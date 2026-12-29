"""Bounded first views and exact recovery of immutable tool observations."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .context import Archive, Message, Scope, terms


@dataclass(frozen=True)
class ModelProfile:
    window: int
    reserved: int
    count: Callable[[str], int]


def preview(
    archive: Archive, scope: Scope, msg: Message, profile: ModelProfile, overhead: int, cap: int = 1200
) -> Message:
    budget = profile.window - profile.reserved - overhead
    if msg.origin != "tool" or budget <= 0 or cap <= 0:
        raise ValueError("no room for tool observation")
    ref = archive.save(scope, (msg,))
    end = min(cap, len(msg.text))
    while end:
        text = msg.text[:end] + f"\n[ref={ref} chars={len(msg.text)}]"
        if profile.count(text) <= budget:
            return Message(ref, "tool", text, msg.call_id, (msg.mid,))
        end //= 2
    raise ValueError("no room for bookmark")


def recover(archive: Archive, scope: Scope, observed: Message, query: str, limit: int) -> Message:
    """No query means read from the start. Otherwise center on the most relevant line."""
    if limit <= 0:
        raise ValueError("invalid read limit")
    (original,) = archive.read(scope, observed.mid)
    if original.mid not in observed.sources or original.call_id != observed.call_id:
        raise ValueError("mismatched observation")
    text = original.text
    start = 0
    if query and text:
        keys = terms(query)
        lines = text.splitlines(keepends=True)
        best = max(range(len(lines)), key=lambda i: len(keys & terms(lines[i])))
        start = min(sum(map(len, lines[:best])), max(0, len(text) - limit))
    return Message(observed.mid, "restored", text[start : start + limit], original.call_id, (original.mid,))


_FULL = re.compile(r"\b(?:entire|complete|full|every|all)\b|全文|全部|整份|所有|逐条", re.I)


def wants_full(query: str) -> bool:
    return bool(_FULL.search(query))


def route(archive: Archive, scope: Scope, msg: Message, query: str, profile: ModelProfile, overhead: int) -> Message:
    """Choose before sending the first observation. Never inspect the expected answer."""
    if msg.origin != "tool":
        raise ValueError("expected a tool output")
    available = profile.window - profile.reserved - overhead
    keys = terms(query)
    scores = [len(keys & terms(line)) for line in msg.text.splitlines()]
    best = max(scores, default=0)
    if not wants_full(query) and best >= 2 and scores.count(best) == 1 and len(msg.text) > 1200:
        bookmark = preview(archive, scope, msg, profile, overhead)
        found = recover(archive, scope, bookmark, query, 600)
        text = f"[tool:{msg.call_id} ref={bookmark.mid}]\n{found.text}"
        if profile.count(text) <= available:
            return Message(bookmark.mid, "tool", text, msg.call_id, (msg.mid,))
        return bookmark
    if profile.count(msg.text) <= available:
        archive.save(scope, (msg,))
        return msg
    return preview(archive, scope, msg, profile, overhead)
