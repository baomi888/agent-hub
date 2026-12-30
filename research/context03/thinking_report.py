"""Reveal the four cells only after anonymous scoring. No API access."""

import hashlib
import math

from .blind_report import tokens, unlock
from .paired_study import _read, fingerprint
from .thinking_run import MODES
from .valley_run import holdout


def metrics(rows):
    usage = {name: sum(r[name] for r in rows) for name in ("hit", "miss", "output")}
    reasons = [r["reason"] for r in rows if r["reason"] is not None]
    correct = sum(r["correct"] for r in rows)
    total = sum(map(tokens, rows))
    return dict(
        tasks=len(rows),
        correct=correct,
        usage=usage,
        tokens=total,
        reasoning_reported=len(reasons),
        reasoning=sum(reasons) if reasons else None,
        token_per_correct=total / correct if correct else None,
        estimated_cny=(usage["hit"] * 0.02 + usage["miss"] + 4 * usage["output"]) / 1e6,
        api_p95=sorted(r["seconds"] for r in rows)[math.ceil(len(rows) * 0.95) - 1],
        non_stop=sum(r["stop"] != "stop" for r in rows),
    )


def compare(before, after):
    left, right = metrics(before), metrics(after)
    gains, losses = [], []
    for a, b in zip(before, after, strict=True):
        if a["case"][:2] != b["case"][:2]:
            raise ValueError("unmatched task")
        if a["correct"] != b["correct"]:
            (losses if a["correct"] else gains).append(a["case"][:2])
    return dict(gains=gains, losses=losses, token_delta_pct=100 * (right["tokens"] / left["tokens"] - 1))


def summarize(rows):
    index = {tuple(r["case"]): r for r in rows}
    if len(index) != len(rows) or len(index) != 240:
        raise ValueError("incomplete pairs")
    result = {}
    for label, kinds, base in (
        ("history", range(4), "B"),
        ("lookup", [4], "A"),
        ("calculation", [5], "A"),
        ("documents", [4, 5], "A"),
    ):
        groups = {
            arm + "_" + mode: [index[k, i, arm, mode] for k in kinds for i in range(10)]
            for arm in (base, "E")
            for mode in MODES
        }
        result[label] = dict(
            metrics={key: metrics(group) for key, group in groups.items()},
            thinking={arm: compare(groups[arm + "_off"], groups[arm + "_high"]) for arm in (base, "E")},
            trimming={mode: compare(groups[base + "_" + mode], groups["E_" + mode]) for mode in MODES},
        )
    return result


def report(folder, digest):
    if fingerprint(folder) != digest:
        raise ValueError("changed batch")
    rows = unlock(folder)
    jobs = {j["uid"]: j for j in _read(folder, "jobs")}
    evidence = {
        c.number: [text.splitlines()[0] for text, _ in c.rows if "\n" in text] for c in holdout() if c.category == 5
    }
    for row in rows:
        k, i, arm, mode = row["case"]
        job = jobs[row["uid"]]
        if job["mode"] != mode:
            raise ValueError("mode mismatch")
        if k == 5:
            facts = evidence[i]
            if len(facts) != 2:
                raise ValueError("expected two original event lines")
            row["visible"] = [fact in job["messages"][1]["content"] for fact in facts]
    return dict(
        frozen=digest,
        scores_sha256=hashlib.sha256((folder / "scores.json").read_bytes()).hexdigest(),
        budget=_read(folder, "budget"),
        overall=metrics(rows),
        summary=summarize(rows),
        rows=sorted(rows, key=lambda r: r["case"]),
    )
