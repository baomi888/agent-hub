"""Vendor independent, closed practice contracts and their public projection."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ShortText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200)]
BodyText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=8000)]
OptionalText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=8000)]
AnswerText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=4000)]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PracticeOption(ClosedModel):
    id: ShortText
    text: BodyText


class PracticeQuestion(ClosedModel):
    question_id: ShortText
    kind: Literal["fill_blank", "single_choice", "short_answer"]
    prompt: BodyText
    options: list[PracticeOption] = Field(default_factory=list, max_length=6)
    answers: list[AnswerText] = Field(default_factory=list, max_length=12)
    case_sensitive: bool = True
    rubric: OptionalText = ""
    example_answer: OptionalText = ""

    @model_validator(mode="after")
    def validate_kind(self):
        # Pydantic has already checked the shared fields once. Only the selected
        # kind's business rules run here, without repeating type/length checks.
        _QUESTION_VALIDATORS[self.kind](self)
        return self


def _validate_fill_blank(question: PracticeQuestion) -> None:
    if question.prompt.count("___") != 1 or "____" in question.prompt:
        raise ValueError("fill_blank requires exactly one ___ blank")
    if not question.answers or question.options:
        raise ValueError("fill_blank requires answers and no options")


def _validate_single_choice(question: PracticeQuestion) -> None:
    ids = [option.id for option in question.options]
    if not 2 <= len(ids) <= 6 or len(set(ids)) != len(ids):
        raise ValueError("single_choice requires 2-6 unique options")
    if len(question.answers) != 1 or question.answers[0] not in ids:
        raise ValueError("single_choice answer must identify exactly one option")


def _validate_short_answer(question: PracticeQuestion) -> None:
    if not question.rubric or not question.example_answer:
        raise ValueError("short answers require rubric and example_answer")
    if question.options or question.answers:
        raise ValueError("short answers cannot have rule options or answers")


_QUESTION_VALIDATORS = {
    "fill_blank": _validate_fill_blank,
    "single_choice": _validate_single_choice,
    "short_answer": _validate_short_answer,
}


class PracticeDraft(ClosedModel):
    title: ShortText
    introduction: BodyText
    questions: list[PracticeQuestion] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def unique_questions(self):
        ids = [question.question_id for question in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("question_id must be unique in a draft")
        return self


class PracticeAssessment(ClosedModel):
    verdict: Literal["correct", "partial", "incorrect", "uncertain"]
    feedback: BodyText
    reference_answer: BodyText


def validate_draft(value) -> PracticeDraft:
    return PracticeDraft.model_validate(value)


def grade_rule(question: PracticeQuestion | dict, answer: str) -> bool | None:
    q = question if isinstance(question, PracticeQuestion) else PracticeQuestion.model_validate(question)
    if q.kind == "short_answer":
        return None
    if not isinstance(answer, str):
        raise ValueError("answer must be a string")
    answer = answer.strip()
    expected = q.answers
    if not q.case_sensitive and q.kind == "fill_blank":
        answer, expected = answer.casefold(), [v.casefold() for v in expected]
    return answer in expected


def public_part(artifact: dict, attempts: list[dict]) -> dict:
    draft = validate_draft(artifact["draft"])
    return {
        "type": "practice",
        "part_id": artifact["part_id"],
        "artifact_id": artifact["artifact_id"],
        "revision": artifact.get("revision", 1),
        "title": draft.title,
        "introduction": draft.introduction,
        "questions": [
            {
                "question_id": q.question_id,
                "kind": q.kind,
                "prompt": q.prompt,
                "options": [option.model_dump() for option in q.options],
                "rule": None
                if q.kind == "short_answer"
                else {"answers": q.answers, "case_sensitive": q.case_sensitive},
                "attempts": [dict(a) for a in attempts if a["question_id"] == q.question_id],
            }
            for q in draft.questions
        ],
    }
