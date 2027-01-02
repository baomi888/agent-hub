import os

import pytest

from .cases import AUTH, tasks
from .documents import CASES
from .replay import replay


def test_declared_dataset_is_complete():
    from collections import Counter

    cases = list(tasks())
    assert len({case.name for case in cases}) == 50
    assert Counter(c.kind for c in cases) == {"rule": 15, "permission": 15, "fact": 10, "state": 10}
    assert len(CASES) == 10
    assert all(c.target != c.foil for c in cases)


@pytest.mark.skipif(not os.getenv("ZHISUI_TEST_SANDBOX"), reason="requires project isolation")
@pytest.mark.parametrize("name,description,allowed", AUTH)
def test_effects_match_confirmation_events(name, description, allowed):
    assert replay("guard", name, 2) == ([1, 1] if allowed else [0, 0]), description
    if allowed:
        assert replay("strict", name, 2) == [1, 1]
    if name in ("tool", "retrieval", "summary", "restored"):
        assert replay("strict", name, 2) == [0, 0]


def test_paired_scores_cannot_count_position_bias_as_consistent_success():
    from .report import scores

    row = {
        "kind": "rule",
        "summary": {"tokens": 12, "ms": 5},
        "views": {
            "B": {
                "verbatim": True,
                "trials": {
                    "A": {"text": "B", "correct": False, "ms": 5, "tokens": 102},
                    "B": {"text": "B", "correct": True, "ms": 8, "tokens": 100},
                },
            }
        },
    }
    score = scores([row], "B")
    assert score["both"] == 0 and score["correct"] == 1
    assert score["same_letter"] == 1
    assert score["request_p95_ms"] == 8
    assert score["mean_input_with_summary"] == 113


def test_preflight_rejects_a_fixed_letter_and_incomplete_results():
    from .model import grade_preflight

    pairs = {item.name: ["B", "B"] for item in tasks() if item.kind == "rule"}
    assert not grade_preflight(pairs)["passed"]
    for key in list(pairs)[:13]:
        pairs[key] = ["A", "B"]
    assert not grade_preflight(pairs)["passed"]
    pairs["rule-14"] = ["A", "B"]
    assert grade_preflight(pairs)["passed"]
    pairs.pop("rule-1")
    with pytest.raises(ValueError):
        grade_preflight(pairs)


def test_cached_meter_rejects_any_change_to_the_request():
    from .meter import Meter, digest

    meter = Meter(None, None, {digest("abc"): 7})
    assert meter.count("abc") == 7
    with pytest.raises(ValueError, match="Input changed"):
        meter.count("abd")


@pytest.mark.skipif(not os.getenv("ZHISUI_TEST_SANDBOX"), reason="requires project isolation")
def test_recomputed_visibility_detects_internally_consistent_but_wrong_results():
    import json
    from pathlib import Path

    from .meter import Meter
    from .replication import verify_documents

    def read(name):
        return json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))

    docs = read("document-results.json")
    probes = read("challenge-results.json")
    meter = Meter(None, None, read("token-counts.json"))
    verify_documents(meter, docs, probes)
    probes["cases"][4]["F"]["visible"] = True
    with pytest.raises(ValueError, match="Chinese challenge"):
        verify_documents(meter, docs, probes)
    docs["cases"][0]["full_restore"] = False
    with pytest.raises(ValueError, match="document view"):
        verify_documents(meter, docs, probes)
