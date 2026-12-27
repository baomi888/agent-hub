"""库变更时不得将失效的在途结果重新发布到缓存。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from langchain_core.documents import Document

from kb import rag_core


def test_bm25_snapshot_invalidated_while_building(monkeypatch):
    name = "kb_revision_bm25"
    started, release = Event(), Event()
    calls = []
    monkeypatch.setattr(rag_core.config, "HYBRID_MAX_DOCS", 2)

    def get(*, include, limit):
        calls.append(limit)
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
            text = "旧规则"
        else:
            text = "新规则"
        return {"documents": [text], "metadatas": [{}], "ids": ["id"]}

    vs = SimpleNamespace(_collection=SimpleNamespace(get=get))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(rag_core._get_bm25, vs, name)
            try:
                assert started.wait(5)
                rag_core._cache_invalidate(name)
            finally:
                release.set()
            assert future.result(timeout=5) is None
        assert name not in rag_core._BM25_CACHE
        assert rag_core._get_bm25(vs, name)[0][0].page_content == "新规则"
        assert calls == [3, 3]  # 限量读取，不扫整库
    finally:
        rag_core._cache_invalidate(name)


def test_bm25_over_limit_negative_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(rag_core.config, "HYBRID_MAX_DOCS", 2)
    calls = []
    def get(*, include, limit):
        calls.append(limit)
        return {"documents": ["文档"] * limit}
    vs = SimpleNamespace(_collection=SimpleNamespace(get=get))
    names = [f"kb_revision_big_{i}" for i in range(rag_core._BM25_CACHE_MAX + 2)]
    try:
        for name in names:
            assert rag_core._get_bm25(vs, name) is None
        assert len(rag_core._BM25_NEG) <= rag_core._BM25_CACHE_MAX
        assert rag_core._get_bm25(vs, names[-1]) is None
        assert calls == [3] * len(names)
    finally:
        for name in names:
            rag_core._cache_invalidate(name)


def test_stale_negative_decision_is_not_cached(monkeypatch):
    name = "kb_revision_old_negative"
    monkeypatch.setattr(rag_core.config, "HYBRID_MAX_DOCS", 1)
    calls = []
    def get(*, include, limit):
        calls.append(limit)
        if len(calls) == 1:
            rag_core._cache_invalidate(name)
            return {"documents": ["旧", "旧"]}
        return {"documents": ["新"], "metadatas": [{}], "ids": ["new"]}
    vs = SimpleNamespace(_collection=SimpleNamespace(get=get))
    try:
        assert rag_core._get_bm25(vs, name) is None
        assert name not in rag_core._BM25_NEG
        assert rag_core._get_bm25(vs, name)[0][0].page_content == "新"
        assert calls == [2, 2]
    finally:
        rag_core._cache_invalidate(name)


def test_invalidate_preserves_other_library_cache():
    a, b = "kb_revision_a", "kb_revision_b"
    try:
        revision = rag_core._cache_revision()
        for name in (a, b):
            rag_core._cache_set(name, "规则", 1, ["cached"], revision=revision)
            rag_core._sources_cache_set(name, [{"name": "cached"}], revision=revision)
        rag_core._cache_invalidate(a)
        assert rag_core._cache_get(a, "规则", 1) is None
        assert rag_core._sources_cache_get(a) is None
        assert rag_core._cache_get(b, "规则", 1) == ["cached"]
        assert rag_core._sources_cache_get(b) == [{"name": "cached"}]
    finally:
        for name in (a, b):
            rag_core._cache_invalidate(name)


def test_result_and_source_cache_skip_inflight_old_snapshot(monkeypatch):
    name = "kb_revision_results"
    pipeline = rag_core.RagPipeline(name)
    search_calls, list_calls = [], []
    monkeypatch.setattr(rag_core.embed_guard, "check", lambda _: None)
    monkeypatch.setattr(rag_core, "_embed_query", lambda _: [1.0])
    monkeypatch.setattr(rag_core.config, "RETRIEVE_FETCH_MULT", 1)

    def search(vec, *, k):
        search_calls.append(k)
        if len(search_calls) == 1:
            rag_core._cache_invalidate(name)
            return [(Document(page_content="旧规则"), 0.1)]
        return [(Document(page_content="新规则"), 0.1)]

    def get(*, include, limit, offset):
        list_calls.append(offset)
        if len(list_calls) == 1:
            rag_core._cache_invalidate(name)
            return {"metadatas": [{"source": "旧规则.txt"}]}
        return {"metadatas": [{"source": "新规则.txt"}]}

    pipeline._vs = SimpleNamespace(
        _collection=SimpleNamespace(get=get, count=lambda: 1),
        similarity_search_by_vector_with_relevance_scores=search,
    )
    try:
        assert pipeline.retrieve_with_score("规则", 1)[0][0].page_content == "旧规则"
        assert pipeline.retrieve_with_score("规则", 1)[0][0].page_content == "新规则"
        assert pipeline.retrieve_with_score("规则", 1)[0][0].page_content == "新规则"
        assert search_calls == [1, 1]
        assert pipeline.list_sources()[0]["name"] == "旧规则.txt"
        assert pipeline.list_sources()[0]["name"] == "新规则.txt"
        assert pipeline.list_sources()[0]["name"] == "新规则.txt"
        assert list_calls == [0, 0]
    finally:
        rag_core._cache_invalidate(name)
