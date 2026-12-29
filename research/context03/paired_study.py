"""Offline preparation and scoring for design 09. No transport or credential handling."""

from __future__ import annotations

import hashlib
import json
import math
import secrets
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .blind import SYSTEM, candidates
from .blind_report import tokens


@dataclass(frozen=True)
class Case:
    category: int  # 0..3 history, 4..5 document
    number: int
    rows: tuple[tuple[str, str], ...]
    question: str
    answer: str


def arms(category: int) -> str:
    if category not in range(6):
        raise ValueError("unexpected category")
    return "ABDEF" if category < 4 else "ABDE"


def check_mapping(mapping: dict) -> None:
    grouped = {}
    for category, number, arm in mapping.values():
        if type(number) is not int or number < 0 or type(category) is not int:
            raise ValueError("invalid case ID")
        key = (category, number)
        group = grouped.setdefault(key, set())
        if arm in group or arm not in set(arms(category)):
            raise ValueError("duplicate or invalid arm")
        group.add(arm)
    if any(group != set(arms(category)) for (category, _), group in grouped.items()):
        raise ValueError("missing arm")
    counts = Counter(category for category, _ in grouped)
    if set(counts) != set(range(6)) or len(set(counts.values())) != 1 or max(counts.values()) > 10:
        raise ValueError("expected 1..10 equally sized cases per category")


def reserve_micro_cny(messages: list[dict], *, input_price: int, output_price: int) -> int:
    """Assume cache misses, one token per UTF-8 byte plus an allowance for the template.

    Prices are whole CNY per million tokens, to be verified before the run.
    """
    if any(type(p) is not int or p <= 0 for p in (input_price, output_price)):
        raise ValueError("invalid price")
    size = len(json.dumps(messages, ensure_ascii=False).encode("utf8"))
    if size > 64000:
        raise ValueError("oversize fixture, do not truncate the reference arm")
    return (size + 2048) * input_price + 512 * output_price


