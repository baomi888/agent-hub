"""Check practice contracts offline, or explicitly exercise the configured gateway.

    python tools/verify_practice_model.py --schema-only
    python tools/verify_practice_model.py

The live check calls generation and assessment, each with at most one schema
repair. It never constructs a repository or writes sessions/production data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from service.practice_deepseek import ASSESS_PAIR, GENERATE_PAIR, MODEL


def verify_schemas() -> None:
    for pair in (GENERATE_PAIR, ASSESS_PAIR):
        value = pair.parse(json.dumps(pair.example, ensure_ascii=False))
        if not isinstance(value, pair.model_type) or pair.schema != pair.model_type.model_json_schema():
            raise ValueError("schema/example/parser mismatch")
        print(f"{pair.contract}: schema/example/parser OK")
    for target, other in ((GENERATE_PAIR, ASSESS_PAIR), (ASSESS_PAIR, GENERATE_PAIR)):
        try:
            target.parse(json.dumps(other.example, ensure_ascii=False))
        except ValueError:
            continue
        raise ValueError("different practice contracts must not be interchangeable")


async def verify_gateway() -> None:
    # Kept inside the live path: --schema-only requires no config, key or client.
    from core import config
    from service.practice_dependencies import _adapter

    if not config.DEEPSEEK_API_KEY:
        raise ValueError("missing model credentials")
    adapter = _adapter()
    source = "Python json.load 从文件对象读取 JSON；json.loads 解析 JSON 字符串。"
    draft = await adapter.generate("根据资料生成一道填空、一道单选和一道简答，检查 load 与 loads 的区别。", source)
    question = next((q for q in draft.questions if q.kind == "short_answer"), None)
    if question is None:
        raise ValueError("live generation omitted the requested short-answer question")
    assessment = await adapter.assess(
        {
            "question": question.model_dump(mode="json"),
            "answer": "load 从文件对象读取，loads 解析字符串。",
            "rubric": question.rubric,
            "source_snapshot": source,
        }
    )
    print(f"{MODEL}: generation OK ({len(draft.questions)} questions); assessment OK ({assessment.verdict})")
    print("Gateway contracts checked; teaching quality still requires human review. No database writes.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--schema-only", action="store_true", help="offline schemas only; no credentials or gateway calls"
    )
    args = parser.parse_args()
    try:
        verify_schemas()
        if not args.schema_only:
            asyncio.run(verify_gateway())
    except Exception as exc:
        # Provider error messages may contain request data. Keep logs credential-safe.
        print(
            f"Practice verification failed ({type(exc).__name__}). Check model configuration and gateway availability.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
