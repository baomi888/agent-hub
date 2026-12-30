import pytest

from .context import Scope
from .forecast import Fact, build, extract, parse, predict_messages
from .forecast_cases import branches, history
from .forecast_run import collect, reserve


def test_forecast_can_only_reference_history():
    facts = extract(history(13, 0)[:26])
    assert len(facts) == 18
    alias = "假设不存在的数字999999"
    guesses = parse(facts, dict(answer=f"0|无依据\n{facts[3].turn}|{alias}\n{facts[3].turn}|重复", stop="stop"))
    assert guesses == {facts[3].turn: alias}
    scope = Scope("a", "1")
    idx = build(scope, facts, "forecast", guesses)
    selected, _ = idx.select(scope, alias, recover=False)
    assert facts[3] in selected
    assert all(alias not in f.text for f in selected)
    assert facts[8] in selected
    for bad in (Scope("b", "1"), Scope("a", "2")):
        with pytest.raises(ValueError):
            idx.select(bad, alias, recover=True)
    assert parse(facts, dict(stop="length", answer="1|预算")) == {}


def test_no_future_query_at_write_time():
    facts = extract(history(17, 0)[:26])
    before = predict_messages(facts)
    first = list(branches(17, 3))
    second = list(branches(17, 4))
    assert first != second and len(first) == len(second) == 36
    assert before == predict_messages(facts)
    assert all(q not in str(before) for _, _, q, _, _ in first + second)
    assert len({(i, k) for i, k, *_ in first}) == 36


def test_query_can_only_restore_scoped_originals():
    facts = [Fact(i, f"旧记录{i}号", 0.1) for i in range(10)]
    facts[0] = Fact(0, "金桂园冷藏柜温度编号是123", 0.1)
    scope = Scope("u", "s")
    idx = build(scope, facts, "recent")
    assert len(idx.hot) == 5
    compact, lookup = idx.select(scope, "冷藏柜温度", recover=False)
    assert not lookup and facts[0] not in compact
    restored, lookup = idx.select(scope, "冷藏柜温度", recover=True)
    assert lookup and facts[0] in restored


def test_spend_guards(tmp_path):
    with pytest.raises(ValueError):
        reserve([dict(content="大" * 6000)], 1536)
    jobs = [dict(uid=str(i), messages=[]) for i in range(12)]
    with pytest.raises(ValueError, match="window"):
        collect(tmp_path, jobs, True, lambda *_: pytest.fail(), lambda: False)
    with pytest.raises(FileExistsError):
        collect(tmp_path, jobs, True, lambda *_: pytest.fail(), lambda: True)


def test_public_forecast_metrics_and_evidence():
    import json
    from pathlib import Path

    from .forecast_report import summarize
    from .forecast_run import POLICIES

    data = json.loads(Path(__file__).with_name("forecast-results.json").read_text(encoding="utf8"))
    rows = data["rows"]
    assert len({r["uid"] for r in rows}) == 252
    assert data["summary"] == summarize(rows, [s["usage"] for s in data["indices"]])
    questions = {
        (i, k): (q, ans, needed) for i, k, q, ans, needed in branches(data["history_seed"], data["future_seed"])
    }
    for i, item in enumerate(data["indices"]):
        scope = Scope("synthetic", str(i))
        facts = extract(history(data["history_seed"], i)[:26])
        indices = {p: build(scope, facts, p, dict(item["aliases"])) for p in item["hot"]}
        for r in rows:
            if r["session"] != i:
                continue
            q, answer, needed = questions[i, r["kind"]]
            assert r["expected"] == answer
            assert r["correct"] == (r["stop"] == "stop" and r["answer"].strip() == answer)
            assert r["required"] == [facts[k].turn for k in needed]
            arm = r["arm"]
            if arm in POLICIES:
                idx = indices[POLICIES[arm]]
                assert r["hot"] == list(idx.hot)
                selected, looked = idx.select(scope, q, recover=arm in "EF")
                assert r["lookup"] == looked
                assert r["visible"] == [facts[k] in selected for k in needed]
