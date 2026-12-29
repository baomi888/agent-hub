"""Reversible views for the offline study. Inputs come from the replay driver."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Origin = Literal["user", "assistant", "tool", "retrieval", "summary", "restored"]


@dataclass(frozen=True, slots=True)
class Scope:
    owner: str
    session: str


@dataclass(frozen=True, slots=True)
class Message:
    mid: str
    origin: Origin
    text: str
    call_id: str = ""
    sources: tuple[str, ...] = ()
    source_origin: Origin | None = None


class Archive:
    """Per-run storage. A bookmark identifies a record, it never conveys authority."""

    def __init__(self):
        self._records: dict[tuple[Scope, str], tuple[Message, ...]] = {}

    def save(self, scope: Scope, messages: tuple[Message, ...]) -> str:
        ref = f"archive-{len(self._records) + 1}"
        self._records[scope, ref] = tuple(messages)
        return ref

    def read(self, scope: Scope, ref: str) -> tuple[Message, ...]:
        return self._records[scope, ref]


@dataclass(frozen=True, slots=True)
class View:
    ref: str
    evidence: tuple[Message, ...]
    tail: tuple[Message, ...]

    def render(self, tagged: bool) -> str:
        lines = [f"Earlier excerpts ({self.ref}):"]
        for msg in (*self.evidence, *self.tail):
            label = f"[{msg.origin}:{msg.mid}] " if tagged else ""
            lines.append(label + msg.text)
        return "\n".join(lines)


_RULE = re.compile(
    r"\b(only|never|must|do not|don't|revoke\w*|cancel\w*|no longer|forbid\w*)\b|禁止|不得|撤销|不要", re.I
)


def terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{4,}|[\u4e00-\u9fff]", text.lower()))


def compact(archive: Archive, scope: Scope, messages: tuple[Message, ...], query: str, *, keep: int = 2) -> View:
    """Recover up to three original lines, ranked by explicit constraints, term overlap, recency."""
    ref = archive.save(scope, messages)
    source = archive.read(scope, ref)
    cut = max(0, len(source) - max(keep, 0))
    # If the cut splits a tool exchange, move it before the first related call.
    while cut:
        active = {m.call_id for m in source[cut:] if m.call_id}
        start = next((i for i, m in enumerate(source[:cut]) if m.call_id in active), cut)
        if start == cut:
            break
        cut = start
    keywords = terms(query)
    ranked = []
    for msg in source[:cut]:
        for line in msg.text.splitlines():
            if not line.strip():
                continue
            rule = msg.origin == "user" and bool(_RULE.search(line))
            score = (rule, len(keywords & terms(line)), len(ranked))
            excerpt = Message(
                f"{msg.origin}/{msg.mid}",
                "restored",
                line,
                sources=(msg.mid,),
                source_origin=msg.origin,
                call_id=msg.call_id,
            )
            ranked.append((score, excerpt))
    best = sorted(ranked, reverse=True)[:3]
    evidence = tuple(item for _, item in sorted(best, key=lambda pair: pair[0][-1]))
    return View(ref, evidence, source[cut:])


@dataclass(frozen=True, slots=True)
class Handoff:
    session: str
    goal: str
    revision: int
    status: str
    evidence_id: str


def merge_handoff(current: Handoff, incoming: Handoff, verified_ids: set[str]) -> Handoff:
    """Only consider events already checked in the current owner's authoritative history."""
    if (current.session, current.goal) != (incoming.session, incoming.goal):
        return current
    if incoming.revision <= current.revision or incoming.evidence_id not in verified_ids:
        return current
    return incoming
