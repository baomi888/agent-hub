import json
from pathlib import Path

import pytest

from tools.eval_campus import evaluate, evidence_by_scope, summarize_evidence

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_public_campus_evidence_regression():
    dataset = json.loads((TOOLS / "campus_public_cases.json").read_text(encoding="utf-8"))
    assert set(dataset["source_urls"]) == set(dataset["documents"])
    for strategy in ("bm25", "mmr", "coverage"):
        result = evaluate(dataset, 3, strategy=strategy)
        assert result["complete"] == result["with_evidence"] == 13
        assert result["evidence_recall"] == result["mrr"] == 1
        assert result["questions"] == 16
        assert result["model_calls"] == 0
        assert all(len(row["hits"]) <= 3 for row in result["rows"])
        # 候选命中不等于能回答：这三题没有标注的依据。
        assert result["unanswerable_with_hits"] == 3
    baseline = evaluate(dataset, 2, strategy="mmr")
    improved = evaluate(dataset, 2, strategy="coverage")
    assert baseline["complete"] == 11
    assert improved["complete"] == 12
    assert improved["evidence_recall"] == pytest.approx(17 / 18)
    assert improved["mrr"] == baseline["mrr"] == 1
    # 保持另一套虚构资料回归无退化，不借用公开题集的标签选择候选。
    synthetic = json.loads((TOOLS / "campus_cases.json").read_text(encoding="utf-8"))
    assert evaluate(synthetic, 2, strategy="coverage")["complete"] == 9
    assert evaluate(synthetic, 3, strategy="coverage")["complete"] == 10


def test_holdout_is_disjoint_and_labels_are_valid():
    dev = json.loads((TOOLS / "campus_public_cases.json").read_text(encoding="utf-8"))
    held = json.loads((TOOLS / "campus_holdout_cases.json").read_text(encoding="utf-8"))
    assert set(held["source_urls"]) == set(held["documents"]) == set(held["formats"])
    assert set(dev["source_urls"].values()).isdisjoint(held["source_urls"].values())
    assert {c[1] for c in dev["cases"]}.isdisjoint(c[1] for c in held["cases"])
    assert len({c[1] for c in held["cases"]}) == len(held["cases"]) == 15
    for kind, _, required, _ in held["cases"]:
        assert set(required) <= held["documents"].keys()
        assert len(required) == len(set(required))
        assert bool(required) == (kind != "无答案")


def test_scope_metrics_count_unique_evidence_and_duplicate_source_slots():
    rows = [
        {"required": ["a"], "hits": ["a", "a", "noise"]},
        {"required": ["a", "b"], "hits": ["noise", "a", "a"]},
        {"required": ["a", "b"], "hits": ["a", "b", "b"]},
        {"required": [], "hits": ["noise"]},
    ]
    total = summarize_evidence(rows)
    assert total["evidence_found"] == 4 and total["evidence_expected"] == 5
    assert total["evidence_recall"] == 0.8 and total["complete"] == 2
    assert total["duplicate_source_hits"] == 3
    groups = evidence_by_scope(rows)
    assert groups["single_source"]["evidence_recall"] == 1
    assert groups["multi_source"]["evidence_recall"] == 0.75
    assert groups["multi_source"]["mrr"] == 0.75
    assert groups["multi_source"]["complete_rate"] == 0.5
    assert groups["unanswerable"]["evidence_recall"] is None
    assert groups["unanswerable"]["unanswerable_with_hits"] == 1
    assert evidence_by_scope([])["multi_source"]["mrr"] is None


def test_evaluation_measures_partial_coverage_and_rejects_bad_labels():
    dataset = {"documents": {"a": "图书借阅", "b": "图书续借"}, "cases": [
        ["跨片段", "图书借阅和续借", ["a", "b"], "示例"],
    ]}
    result = evaluate(dataset, 1)
    assert result["complete"] == 0
    assert result["evidence_recall"] == 0.5
    assert result["mrr"] == 1
    with pytest.raises(ValueError):
        evaluate(dataset, 0)
    with pytest.raises(ValueError):
        evaluate(dataset, strategy="invalid")
    dataset["cases"][0][2] = ["a", "a"]
    with pytest.raises(ValueError):
        evaluate(dataset)
