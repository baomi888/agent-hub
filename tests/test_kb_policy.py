from langchain_core.documents import Document

from kb import policy, rag_core


def doc(text, **metadata):
    return Document(page_content=text, metadata=metadata)


def test_explicit_policy_dates_and_source_card(tmp_path):
    p = tmp_path / "规定.txt"
    p.write_text(
        "本办法自2025年1月1日起施行。\n有效期至：2025-12-31\n2024级学生适用本规定。",
        encoding="utf-8",
    )
    docs = rag_core.load_document(str(p), p.name)
    meta = docs[0].metadata
    assert meta["effective_from"] == "2025-01-01"
    assert meta["effective_through"] == "2025-12-31"
    chunk = rag_core.split_documents(docs, 100, 5)[0]
    sources = rag_core.RagPipeline.build_sources([(chunk, 0.1)])
    assert sources[0]["effective_from"] == "2025-01-01"
    note = rag_core.grounding_note(rag_core.assess_grounding([(chunk, 0.1)]))
    assert "[1]" in note and "2025-12-31" in note


def test_ambiguous_invalid_and_non_policy_dates_do_not_guess():
    assert policy.extract_validity([doc("发布于2025年1月1日。申请截止2025年6月1日。")]) == {}
    assert policy.extract_validity([doc("本办法自2025年2月30日起施行。")]) == {}
    assert policy.extract_validity([doc("本规定自2024年1月1日起执行。\n生效日期：2025-01-01")]) == {}
    assert policy.extract_validity([doc("生效日期：2025-01-01\n有效期至：2024-01-01")]) == {}


def test_query_period_and_year_comparison():
    assert policy.query_period("2025年3月1日能申请吗") == ("2025-03-01", "2025-03-01")
    assert policy.query_period("2024年2月") == ("2024-02-01", "2024-02-29")
    assert policy.query_period("2025级申请") is None
    assert policy.query_period("比较2024年和2025年的规定") is None
    assert policy.query_period("2025年2月30日") is None


def test_time_bias_only_prefers_explicit_compatible_evidence():
    old = doc("借阅规定", effective_from="2024-01-01", effective_through="2024-12-31")
    new = doc("借阅规定", effective_from="2025-01-01", effective_through="2025-12-31")
    unknown = doc("不清楚日期")
    candidates = [(old, 0.2), (new, 0.24), (unknown, 0.24)]
    assert rag_core.select_diverse(candidates, 1, question="2025年借阅规定")[0][0] == new
    assert rag_core.select_diverse(candidates, 1, question="2024年借阅规定")[0][0] == old
    assert rag_core.select_diverse(candidates, 1, question="比较2024年和2025年")[0][0] == old
    assert policy.time_bias(unknown.metadata, ("2025-01-01", "2025-12-31")) == 0
    assert policy.time_bias(new.metadata, ("2025-12-31", "2025-12-31")) > 0


def test_conflicts_are_conservative_and_cited():
    a = doc("校赛报名截止日期为2025年5月9日。", source="校赛通知.txt", original_digest="a")
    b = doc("校赛报名截止日期：2025-05-10", source="校赛通知 (2).txt", original_digest="b")
    hits = [(a, 0.1), (b, 0.2)]
    assessment = rag_core.assess_grounding(hits)
    assert assessment["policy_conflicts"] == [[1, 2]]
    assert "[1] 与 [2]" in rag_core.grounding_note(assessment)
    assert policy.possible_conflicts([(a, 0.1), (a, 0.2)]) == []
    for other in (
        doc(b.page_content, source="其他竞赛.txt"),
        doc("院赛报名截止日期：2025-05-10", source=b.metadata["source"]),
        doc("校赛报名截止日期：2025-05-09", source=b.metadata["source"]),
        doc("校赛报名截止日期：2025-05-10（特殊情况）", source=b.metadata["source"]),
        doc("校赛报名截止日期：2025-05-10", source=b.metadata["source"], original_digest="a"),
    ):
        assert policy.possible_conflicts([(a, 0.1), (other, 0.2)]) == []
    a.metadata["effective_through"] = "2025-05-09"
    b.metadata["effective_from"] = "2025-05-10"
    assert policy.possible_conflicts(hits) == []

