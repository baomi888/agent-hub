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


def test_supplement_missing_is_bounded_and_preserves_scores():
    old = doc("2024年图书借阅规定：最多十本")
    new = doc("2025年图书借阅规定：最多八本")
    noise = doc("2025年天气预报")
    question = "比较2024年和2025年图书借阅规定"
    calls = []
    class Index:
        def top(self, query, k):
            calls.append((query, k))
            return [(0, 10), (1, 8)]
    def get_index():
        return [noise, new], Index()
    selected = [(old, 0.1)]
    hits = rag_core._supplement_missing(question, selected, 2, get_index, [])
    assert len(calls) == 1 and calls[0][1] == 2
    assert hits[0] == selected[0]
    assert hits[1][0].page_content == new.page_content and hits[1][1] is None
    assert "supplemental" not in new.metadata
    assessment = rag_core.assess_grounding(hits)
    assert assessment["supplemental_refs"] == [2]
    assert "[2]" in rag_core.grounding_note(assessment)
    assert rag_core.RagPipeline.build_sources(hits)[1]["supplemental"] is True
    assert rag_core._supplement_missing(question, hits, 2, get_index, []) == hits
    assert len(calls) == 1


def test_supplement_does_not_replace_strong_or_unique_evidence():
    question = "比较2024年和2025年图书借阅规定及第十条"
    old = doc("2024年图书借阅规定")
    unique = doc("第十条 图书借阅规定")
    other = doc("图书借阅规定")
    def no_lookup():
        raise AssertionError("没有可替换位置，不应查询")
    for selected in ([(old, 0.1), (other, 0.1)], [(old, 0.1), (unique, 1.8)]):
        assert rag_core._supplement_missing(question, selected, 2, no_lookup, []) == selected
    assert rag_core._supplement_missing("什么是图书借阅", [(old, 0.1)], 2, no_lookup, []) == [(old, 0.1)]


def test_real_bm25_recheck_preserves_known_vector_distance():
    old = doc("2024年图书借阅规定")
    new = doc("2025年图书借阅规定")
    new.id = "new"
    noise = doc("2025年天气预报")
    candidates = [noise, new]
    index = rag_core._BM25([rag_core._tokenize(d.page_content) for d in candidates])
    def get_index():
        return candidates, index
    selected = [(old, 0.1)]
    question = "比较2024年和2025年图书借阅规定"
    hits = rag_core._supplement_missing(question, selected, 2, get_index, [(new, 0.8)])
    assert hits[1][1] == 0.8
    assert hits[1][0].id == "new"
    assert rag_core._supplement_missing(question, selected, 2, get_index, [(new, 3.9)]) == selected


def test_lexical_fallback_is_independent_but_does_not_raise_confidence(monkeypatch):
    monkeypatch.setattr(rag_core.config, "RETRIEVE_MIN_SIM", 0.25)
    question = "图书借阅规定"
    relevant = doc("图书借阅规定：每人十册", source="规则.txt")
    relevant.id = "relevant"
    generic = doc("图书", source="目录.txt")
    generic.id = "generic"
    vec = [(generic, 1.6), (relevant, 1.8)]
    lexical = [(0, 5.0), (1, 1.0)]
    candidates = rag_core._lexical_fallback(question, vec, lexical, [relevant, generic])
    assert len(candidates) == 1
    hits = rag_core.select_diverse(candidates, 2, question=question)
    assert hits[0][1] == 1.8
    assert hits[0][0].page_content == relevant.page_content
    assert "lexical_fallback" not in relevant.metadata  # 缓存索引本体不被污染
    assessment = rag_core.assess_grounding(hits)
    assert assessment["lexical_fallback_refs"] == [1]
    assert assessment["strength"] == "low" and assessment["weak"]
    assert "核对原文" in rag_core.grounding_note(assessment)
    sources = rag_core.RagPipeline.build_sources(hits)
    assert sources[0]["score"] == 0.1 and sources[0]["lexical_fallback"]
    assert rag_core._lexical_fallback(question, [(generic, 0.2), (relevant, 1.8)],
                                      lexical, [relevant, generic]) is None
    assert rag_core._lexical_fallback(question, [(generic, 5.0)], lexical, [relevant, generic]) is None
    assert rag_core._lexical_fallback(question, vec, [(1, 1.0)], [relevant, generic]) is None

