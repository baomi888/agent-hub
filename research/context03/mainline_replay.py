"""Offline probe: real mainline grounding and citations, synthetic pre-filtered hits only."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock


def main(root: Path):
    # Start a clean process so the old research checkout cannot supply its older kb package.
    if not (root / "kb" / "evidence.py").is_file():
        raise ValueError("expected an isolated checkout of main 1c89d9c")
    sys.path[:0] = [str(root), str(Path(__file__).resolve().parents[2])]
    from tools.run_isolated_tests import configure

    configure(root)
    from langchain_core.documents import Document

    from research.context03.context import Archive, Message, Scope
    from research.context03.kb_evidence import Retrieval
    from research.context03.pressure import ModelProfile
    from research.context03.request_plan import Envelope, plan_request

    interface = Retrieval.mainline()
    from kb import rag_core

    if Path(rag_core.__file__).resolve().parent != root / "kb":
        raise RuntimeError("incorrect kb import")
    scope = Scope("lab", "synthetic")
    archive = Archive()
    history = (
        Message("1", "user", "陶艺课的集合楼是南楼。"),
        Message("2", "assistant", "已记录集合地点。"),
        Message("3", "user", "这次请用中文回答。"),
        Message("4", "assistant", "好的。"),
    )
    ref = archive.save(scope, history)
    body = "陶艺课在南楼三层实训室集合。"
    meta = {
        "source": "example.txt",
        "original_digest": "example-version",
        "text_digest": "example-text",
        "page": 0,
        "char_start": 0,
        "char_end": len(body),
    }
    doc = Document(page_content=body, metadata=meta)
    reader = Mock()
    mock_open = Mock(return_value=reader)
    reports = {}
    for scenario, other, distance in (
        ("duplicate", doc, 0.1),
        ("different_page", Document(page_content=body, metadata={**meta, "page": 2}), 0.1),
        ("multiple_sources", Document(page_content=body, metadata={**meta, "source": "b.txt"}), 0.1),
        ("weak", doc, 3.5),
    ):
        reader.reset_mock()
        reader.retrieve_with_score.return_value = [(doc, distance), (other, distance)]
        plan = plan_request(
            scope=scope,
            store=archive,
            history_ref=ref,
            kb_id="fixture",
            question="陶艺课在哪栋楼集合？",
            retrieval=replace(interface, open_reader=mock_open),
            profile=ModelProfile(32000, 1024, lambda s: len(s.encode("utf8"))),
            render=Envelope("仅根据可见记录作答。").render,
            recent=2,
        )
        reader.retrieve_with_score.assert_called_once()
        picked = plan.require_fit()
        if (len(picked.evidence.hits) == 1) != (scenario == "duplicate"):
            raise RuntimeError(f"unexpected evidence decision: {scenario} {plan.evidence_reason}")
        reports[scenario] = {
            "route": plan.evidence_reason,
            "input_bytes": [option.units for option in plan.options],
            "mapping": picked.evidence.reference_map,
            "grounding": picked.evidence.grounding,
        }
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
