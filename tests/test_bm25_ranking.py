"""校验预计算和有界堆对原 BM25 公式及同分顺序无影响。"""

from collections import defaultdict
from types import SimpleNamespace

from langchain_core.documents import Document

from kb import rag_core
from kb.rag_core import _BM25, _tokenize


def _original_top(index, tokenized, query, k):
    lengths = [len(t) for t in tokenized]
    avgdl = (sum(lengths) / len(lengths) if lengths else 0.0) or 1.0
    scores = defaultdict(float)
    for term in _tokenize(query):
        idf = index.idf.get(term)
        if idf is None:
            continue
        for i, f in index.postings[term]:
            dl = lengths[i] or 1
            denom = f + index.k1 * (1 - index.b + index.b * dl / avgdl)
            scores[i] += idf * f * (index.k1 + 1) / denom
    return sorted(scores.items(), key=lambda x: -x[1])[:k]


def test_bm25_rank_and_scores_exactly_match_original():
    texts = ["", "图书借阅", "图书续借"] + [
        f"图书借阅 续借 预约 {i % 11} " + "规则 " * (i % 7)
        for i in range(240)
    ]
    tokenized = [_tokenize(t) for t in texts]
    index = _BM25(tokenized)
    for query in ("图书 借阅 续借 2", "预约 预约 规则", "图书", "天气"):
        for k in (0, 1, 5, 20, 100, 400):
            assert index.top(query, k) == _original_top(index, tokenized, query, k)
    assert _BM25([]).top("图书", 3) == []


def test_section_context_reorders_body_matches_without_creating_metadata_only_hits():
    texts = ["申请材料包括身份证明和表格", "申请材料包括身份证明和表格", "体育训练"]
    query = "海滨大学申请材料"
    terms = [_tokenize(t) for t in texts]
    titles = {0: set(_tokenize("山城大学")), 1: set(_tokenize("海滨大学")),
              2: set(_tokenize("海滨大学申请材料"))}
    raw = _BM25(terms).top(query, 3)
    context = _BM25(terms, titles).top(query, 3)
    assert [i for i, _ in raw] == [0, 1]
    assert [i for i, _ in context] == [1, 0]
    assert raw[0][1] <= context[-1][1] < context[0][1]
    assert _BM25(terms, titles).top("海滨", 3) == []


def test_single_body_match_can_use_section_keywords():
    texts = ["本科成绩管理办法", "暂记成绩 I", "其他规则"]
    terms = [_tokenize(t) for t in texts]
    titles = {1: set(_tokenize("海滨大学缓考")), 2: set(_tokenize("海滨大学缓考"))}
    index = _BM25(terms, titles)
    assert index.top("海滨大学缓考成绩", 3)[0][0] == 1
    assert all(i != 2 for i, _ in index.top("海滨大学缓考成绩", 3))


def test_bm25_cache_uses_section_context_but_keeps_citation_text():
    name = "kb_context_bm25_test"
    docs = [Document(page_content="申请材料包括身份证明和表格", metadata={"section_path": school})
            for school in ("山城大学", "海滨大学")]
    collection = SimpleNamespace(get=lambda **_: {
        "documents": [d.page_content for d in docs], "metadatas": [d.metadata for d in docs],
        "ids": ["first", "second"],
    })
    try:
        indexed, index = rag_core._get_bm25(SimpleNamespace(_collection=collection), name)
        assert index.top("海滨大学申请材料", 1)[0][0] == 1
        assert indexed[1].page_content == docs[1].page_content
        assert indexed[1].metadata == docs[1].metadata
        assert rag_core._matched_terms(indexed[1], set(_tokenize("海滨大学申请材料"))) >= {"海滨", "申请"}
        assert rag_core._matched_terms(indexed[1], set(_tokenize("海滨大学"))) == set()
    finally:
        rag_core._cache_invalidate(name)


def test_same_score_keeps_posting_insertion_order():
    index = _BM25([["a"]] * 100)
    assert [i for i, _ in index.top("a", 5)] == list(range(5))
