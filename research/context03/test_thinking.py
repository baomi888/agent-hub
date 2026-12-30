"""Exercise the paid-run guards using a synthetic local transport."""

import json
from datetime import datetime

import pytest

from . import thinking_run as study
from .thinking_report import report


def batch(tmp_path, monkeypatch):
    source, folder = tmp_path / "original", tmp_path / "replay"
    source.mkdir()
    mapping = {f"{k}-{i}-{a}": [k, i, a] for k in range(6) for i in range(10) for a in ("E", "A" if k >= 4 else "B")}
    messages = [{"role": "system", "content": "test"}, {"role": "user", "content": "test"}]
    amount = study.reserve_micro_cny(messages, input_price=1, output_price=4)
    jobs = [dict(uid=uid, messages=messages, reserve_micro_cny=amount) for uid in mapping]
    for name, content in dict(
        mapping=mapping, jobs=jobs, gold=dict.fromkeys(mapping, "25"), budget={}, routes={}
    ).items():
        (source / f"{name}.json").write_text(json.dumps(content), encoding="utf8")
    monkeypatch.setattr(study, "SOURCE", study.fingerprint(source))
    return folder, study.freeze(source, folder)


def fake(messages, mode):
    high = mode == "high"
    return dict(
        model="deepseek-flash",
        hit=1,
        miss=3,
        output=6 if high else 1,
        reason=5 if high else None,
        seconds=1,
        created=0,
        answer="25",
        stop="stop" if high else "length",
        reasoning_content="discard",
    )


def test_pairs_visibility_scoring_and_duplicate_guard(tmp_path, monkeypatch):
    folder, digest = batch(tmp_path, monkeypatch)
    study.collect(folder, digest, fake, lambda: True)
    assert "discard" not in (folder / "answers.jsonl").read_text(encoding="utf8")
    with pytest.raises(FileExistsError):
        study.collect(folder, digest, fake, lambda: True)
    with pytest.raises(FileNotFoundError):
        report(folder, digest)
    study.lock_scores(folder)
    result = report(folder, digest)
    assert result["overall"]["tokens"] == 120 * 15
    assert result["overall"]["reasoning"] == 120 * 5
    assert result["overall"]["correct"] == 120
    assert len(result["summary"]["calculation"]["thinking"]["E"]["gains"]) == 10
    assert result["rows"][-1]["visible"] == [False, False]


def test_window_budget_and_digest(tmp_path, monkeypatch):
    folder, digest = batch(tmp_path, monkeypatch)
    for hour in (9, 11, 14, 17, 18, 21, 1):
        assert study.off_peak(datetime(2026, 12, 30, hour, tzinfo=study.CST)) == (hour >= 18 or hour < 9)
    for key, window in (("wrong", True), (digest, False)):
        with pytest.raises(ValueError):
            study.collect(folder, key, fake, lambda window=window: window)
    monkeypatch.setattr(study, "LIMIT", 1)
    with pytest.raises(ValueError, match="budget exceeded"):
        study.collect(folder, digest, fake, lambda: True)
    assert not (folder / "submitted.jsonl").exists()


def test_stop_after_unconfirmed_request(tmp_path, monkeypatch):
    folder, digest = batch(tmp_path, monkeypatch)

    def fail(*args):
        raise TimeoutError

    with pytest.raises(TimeoutError):
        study.collect(folder, digest, fail, lambda: True)
    with pytest.raises(FileExistsError):
        study.collect(folder, digest, fake, lambda: True)
    with pytest.raises(ValueError):
        study.lock_scores(folder)


def test_published_replay_against_synthetic_answers_and_original_events():
    from pathlib import Path

    from .blind import candidates
    from .thinking_report import metrics, summarize
    from .valley_run import holdout

    data = json.loads(Path(__file__).with_name("thinking-results.json").read_text(encoding="utf8"))
    rows = data["rows"]
    assert len({r["uid"] for r in rows}) == len(rows) == 240
    cases = {(c.category, c.number): c for c in holdout()}
    for r in rows:
        k, i, arm, mode = r["case"]
        task = cases[k, i]
        assert r["expected"] == task.answer
        assert r["correct"] == (r["stop"] == "stop" and r["answer"].strip() == task.answer)
        assert 0 <= r["reason"] <= r["output"] <= data["budget"]["cap"]
        assert (r["reason"] > 0) == (mode == "high")
        if k == 5:
            contexts, _ = candidates(task.rows, task.question, document=True)
            facts = [text.splitlines()[0] for text, _ in task.rows if "\n" in text]
            assert r["visible"] == [fact in contexts[arm] for fact in facts]
    assert metrics(rows) == data["overall"]
    assert summarize(rows) == data["summary"]
