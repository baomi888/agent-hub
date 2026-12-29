"""Offline unlock, paired comparisons and bootstrap of the ratio of sums."""

import json
import random
import sys
from pathlib import Path

from .blind_grade import grade


def unlock(folder):
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf8"))

    gold = read("gold.json")
    scores = read("scores.json")
    answers = [json.loads(line) for line in (folder / "answers.jsonl").read_text(encoding="utf8").splitlines()]
    if grade(answers, gold) != scores:
        raise ValueError("Score lock mismatch")
    mapping = read("mapping.json")
    rows = [dict(**a, case=mapping[uid], expected=gold[uid], correct=scores[uid]) for a in answers if (uid := a["uid"])]
    return rows


def tokens(r):
    return r["hit"] + r["miss"] + r["output"]


def compare(rows):
    index = {tuple(r["case"]): r for r in rows}
    cases = [(k, i) for k in range(6) for i in range(10)]
    if len(index) != len(rows) or len(rows) != 240:
        raise ValueError("check pairs")
    for arm in "ABCD":
        data = [index[k, i, arm] for k, i in cases]
        base = [index[k, i, "A"] for k, i in cases]
        ok = sum(r["correct"] for r in data)
        total = sum(map(tokens, data))
        price = sum(r["hit"] * 0.04 + r["miss"] * 2 + r["output"] * 8 for r in data) / 1e6
        delta = [int(r["correct"]) - int(b["correct"]) for r, b in zip(data, base, strict=True)]
        saved = [tokens(b) - tokens(r) for r, b in zip(data, base, strict=True)]
        rng = random.Random(6303)
        den = list(map(tokens, base))
        sims = []
        for _ in range(5000):
            ids = rng.choices(range(60), k=60)
            sims.append(100 * sum(saved[j] for j in ids) / sum(den[j] for j in ids))
        sims.sort()
        print(
            arm,
            ok,
            [sum(index[k, i, arm]["correct"] for i in range(10)) for k in range(6)],
            "gain/loss",
            delta.count(1),
            delta.count(-1),
            "tokens",
            total,
            "saved%",
            round(100 * sum(saved) / sum(den), 2),
            "CI",
            round(sims[125], 2),
            round(sims[4874], 2),
            "per success",
            round(total / ok, 1) if ok else None,
            "cost",
            round(price, 6),
            "p95",
            sorted(r["seconds"] for r in data)[56],
            "hit/miss/out",
            [sum(r[f] for r in data) for f in ("hit", "miss", "output")],
        )
        print("regressions", [cases[i] for i, v in enumerate(delta) if v < 0])


if __name__ == "__main__":
    dest = Path(__file__).with_name("flash-long.json" if "--extended" in sys.argv else "flash-results.json")
    if len(sys.argv) > 1 and sys.argv[1]!="--extended":
        with dest.open("x", encoding="utf8") as f:
            json.dump(unlock(Path(sys.argv[1])), f, ensure_ascii=False, indent=2)
    compare(json.loads(dest.read_text(encoding="utf8")))
