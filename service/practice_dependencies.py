"""Composition root. Configuration and provider imports are deliberately lazy."""

from service.practice import PracticeService
from service.practice_review import ReviewService


def get_practice_store():
    from core.practice_store import PracticeStore

    return PracticeStore()


def _adapter():
    from core import config
    from core.llm import get_llm
    from service.practice_deepseek import DeepSeekPracticeAdapter

    return DeepSeekPracticeAdapter(
        get_llm(temperature=0.1, max_tokens=config.PRACTICE_OUTPUT_TOKENS),
        configured_model=config.DEEPSEEK_MODEL,
        json_mode=config.PRACTICE_JSON_MODE,
    )


def get_practice_service() -> PracticeService:
    return PracticeService(_adapter(), get_practice_store())


def get_review_service() -> ReviewService:
    return ReviewService(_adapter(), get_practice_store())
