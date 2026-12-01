"""Assessment orchestration against the original frozen question and answer."""

from __future__ import annotations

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
