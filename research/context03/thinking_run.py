"""Design 13. Only collect can contact DeepSeek. Each folder permits one submission."""

import argparse
import json
import os
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event, Lock

from .flash_api import request
from .paired_study import _read, fingerprint, lock_scores, reserve_micro_cny
from .valley_run import CST

SOURCE = "6bc12962a579500192c206741d806d5e29b084cc23d56869b173bdb7105b041f"
CAP = 3072
LIMIT = 8_000_000
MODES = ("off", "high")


def budget(jobs):
    if len(jobs) != 240 or len({j["uid"] for j in jobs}) != 240:
        raise ValueError("incomplete or duplicate jobs")
    total = 0
    for j in jobs:
        base = reserve_micro_cny(j["messages"], input_price=1, output_price=4)
        amount = base + (CAP - 512) * 4
        if j["reserve"] != amount or j["mode"] not in MODES:
            raise ValueError("invalid reservation or mode")
        total += amount
    if total > LIMIT:
        raise ValueError("budget exceeded")
    return dict(reserved=total, limit=LIMIT, cap=CAP, model="deepseek-flash", hit=0.02, miss=1, output=4)


def freeze(source, folder):
    if fingerprint(source) != SOURCE:
        raise ValueError("expected the frozen December 29 synthetic batch")
    old, expected = _read(source, "mapping"), _read(source, "gold")
    jobs, mapping, gold = [], {}, {}
    for original in _read(source, "jobs"):
        key = original["uid"]
        k, i, arm = old[key]
        if arm not in ("E", "B" if k < 4 else "A"):
            continue
        for mode in MODES:
            uid = secrets.token_hex(16)
            mapping[uid] = [k, i, arm, mode]
            gold[uid] = expected[key]
            jobs.append(
                dict(
                    uid=uid,
                    messages=original["messages"],
                    mode=mode,
                    reserve=original["reserve_micro_cny"] + (CAP - 512) * 4,
                )
            )
    secrets.SystemRandom().shuffle(jobs)
    data = dict(jobs=jobs, mapping=mapping, gold=gold, budget=budget(jobs), routes={"source": SOURCE})
    folder.mkdir(exist_ok=False)
    for name, content in data.items():
        (folder / f"{name}.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf8")
    return fingerprint(folder)


def off_peak(now):
    # Conservative subset of idle hours. Leave a margin before the morning peak.
    local = now.astimezone(CST)
    return local.hour >= 18 or (local + timedelta(minutes=2)).hour < 9


def collect(folder, digest, send, in_window):
    if fingerprint(folder) != digest or not in_window():
        raise ValueError("changed batch or outside window")
    jobs = _read(folder, "jobs")
    if budget(jobs) != _read(folder, "budget"):
        raise ValueError("unexpected budget")
    stopped, lock = Event(), Lock()
    count = 0
    remaining = LIMIT
    with (
        (folder / "answers.jsonl").open("x", encoding="utf8") as answers,
        (folder / "submitted.jsonl").open("x", encoding="utf8") as journal,
    ):

        def worker(job):
            nonlocal count, remaining
            try:
                with lock:
                    if stopped.is_set():
                        return
                    if not in_window() or job["reserve"] > remaining:
                        raise RuntimeError("window or budget exhausted")
                    remaining -= job["reserve"]
                    uid = job["uid"]
                    print(json.dumps(dict(uid=uid, reserved=job["reserve"])), file=journal, flush=True)
                r = send(job["messages"], job["mode"])
                fields = ("model", "hit", "miss", "output", "reason", "seconds", "created", "stop", "answer")
                row = {k: r[k] for k in fields}
                if (
                    r["model"] != "deepseek-flash"
                    or not 0 <= r["output"] <= CAP
                    or r["hit"] + r["miss"] + 4 * r["output"] > job["reserve"]
                ):
                    raise ValueError("unexpected usage or model")
                with lock:
                    print(json.dumps(dict(uid=uid, **row), ensure_ascii=False), file=answers, flush=True)
                    count += 1
                    if count % 20 == 0:
                        print("Completed", count, flush=True)
            except Exception:
                stopped.set()
                raise

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker, jobs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("freeze", "collect", "score", "report"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--digest")
    opts = parser.parse_args()
    folder = opts.folder
    if opts.step == "freeze" and opts.source:
        print(freeze(opts.source, folder), _read(folder, "budget"))
    elif opts.step == "score":
        lock_scores(folder)
    elif opts.step == "collect" and opts.digest:
        key = Path(os.environ["CONTEXT03_DEEPSEEK_KEY_FILE"]).read_text(encoding="utf-8-sig").strip()
        if not re.fullmatch(r"sk-[a-zA-Z0-9_-]+", key):
            parser.error("invalid key file")

        def send(messages, mode):
            return request(
                key, messages, mode == "high", byte_limit=66000, max_tokens=CAP, effort=mode if mode == "high" else None
            )

        collect(folder, opts.digest, send, lambda: off_peak(datetime.now(CST)))
    elif opts.step == "report" and opts.digest:
        from .thinking_report import report

        print(json.dumps(report(folder, opts.digest), ensure_ascii=False, indent=2))
    else:
        parser.error("freeze needs --source, collect and report need --digest")


if __name__ == "__main__":
    main()
