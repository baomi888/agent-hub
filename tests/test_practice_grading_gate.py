"""批阅判分分流（2026-12-27）的回归测试。

用户实测：标准答案不是 B，交卷解析却判"选 B 正确"—— 客观题的对错
本来是代码按标准答案判出来的（practice_attempts.correct），模型批阅
却自己重新推理改了结论。

分流原则：客观题模型只讲题、不改卷。三层防线：
  1. 批阅上下文带 local_correct（store 层，本文件）；
  2. 提示词硬约束（service 层，prompt 内容测试钉住）；
  3. verdict 数据闸（api 层，模型判错也在落库/下发前纠正）。
"""

import pytest
from pydantic import ValidationError

from api.practice import _enforce_batch_verdicts
from api.practice_review import _enforce_local_verdict
from core.practice_schema import PracticeAssessment
from core.practice_store import PracticeStore


@pytest.fixture
def store(tmp_path):
    import sqlite3

    path = str(tmp_path / "practice.db")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE conversations(id TEXT PRIMARY KEY, owner_id TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT,
                content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'done');
            INSERT INTO conversations VALUES ('s', 'alice');
            INSERT INTO messages(id, conversation_id, role, status) VALUES
                (1, 's', 'assistant', 'done'), (3, 's', 'user', 'done');
        """)
    return PracticeStore(path)


def draft():
    return {
        "title": "判分分流",
        "introduction": "请作答",
        "questions": [
            {
                "question_id": "q1",
                "kind": "single_choice",
                "prompt": "零点定理要求区间端点函数值满足什么？",
                "options": [{"id": "A", "text": "异号"}, {"id": "B", "text": "同号"}],
                "answers": ["A"],
            },
            {
                "question_id": "q2",
                "kind": "short_answer",
                "prompt": "简述零点定理。",
                "rubric": "要提到连续与端点异号",
                "example_answer": "闭区间连续且端点异号，则存在零点。",
            },
        ],
    }


def test_batch_context_carries_local_verdict(store):
    """交给模型的上下文里必须带代码判的分：答错 False、答对 True、简答 None。"""
    part = store.freeze("alice", "s", 1, draft(), "SRC", "m")
    store.submit("alice", "s", part["artifact_id"], "a1", "q1", part["revision"], "B")  # 标准答案 A → False
    store.submit("alice", "s", part["artifact_id"], "a2", "q2", part["revision"], "随便写的")
    ctx = store.batch_review_context("alice", "s", part["artifact_id"])
    by_qid = {q["question_id"]: q["local_correct"] for q in ctx["questions"]}
    assert by_qid["q1"] is False, "选 B 是错的，代码判分必须是 False"
    assert by_qid["q2"] is None, "简答题才轮到模型评"


def test_single_review_context_carries_local_verdict(store):
    """单题评阅上下文同样带 local_correct。"""
    part = store.freeze("alice", "s", 1, draft(), "SRC", "m")
    store.submit("alice", "s", part["artifact_id"], "a1", "q1", part["revision"], "B")
    ctx = store.review_context("alice", "s", part["artifact_id"], "a1")
    assert ctx["local_correct"] is False


def test_gate_overrides_wrong_model_verdict(store):
    """数据闸：模型判 correct 但代码判 False → 落库前改回 incorrect。"""
    part = store.freeze("alice", "s", 1, draft(), "SRC", "m")
    store.submit("alice", "s", part["artifact_id"], "a1", "q1", part["revision"], "B")
    ctx = store.batch_review_context("alice", "s", part["artifact_id"])
    from core.practice_schema import PracticeBatchItem, PracticeBatchReview

    review = PracticeBatchReview.model_validate(
        {
            "overview": "整组全对。",
            "items": [{"question_id": "q1", "verdict": "correct", "feedback": "你答对了。"}],
        }
    )
    assert _enforce_batch_verdicts(ctx, review) == 1
    assert review.items[0].verdict == "incorrect"


def test_gate_keeps_consistent_verdicts(store):
    """模型判分与代码一致时零改写；简答题（None）任何 verdict 都不动。"""
    part = store.freeze("alice", "s", 1, draft(), "SRC", "m")
    store.submit("alice", "s", part["artifact_id"], "a1", "q1", part["revision"], "A")  # 对
    store.submit("alice", "s", part["artifact_id"], "a2", "q2", part["revision"], "答案")
    ctx = store.batch_review_context("alice", "s", part["artifact_id"])
    from core.practice_schema import PracticeBatchReview

    review = PracticeBatchReview.model_validate(
        {
            "overview": "简答讲到位，选择也对。",
            "items": [
                {"question_id": "q1", "verdict": "correct", "feedback": "记对了。"},
                {"question_id": "q2", "verdict": "partial", "feedback": "漏了连续性。"},
            ],
        }
    )
    assert _enforce_batch_verdicts(ctx, review) == 0
    assert [i.verdict for i in review.items] == ["correct", "partial"]


def test_single_gate_overrides_and_keeps_short_answer():
    """单题数据闸：客观题错判被纠正，简答题（local_correct=None）原样放行。"""
    wrong = PracticeAssessment(verdict="correct", feedback="x", reference_answer="y")
    fixed = _enforce_local_verdict(wrong, False)
    assert fixed.verdict == "incorrect"
    assert fixed.feedback == "x", "闸只改 verdict，讲解文字出自模型"

    flipped = _enforce_local_verdict(
        PracticeAssessment(verdict="incorrect", feedback="x", reference_answer="y"), True
    )
    assert flipped.verdict == "correct"

    short = PracticeAssessment(verdict="uncertain", feedback="x", reference_answer="y")
    assert _enforce_local_verdict(short, None) is short, "简答题闸不干预"

    consistent = _enforce_local_verdict(wrong, True)
    assert consistent is wrong, "模型判分与代码一致时返回原对象"


def test_generate_prompt_pins_answer_and_count_rules():
    """提示词锚点：材料标准答案照抄、数量 1–50（防提示词回退）。"""
    from service.practice_deepseek import GENERATE_PAIR

    async def fake_generate():
        return None

    # GENERATE_PAIR 的 instruction 在 generate() 里拼装，这里直接钉适配器源码
    import inspect

    from service.practice_deepseek import DeepSeekPracticeAdapter

    src = inspect.getsource(DeepSeekPracticeAdapter.generate)
    assert "1–50 题" in src, "出题数量表述必须与 50 上限一致"
    assert "标准答案完全一致" in src, "材料带标准答案的题必须照抄"
    assert "绝对不要凭自己的理解改判" in src

    src_batch = inspect.getsource(DeepSeekPracticeAdapter.assess_batch)
    assert "local_correct" in src_batch, "整组批阅提示词必须钉 local_correct"
    src_single = inspect.getsource(DeepSeekPracticeAdapter.assess)
    assert "local_correct" in src_single, "单题批阅提示词必须钉 local_correct"


def test_schema_allows_fifty_and_rejects_fiftyone():
    from core.practice_schema import validate_batch_review

    def item(i):
        return {"question_id": f"q{i}", "verdict": "correct", "feedback": "讲解。"}

    payload = {"overview": "总评。", "items": [item(i) for i in range(1, 51)]}
    ids = [f"q{i}" for i in range(1, 51)]
    assert len(validate_batch_review(payload, ids).items) == 50
    with pytest.raises(ValidationError):
        validate_batch_review(
            {"overview": "总评。", "items": [item(i) for i in range(1, 52)]}, ids + ["q51"]
        )
