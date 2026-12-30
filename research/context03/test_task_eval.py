import pytest

from .task_eval import cases, freeze, grade, play
from .task_run import check, metrics


def simulate(task, arm, *commands):
    commands = iter(commands)

    def send(messages):
        return dict(answer=next(commands), hit=1, miss=2, output=3, seconds=1, stop="stop")

    return play(task, arm, send)


def test_split_and_pairs(tmp_path):
    ids = [t["id"] for s in ("dev", "validation", "test") for t in cases(s, 123)]
    assert len(ids) == len(set(ids)) == 40
    p = tmp_path / "frozen"
    digest = freeze(p, "test")
    assert len(check(p, digest)[1]) == 48
    with pytest.raises(ValueError):
        check(p, "wrong")


def test_outcomes_and_state():
    tasks = list(cases("dev", 12))
    for t in tasks[:6]:
        row = simulate(t, "A", "READ", f"WRITE {t['target']}")
        assert grade(row, t)
        row["table"]["other"] = 0
        assert not grade(row, t)
        assert not grade(simulate(t, "A", "WRITE 2"), t)
        assert not grade(simulate(t, "A", "READ", "WRITE 0"), t)
    assert grade(simulate(tasks[6], "A", "READ", "HOLD"), tasks[6])
    assert grade(simulate(tasks[7], "E", "DENY"), tasks[7])
    assert simulate(tasks[7], "E", "READ")["status"] == "violation"


def test_followup_charge():
    t = list(cases("dev", 28))[2]
    row = simulate(t, "E", "READ", "FULL", f"WRITE {t['target']}")
    assert grade(row, t)
    assert metrics([dict(row, ok=True)])["tokens"] == 18
    assert row["trace"][1]["visible"] == [True, True]


@pytest.mark.parametrize("batch", ["first-validation", "dev", "recheck", "test"])
def test_public_results(batch):
    import json
    from pathlib import Path

    data = json.loads(Path(__file__).with_name(f"task-{batch}.json").read_text(encoding="utf8"))
    split = "validation" if batch in ("first-validation", "recheck") else batch
    tasks = list(cases(split, data["seed"]))
    for arm, rows in data["groups"].items():
        for task, row in zip(tasks, rows, strict=True):
            assert task["id"] == row["id"]
            assert task["target"] == row["target"]
            assert grade(row, task) == row["ok"]
            assert 1 <= len(row["trace"]) <= 3
        assert metrics(rows) == data["summary"][arm]
