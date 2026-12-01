import copy

import pytest
from pydantic import ValidationError

from core.practice_schema import PracticeAssessment, grade_rule, public_part, validate_draft


def draft():
    return {
        "title": "JSON 练习",
        "introduction": "请作答。",
        "questions": [
            {
                "question_id": "q1",
                "kind": "fill_blank",
                "prompt": "解析文本用 ___。",
                "answers": ["loads"],
                "case_sensitive": True,
            },
            {
                "question_id": "q2",
                "kind": "single_choice",
                "prompt": "哪个读取文件？",
                "options": [{"id": "A", "text": "load"}, {"id": "B", "text": "loads"}],
                "answers": ["A"],
            },
            {
                "question_id": "q3",
                "kind": "short_answer",
                "prompt": "解释两者区别。",
                "rubric": "区分文件与字符串",
                "example_answer": "load 读文件，loads 读字符串。",
            },
        ],
    }


def test_valid_draft_and_deterministic_grading():
    value = validate_draft(draft())
    assert value.questions[0].question_id == "q1"
    assert grade_rule(value.questions[0], " loads ") is True
    assert grade_rule(value.questions[0], "LOADS") is False
    assert grade_rule(value.questions[1], "A") is True
    assert grade_rule(value.questions[2], "anything") is None
    q = value.questions[0].model_copy(update={"case_sensitive": False})
    assert grade_rule(q, "LOADS") is True


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(extra="untrusted"),
        lambda d: d.update(title="  "),
        lambda d: d.update(questions=[]),
        lambda d: d.update(questions=d["questions"] * 3),
        lambda d: d["questions"][0].update(prompt="___ 和 ___"),
        lambda d: d["questions"][0].update(answers=[]),
        lambda d: d["questions"][0].update(answers=[""]),
        lambda d: d["questions"][1]["options"][1].update(id="A"),
        lambda d: d["questions"][1].update(answers=["C"]),
        lambda d: d["questions"][1].update(answers=["A", "B"]),
        lambda d: d["questions"][2].update(rubric=""),
        lambda d: d["questions"][2].update(example_answer=""),
        lambda d: d["questions"][2].update(question_id="q1"),
        lambda d: d["questions"][0].update(case_sensitive="true"),
    ],
)
def test_invalid_draft_rejected(mutate):
    value = copy.deepcopy(draft())
    mutate(value)
    with pytest.raises((ValidationError, ValueError)):
        validate_draft(value)


def test_public_part_hides_semantic_keys_until_confirmation():
    frozen = {
        "artifact_id": "art",
        "part_id": "part",
        "revision": 1,
        "draft": draft(),
        "source_snapshot": "private",
        "model": "model",
    }
    part = public_part(frozen, [])
    assert part["questions"][0]["rule"] == {"answers": ["loads"], "case_sensitive": True}
    assert part["questions"][2]["rule"] is None
    assert "rubric" not in str(part) and "example_answer" not in str(part)
    assert "source_snapshot" not in part


def test_assessment_has_closed_bounded_contract():
    assert (
        PracticeAssessment.model_validate(
            {"verdict": "partial", "feedback": "再说明输入类型。", "reference_answer": "文件与字符串。"}
        ).verdict
        == "partial"
    )
    with pytest.raises(ValidationError):
        PracticeAssessment.model_validate({"verdict": "correct", "feedback": "", "reference_answer": "ok", "extra": 1})
