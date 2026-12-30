"""Assessment orchestration against the original frozen question and answer."""

from __future__ import annotations

import re
from typing import Protocol

from core.practice_schema import PracticeAssessment


class PracticeReviewer(Protocol):
    async def assess(self, context: dict) -> PracticeAssessment: ...


class ReviewRepository(Protocol):
    def review_context(self, owner: str, sid: str, artifact_id: str, attempt_id: str) -> dict: ...


class ReviewService:
    def __init__(self, reviewer: PracticeReviewer, store: ReviewRepository):
        self.reviewer = reviewer
        self.store = store

    async def assess(self, context: dict) -> PracticeAssessment:
        # The caller loads this context by stable IDs, never by semantic retrieval.
        return PracticeAssessment.model_validate(await self.reviewer.assess(context))


_TERM = re.compile(r"[A-Za-z][A-Za-z0-9_.+-]{2,}")


def question_anchors(question: dict) -> set[str]:
    """Conservative distinctive terms, not a semantic correctness classifier."""
    values = [o["text"] for o in question.get("options", [])] + list(question.get("answers", []))
    terms = {term.casefold() for value in [question["prompt"], *values] for term in _TERM.findall(value)}
    generic = {"正确", "错误", "以上都是", "以上都不是", "以上均正确", "以上均错误", "不确定"}
    terms.update(value.strip() for value in values
                 if 2 <= len(value.strip()) <= 24 and re.fullmatch(r"[\u4e00-\u9fff]+", value.strip())
                 and value.strip() not in generic)
    return terms


def refers_to_other_question(feedback: str, own: set[str], others: set[str]) -> bool:
    """Flag foreign-only distinctive anchors; allow genuine comparisons."""
    latin = {term.casefold() for term in _TERM.findall(feedback)}
    def present(term: str) -> bool:
        return term in latin if _TERM.fullmatch(term) else term in feedback

    return bool(own) and not any(present(term) for term in own) and any(present(term) for term in others - own)


def enforce_objective_review(assessment, question: dict, local_correct: bool | None,
                             *, foreign_feedback: bool = False) -> bool:
    """Bind published answers to the frozen question; suppress contradictory prose.

    Return whether the model's verdict or reference was inconsistent. This
    checks explicit contradictions, not the truth of unrestricted explanations.
    """
    if local_correct is None:
        return False
    answers = question["answers"]
    expected = "correct" if local_correct else "incorrect"
    option = next((o for o in question.get("options", []) if o["id"] == answers[0]), None)
    reference = f"{option['id']}. {option['text']}" if option else " / ".join(answers)
    allowed = {reference, *answers}
    if option:
        allowed.add(option["text"])

    def normalize(value: str) -> str:
        return re.sub(r"\s+", "", value).rstrip("。")

    claims = re.findall(r"(?:正确|标准|参考)答案[：:是为]\s*\*{0,2}([A-F])\b", assessment.feedback)
    conflict = (
        assessment.verdict != expected
        or normalize(assessment.reference_answer) not in {normalize(a) for a in allowed}
        or (option is not None and any(label != option["id"] for label in claims))
        or foreign_feedback
    )
    assessment.verdict = expected
    assessment.reference_answer = reference
    if question.get("source_explanation"):
        # Verbatim source evidence outranks a separately generated explanation.
        assessment.feedback = question["source_explanation"]
    elif conflict:
        assessment.feedback = "本题按冻结答案判定。生成的解析与题目答案未能一致核对，暂不展示，避免误导。"
    return conflict
