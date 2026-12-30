"""Multi-call reference numbering and literal claim auditing."""

from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from agent.tools import kb_search
from core.citations import citation_warning, strip_phantom_citations
from kb import pipelines, rag_core


def test_agent_searches_share_reference_namespace(monkeypatch):
    first = Document(page_content="甲乙学院报名费350元。", metadata={"source": "a.md"})
    second = Document(page_content="丙丁学院报名费420元。", metadata={
        "source": "b.md", "supplemental": True,
    })
    by_query = {"甲乙": [(first, 0.1)], "丙丁": [(second, None)]}
    pipe = SimpleNamespace(peek=lambda: 2, retrieve_with_score=lambda q, *_: by_query[q])
    monkeypatch.setattr(pipelines, "get_or_create", lambda *_, **__: pipe)
    monkeypatch.setattr("core.data_boundary.kb_origin_map", lambda *_: {})
    bag = []
    cfg = {"configurable": {"owner_id": "u", "kb_id": "kb", "kb_hits": bag}}
    a = kb_search.invoke({"query": "甲乙"}, config=cfg)
    b = kb_search.invoke({"query": "丙丁"}, config=cfg)
    assert "**[1]** a.md" in a and "**[2]** b.md" in b
    assert "【补查候选】[2]" in b
    assert [d.metadata["source"] for d, _ in bag] == ["a.md", "b.md"]
    cards = rag_core.RagPipeline.build_sources(bag)
    assert [(c["id"], c["source"]) for c in cards] == [(1, "a.md"), (2, "b.md")]


def test_exact_citation_range_and_claim_values():
    passages = ["甲乙学院每晚350元。", "丙丁学院每晚420元。"]
    assert not citation_warning("甲乙350元[1]，丙丁420元[2]。", passages)
    assert citation_warning("甲乙420元[1]。", passages)
    assert citation_warning("依据[3]。", passages)
    assert not citation_warning("合计770元[1][2]。", passages)
    assert not citation_warning("另据网页为500元[W1][2]。", passages)
    assert not citation_warning("图片内为500元[2]。", passages, check_values=False)
    assert strip_phantom_citations("甲[1]乙[3]", has_kb=True, kb_ids={1, 2}) == "甲[1]乙"


def test_year_specific_value_cannot_be_borrowed_from_another_year():
    hits = [
        (Document(page_content="甲乙学院2026年住宿费为500元。"), 0.1),
        (Document(page_content="甲乙学院2027年住宿费办法待公布。"), 0.1),
    ]
    result = rag_core.assess_grounding(hits, "甲乙学院2026年和2027年住宿费分别多少？")
    assert result["weak"] and "money" in result["evidence_issues"]


def test_kb_citation_cleanup_preserves_code_indexes():
    text = "示例 `items[9]`，来源[1][9]。\n```py\nprint(values[8])\n```"
    assert strip_phantom_citations(text, has_kb=True, kb_ids={1}) == text.replace("[1][9]", "[1]")


@pytest.mark.parametrize(("question", "body"), [
    ("甲乙学院2026年和2027年住宿费分别多少？", "甲乙学院2026年住宿费500元。2027年住宿费待公布。"),
    ("甲乙大学和丙丁大学住宿费分别多少？", "甲乙大学住宿费待公布。丙丁大学住宿费500元。"),
    ("甲乙大学住宿费多少？", "甲乙大学住宿费待公布。丙丁大学住宿费500元。"),
    ("甲乙大学2027年奖学金具体日期？", "甲乙大学2027年奖学金日期未定。2026年奖学金评选为5月2日。"),
    ("甲乙大学学费多少？", "甲乙大学住宿费为500元。"),
    ("甲乙学院2027年住宿费多少？", "甲乙学院2026年住宿费500元，2027年住宿费待公布。"),
    ("甲乙大学住宿费多少？", "甲乙大学住宿费待公布，丙丁大学住宿费500元。"),
])
def test_nearby_value_does_not_satisfy_a_different_requirement(question, body):
    result = rag_core.assess_grounding([(Document(page_content=body), 0.05)], question)
    assert result["weak"] and result["similarity_strength"] == "high"


def test_values_can_share_an_unambiguous_section():
    doc = Document(page_content="2026年住宿费500元。2027年住宿费600元。", metadata={"section_path": "甲乙学院"})
    assert not rag_core.assess_grounding([(doc, 0.05)], "甲乙学院2026年和2027年住宿费分别多少？")["weak"]


def test_comma_does_not_split_one_fact_into_unrelated_fragments():
    hit = Document(page_content="甲乙学院2027年住宿费，标准为500元。")
    assert not rag_core.assess_grounding([(hit, 0.05)], "甲乙学院2027年住宿费多少？")["weak"]
