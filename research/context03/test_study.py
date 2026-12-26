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
