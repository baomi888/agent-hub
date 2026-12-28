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
    assert not check("甲乙大学住宿有哪些费用？", "甲乙大学住宿费用包括网络费和水电费。")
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
        chosen = [texts[key] for key in expected] if expected else list(texts.values())
        # Stress the actual grounding contract with deliberately high similarity,
        # not just the lexical checker or a weak fake embedding.
        hits = [(Document(page_content=value), 0.05) for value in chosen]
        g = assess_grounding(hits, question)
        assert g["similarity_strength"] == "high", question
        assert g["weak"] == (not expected), (question, g)
        assert g["strength"] == ("high" if expected else "medium"), (question, g)


def test_high_similarity_does_not_override_missing_facts():
    hits = [(Document(page_content="甲乙大学图书馆2026年借阅规则：可借30册。"), 0.05)]
    g = assess_grounding(hits, "甲乙大学2028年国家奖学金具体日期？")
    assert g["similarity_strength"] == "high"
    assert g["strength"] == "medium" and g["weak"]
    assert g["best"] == assess_grounding(hits)["best"]
    assert "限定条件未核实" in grounding_note(g)
    assert "只回答有直接证据的部分" in grounding_note(g)
    assert assess_grounding(hits, "甲乙大学图书馆借阅额度多少？")["strength"] == "high"


def test_dates_cannot_be_borrowed_from_unrelated_paragraph():
    assert "date" in check(
        "甲乙大学奖学金申请截止日期？",
        "甲乙大学奖学金申请流程：提交表格。图书馆预约截止日期5月2日。",
    )


def test_explicit_validity_interval_is_not_publication_date():
    doc = Document(page_content="甲乙大学图书馆借阅规则：每人20册。", metadata={
        "effective_from": "2026-01-01", "effective_through": "2028-12-31",
    })
    assert not evidence.check("甲乙大学2027年图书馆借阅规则？", [(doc, 0.1)], _tokenize)
    assert "year:2029" in evidence.check("甲乙大学2029年图书馆借阅规则？", [(doc, 0.1)], _tokenize)
