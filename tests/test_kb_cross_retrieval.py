"""Regression for mixed-channel and cross-document retrieval."""

from types import SimpleNamespace

import chromadb
import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from kb import pipelines
from kb import rag_core as rc


def doc(key, text, source=None, digest="v1"):
    return Document(id=key, page_content=text, metadata={
        "source": source or key + ".md", "original_digest": digest,
    })


def test_missing_clause_keeps_only_matching_keyword_candidate(monkeypatch):
    monkeypatch.setattr(rc.config, "RETRIEVE_MIN_SIM", 0.25)
    standard = doc("standard", "财务差旅住宿报销上限每晚350元。")
    voucher = doc("voucher", "报销凭证必须包含电子发票和行程单。")
    noise = doc("noise", "其他制度：员工考勤登记。")
    question = "差旅住宿报销上限及报销凭证分别是什么？"
    merged = [(standard, 0.4, 1.0), (voucher, 1.6, 0.97), (noise, 1.8, 0.9)]
    retained = rc._retain_missing_facets(question, merged, {"standard", "voucher", "noise"})
    assert retained[1][0].metadata["lexical_fallback"]
    assert retained[1][1:] == (1.6, 0.97)
    assert not retained[2][0].metadata.get("lexical_fallback")
    assert not voucher.metadata.get("lexical_fallback")
    hits = rc.select_diverse(retained, 2, question=question)
    assert {d.id for d, _ in hits} == {"standard", "voucher"}
    assert "向量依据不足" in rc.grounding_note(rc.assess_grounding(hits, question))


def test_heading_does_not_displace_other_document_or_merge_versions():
    title = doc("title", "# 甲乙学院补充规定", "a.md")
    body = doc("body", "甲乙学院申请材料需提交成绩单及申请书。", "a.md")
    other = doc("other", "丙丁学院申请材料需提交获奖证明。", "b.md")
    different_version = doc("new", "# 新版甲乙学院补充规定", "a.md", "v2")
    hits = rc.select_diverse([(title, 0.02), (body, 0.1), (other, 0.25)], 2)
    assert {d.id for d, _ in hits} == {"body", "other"}
    hits = rc.select_diverse([(different_version, 0.01), (body, 0.1)], 2)
    assert {d.id for d, _ in hits} == {"new", "body"}


@pytest.mark.parametrize("fetch_mult", [1, 3])
def test_top_one_mixed_search_does_not_bypass_keywords(monkeypatch, fetch_mult):
    pipe = rc.RagPipeline("kb_top_one_cross_regression")
    noise = doc("noise", "设备运行日志和人员登记。")
    target = doc("target", "设备编号 AX-731 的保修期限为三年。")
    docs = [noise, target]
    index = rc._BM25([rc._tokenize(d.page_content) for d in docs])
    monkeypatch.setattr(rc.embed_guard, "check", lambda _: None)
    monkeypatch.setattr(rc.config, "HYBRID_ENABLED", True)
    monkeypatch.setattr(rc.config, "RETRIEVE_FETCH_MULT", fetch_mult)
    monkeypatch.setattr(rc, "_embed_query", lambda _: [1.0])
    monkeypatch.setattr(rc, "_get_bm25", lambda *_: (docs, index))
    pipe._vs = SimpleNamespace(
        _collection=SimpleNamespace(count=lambda: len(docs)),
        similarity_search_by_vector_with_relevance_scores=lambda *_, k: [(noise, 0.1), (target, 0.2)][:k],
    )
    try:
        hits = pipe.retrieve_with_score("AX-731 保修期限", 1)
        assert [(d.id, score) for d, score in hits] == [("target", 0.2)]
    finally:
        rc._cache_invalidate(pipe.collection_name)


def test_high_scoring_title_cannot_block_body_keyword_fallback(monkeypatch):
    monkeypatch.setattr(rc.config, "RETRIEVE_MIN_SIM", 0.25)
    heading = doc("title", "# 甲乙学院", "a.md")
    body = doc("body", "申请材料需提交成绩单与申请表。", "a.md")
    result = rc._lexical_fallback(
        "甲乙学院申请材料", [(heading, 0.05), (body, 1.9)], [(0, 3.0), (1, 2.0)], [heading, body],
    )
    assert result is not None
    assert [(d.id, score) for d, score, _ in result] == [("body", 1.9)]
    assert result[0][0].metadata["lexical_fallback"]


