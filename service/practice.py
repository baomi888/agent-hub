"""Vendor-neutral practice generation use case."""

from __future__ import annotations

import asyncio
import re
from typing import Protocol

from core.practice_schema import PracticeDraft, validate_draft


class PracticeGenerator(Protocol):
    @property
    def model(self) -> str: ...

    async def generate(self, question: str, source_snapshot: str) -> PracticeDraft: ...


class PracticeRepository(Protocol):
    def freeze(
        self, owner: str, sid: str, message_id: int, draft: PracticeDraft, source_snapshot: str, model: str
    ) -> dict: ...


_REQUEST = re.compile(
    r"考考?我|(?:出|生成|设计|给我|给我们)(?:[一二三四五六两\d]+)?(?:道|个|组)?(?:练习(?:题)?|题目|试题|题|单选题|填空题|简答题)"
)
_NEGATIVE = re.compile(
    r"(?:不要|不用|不必|别|无需|不想|不能|不需要|先不|暂不|不是)[^，。！？；\n]{0,24}$|不(?:再|给我|帮我|让你)?$"
)


def detect_practice_intent(question: str) -> bool:
    """Route explicit requests only; knowledge discussion keeps ordinary chat."""
    if not isinstance(question, str):
        return False
    # Mentioning a quoted command is not itself an instruction.
    text = re.sub(r"[“「『\"][^”」』\"]*[”」』\"]", "", question)
    if re.search(r"(?:是什么意思|有什么意义|如何出题|怎么出题|出题(?:思路|方法|背景|意图|依据|原因|特点))", text):
        return False
    for match in _REQUEST.finditer(text):
        if not _NEGATIVE.search(text[: match.start()]):
            return True
    return False


def freeze_source_snapshot(history: list[dict], limit: int = 16000) -> str:
    """Keep the nearest user/assistant text in chronological order, bounded in total."""
    if limit <= 0:
        return ""
    recent: list[str] = []
    remaining = limit
    for message in reversed(history):
        role, content = message.get("role"), message.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            continue
        prefix = f"{role}: "
        separator = 2 if recent else 0
        room = remaining - separator
        if room <= len(prefix):
            break
        entry = prefix + content[-(room - len(prefix)) :]
        recent.append(entry)
        remaining -= len(entry) + separator
        if remaining <= 0:
            break
    return "\n\n".join(reversed(recent))


class PracticeService:
    def __init__(self, generator: PracticeGenerator, store: PracticeRepository):
        self.generator = generator
        self.store = store

    async def generate(self, owner: str, sid: str, message_id: int, question: str, history: list[dict]) -> dict:
        source = freeze_source_snapshot(history)
        draft = validate_draft(await self.generator.generate(question, source))
        # Once started, SQLite commit must finish before cancellation cleanup reads
        # the message. Keep the event loop free while the synchronous repository writes.
        write = asyncio.create_task(
            asyncio.to_thread(self.store.freeze, owner, sid, message_id, draft, source, self.generator.model)
        )
        try:
            return await asyncio.shield(write)
        except asyncio.CancelledError:
            while not write.done():
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            # Observe errors even when cancellation wins. The original cancellation
            # remains the caller's outcome; cleanup can now retrieve committed parts.
            if not write.cancelled():
                write.exception()
            raise
