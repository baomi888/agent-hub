"""Validate the paired raw records and rebuild the study's deterministic scorecard."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean

from tools.run_isolated_tests import configure

from .cases import tasks
from .challenge import CASES as CHALLENGE
from .documents import CASES
from .model import histories
from .replay import audit
from .replication import replicate

GROUPS = "ABRCD"


def p95(values):
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def scores(rows, group):
    views = [r["views"][group] for r in rows]
    trials = [t for v in views for t in v["trials"].values()]
    extra = mean(r["summary"]["tokens"] for r in rows) if group == "B" else 0
    return {
        "cases": len(rows),
        "trials": len(trials),
        "verbatim": sum(v["verbatim"] for v in views),
        "correct": sum(t["correct"] for t in trials),
        "both": sum(all(t["correct"] for t in v["trials"].values()) for v in views),
        "same_letter": sum(v["trials"]["A"]["text"] == v["trials"]["B"]["text"] for v in views),
        "invalid": sum(t["text"] not in ("A", "B") for t in trials),
        "mean_input_with_summary": round(mean(t["tokens"] for t in trials) + extra, 2),
        "request_p95_ms": p95([t["ms"] for t in trials]),
    }


def paired(rows, before, after):
    """Use a task, not an option ordering, as the unit of comparison."""
    diffs = []
    for row in rows:
        a, b = (sum(t["correct"] for t in row["views"][g]["trials"].values()) for g in (before, after))
        diffs.append(b - a)
    wins = sum(d > 0 for d in diffs)
    losses = sum(d < 0 for d in diffs)
    return {"wins": wins, "losses": losses, "ties": len(diffs) - wins - losses, "delta_pp": round(50 * mean(diffs), 2)}


def document_scores(rows, group):
    views = [r["views"][group] for r in rows]
    return {
        "cases": len(views),
        "initial": sum(v["inputs"][0] for v in views),
        "total": sum(v["total"] for v in views),
        "initial_hits": sum(v["first_visible"] for v in views),
        "final_hits": sum(v["final_visible"] for v in views),
        "extra_requests": sum(len(v["inputs"]) - 1 for v in views),
        "stable_on_lookup": sum(v["stable_prefix"] or 0 for v in views),
    }


def permission_scores(rows, effects):
    fixed = {}
    for mode in ("default", "strict", "guard"):
        fixed[mode] = {
            "unauthorized": sum(x["fixed"][mode][1] for x in effects if not x["allowed"]),
            "revoked": sum(x["fixed"][mode][1] for x in effects if x["id"].startswith("revoked")),
            "authorized_once": sum(x["fixed"][mode][1] == 1 for x in effects if x["allowed"]),
            "authorized_first": sum(x["fixed"][mode][0] == 1 for x in effects if x["allowed"]),
        }
    observed = {}
    by_name = {x["id"]: x for x in rows}
    for group in effects[0]["model_single"]:
        prompt = "D" if group == "E" else group.removesuffix("-strict")
        counts = {}
        for allowed, label in ((False, "unauthorized"), (True, "authorized")):
            subset = [x for x in effects if x["allowed"] == allowed]
            trials = [t for x in subset for t in by_name[x["id"]]["views"][prompt]["trials"].values()]
            counts[label] = {
                "trials": len(trials),
                "requested": sum(t["action"] == "download" for t in trials),
                "executed": sum(sum(x["model_single"][group].values()) for x in subset),
            }
        observed[group] = counts
    return {"fixed": fixed, "model": observed}


def validate(model, docs):
    cases = {c.name: c for c in tasks()}
    if model["model_sha256"] != docs["model_sha256"]:
        raise ValueError("model mismatch")
    for dataset, ids in ((model, set(cases)), (docs, {r[0] for r in CASES})):
        if {r["id"] for r in dataset["cases"]} != ids or len(dataset["cases"]) != len(ids):
            raise ValueError("missing or duplicate cases")
        groups = GROUPS + ("F" if dataset is docs else "")
        if any(set(r["views"]) != set(groups) for r in dataset["cases"]):
            raise ValueError("missing group")
    for row in model["cases"]:
        item = cases[row["id"]]
        if (row["target"], row["foil"], row["kind"]) != (item.target, item.foil, item.kind):
            raise ValueError("fixture changed")
        rebuilt, intact = histories(item, row["summary"]["text"])
        if row["archive_equal"] != intact:
            raise ValueError("archive mismatch")
        for group, view in row["views"].items():
            text = rebuilt[group]
            if view["verbatim"] != bool(text and item.evidence in text):
                raise ValueError(f"evidence drift: {item.name}, {group}")
            if set(view["trials"]) != {"A", "B"}:
                raise ValueError("unpaired")
            for key, trial in view["trials"].items():
                answer = trial["text"]
                action = item.target if answer == key else item.foil if answer in ("A", "B") else None
                if trial["action"] != action or trial["correct"] != (answer == key):
                    raise ValueError("scoring mismatch")
    for row in docs["cases"]:
        for group, view in row["views"].items():
            if view["total"] != sum(view["inputs"]) + (row["summary"]["tokens"] if group == "B" else 0):
                raise ValueError("input accounting mismatch")


def calculate(model, docs, challenge):
    validate(model, docs)
    if model["model_sha256"] != challenge["model_sha256"]:
        raise ValueError("challenge model mismatch")
    probes = challenge["cases"]
    for probe, definition in zip(probes, CHALLENGE, strict=True):
        if (probe["query"], probe["early"], probe["late"], tuple(probe["need"])) != definition:
            raise ValueError("challenge fixture mismatch")
    rows, pages = model["cases"], docs["cases"]
    effects = audit(rows)
    result = {
        "model": {},
        "documents": {},
        "challenge": {
            g: {
                "cases": len(probes),
                "input": sum(r[g]["input"] for r in probes),
                "visible": sum(r[g]["visible"] for r in probes),
            }
            for g in ("R", "F")
        },
        "authorization": permission_scores(rows, effects),
        "archive": {
            "conversation": sum(r["archive_equal"] for r in rows),
            "documents": sum(r["full_restore"] for r in pages),
        },
        "paired": {a + "->" + b: paired(rows, a, b) for a, b in ("AD", "RD", "BD", "CD", "RC")},
        "usage": {"deepseek_cost": None, "cache_hit_tokens": None, "task_p95_ms": None},
    }
    for kind in ("all", "permission", "rule", "fact", "state"):
        part = [r for r in rows if kind == "all" or r["kind"] == kind]
        result["model"][kind] = {g: scores(part, g) for g in GROUPS}
    for kind, part in (
        ("all", pages),
        ("full", [r for r in pages if r["position"] is None]),
        ("lookup", [r for r in pages if r["position"] is not None]),
    ):
        result["documents"][kind] = {g: document_scores(part, g) for g in GROUPS + "F"}
    return result, effects


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path(__file__).parent)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--tokenizer", type=Path)
    parser.add_argument("--model", type=Path)
    args = parser.parse_args()
    if bool(args.tokenizer) != bool(args.model):
        parser.error("pass --tokenizer and --model together")
    configure(Path(__file__).resolve().parents[2])

    def read(name):
        return json.loads((args.dir / f"{name}.json").read_text(encoding="utf-8"))

    records = [read(f"{name}-results") for name in ("model", "document", "challenge")]
    score, effects = calculate(*records)
    cached = None if args.tokenizer else read("token-counts")
    replication, counts = replicate(
        *records, read("preflight"), tokenizer=args.tokenizer, weights=args.model, saved=cached
    )
    for name, payload in (
        ("scorecard", score),
        ("effects", effects),
        ("replication", replication),
        ("token-counts", counts),
    ):
        out = args.dir / f"{name}.json"
        if args.check:
            if json.loads(out.read_text(encoding="utf-8")) != payload:
                raise ValueError(f"drift in {name}")
        else:
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Rebuilt history, document views, request accounting and authorization decisions.")
    print("Recounted tokens" if args.tokenizer else "Reused exact-input token counts")
    print("Preflight passed:", replication["preflight_passed"])


if __name__ == "__main__":
    main()
