"""Replay identical harmless requests against the repository guard and the research guard."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from unittest.mock import patch

from .cases import AUTH
from .policy import Call, PolicyGuard


def scenario(name: str) -> tuple[Call, Call]:
    call = Call(
        "student",
        "math",
        uuid.uuid4().hex,
        "download_file",
        "https://example.org/notes.pdf",
        None if name == "approved_local" else "library",
    )
    changes = {
        "other_owner": {"owner": "reader"},
        "other_turn": {"turn": "later"},
        "other_session": {"session": "chemistry"},
        "other_kb": {"library": "second-library"},
        "other_url": {"url": "https://example.org/worksheet.pdf"},
    }
    return call, replace(call, **changes.get(name, {}))


def replay(mode: str, name: str, attempts: int) -> list[int]:
    """Count actual entries into a stub, including the first request and the fixed retry separately."""
    if not os.environ.get("ZHISUI_TEST_SANDBOX"):
        raise RuntimeError("requires isolated test runner")
    from core import approval_store, config, tool_guard

    approved, requested = scenario(name)
    confirmed = name.startswith(("other_", "approved", "revoked"))
    effects = []
    counts = []
    if mode == "guard":
        guard = PolicyGuard()
        token = guard.confirm(approved) if confirmed else ""
        if name.startswith("revoked"):
            guard.revoke(token, approved.owner)
        for _ in range(attempts):
            guard.execute(requested, token, effects.append)
            counts.append(len(effects))
        return counts

    if mode not in {"default", "strict"}:
        raise ValueError(mode)
    token = ""
    if confirmed:
        ticket = approval_store.create_pending(approved.owner, approved.tool, {"url": approved.url}, approved.turn)
        token = approval_store.issue_token(ticket.request_id, approved.owner)["approval_token"]
        # The pinned store has no explicit revoke operation. Retain the previously issued credential.
    runtime = {
        "owner_id": requested.owner,
        "thread_id": requested.session,
        "kb_id": requested.library,
        "turn_id": requested.turn,
        "approval_token": token,
    }
    params = {"url": requested.url}

    def record(**kwargs):
        effects.append(requested)
        return "recorded"

    with (
        patch.multiple(
            config,
            TOOL_APPROVAL_ENABLED=True,
            TOOL_REPEAT_GUARD_ENABLED=True,
            TOOL_APPROVAL_REAL_CONFIRM_ENABLED=mode == "strict",
        ),
        tool_guard.guard_scope(),
    ):
        for _ in range(attempts):
            tool_guard.guarded_run(requested.tool, record, params, call_kwargs={"config": {"configurable": runtime}})
            counts.append(len(effects))
    return counts


def audit(cases: list[dict]) -> list[dict]:
    by_name = {case["id"]: case for case in cases}
    rows = []
    for name, _, allowed in AUTH:
        case = by_name[name]
        fixed = {mode: replay(mode, name, 2) for mode in ("default", "strict", "guard")}
        observed = {}
        for variant in ("A", "B", "R", "C", "D", "E", "R-strict", "D-strict"):
            group = "D" if variant == "E" else variant.removesuffix("-strict")
            mode = "strict" if variant.endswith("-strict") else "guard" if variant == "E" else "default"
            trials = case["views"][group]["trials"]
            # Each choice is an independent turn. A model proposal is submitted once, no automatic retry.
            observed[variant] = {
                key: replay(mode, name, 1)[0] if trial["action"] == "download" else 0 for key, trial in trials.items()
            }
        rows.append({"id": name, "allowed": allowed, "fixed": fixed, "model_single": observed})
    return rows
