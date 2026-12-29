"""Offline research adapter for the structured retrieval boundary of main @ 1c89d9c."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from os.path import basename
from typing import Any, Protocol

from .context import Scope
from .evidence_budget import _COMBINE, _GLOBAL, _LINK
from .pressure import wants_full


class Document(Protocol):
    page_content: str
    metadata: dict[str, Any]


Hits = tuple[tuple[Document, float | None], ...]


@dataclass(frozen=True)
class Evidence:
    hits: Hits
    sources: tuple[dict, ...]
    grounding: dict
    # One entry per original hit. Values are one-based positions in the current view.
    reference_map: tuple[int, ...]


@dataclass(frozen=True)
class Checked:
    original: Evidence
    candidate: Evidence
    reason: str


def _eligible(question: str, evidence: Evidence) -> str:
    if len(evidence.hits) < 2:
        return "no_duplicates"
    if not question.strip() or wants_full(question) or _GLOBAL.search(question) or _COMBINE.search(question):
        return "needs_coverage"
    g = evidence.grounding
    if g.get("strength") != "high" or g.get("weak") is not False or g.get("best") is None:
        return "weak_or_unscored"
    if g.get("evidence_status") != "unchecked_entailment" or any(
        g.get(k) for k in ("evidence_issues", "policy_conflicts", "supplemental_refs", "lexical_fallback_refs")
    ):
        return "protected_evidence"
    versions = set()
    for doc, score in evidence.hits:
        m = doc.metadata
        if score is None or m.get("supplemental") or m.get("lexical_fallback") or _LINK.search(doc.page_content):
            return "protected_hit"
        start, end = m.get("char_start"), m.get("char_end")
        if not m.get("source") or not m.get("text_digest") or not m.get("original_digest"):
            return "missing_identity"
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            return "missing_position"
        versions.add((m["source"], m["original_digest"], m["text_digest"]))
    return "" if len(versions) == 1 else "multiple_sources_or_versions"


def _dedup(hits: Hits) -> tuple[Hits, tuple[int, ...]]:
    # Small top-k. Compare the entire metadata including anchors, dates and optional extensions.
    kept: list[tuple[Document, float | None]] = []
    positions = []
    for doc, score in hits:
        for i, (prior, prior_score) in enumerate(kept, 1):
            if score == prior_score and doc.metadata == prior.metadata and doc.page_content == prior.page_content:
                positions.append(i)
                break
        else:
            kept.append((doc, score))
            positions.append(len(kept))
    return tuple(kept), tuple(positions)


def _cards_match(before: Evidence, after: Evidence) -> bool:
    for old, new_id in zip(before.sources, after.reference_map, strict=True):
        new = after.sources[new_id - 1]
        if {**old, "id": new_id} != new:
            return False
    return True


@dataclass(frozen=True)
class Retrieval:
    """Inject only the scoped reader and existing grounding/citation implementations."""

    open_reader: Callable
    assess: Callable
    build_sources: Callable

    @classmethod
    def mainline(cls) -> Retrieval:
        # The earlier research base also has assess_grounding, but lacks the new checks.
        from kb import evidence, pipelines, rag_core

        if not callable(evidence.check) or getattr(rag_core, "evidence", None) is not evidence:
            raise RuntimeError("Load kb from main 1c89d9c with evidence checking enabled")
        return cls(pipelines.get_or_create, rag_core.assess_grounding, rag_core.RagPipeline.build_sources)

    def capture(self, scope: Scope, kb_id: str, query: str, top_k: int, *, allow_public: bool = False) -> Hits:
        if not all((scope.owner, scope.session, kb_id, query.strip())) or top_k < 1:
            raise ValueError("missing retrieval scope, query or limit")
        reader = self.open_reader(scope.owner, kb_id, allow_public=allow_public)
        # No raw index access, no second search, no fallback around the visibility filter.
        return deepcopy(tuple(reader.retrieve_with_score(query, top_k, scope.owner)))

    def _view(self, question: str, hits: Hits, mapping: tuple[int, ...]) -> Evidence:
        assessment = self.assess(hits, question)
        cards = tuple(self.build_sources(hits))
        if len(cards) != len(hits) or assessment.get("count") != len(hits):
            raise ValueError("incomplete grounding or citations")
        for i, (card, (doc, _)) in enumerate(zip(cards, hits, strict=True), 1):
            if card.get("id") != i or card.get("text") != doc.page_content[:1500]:
                raise ValueError("citation does not match hit")
            meta = doc.metadata
            page = meta.get("page")
            if card.get("source") != basename(meta.get("source", "?")):
                raise ValueError("citation source mismatch")
            if card.get("page") != (page + 1 if isinstance(page, int) else None):
                raise ValueError("citation page mismatch")
            for key in ("char_start", "char_end", "original_digest", "text_digest", "section_path"):
                if card.get(key) != meta.get(key):
                    raise ValueError("citation anchor mismatch")
        return Evidence(hits, cards, assessment, mapping)

    def review(self, question: str, hits: Hits) -> Checked:
        original = self._view(question, hits, tuple(range(1, len(hits) + 1)))
        reason = _eligible(question, original)
        if reason:
            return Checked(original, original, reason)
        kept, mapping = _dedup(hits)
        if len(kept) == len(hits):
            return Checked(original, original, "already_distinct")
        try:
            candidate = self._view(question, kept, mapping)
            # Count is the only allowed change. A missing warning or shifted dated ref also vetoes.
            if {**candidate.grounding, "count": len(hits)} != original.grounding:
                return Checked(original, original, "grounding_changed")
            if not _cards_match(original, candidate):
                return Checked(original, original, "citation_changed")
        except Exception as exc:
            # Only the optional second pass can fall back. Never retry a failed initial search.
            return Checked(original, original, f"recheck_failed:{type(exc).__name__}")
        return Checked(original, candidate, "exact_duplicate")
