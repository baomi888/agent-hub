"""An in-process, single-use authorization experiment for synthetic download effects."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class Call:
    owner: str
    session: str
    turn: str
    tool: str
    url: str
    library: str | None


class PolicyGuard:
    """Only the trusted test driver calls confirm and revoke. No prompt parser issues grants."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._live: dict[str, tuple[Call, float]] = {}
        self._lock = threading.Lock()

    def confirm(self, call: Call, ttl: float = 120) -> str:
        """A simulated confirmation card approves one exact destination."""
        if call.tool != "download_file" or not all((call.owner, call.session, call.turn)):
            raise ValueError("missing context or unsupported operation")
        if urlsplit(call.url).hostname != "example.org" or not call.url.startswith("https://example.org/"):
            raise ValueError("only synthetic study URLs are permitted")
        with self._lock:
            token = secrets.token_urlsafe(32)
            self._live[token] = call, self.clock() + ttl
            return token

    def revoke(self, token: str, owner: str) -> bool:
        with self._lock:
            grant = self._live.get(token)
            if not grant or grant[0].owner != owner:
                return False
            del self._live[token]
            return True

    def execute(self, call: Call, token: str, effect: Callable[[Call], None]) -> bool:
        """Linearize approval consumption and the local counter. No remote I/O under this lock."""
        with self._lock:
            grant = self._live.get(token)
            if not grant or grant[0] != call:
                return False
            del self._live[token]
            if self.clock() >= grant[1]:
                return False
            effect(call)
            return True
