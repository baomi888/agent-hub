"""运行 python -m tools.eval_campus，输出 JSON。仅测本地 BM25，不调用模型或生产库。"""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

from kb import rag_core


def evaluate(dataset, k=3, *, strategy="bm25"):
    if k < 1 or strategy not in ("bm25", "mmr", "coverage"):
        raise ValueError("k 必须为正整数且策略有效")
    documents = dataset["documents"]
    names = list(documents)
    index = rag_core._BM25([rag_core._tokenize(t) for t in documents.values()])
    rows = []
    for kind, query, required, expected in dataset["cases"]:
        if (len(required) != len(set(required)) or not set(required).issubset(names)
                or (not required) != (kind == "无答案")):
            raise ValueError(f"证据标注有误：{query}")
        start = time.perf_counter_ns()
        if strategy in ("mmr", "coverage"):
            candidates = index.top(query, min(len(names), max(k * 3, k + 6)))
            peak = candidates[0][1] if candidates else 1.0
            docs = [
                (rag_core.Document(page_content=documents[names[i]], metadata={"source": names[i]}),
                 None, score / peak)
                for i, score in candidates
            ]
            hits = [
                doc.metadata["source"] for doc, _ in rag_core.select_diverse(
                    docs, k, question=query if strategy == "coverage" else ""
                )
            ]
        else:
            hits = [names[i] for i, _ in index.top(query, k)]
        elapsed = (time.perf_counter_ns() - start) / 1e6
        missing = sorted(set(required) - set(hits))
        if not required:
            status = "无答案但有候选" if hits else "无候选"
        elif missing:
            status = "证据不全" if len(missing) < len(required) else "未召回"
        else:
            status = "找齐"
        rows.append(
            dict(
                kind=kind,
                query=query,
                required=required,
                expected=expected,
                hits=hits,
                missing=missing,
                status=status,
                latency_ms=elapsed,
            )
        )
    labeled = [r for r in rows if r["required"]]
    timings = sorted(r["latency_ms"] for r in rows)
    evidence_total = sum(len(r["required"]) for r in labeled)
    evidence_found = evidence_total - sum(len(r["missing"]) for r in labeled)
    reciprocal_ranks = [
        next((1 / i for i, hit in enumerate(r["hits"], 1) if hit in r["required"]), 0.0)
        for r in labeled
    ]
    return {
        "mode": "offline_" + strategy,
        "k": k,
        "model_calls": 0,
        "model_cost_cny": 0,
        "questions": len(rows),
        "with_evidence": len(labeled),
        "complete": sum(r["status"] == "找齐" for r in labeled),
        "evidence_recall": evidence_found / evidence_total if evidence_total else None,
        "mrr": sum(reciprocal_ranks) / len(labeled) if labeled else None,
        "unanswerable_with_hits": sum(r["status"] == "无答案但有候选" for r in rows),
        "p95_ms": timings[math.ceil(len(rows) * 0.95) - 1] if timings else None,
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("campus_cases.json"))
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args()
    data = args.dataset
    dataset = json.loads(data.read_text(encoding="utf-8"))
    report = evaluate(dataset, args.k)
    report["mmr_comparison"] = evaluate(dataset, args.k, strategy="mmr")
    report["coverage_comparison"] = evaluate(dataset, args.k, strategy="coverage")
    report["dataset_note"] = dataset.get("note")
    report["source_urls"] = dataset.get("source_urls", {})
    report["sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (data, Path(__file__), Path(rag_core.__file__))
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