def freeze(folder: Path, cases: Iterable[Case], *, input_price: int, output_price: int, limit: int) -> None:
    """Call only after tools.run_isolated_tests.configure. Use a fresh folder for each design."""
    import os

    if not os.environ.get("ZHISUI_TEST_SANDBOX"):
        raise RuntimeError("prepare synthetic sessions in the isolated process only")
    if type(limit) is not int or not 0 < limit <= 8_000_000:
        raise ValueError("limit must be positive and within the remaining research allowance")
    mapping, gold, routes, jobs = {}, {}, {}, []
    for case in cases:
        document = case.category >= 4
        if not case.rows or not case.question.strip() or not case.answer.strip():
            raise ValueError("incomplete case")
        if not document and len(case.rows) <= 35:
            raise ValueError("history cases require verified compaction")
        contexts, route = candidates(case.rows, case.question, document=document)
        if not document:
            contexts["F"] = "\n".join(text for pair in case.rows for text in pair)
        for arm in arms(case.category):
            uid = secrets.token_hex(16)
            messages = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": contexts[arm] + "\n问题：" + case.question},
            ]
            reserve = reserve_micro_cny(messages, input_price=input_price, output_price=output_price)
            jobs.append({"uid": uid, "messages": messages, "reserve_micro_cny": reserve})
            mapping[uid] = [case.category, case.number, arm]
            gold[uid] = case.answer.strip()
            if arm == "E":
                routes[uid] = route
    check_mapping(mapping)
    total = sum(job["reserve_micro_cny"] for job in jobs)
    if len(mapping) != len(jobs) or total > limit:
        raise ValueError(f"invalid batch or reserve over limit: {total} micro-CNY")
    secrets.SystemRandom().shuffle(jobs)
    budget = dict(input_price=input_price, output_price=output_price, limit=limit, reserved=total)
    folder.mkdir(exist_ok=False)
    for name, data in (("gold", gold), ("mapping", mapping), ("routes", routes), ("budget", budget), ("jobs", jobs)):
        (folder / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


def fingerprint(folder: Path) -> str:
    """Record externally at freeze time, before any calls. Do not recompute the expected value later."""
    digest = hashlib.sha256()
    for name in ("jobs", "budget", "routes", "gold", "mapping"):
        digest.update(hashlib.sha256((folder / f"{name}.json").read_bytes()).digest())
    return digest.hexdigest()


def _read(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf8"))


def _answers(folder):
    lines = (folder / "answers.jsonl").read_text(encoding="utf8").splitlines()
    return [json.loads(line) for line in lines]


def _grade(answers, gold):
    if not gold or len(answers) != len(gold) or {r["uid"] for r in answers} != set(gold):
        raise ValueError("missing or duplicate response")
    return {r["uid"]: r["stop"] == "stop" and r["answer"].strip() == gold[r["uid"]] for r in answers}


def lock_scores(folder: Path) -> None:
    """This step deliberately has no dependency on arm labels, routes or usage prices."""
    scores = _grade(_answers(folder), _read(folder, "gold"))
    with (folder / "scores.json").open("x", encoding="utf8") as f:
        json.dump(scores, f)


def unlock(folder: Path, frozen: str) -> list[dict]:
    if fingerprint(folder) != frozen:
        raise ValueError("changed batch")
    scores = _read(folder, "scores")
    gold, answers = _read(folder, "gold"), _answers(folder)
    if scores != _grade(answers, gold):
        raise ValueError("score lock mismatch")
    mapping = _read(folder, "mapping")
    check_mapping(mapping)
    if set(mapping) != set(scores):
        raise ValueError("different IDs in scores and mapping")
    for r in answers:
        if any(type(r.get(k)) is not int or r[k] < 0 for k in ("hit", "miss", "output")):
            raise ValueError("missing usage, report incomplete batch and reserved amount separately")
    return [dict(r, case=mapping[r["uid"]], correct=scores[r["uid"]], expected=gold[r["uid"]]) for r in answers]


def summarize(rows: list[dict], *, hit_price: float, input_price: float, output_price: float) -> dict:
    """Per-path paired comparison. No pooling across quality and cost baselines."""
    check_mapping({i: r["case"] for i, r in enumerate(rows)})
    index = {tuple(r["case"]): r for r in rows}
    report = {}
    for label, categories, baseline in (
        ("history", range(4), "B"),
        ("documents", (4, 5), "A"),
        ("lookup", (4,), "A"),
        ("multi_step", (5,), "A"),
    ):
        keys = sorted((k, i) for k, i, a in index if k in categories and a == baseline)
        metrics = {}
        for arm in arms(categories[0]):
            group = [index[k, i, arm] for k, i in keys]
            correct = sum(r["correct"] for r in group)
            usage = sum(map(tokens, group))
            costs = sum(r["hit"] * hit_price + r["miss"] * input_price + r["output"] * output_price for r in group)
            metrics[arm] = dict(
                tasks=len(group),
                correct=correct,
                tokens=usage,
                per_success=usage / correct if correct else None,
                estimated_cny=costs / 1e6,
                api_p95=sorted(r["seconds"] for r in group)[math.ceil(len(group) * 0.95) - 1],
                usage={key: sum(r[key] for r in group) for key in ("hit", "miss", "output")},
            )
        losses, gains = [], []
        for k, i in keys:
            before, after = index[k, i, baseline]["correct"], index[k, i, "E"]["correct"]
            if before != after:
                (losses if before else gains).append((k, i))
        denominator = metrics[baseline]["tokens"]
        if denominator <= 0:
            raise ValueError("cannot compute savings without baseline usage")
        savings = 1 - metrics["E"]["tokens"] / denominator
        report[label] = dict(
            baseline=baseline,
            metrics=metrics,
            losses=losses,
            gains=gains,
            protected_losses=[case for case in losses if case[0] in (1, 2, 5)],
            saved_pct=100 * savings,
            savings_thresholds={
                pct: (denominator - metrics["E"]["tokens"]) * 100 >= pct * denominator for pct in (10, 20, 30)
            },
        )
    return report


def collect(
    folder: Path,
    frozen: str,
    *,
    send,
    in_window,
    input_price: int,
    output_price: int,
    limit: int,
) -> None:
    """Explicit transport injection. Require a verified window and one exclusive batch attempt."""
    if fingerprint(folder) != frozen or not in_window():
        raise ValueError("changed batch or outside approved window")
    jobs = _read(folder, "jobs")
    budget = _read(folder, "budget")
    if not 0 < limit <= 8_000_000 or not 1 <= len(jobs) <= 280:
        raise ValueError("batch outside study limits")
    if len({j["uid"] for j in jobs}) != len(jobs):
        raise ValueError("duplicate requests")
    total = 0
    for j in jobs:
        reserve = reserve_micro_cny(j["messages"], input_price=input_price, output_price=output_price)
        if reserve != j["reserve_micro_cny"]:
            raise ValueError("reservation mismatch")
        total += reserve
    expected = dict(input_price=input_price, output_price=output_price, limit=limit, reserved=total)
    if expected != budget or total > limit:
        raise ValueError("price or budget mismatch")
    # Never restart a partially submitted batch. A timeout may already have been charged.
    remaining = limit
    with (
        (folder / "answers.jsonl").open("x", encoding="utf8") as answers,
        (folder / "submitted.jsonl").open("x", encoding="utf8") as journal,
    ):
        for job in jobs:
            reserve = job["reserve_micro_cny"]
            if not in_window() or reserve > remaining:
                raise RuntimeError("stopped before submission")
            remaining -= reserve
            print(json.dumps({"uid": job["uid"], "reserved": reserve}), file=journal, flush=True)
            r = send(job["messages"])
            fields = ("model", "hit", "miss", "output", "reason", "created", "seconds", "stop", "answer")
            row = {k: r[k] for k in fields}
            print(json.dumps(dict(uid=job["uid"], **row), ensure_ascii=False), file=answers, flush=True)
            upper = (r["hit"] + r["miss"]) * input_price + r["output"] * output_price
            if r["model"] != "deepseek-flash" or upper > reserve or r["output"] > 512:
                raise RuntimeError("unexpected usage or model")
