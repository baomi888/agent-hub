"""校验预计算和有界堆对原 BM25 公式及同分顺序无影响。"""

from collections import defaultdict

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


def test_same_score_keeps_posting_insertion_order():
    index = _BM25([["a"]] * 100)
    assert [i for i, _ in index.top("a", 5)] == list(range(5))
