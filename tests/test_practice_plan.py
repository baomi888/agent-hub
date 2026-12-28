import asyncio

import pytest

from core.practice_schema import PracticeBatchReview, PracticeDraft
from service.practice import detect_practice_intent
from service.practice_deepseek import DeepSeekPracticeAdapter, check_figures, practice_plan


def test_mixed():
    request = "根据两份复习资料出名词解释、选择题10道填空题10道论述题、简答题"
    assert detect_practice_intent(request)
    assert practice_plan(request) == [("名词解释",1),("选择题",10),("填空题",10),("论述题",1),("简答题",1)]
    assert len(practice_plan("出名词解释、选择题、填空题、论述题、简答题各20道")) == 10
    with pytest.raises(ValueError):
        practice_plan("出101道题")


def test_hundred():
    class Fake(DeepSeekPracticeAdapter):
        def __init__(self):
            self.calls = 0

        async def _request(self, pair, data, instruction):
            self.calls += 1
            if "request" in data:
                return PracticeDraft(title="复习", introduction="练习", questions=[
                    dict(question_id=str(i), prompt=f"{self.calls}-{i} ___", kind="fill_blank", answers=["1"])
                    for i in range(10)])
            return PracticeBatchReview(overview="总评", items=[
                dict(question_id=q["question_id"], verdict="correct", feedback="正确")
                for q in data["questions"]])

    adapter = Fake()
    draft = asyncio.run(adapter.generate("出100道填空题", "资料"))
    review = asyncio.run(adapter.assess_batch({"questions": draft.model_dump()["questions"]}))
    assert adapter.calls == 20
    assert [x.question_id for x in review.items] == [f"q{i}" for i in range(1,101)]


def test_duplicate_batch_is_topped_up_instead_of_failing():
    """100 题的第二批常复述第一批题干：丢重复 + 带避重清单补题，不能整次失败。"""
    class Fake(DeepSeekPracticeAdapter):
        def __init__(self):
            self.calls = 0
            self.seen_instructions = []

        async def _generate_batch(self, question, source_snapshot, diverse=False):
            self.calls += 1
            self.seen_instructions.append((question, diverse))
            if self.calls == 2:
                base = 100  # 整批复述第一批题干
            else:
                base = self.calls * 100
            return PracticeDraft(title="复习", introduction="练习", questions=[
                dict(question_id=f"x{base+i}", prompt=f"题干{base+i} ___", kind="fill_blank", answers=["1"])
                for i in range(10)])

    adapter = Fake()
    draft = asyncio.run(adapter.generate("出20道填空题", "资料"))
    assert adapter.calls == 3, "第二批重复后应补一批，而不是重试后整次失败"
    assert len(draft.questions) == 20
    assert len({q.prompt for q in draft.questions}) == 20
    assert [q.question_id for q in draft.questions] == [f"q{i}" for i in range(1, 21)]
    retry_task, retry_diverse = adapter.seen_instructions[2]
    assert "题干" in retry_task and "不能重复" in retry_task, "补题请求必须带已出题干避重清单"
    assert retry_diverse is True, "补题应使用更高的生成温度"


def test_all_duplicate_batches_still_fail():
    """模型四次都只复述同一题：仍要报错，不能悄悄少给题。"""
    class Fake(DeepSeekPracticeAdapter):
        def __init__(self):
            self.calls = 0

        async def _generate_batch(self, question, source_snapshot, diverse=False):
            self.calls += 1
            return PracticeDraft(title="复习", introduction="练习", questions=[
                dict(question_id=f"x{i}", prompt="同一题 ___", kind="fill_blank", answers=["1"])
                for i in range(10)])

    adapter = Fake()
    with pytest.raises(ValueError, match="重复"):
        asyncio.run(adapter.generate("出20道填空题", "资料"))
    assert adapter.calls == 4


def test_short_batch_is_topped_up():
    """模型只给了不足题数的批次：按缺额补题，最终题数精确。"""
    class Fake(DeepSeekPracticeAdapter):
        def __init__(self):
            self.calls = 0

        async def _generate_batch(self, question, source_snapshot, diverse=False):
            self.calls += 1
            n = 6 if self.calls == 1 else 4
            base = 0 if self.calls == 1 else 100
            return PracticeDraft(title="复习", introduction="练习", questions=[
                dict(question_id=f"x{base+i}", prompt=f"补题{base+i} ___", kind="fill_blank", answers=["1"])
                for i in range(n)])

    adapter = Fake()
    draft = asyncio.run(adapter.generate("出10道填空题", "资料"))
    assert adapter.calls == 2
    assert len(draft.questions) == 10
    assert [q.question_id for q in draft.questions] == [f"q{i}" for i in range(1, 11)]


def test_figures():
    prompt = "如图，求导体内的电流___"
    source = "【材料1】"+prompt+"〔kbimg:k:a.png〕【材料2】〔kbimg:k:b.png〕"
    draft = PracticeDraft(title="题", introduction="答", questions=[
        dict(question_id="q", prompt=prompt, kind="fill_blank", answers=["1"])])
    for ref in ("b.png","fake.png",None,"a.png"):
        q = draft.questions[0]
        imgs = [{"src": "kbimg:k:" + ref}] if ref else []
        draft.questions[0] = type(q).model_validate({**q.model_dump(), "images": imgs})
        if ref == "a.png":
            check_figures(draft, source)
        else:
            with pytest.raises(ValueError):
                check_figures(draft, source)
