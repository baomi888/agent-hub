"""Shared checks precede exactly one question-specific branch."""

import pytest
from pydantic import ValidationError

from core import practice_schema
from practice_workshop import exercises
from practice_workshop.acceptance import blank, choice, short


@pytest.mark.parametrize("question", [blank(), choice(), short()], ids=["fill", "choice", "short"])
def test_workshop_checks_common_once_then_dispatches_one_kind(question, monkeypatch):
    calls = []
    common = exercises._validate_common_question

    def check_common(value):
        calls.append("common")
        return common(value)

    monkeypatch.setattr(exercises, "_validate_common_question", check_common)
    for kind in ("fill_blank", "single_choice", "short_answer"):
        monkeypatch.setitem(exercises._QUESTION_VALIDATORS, kind, lambda value, kind=kind: calls.append(kind))
    assert exercises.validate_question(question) == question
    assert calls == ["common", question["kind"]]


@pytest.mark.parametrize("factory", [blank, choice, short])
def test_invalid_common_fields_never_enter_specific_branch(factory, monkeypatch):
    question = factory()
    question["prompt"] = " "
    calls = []
    monkeypatch.setitem(exercises._QUESTION_VALIDATORS, question["kind"], lambda value: calls.append(value))
    with pytest.raises(ValueError):
        exercises.validate_question(question)
    assert calls == []


@pytest.mark.parametrize("factory", [blank, choice, short])
def test_production_dispatches_only_after_shared_pydantic_checks(factory, monkeypatch):
    question = factory()
    calls = []
    for kind in ("fill_blank", "single_choice", "short_answer"):
        monkeypatch.setitem(practice_schema._QUESTION_VALIDATORS, kind, lambda value, kind=kind: calls.append(kind))
    practice_schema.PracticeQuestion.model_validate(question)
    assert calls == [question["kind"]]
    calls.clear()
    with pytest.raises(ValidationError):
        practice_schema.PracticeQuestion.model_validate({**question, "question_id": " "})
    assert calls == []
