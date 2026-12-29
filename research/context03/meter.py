"""Replay stored counts only when the entire serialized input matches."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Meter:
    def __init__(self, tokenizer: Path | None, model: Path | None, saved: dict | None = None):
        self.tokenizer = tokenizer
        self.model = model
        self.saved = saved
        self.counts = {}

    def _ids(self, text):
        proc = subprocess.run(
            [str(self.tokenizer), "-m", str(self.model), "--ids", "--stdin", "--no-escape"],
            capture_output=True,
            input=text.encode("utf-8"),
            check=True,
            timeout=60,
        )
        return json.loads(proc.stdout)

    def _read(self, key, compute):
        if key not in self.counts:
            if self.saved is None:
                self.counts[key] = compute()
            elif key in self.saved:
                self.counts[key] = self.saved[key]
            else:
                raise ValueError("Input changed. Recount with --tokenizer and --model")
        return self.counts[key]

    def count(self, text):
        return self._read(digest(text), lambda: len(self._ids(text)))

    def prefix(self, first, second):
        def common():
            a, b = self._ids(first), self._ids(second)
            return next(
                (i for i, pair in enumerate(zip(a, b, strict=False)) if pair[0] != pair[1]), min(len(a), len(b))
            )

        return self._read("prefix-" + digest(digest(first) + digest(second)), common)
