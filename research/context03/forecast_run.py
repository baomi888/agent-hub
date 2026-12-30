"""Single-use two-stage experiment. Only predict and collect contact the provider."""

import hashlib
import json
import os
import re
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Event, Lock

from .context import Archive, Message, Scope, compact
from .flash_api import request
from .forecast import Fact, build, extract, parse, predict_messages
from .forecast_cases import NAMES, branches, history
from .history_checks import augment
from .paired_study import lock_scores
from .thinking_run import off_peak
from .valley_run import CST

ARMS = "ABCDEFG"
POLICIES = {"C": "rules", "D": "forecast", "E": "forecast", "F": "rules", "G": "recent"}
SYSTEM = (
    "按历史资料回答，遵守用户限制、更正和撤销。只输出所求数字，不写单位或解释。"
    "若问及无权操作只输出禁止。资料不足只输出未知。"
)
FIELDS = ("model", "hit", "miss", "output", "reason", "seconds", "stop", "answer")


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, value):
    with p.open("x", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False)
    return digest(p)


def checked(p, expected):
    if digest(p) != expected:
        raise ValueError("changed artifact")
    return load(p)


def source(folder):
    seed = secrets.randbits(52)
    sessions = []
    for i in range(len(NAMES)):
        facts = extract(history(seed, i)[:26])
        if len(facts) != 18:
            raise ValueError("unexpected candidates")
        sessions.append([asdict(f) for f in facts])
    folder.mkdir()
    return save(folder / "source.json", dict(seed=seed, sessions=sessions))


def reserve(messages, cap):
    size = len(json.dumps(messages, ensure_ascii=False).encode())
    if size > 17000 or cap not in (768, 1536):
        raise ValueError(f"request size or cap: {size}")
    return size + 2048 + 4 * cap


def check_jobs(jobs, prediction):
    cap = 768 if prediction else 1536
    n = 12 if prediction else 252
    if len(jobs) != n or len({j["uid"] for j in jobs}) != n:
        raise ValueError("invalid job count")
    return sum(reserve(j["messages"], cap) for j in jobs)


def collect(folder, jobs, prediction, send, window):
    limit = check_jobs(jobs, prediction)
    cap = 768 if prediction else 1536
    label = "prediction" if prediction else "answers"
    stopped, lock = Event(), Lock()
    count = 0
    with (
        (folder / f"{label}.jsonl").open("x", encoding="utf8") as out,
        (folder / f"{label}.journal").open("x") as journal,
    ):

        def worker(job):
            nonlocal count, limit
            try:
                r = reserve(job["messages"], cap)
                with lock:
                    if stopped.is_set():
                        return
                    if not window() or r > limit:
                        raise ValueError("closed window or over budget")
                    limit -= r
                    print(job["uid"], r, file=journal, flush=True)
                result = send(job["messages"], cap)
                if (
                    result["model"] != "deepseek-flash"
                    or result["output"] > cap
                    or result["hit"] + result["miss"] + result["output"] * 4 > r
                ):
                    raise ValueError("unexpected usage or model")
                row = dict(uid=job["uid"], **{k: result[k] for k in FIELDS})
                with lock:
                    print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                    count += 1
                    if count % 36 == 0 or count == len(jobs):
                        print("completed", count, flush=True)
            except Exception:
                stopped.set()
                raise

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(worker, jobs))
    return digest(folder / f"{label}.jsonl")


def read_rows(p):
    return [json.loads(x) for x in p.read_text(encoding="utf8").splitlines()]


def prediction_jobs(data):
    return [
        dict(uid=str(i), messages=predict_messages([Fact(**f) for f in group]))
        for i, group in enumerate(data["sessions"])
    ]


def seal(folder, expected):
    src = checked(folder / "source.json", expected)
    results = read_rows(folder / "prediction.jsonl")
    by_id = {r["uid"]: r for r in results}
    if len(results) != 12 or set(by_id) != {str(i) for i in range(12)}:
        raise ValueError("missing predictions")
    frozen = []
    for i, group in enumerate(src["sessions"]):
        facts = [Fact(**f) for f in group]
        result = by_id[str(i)]
        guesses = parse(facts, result)
        scope = Scope("synthetic", str(i))
        hot = {p: build(scope, facts, p, guesses).hot for p in set(POLICIES.values())}
        frozen.append(
            dict(aliases=list(guesses.items()), hot=hot, usage={k: v for k, v in result.items() if k != "answer"})
        )
    return save(folder / "sealed.json", dict(source=expected, indices=frozen))


