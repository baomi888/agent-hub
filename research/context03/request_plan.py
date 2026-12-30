"""Joint history and evidence budget for isolated, text-only experiments. No API dispatch."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

from .context import _RULE, Archive, Message, Scope
from .evidence_budget import _COMBINE, _CONSTRAINT, _GLOBAL, features
from .kb_evidence import Evidence, Retrieval
from .pressure import ModelProfile, wants_full

_CORRECTION = re.compile(r"纠正|更正|改口|更新为|现在用|从今天起|取消|修改为|改成|作废|instead|correction", re.I)
History = tuple[Message, ...]


def _protected(m: Message) -> bool:
    return bool(
        m.call_id
        or m.origin not in ("user", "assistant")
        or m.sources
        or _RULE.search(m.text)
        or _CONSTRAINT.search(m.text)
        or _CORRECTION.search(m.text)
    )


def history_option(original: History, archive: History, question: str, recent: int = 12) -> History:
    """Keep whole records, using IDs rather than text to distinguish repeated messages."""
    if recent < 1:
        raise ValueError("at least one recent message must be protected")
    if not question.strip() or wants_full(question) or _GLOBAL.search(question) or _COMBINE.search(question):
        return original
    if len(original) < recent or len(archive) <= recent:
        return original
    by_id = {m.mid: m for m in archive}
    if len(by_id) != len(archive) or "" in by_id:
        raise ValueError("archive must have unique, nonempty message IDs")
    # A prelude must be explicitly marked as a summary. Do not guess whether a user message is derived.
    first = next((i for i, m in enumerate(original) if m.origin != "summary"), len(original))
    prefix, visible = original[:first], original[first:]
    if len(visible) < recent or visible != archive[-len(visible) :]:
        return original
    keys = features(question)
    if not keys:
        return original
    # Keep the tail intact and never restore an old tool result or detached assistant call.
    cut = len(archive) - len(visible)
    if any(m.call_id or m.origin not in ("user", "assistant") for m in archive[:cut]):
        return original
    if cut and any(m.mid.startswith("restored/") or m.mid in by_id for m in prefix):
        return original
    if cut and any(m.mid.startswith("restored/") for m in archive):
        return original
    keep = {m.mid for m in archive[-recent:]}
    keep.update(m.mid for m in archive if _protected(m))
    ranked = []
    for position, m in enumerate(archive[:-recent]):
        overlap = len(features(m.text) & keys)
        if overlap >= 2:
            ranked.append((overlap, position, m.mid))
    if not ranked:
        return original
    keep.update(mid for _, _, mid in sorted(ranked, reverse=True)[:6])
    selected = []
    for i, m in enumerate(archive):
        if m.mid not in keep:
            continue
        if i < cut:
            selected.append(Message(f"restored/{m.mid}", "restored", m.text, sources=(m.mid,), source_origin=m.origin))
        else:
            selected.append(m)
    return prefix + tuple(selected)


def _with_recovered(original: History, compacted: History) -> History:
    """Compare trimming with the same recovered evidence on both sides."""
    if compacted is original:
        return original
    ids = {m.mid for m in original}
    prelude = next((i for i, m in enumerate(original) if m.origin != "summary"), len(original))
    restored = tuple(m for m in compacted if m.origin == "restored" and m.mid not in ids)
    return original[:prelude] + restored + original[prelude:]


@dataclass(frozen=True)
class Option:
    history: History
    evidence: Evidence
    serialized: str
    units: int
    fits: bool
    history_enabled: bool
    dedup_enabled: bool


@dataclass(frozen=True)
class Plan:
    options: tuple[Option, ...]
    selected: Option | None
    evidence_reason: str
    available: int

    def require_fit(self) -> Option:
        if self.selected is None:
            minimum = min(o.units for o in self.options)
            raise ValueError(f"no safe input fits: minimum={minimum}, available={self.available}")
        return self.selected


@dataclass(frozen=True)
class Envelope:
    """Research serialization. No claim to reproduce a provider-specific chat template."""

    system: str
    tools: tuple[dict, ...] = ()

    def render(self, question: str, history: History, evidence: Evidence) -> str:
        records = [
            {"id": card["id"], "source": card["source"], "page": card["page"], "text": doc.page_content}
            for card, (doc, _) in zip(evidence.sources, evidence.hits, strict=True)
        ]
        body = {
            "system": self.system,
            "tools": self.tools,
            "history": [asdict(m) for m in history],
            "references": records,
            "grounding": evidence.grounding,
            "question": question,
        }
        return json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def plan_request(
    *,
    scope: Scope,
    store: Archive,
    history_ref: str,
    kb_id: str,
    question: str,
    retrieval: Retrieval,
    profile: ModelProfile,
    render: Callable[[str, History, Evidence], str],
    archive_ref: str | None = None,
    search_query: str | None = None,
    top_k: int = 3,
    allow_public: bool = False,
    recent: int = 12,
) -> Plan:
    """Plan once per bound, authorized request. A scope miss never triggers a search."""
    if not question.strip() or not 0 <= profile.reserved < profile.window:
        raise ValueError("invalid question or output reserve")
    available = profile.window - profile.reserved
    original = store.read(scope, history_ref)
    archive = store.read(scope, archive_ref) if archive_ref is not None else original
    compacted = history_option(original, archive, question, recent)
    original = _with_recovered(original, compacted)
    hits = retrieval.capture(scope, kb_id, search_query or question, top_k, allow_public=allow_public)
    checked = retrieval.review(question, hits)
    options = []
    for h, history in ((False, original), (True, compacted)):
        for d, evidence in ((False, checked.original), (True, checked.candidate)):
            body = render(question, history, evidence)
            units = profile.count(body)
            if type(units) is not int or units < 0:
                raise ValueError("invalid request measurement")
            options.append(Option(history, evidence, body, units, units <= available, h, d))
    # Original/original is first. A tie must not introduce a needless transformation.
    selected = min((o for o in options if o.fits), key=lambda o: o.units, default=None)
    return Plan(tuple(options), selected, checked.reason, available)
