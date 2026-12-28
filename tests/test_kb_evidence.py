import json
from pathlib import Path

import pytest
from langchain_core.documents import Document

from kb import evidence
from kb.rag_core import _tokenize, assess_grounding, grounding_note


def check(question, *texts):
    return evidence.check(question, [(Document(page_content=t), 0.05) for t in texts], _tokenize)


@pytest.mark.parametrize(("question", "text", "issue"), [
    ("甲乙大学2028年奖学金具体日期？", "甲乙大学奖学金规定：2027年5月1日评选。", "year:2028"),
    ("甲乙大学申请截止日期？", "甲乙大学申请流程（网页发布日期2026年4月10日）：提交表格。", "date"),
    ("甲乙大学游泳馆票价多少？", "甲乙大学图书馆借阅规则：借期30天。", "topic"),
    ("甲乙大学预约书在哪个楼层？", "甲乙大学预约后通知取书。", "floor"),
    ("甲乙大学学费多少？", "丙丁大学学费为5000元。", "scope:甲乙大学"),
])
def test_missing_explicit_requirements(question, text, issue):
    assert issue in check(question, text)


def test_positive_and_partial_requirements():
    assert not check("甲乙大学游泳馆票价多少？", "甲乙大学游泳馆对学生免费开放。")
    assert not check("甲乙大学2028年报名具体日期？", "甲乙大学2028年报名日期为5月1日。")
    assert not check("甲乙大学预约书在哪个楼层？", "甲乙大学预约书在地下一层取书。")
    assert not check("比较甲乙大学和丙丁大学学费多少？", "甲乙大学学费5000元。", "丙丁大学学费6000元。")
    assert "scope:丙丁大学" in check("比较甲乙大学和丙丁大学学费多少？", "甲乙大学学费5000元。")
    assert "money" in check("甲乙大学游泳馆票价多少？", "甲乙大学游泳馆开放。", "丙丁大学游泳馆票价30元。")


@pytest.mark.parametrize("dataset", ["campus_public_cases.json", "campus_holdout_cases.json"])
def test_campus_explicit_requirements(dataset):
    data = json.loads((Path(__file__).resolve().parents[1] / "tools" / dataset).read_text(encoding="utf-8"))
    for _category, question, expected, _ in data["cases"]:
        texts = data["documents"]
        if not expected:
            assert check(question, *texts.values()), question
        else:
            assert not check(question, *(texts[key] for key in expected)), question


def test_high_similarity_does_not_override_missing_facts():
    hits = [(Document(page_content="甲乙大学图书馆2026年借阅规则：可借30册。"), 0.05)]
    g = assess_grounding(hits, "甲乙大学2028年国家奖学金具体日期？")
    assert g["similarity_strength"] == "high"
    assert g["strength"] == "medium" and g["weak"]
    assert g["best"] == assess_grounding(hits)["best"]
    assert "限定条件未核实" in grounding_note(g)
    assert "只回答有直接证据的部分" in grounding_note(g)
    assert assess_grounding(hits, "甲乙大学图书馆借阅额度多少？")["strength"] == "high"