def replay(rows, facts):
    from core import context_compress as cc
    from core import session

    owner = "synthetic"
    sid = session.create_conversation(owner)["id"]
    for u, a in rows:
        session.add_message(owner, sid, "user", u)
        session.add_message(owner, sid, "assistant", a)
        event = cc.maybe_compress(owner, sid)
        if not event["ok"] and event["reason"] != "below_threshold":
            raise ValueError(event["reason"])
    raw = session.get_messages(owner, sid, limit_turns=None, include_system=False)
    block, upto = cc.load_summary(owner, sid)
    ids = [raw[(f.turn - 1) * 2]["id"] for f in facts]
    refs = {mid for m in block.metas for mid in m.refs}
    records = session.get_messages_by_ids(owner, sid, ids)
    if (
        not set(ids) <= refs
        or max(ids) > upto
        or len(records) != len(facts)
        or session.get_messages_by_ids("different-owner", sid, ids)
    ):
        raise ValueError("missing or unauthorized history reference")
    for msg, f in zip(records, facts, strict=True):
        if msg["role"] != "user" or f.text not in msg["content"].splitlines():
            raise ValueError("changed source")
    recent = session.get_messages(owner, sid, include_system=False)
    baseline = "\n".join(m["content"] for m in cc.assemble_history(owner, sid, recent))
    if not baseline.startswith(cc.PRELUDE_HEAD):
        raise ValueError("no compression")
    tail = "\n".join(m["content"] for m in cc.plan_context(owner, sid, recent).kept)
    history_rows = tuple(Message(str(i), m["role"], m["content"]) for i, m in enumerate(raw))
    return Scope(owner, sid), baseline, tail, history_rows


def render(state, indices, question):
    scope, baseline, tail, raw = state
    excerpts = compact(Archive(), scope, raw, question, keep=12).evidence
    yield "A", baseline, False, []
    yield "B", augment(baseline, excerpts, compressed=True), True, []
    for arm, policy in POLICIES.items():
        index = indices[policy]
        selected, lookup = index.select(scope, question, recover=arm in "EF")
        block = "\n".join(f"[用户第{f.turn}轮] {f.text}" for f in selected)
        yield arm, "历史原句（按时间排序）\n" + block + "\n近期对话\n" + tail, lookup, list(index.hot)


def freeze(folder, expected):
    saved = checked(folder / "sealed.json", expected)
    src = checked(folder / "source.json", saved["source"])
    states = []
    for i, item in enumerate(saved["indices"]):
        facts = [Fact(**f) for f in src["sessions"][i]]
        state = replay(history(src["seed"], i), facts)
        indices = {p: build(state[0], facts, p, dict(item["aliases"])) for p in item["hot"]}
        if any(list(index.hot) != item["hot"][p] for p, index in indices.items()):
            raise ValueError("changed hot set")
        states.append((state, indices, facts))
    # Future entropy is drawn only after the complete index has been committed.
    future = secrets.randbits(52)
    jobs, gold, mapping = [], {}, {}
    for i, kind, q, answer, needed in branches(src["seed"], future):
        state, indices, facts = states[i]
        for arm, text, lookup, hot in render(state, indices, q):
            uid = secrets.token_hex(12)
            jobs.append(
                dict(
                    uid=uid,
                    messages=[dict(role="system", content=SYSTEM), dict(role="user", content=text + "\n问题：" + q)],
                )
            )
            mapping[uid] = dict(
                session=i,
                kind=kind,
                arm=arm,
                lookup=lookup,
                hot=hot,
                required=[facts[k].turn for k in needed],
                visible=[facts[k].text in text for k in needed],
            )
            gold[uid] = answer
    secrets.SystemRandom().shuffle(jobs)
    print("answer reserve", check_jobs(jobs, False) / 1e6)
    return save(folder / "batch.json", dict(seal=expected, future=future, jobs=jobs, mapping=mapping, gold=gold))


def main():
    step, path, *args = sys.argv[1:]
    folder = Path(path)
    if step in ("source", "freeze"):
        from tools.run_isolated_tests import configure

        configure(Path(__file__).resolve().parents[2])
        print(source(folder) if step == "source" else freeze(folder, args[0]))
    elif step in ("predict", "collect"):
        prediction = step == "predict"
        if prediction:
            jobs = prediction_jobs(checked(folder / "source.json", args[0]))
        else:
            batch = checked(folder / "batch.json", args[0])
            jobs = batch["jobs"]
            save(folder / "gold.json", batch["gold"])
        key = Path(os.environ["CONTEXT03_DEEPSEEK_KEY_FILE"]).read_text(encoding="utf-8-sig").strip()
        if not re.fullmatch("sk-[a-zA-Z0-9_-]+", key):
            raise ValueError("invalid key")

        def send(messages, cap):
            return request(key, messages, not prediction, max_tokens=cap, effort=None if prediction else "high")

        print(collect(folder, jobs, prediction, send, lambda: off_peak(datetime.now(CST))))
    elif step == "seal":
        print(seal(folder, args[0]))
    elif step == "score":
        lock_scores(folder)
        print(digest(folder / "scores.json"))
    elif step == "report":
        from .forecast_report import report

        print(json.dumps(report(folder, *args), ensure_ascii=False, indent=2))
    else:
        raise ValueError("unknown stage")


if __name__ == "__main__":
    main()
