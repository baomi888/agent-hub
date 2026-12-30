"""Explicit comparison recall: exercise real ranking without network services."""

from types import SimpleNamespace

from langchain_core.documents import Document

from kb import rag_core as rc

QUESTION = "比较北港学院和南川学院的奖学金申请材料分别是什么"


def _doc(text, school, key):
    return Document(page_content=text, id=key,
                    metadata={"source": key + ".md", "section_path": school + " / 奖学金"})


def _corpus():
    north = [_doc("北港学院奖学金申请材料包含成绩单、申请书。" * 2, "北港学院", str(i))
             for i in range(16)]
    south = _doc("奖学金申请材料包含获奖证明。", "南川学院", "south")
    unrelated = _doc("体育训练地点与运动场开放安排。", "南川学院", "noise")
    docs = [*north, south, unrelated]
    index = rc._BM25([rc._tokenize(d.page_content) for d in docs],
                     {i: rc._section_terms(d) for i, d in enumerate(docs)})
    return docs, index


def test_missing_comparison_candidate_is_rescued_with_original_score():
    docs, index = _corpus()
    # Simulate a truncated first pass containing only the dominant source.
    original = [(i, score) for i, score in index.top(QUESTION, len(docs))
                if docs[i].id not in {"south", "noise"}][:3]
    assert all(docs[i].id != "south" for i, _ in original)
    expanded = rc._expand_comparison_keywords(QUESTION, original, docs, index)
    assert expanded[:3] == original
    new = expanded[3:]
    assert len(new) == 1 and docs[new[0][0]].id == "south"
    assert new[0][1] == index.scores(QUESTION)[new[0][0]]
    assert rc._expand_comparison_keywords("北港学院奖学金申请材料", original, docs, index) == original
    # Once both sides are represented, no additional lexical pass is needed.
    assert rc._expand_comparison_keywords(QUESTION, expanded, docs, index) == expanded


def test_comparison_reserves_slot_without_lowering_vector_gate(monkeypatch):
    monkeypatch.setattr(rc.config, "RETRIEVE_MIN_SIM", 0.25)
    a = _doc("北港学院奖学金申请材料需要成绩单", "北港学院", "a")
    a2 = _doc("北港学院奖学金申请材料还需班主任签字", "北港学院", "a2")
    b = _doc("奖学金申请材料需要获奖证明", "南川学院", "b")
    noise = _doc("体育训练和参观路线", "南川学院", "noise")
    candidates = [(a, 0.05, 1.0), (a2, 0.08, 0.99), (b, 0.85, 0.55), (noise, 0.1, 0.9)]
    selected = rc.select_diverse(candidates, 2, lambda_mult=0.65, question=QUESTION)
    assert selected == [(a, 0.05), (b, 0.85)]
    assert rc.select_diverse(candidates, 2, lambda_mult=1, question=QUESTION) == [(a, 0.05), (a2, 0.08)]
    rejected = [*candidates[:2], (b, 3.9, 0.55), candidates[-1]]
    assert all(d.id != "b" for d, _ in rc.select_diverse(rejected, 2, question=QUESTION))
    assert "section_path" in b.metadata and "南川学院" not in b.page_content


def test_comparison_retrieval_uses_one_embedding_and_keeps_unknown_distance(monkeypatch):
    docs, index = _corpus()
    pipe = rc.RagPipeline("kb_comparison_test")
    monkeypatch.setattr(rc.embed_guard, "check", lambda _: None)
    monkeypatch.setattr(rc.config, "HYBRID_ENABLED", True)
    monkeypatch.setattr(rc.config, "HYBRID_KEYWORD_TOP", 3)
    monkeypatch.setattr(rc.config, "RETRIEVE_FETCH_MULT", 3)
    monkeypatch.setattr(rc.config, "RETRIEVE_MIN_SIM", 0.25)
    queries = []
    monkeypatch.setattr(rc, "_embed_query", lambda q: queries.append(q) or [1.0])
    monkeypatch.setattr(rc, "_get_bm25", lambda *_: (docs, index))
    top = rc._BM25.top
    monkeypatch.setattr(rc._BM25, "top", lambda self, q, k: [
        (i, score) for i, score in top(self, q, len(docs))
        if docs[i].id not in {"south", "noise"}
    ][:k])
    pipe._vs = SimpleNamespace(
        _collection=SimpleNamespace(count=lambda: len(docs)),
        similarity_search_by_vector_with_relevance_scores=lambda *_, **__: [(d, 0.2) for d in docs[:6]],
    )
    try:
        hits = pipe.retrieve_with_score(QUESTION, 2)
        assert queries == [QUESTION]
        assert len(hits) == 2
        south = next((d, score) for d, score in hits if d.id == "south")
        assert south[1] is None
        assert south[0].page_content == docs[-2].page_content
        card = pipe.build_sources([south])[0]
        assert card["score"] is None and card["supplemental"] is True
        assert "请核对原文" in rc.grounding_note(rc.assess_grounding(hits))
        assert "supplemental" not in docs[-2].metadata
    finally:
        rc._cache_invalidate(pipe.collection_name)
