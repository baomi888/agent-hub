"""Use-case tests deliberately use independent generator and storage implementations."""

import asyncio
import importlib

import pytest


def test_only_explicit_practice_requests_route_to_practice():
    service = importlib.import_module("service.practice")
    for text in ["考我两个函数", "请根据对话生成练习", "给我出三道题", "帮我出题", "生成两道单选题"]:
        assert service.detect_practice_intent(text), text
    for text in [
        "解释 json.load 的用法",
        "不要考我，先解释",
        "不用出题",
        "练习有什么意义",
        "这个考试题怎么做",
        "“考我”是什么意思",
        "现在不出题，先讲解",
        "不考我了，继续解释",
        "请解释这道题的出题背景",
        "分析这道题的出题意图",
    ]:
        assert not service.detect_practice_intent(text), text


def test_recent_snapshot_excludes_system_and_bounds_whole_serialization():
    service = importlib.import_module("service.practice")
    history = [
        {"role": "system", "content": "secret instructions"},
        {"role": "user", "content": "older" * 10000},
        {"role": "assistant", "content": "recent material"},
    ]
    snapshot = service.freeze_source_snapshot(history)
    assert len(snapshot) <= 16000
    assert "secret instructions" not in snapshot
    assert "recent material" in snapshot
    assert snapshot.index("user:") < snapshot.index("assistant:")


def test_generation_freezes_validated_draft_with_injected_model():
    service = importlib.import_module("service.practice")
    from core.practice_schema import validate_draft
    from service.practice_deepseek import GENERATE_PAIR

    calls = []

    class Generator:
        model = "independent-test-model"

        async def generate(self, question, source_snapshot):
            calls.append((question, source_snapshot))
            return validate_draft(GENERATE_PAIR.example)

    class Store:
        def freeze(self, *args):
            calls.append(args)
            return {"part_id": "saved"}

    result = asyncio.run(
        service.PracticeService(Generator(), Store()).generate(
            "owner", "sid", "mid", "考我两个函数", [{"role": "assistant", "content": "json loads"}]
        )
    )
    assert result == {"part_id": "saved"}
    assert calls[0][0] == "考我两个函数"
    assert calls[1][:3] == ("owner", "sid", "mid")
    assert calls[1][-1] == "independent-test-model"
    assert calls[1][-2] == calls[0][1]


def test_invalid_generation_does_not_freeze_half_card():
    service = importlib.import_module("service.practice")

    class Generator:
        model = "test"

        async def generate(self, *args):
            return {"title": "broken"}

    class Store:
        def freeze(self, *args):
            pytest.fail("must not freeze invalid output")

    with pytest.raises(ValueError):
        asyncio.run(service.PracticeService(Generator(), Store()).generate("o", "s", "m", "考我", []))


def test_review_preserves_exact_frozen_context_and_validates_result():
    service = importlib.import_module("service.practice_review")
    context = {
        "question": {"prompt": "Explain load/loads"},
        "answer": "my answer",
        "rubric": "frozen rubric",
        "source_snapshot": "frozen source",
    }
    seen = []

    class Reviewer:
        async def assess(self, value):
            seen.append(value)
            return {
                "verdict": "partial",
                "feedback": "需要区分文件和字符串。",
                "reference_answer": "load 读文件；loads 读字符串。",
            }

    result = asyncio.run(service.ReviewService(Reviewer(), object()).assess(context))
    assert seen == [context]
    assert result.verdict == "partial"


def test_cancellation_waits_for_freeze_commit_without_blocking_loop():
    import threading

    service = importlib.import_module("service.practice")
    from service.practice_deepseek import GENERATE_PAIR

    entered, release = threading.Event(), threading.Event()
    committed = []

    class Generator:
        model = "test"

        async def generate(self, *args):
            return GENERATE_PAIR.example

    class Store:
        def freeze(self, *args):
            entered.set()
            assert release.wait(3)
            committed.append(args[2])
            return {"part_id": "durable"}

    async def scenario():
        task = asyncio.create_task(service.PracticeService(Generator(), Store()).generate("o", "s", 5, "考我", []))
        try:
            await asyncio.wait_for(asyncio.to_thread(entered.wait, 2), 2.5)
            assert entered.is_set()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()  # Repeated cancellation must not abandon the pending write.
            await asyncio.sleep(0)
            assert not task.done()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert committed == [5]
        finally:
            release.set()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "text",
    [
        "别给我出题",
        "我不想让你考我",
        "请先不要生成练习",
        "不是让你出题，是想了解出题方法",
        "他问“考我两个函数”，是什么意思",
        "别考我了，先解释",
    ],
)
def test_negated_requests_are_not_generation(text):
    assert not importlib.import_module("service.practice").detect_practice_intent(text)


def test_review_rejects_unstructured_or_empty_feedback():
    from service.practice_review import ReviewService

    class Reviewer:
        async def assess(self, value):
            return {"verdict": "correct", "feedback": "", "reference_answer": "x"}

    with pytest.raises(ValueError):
        asyncio.run(ReviewService(Reviewer(), object()).assess({}))


def test_original_choice_answer_checks_text_not_original_letter():
    from core.practice_schema import PracticeDraft
    from service.practice_deepseek import check_original_answers

    source = "【材料1】甲题库\n1. 数据清洗工具是什么？\nA. Kettle\nB. Word\n答案：A"
    draft = PracticeDraft.model_validate({
        "title": "练习", "introduction": "作答",
        "questions": [{
            "question_id": "q1", "kind": "single_choice", "prompt": "数据清洗工具是什么？",
            "options": [{"id": "A", "text": "Word"}, {"id": "B", "text": "Kettle"}],
            "answers": ["B"],
        }],
    })
    check_original_answers(draft, source)
    draft.questions[0].answers = ["A"]
    with pytest.raises(ValueError, match="标准答案不一致"):
        check_original_answers(draft, source)
    draft.questions[0].answers = ["B"]
    conflicting = source + "\n\n【材料2】乙题库\n1. 数据清洗工具是什么？\nA. Kettle\nB. Word\n答案：B"
    with pytest.raises(ValueError, match="标准答案不一致"):
        check_original_answers(draft, conflicting)
