"""Exploratory paired session bootstrap. Reads only the published synthetic results."""

import json
import random
from pathlib import Path

from .forecast_report import usage


def compare(data, candidate="E", baseline="F", n=10000):
    groups = {}
    for arm in (candidate, baseline):
        sessions = []
        for i, item in enumerate(data["indices"]):
            rows = [r for r in data["rows"] if r["session"] == i and r["arm"] == arm]
            extra = [item["usage"]] if arm in "DE" else []
            sessions.append((sum(r["correct"] for r in rows), usage(rows + extra)["tokens"]))
        groups[arm] = sessions
    rng = random.Random(1636)
    results = []
    for _ in range(n):
        ids = rng.choices(range(len(sessions)), k=len(sessions))
        a, b = ([sum(groups[arm][i][metric] for i in ids) for metric in (0, 1)] for arm in (candidate, baseline))
        results.append(((a[0] - b[0]) * 100 / (3 * len(ids)), 100 * (1 - a[1] / b[1])))

    def middle(j):
        values = sorted(row[j] for row in results)
        return [round(values[int(q * n)], 2) for q in (0.025, 0.975)]

    return dict(accuracy_delta_pp=middle(0), savings_pct=middle(1))


if __name__ == "__main__":
    data = json.loads(Path(__file__).with_name("forecast-results.json").read_text(encoding="utf8"))
    for left, right in ["EB", "EF", "FB", "DC", "CG"]:
        print(left, right, compare(data, left, right))
