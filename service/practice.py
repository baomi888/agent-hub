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


# 2026-12-03 修：原正则"给我|出"后面**必须先接数量词**，于是
#   "给我出几道练习题"（给我 + 出 + 几道）匹配不上 → 练习卡永远不触发。
#   实测这些常见说法全落在缝里：给我出几道练习题 / 帮我出几道题 /
#   来几道练习题 / 我想做题。
# 现在把"请求动作"和"数量+量词+题名"拆成两段，中间允许再插一个动作词，
# 顺序也放宽（先数量后动作、先动作后数量都收）。
#
# ★ 2026-12-04 再修（用户要求「按我的描述出题」）：
#   上一版仍是"动作词 + 紧邻数量/题型"。但真实说法中间会夹章节和知识点：
#     "给我出第三章的填空题"            ← 夹了"第三章的"
#     "帮我出几道 Python 面向对象的判断题"  ← 夹了学科+章节
#     "出 5 道关于列表和字典的选择题"      ← 夹了"关于…"
#     "根据资料给我出理解题"            ← 中间是"资料"
#   这些全都匹配不上，等于"按描述出题"这条需求根本没接上。
#   现在允许动作词与题型之间**隔着最多 20 个非标点字符**（章节/学科/知识点），
#   只要最后落到一个题型词就认。
_TYPES = (
    r"(?:练习题|练习|题目|试题|单选题|多选题|填空题|填空题|选择题|简答题|判断题"
    r"|辨析题|理解题|应用题|编程题|计算题|题)"
)
# 中间那段：不含标点的任意描述（"第三章的"、"Python 面向对象的"、"关于列表和字典的"）
_GAP = r"[^，。！？；、\n]{0,20}"

_REQUEST = re.compile(
    r"考考?我"
    r"|(?:给我|帮我|帮忙|出|生成|设计|来|做|整|准备|安排)" + _GAP +
    # 数量段可以出现在题型前面
    r"(?:[一二三四五六七八九十两\d]+(?:道|个|组))?" + _GAP + _TYPES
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
