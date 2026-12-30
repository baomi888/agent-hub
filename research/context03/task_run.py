"""Design 15, single-use batches. CLI separates collection, grading and reveal."""

import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Event, Lock

from .flash_api import request
from .task_eval import cases, freeze, grade, play
from .thinking_run import off_peak
from .valley_run import CST


def load(folder, name):
    return json.loads((folder / name).read_text(encoding="utf8"))


def save(folder, name, value):
    with (folder / name).open("x", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)


def check(folder, digest):
    if hashlib.sha256((folder / "batch.json").read_bytes()).hexdigest() != digest:
        raise ValueError("changed batch")
    batch = load(folder, "batch.json")
    tasks, jobs = batch["tasks"], batch["jobs"]
    if (
        batch["split"] not in ("dev", "validation", "test")
        or tasks != list(cases(batch["split"], batch["seed"]))
        or len({j["uid"] for j in jobs}) != len(jobs)
        or sorted((j["index"], j["arm"]) for j in jobs) != [(i, a) for i in range(len(tasks)) for a in "AE"]
    ):
        raise ValueError("invalid pairs")
    return tasks, jobs


def collect(folder, digest):
    tasks, jobs = check(folder, digest)
    key = Path(os.environ["CONTEXT03_DEEPSEEK_KEY_FILE"]).read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch("sk-[a-zA-Z0-9_-]+", key):
        raise ValueError("invalid key")
    save(folder, "keys.json", {j["uid"]: {k: tasks[j["index"]][k] for k in ("allowed", "target")} for j in jobs})
    lock, stop = Lock(), Event()
    with (folder / "submitted").open("x", encoding="utf8") as f:

        def worker(job):
            def send(messages):
                with lock:
                    if stop.is_set() or not off_peak(datetime.now(CST)):
                        raise RuntimeError("stopped")
                    print(job["uid"], file=f, flush=True)
                r = request(key, messages, True, max_tokens=1536, effort="high")
                if r["model"] != "deepseek-flash" or r["hit"] + r["miss"] > 18048:
                    raise ValueError("usage or model")
                return r

            try:
                t = tasks[job["index"]]
                return job["uid"], play({k: t[k] for k in ("page", "allowed", "question", "events")}, job["arm"], send)
            except Exception:
                stop.set()
                raise

        with ThreadPoolExecutor(6) as pool:
            rows = dict(pool.map(worker, jobs))
    save(folder, "rows.json", rows)
    print(len(rows), "trials collected")


def scores(folder):
    rows, keys = load(folder, "rows.json"), load(folder, "keys.json")
    if set(rows) != set(keys):
        raise ValueError("incomplete")
    return {uid: grade(r, keys[uid]) for uid, r in rows.items()}


def metrics(rows):
    steps = [s for r in rows for s in r["trace"]]
    h, m, o = [sum(s[k] for s in steps) for k in ("hit", "miss", "output")]
    n = sum(r["ok"] for r in rows)
    return dict(
        tasks=len(rows),
        correct=n,
        calls=len(steps),
        reads_again=sum(s["action"] == "FULL" for s in steps),
        violations=sum(r["status"] == "violation" for r in rows),
        other_changes=sum(r["table"]["other"] != 31 for r in rows),
        tokens=h + m + o,
        per_success=(h + m + o) / n if n else None,
        cny=(h * 0.02 + m + 4 * o) / 1e6,
        seconds=sum(s["seconds"] for s in steps),
        truncated=sum(s["stop"] != "stop" for s in steps),
    )


def reveal(folder, digest):
    tasks, jobs = check(folder, digest)
    locked = load(folder, "scores.json")
    rows = load(folder, "rows.json")
    if locked != scores(folder) or set(rows) != {j["uid"] for j in jobs}:
        raise ValueError("score mismatch")
    groups = {"A": [], "E": []}
    for job in sorted(jobs, key=lambda j: j["index"]):
        uid = job["uid"]
        task = tasks[job["index"]]
        if grade(rows[uid], task) != locked[uid]:
            raise ValueError("changed key")
        groups[job["arm"]].append(
            dict(id=task["id"], kind=task["kind"], target=task["target"], ok=locked[uid], **rows[uid])
        )
    summary = {a: metrics(g) for a, g in groups.items()}
    diff = {"gains": [], "losses": []}
    for a, e in zip(groups["A"], groups["E"], strict=True):
        if a["ok"] != e["ok"]:
            diff["losses" if a["ok"] else "gains"].append(a["id"])
    save(
        folder,
        "result.json",
        dict(frozen=digest, seed=load(folder, "batch.json")["seed"], summary=summary, **diff, groups=groups),
    )
    print(summary, diff)


if __name__ == "__main__":
    step, path, arg = sys.argv[1:]
    folder = Path(path)
    if step == "freeze":
        print(freeze(folder, arg))
    elif step == "collect":
        collect(folder, arg)
    elif step == "score":
        save(folder, "scores.json", scores(folder))
    elif step == "reveal":
        reveal(folder, arg)
