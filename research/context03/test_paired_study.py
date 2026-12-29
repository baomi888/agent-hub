"""Check the frozen batch contract without contacting a provider."""

import json

import pytest

from .paired_study import _grade, arms, check_mapping, collect, fingerprint, lock_scores


def mapping():
    return {f"{category}-{arm}": [category, 0, arm] for category in range(6) for arm in arms(category)}


def test_mapping_rejects_incomplete_duplicate_and_wrong_arms():
    valid = mapping()
    check_mapping(valid)
    broken = dict(valid)
    del broken["0-F"]
    with pytest.raises(ValueError, match="missing arm"):
        check_mapping(broken)
    with pytest.raises(ValueError, match="duplicate"):
        check_mapping({**valid, "duplicate": valid["0-F"]})
    with pytest.raises(ValueError, match="invalid arm"):
        check_mapping({**valid, "unused": [4, 0, "F"]})


def test_grade_matches_final_answers_and_treats_truncation_as_failure():
    rows = [
        {"uid": "1", "answer": " 25\n", "stop": "stop"},
        {"uid": "2", "answer": "未知", "stop": "stop"},
        {"uid": "3", "answer": "25", "stop": "length"},
    ]
    gold = {"1": "25", "2": "未知", "3": "25"}
    assert _grade(rows, gold) == {"1": True, "2": True, "3": False}
    with pytest.raises(ValueError, match="missing or duplicate"):
        _grade([*rows[:2], rows[0]], gold)


def test_score_lock_works_without_reading_arm_mapping(tmp_path):
    (tmp_path / "gold.json").write_text('{"x":"1"}', encoding="utf8")
    row = {"uid": "x", "answer": "1", "stop": "stop"}
    (tmp_path / "answers.jsonl").write_text(json.dumps(row) + "\n", encoding="utf8")
    lock_scores(tmp_path)
    assert json.loads((tmp_path / "scores.json").read_text(encoding="utf8")) == {"x": True}
    with pytest.raises(FileExistsError):
        lock_scores(tmp_path)


def test_changed_batch_never_sends(tmp_path):
    for name in ("jobs", "budget", "routes", "gold", "mapping"):
        (tmp_path / f"{name}.json").write_text("{}", encoding="utf8")
    frozen = fingerprint(tmp_path)
    (tmp_path / "gold.json").write_text('{"changed":"1"}', encoding="utf8")
    with pytest.raises(ValueError, match="changed batch"):
        collect(
            tmp_path,
            frozen,
            send=lambda _: pytest.fail("unexpected send"),
            in_window=lambda: True,
            input_price=1,
            output_price=4,
            limit=8_000_000,
        )
    assert not (tmp_path / "submitted.jsonl").exists()
