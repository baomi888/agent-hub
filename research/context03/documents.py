"""Counterfactual token accounting on synthetic kb_read_file observations, no service calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from tools.run_isolated_tests import configure

from .context import Archive, Message, Scope
from .model import LocalModel, chat
from .pressure import ModelProfile, preview, recover, route

# 3 answers near the start, 3 halfway, 2 at the end, 2 full-text tasks.
CASES = [
    ("botany", 40, 0.01),
    ("traffic", 65, 0.05),
    ("design", 91, 0.08),
    ("music", 44, 0.45),
    ("optics", 62, 0.50),
    ("geology", 85, 0.55),
    ("writing", 58, 0.95),
    ("physics", 92, 0.98),
    ("biology", 47, None),
    ("robotics", 86, None),
]


def fixture(name, size, position):
    rows = [
        f"Record {i:03}: The group reviewed the library schedule and checked "
        "whether all study rooms had working lights."
        for i in range(size)
    ]
    if position is None:
        text = "\n".join(rows)
        return text, "Return the complete original record list.", text
    needle = f"The {name} seminar meets in room {size + 203} at 10 AM."
    rows[int(size * position)] = needle
    return "\n".join(rows), f"Find the room assigned to the {name} seminar.", needle


def prefix(first, second):
    return next(
        (i for i, pair in enumerate(zip(first, second, strict=False)) if pair[0] != pair[1]),
        min(len(first), len(second)),
    )


def measure(tokenizer: Path, engine: LocalModel, name, size, position):
    from core.tool_guard import truncate_output
    from core.tool_registry import TOOL_META

    def tokens(text):
        proc = subprocess.run(
            [str(tokenizer), "-m", str(engine.model), "--ids", "--stdin", "--no-escape"],
            capture_output=True,
            input=text.encode(),
            check=True,
            timeout=60,
        )
        return json.loads(proc.stdout)

    source, query, needle = fixture(name, size, position)
    scope = Scope("lab", name)
    record = Message("m1", "tool", source, "call-1")
    archive = Archive()
    prompt = f"[user] {query}\n[assistant] kb_read_file\n[tool] "
    profile = ModelProfile(4096, 256, lambda text: len(tokens(text)))
    first = preview(archive, scope, record, profile, overhead=len(tokens(prompt)))
    current = truncate_output("kb_read_file", source, TOOL_META["kb_read_file"].max_output_chars)
    summary = engine.generate(
        chat("Summarize the observations in 50 words, preserving important details.", source), summary=True
    )
    if summary["tokens"] + 72 > profile.window:
        raise ValueError("summary would overflow")
    groups = {
        "A": source,
        "R": current,
        "B": summary["text"],
        "C": first.text,
        "D": f"[tool:{first.call_id}] {first.text}",
        "F": route(Archive(), scope, record, query, profile, len(tokens(prompt))).text,
    }
    result = {
        "id": name,
        "chars": len(source),
        "position": position,
        "summary": summary,
        "views": {},
        "full_restore": recover(archive, scope, first, "", len(source)).text == source,
    }
    for group, text in groups.items():
        initial = prompt + text
        ids = tokens(initial)
        needed = needle not in text
        lengths = [len(ids)]
        # Optimistic recovery controller: it knows WHEN a lookup is needed, not the answer's offset.
        # The generated-summary baseline gets the same archive and lookup if needed.
        extra = ""
        stable = None
        if needed and group != "F":
            limit = len(source) if position is None else 600
            extra = recover(archive, scope, first, "" if position is None else query, limit).text
            suffix = "\n[assistant] read_archive\n[tool] " + extra
            again = tokens(initial + suffix)
            stable = prefix(ids, again)
            lengths.append(len(again))
        if max(lengths) > profile.window - profile.reserved:
            raise ValueError("request exceeds study profile")
        result["views"][group] = {
            "inputs": lengths,
            "first_visible": not needed,
            "final_visible": needle in text or needle in extra,
            "stable_prefix": stable,
            "total": sum(lengths) + (summary["tokens"] if group == "B" else 0),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "model", "tokenizer", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    configure(Path(__file__).resolve().parents[2])
    engine = LocalModel(args.binary, args.model)
    result = {"model_sha256": hashlib.sha256(args.model.read_bytes()).hexdigest(), "cases": []}
    for params in CASES:
        row = measure(args.tokenizer, engine, *params)
        result["cases"].append(row)
        print(row["id"], row["views"]["D"], flush=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