def test_heading_rank_supports_body_without_borrowing_distance():
    title = doc("title", "# 北山大学缓考", "rules.md")
    title.metadata["section_path"] = "北山大学缓考"
    body = doc("body", "考试成绩暂缓登记。", "rules.md")
    body.metadata["section_path"] = "北山大学缓考 / 成绩"
    other = doc("other", "南山大学缓考流程。", "misc.md")
    q = "北山大学缓考成绩如何登记？"
    hits = rc.select_diverse([(title, 0.1, 1.0), (other, 0.3, 0.9), (body, 0.8, 0.7)], 1, question=q)
    assert hits == [(body, 0.8)]
    body.metadata["section_path"] = "其他规定 / 成绩"
    assert rc.select_diverse([(title, 0.1, 1.0), (other, 0.3, 0.9), (body, 0.8, 0.7)], 1,
                             question=q) == [(other, 0.3)]


def test_side_topic_cannot_replace_exact_comparison():
    q = "东海学院与西部学院在毕业论文答辩时间方面有什么区别？"
    first = doc("a", "东海学院毕业论文答辩时间为5月。")
    other = doc("b", "西部学院毕业论文答辩时间为6月。")
    noise = doc("noise", "西部学院毕业论文格式要求与提交时间。")
    hits = rc.select_diverse([(first, 0.1, 1.0), (noise, 0.2, 0.99), (other, 0.8, 0.6)], 2, question=q)
    assert {d.id for d, _ in hits} == {"a", "b"}


@pytest.mark.parametrize("hybrid", [False, True])
def test_public_search_ranks_only_visible_sources(tmp_path, monkeypatch, hybrid):
    class FixedEmbeddings(Embeddings):
        def embed_documents(self, texts):
            return [[1.0, 0.0] if t.startswith("private") else [0.8, 0.6] for t in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    path = str(tmp_path / "chroma")
    monkeypatch.setattr(rc.config, "PERSIST_DIR", path)
    monkeypatch.setattr(rc, "_CHROMA_CLIENT", chromadb.PersistentClient(path=path))
    monkeypatch.setattr(rc, "get_embeddings", FixedEmbeddings)
    monkeypatch.setattr(rc, "_embed_query", lambda _: [1.0, 0.0])
    monkeypatch.setattr(rc.config, "HYBRID_ENABLED", hybrid)
    monkeypatch.setattr(rc.config, "HYBRID_MAX_DOCS", 4)
    monkeypatch.setattr(rc.config, "RETRIEVAL_BIAS_ENABLED", False)
    pipe = rc.RagPipeline("kb_public_scope_regression")
    private = [doc(f"hidden-{i}", f"private 设备 AX-731 保修期限 {i}", "private.md") for i in range(110)]
    public = [doc("public-a", "设备 AX-731 保修三年", "a.md"), doc("public-b", "设备 AX-731 保修五年", "b.md")]
    pipe.store_chunks(private + public, "rebuild", 500, 0, defer_topics=True)
    visible = {"a.md"}
    monkeypatch.setattr(pipelines, "visible_names", lambda _: set(visible))
    reader = pipelines.public_reader("kb", pipe)
    try:
        query = "设备 AX-731 保修期限"
        assert pipe.retrieve_with_score(query, 1, "u")[0][0].metadata["source"] == "private.md"
        assert [d.metadata["source"] for d, _ in reader.retrieve_with_score(query, 1, "u")] == ["a.md"]
        visible.clear()
        visible.add("b.md")
        assert [d.metadata["source"] for d, _ in reader.retrieve_with_score(query, 1, "u")] == ["b.md"]
        if hybrid:
            assert (pipe.collection_name, frozenset({"a.md"})) in rc._BM25_CACHE
        pipe.delete_by_source("b.md")
        assert reader.retrieve_with_score(query, 1, "u") == []
        assert (pipe.collection_name, frozenset({"a.md"})) not in rc._BM25_CACHE
        visible.clear()
        assert reader.retrieve_with_score(query, 1, "u") == []
    finally:
        pipe.delete()
