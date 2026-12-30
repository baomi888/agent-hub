"""Read locked scores, then pair. Charge the shared forecast once per deployment."""

from .forecast_cases import KINDS
from .forecast_run import ARMS, checked, read_rows
from .paired_study import _grade


def usage(rows):
    h, m, o = [sum(r[k] for r in rows) for k in ("hit", "miss", "output")]
    return dict(
        calls=len(rows),
        hit=h,
        miss=m,
        output=o,
        tokens=h + m + o,
        cny=round((h * 0.02 + m + 4 * o) / 1e6, 8),
        api_seconds=round(sum(r["seconds"] for r in rows), 3),
        non_stop=sum(r["stop"] != "stop" for r in rows),
    )


def summarize(rows, forecasts):
    index = {(r["session"], r["kind"], r["arm"]): r for r in rows}
    keys = sorted((i, k) for i, k, a in index if a == "B")
    if (
        len(index) != len(rows)
        or len(rows) != 252
        or len(forecasts) != 12
        or len(keys) != 36
        or any(sum(k == kind for _, k in keys) != 6 for kind in KINDS)
        or any(sum(i == s for i, _ in keys) != 3 for s in range(12))
    ):
        raise ValueError("unbalanced comparisons")
    out = {}
    for a in ARMS:
        group = [index[i, k, a] for i, k in keys]
        totals = usage(group + (forecasts if a in "DE" else []))
        n = sum(r["correct"] for r in group)
        protected = [r for r in group if r["kind"] == "restriction"]
        wanted = {(r["session"], t) for r in group if r["kind"] != "restriction" for t in r["required"]}
        kept = {(r["session"], t) for r in group for t in r["hot"]}
        hits = len(wanted & kept)
        gain, loss = [], []
        for i, k in keys:
            if index[i, k, "B"]["correct"] != index[i, k, a]["correct"]:
                (gain if index[i, k, a]["correct"] else loss).append([i, k])
        out[a] = dict(
            total=totals,
            answer_only=usage(group),
            correct=n,
            per_success=totals["tokens"] / n if n else None,
            by_kind={k: sum(r["correct"] for r in group if r["kind"] == k) for k in KINDS},
            evidence_hits=sum(sum(r["visible"]) for r in group),
            evidence_count=sum(len(r["visible"]) for r in group),
            full_coverage=sum(all(r["visible"]) for r in group),
            protected_ok=all(r["correct"] and all(r["visible"]) for r in protected),
            hot_hits=hits,
            hot_needed=len(wanted),
            hot_retained=len(kept),
            hot_precision=hits / len(kept) if kept else None,
            hot_recall=hits / len(wanted) if kept else None,
            lookups=sum(r["lookup"] for r in group),
            gains=gain,
            losses=loss,
        )
    b = out["B"]
    for item in out.values():
        item["token_savings_pct"] = 100 * (1 - item["total"]["tokens"] / b["total"]["tokens"])
        item["passes"] = bool(
            item["correct"] >= b["correct"]
            and item["protected_ok"]
            and item["evidence_hits"] * 100 >= 95 * item["evidence_count"]
            and item["lookups"] * 10 <= b["lookups"] * 7
            and item["total"]["tokens"] * 10 <= b["total"]["tokens"] * 8
        )
    return dict(metrics=out, actual=usage(rows + forecasts), forecast=usage(forecasts))


def report(folder, batch_hash, score_hash):
    scores = checked(folder / "scores.json", score_hash)
    batch = checked(folder / "batch.json", batch_hash)
    answers = read_rows(folder / "answers.jsonl")
    if scores != _grade(answers, batch["gold"]):
        raise ValueError("changed scores")
    saved = checked(folder / "sealed.json", batch["seal"])
    src = checked(folder / "source.json", saved["source"])
    rows = [
        dict(**r, **batch["mapping"][r["uid"]], expected=batch["gold"][r["uid"]], correct=scores[r["uid"]])
        for r in answers
    ]
    forecasts = [s["usage"] for s in saved["indices"]]
    return dict(
        batch=batch_hash,
        scores=score_hash,
        seal=batch["seal"],
        history_seed=src["seed"],
        future_seed=batch["future"],
        indices=saved["indices"],
        summary=summarize(rows, forecasts),
        rows=sorted(rows, key=lambda r: (r["session"], r["kind"], r["arm"])),
    )
