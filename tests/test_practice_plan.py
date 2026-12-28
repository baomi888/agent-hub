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
