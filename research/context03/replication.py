"""Rebuild evidence, guard decisions and request sizes before trusting a saved scorecard."""

from __future__ import annotations

import hashlib

from . import challenge, documents, request_cost
from .history_checks import history_audit
from .meter import Meter
from .model import grade_preflight
from .replay import source_matrix


def verify_documents(meter, docs, probes):
    for row, params in zip(docs["cases"], documents.CASES, strict=True):
        if documents.measure(meter, row["summary"], *params) != row:
            raise ValueError(f"document view drift: {row['id']}")
    if challenge.measure(meter.count) != probes["cases"]:
        raise ValueError("Chinese challenge evidence or token counts changed")


def totals(histories, requests):
    history = {}
    for size in (0, 10000, 30000, 50000):
        rows = [entry for entry in histories.values() if (entry["chars"] if entry["chars"] >= 10000 else 0) == size]
        if len(rows) != (10 if size else 50):
            raise ValueError("incomplete history checkpoints")
        history[str(size) if size else "short"] = {
            "n": len(rows),
            "max_chars": max(row["chars"] for row in rows),
            "visible": {k: sum(row["visible"][k] for row in rows) for k in rows[0]["visible"]},
            "mean_chars": {k: sum(row["view_chars"][k] for row in rows) / len(rows) for k in rows[0]["view_chars"]},
        }
    costs = {}
    for group, rows in requests.items():
        costs[group] = {}
        for mode in ("full", "preview", "single", "conservative"):
            lengths = [n for row in rows for n in row[mode]["inputs"]]
            costs[group][mode] = {
                "calls": len(lengths),
                "input": sum(lengths),
                "max_input": max(lengths),
                "visible": sum(row[mode]["visible"] for row in rows),
                "n": len(rows),
            }
    return {"history": history, "requests": costs}


def replicate(model, docs, probes, precheck, *, tokenizer=None, weights=None, saved=None):
    sha = model["model_sha256"]
    if precheck["model_sha256"] != sha or model["version"] != precheck["version"]:
        raise ValueError("preflight engine mismatch")
    checked = grade_preflight(precheck["preflight"]["pairs"])
    if precheck["preflight"] != checked or model.get("preflight", checked) != checked:
        raise ValueError("preflight result mismatch")
    if weights and hashlib.sha256(weights.read_bytes()).hexdigest() != sha:
        raise ValueError("wrong tokenizer weights")
    meter = Meter(tokenizer, weights, saved)
    verify_documents(meter, docs, probes)
    requests = request_cost.measure(meter.count)
    histories = history_audit()
    sources = source_matrix()
    for variants in sources.values():
        for outcomes in variants.values():
            if outcomes != {"text": [0, 0], "approved": [1, 1], "revoked": [0, 0], "changed": [0, 0]}:
                raise ValueError("authorization regression")
    return {
        "model_sha256": sha,
        "preflight_passed": checked["passed"],
        "totals": totals(histories, requests),
        "source_matrix": sources,
        "histories": histories,
        "requests": requests,
    }, meter.counts
