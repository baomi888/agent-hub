"""压缩层保留编号/条目型长回答的回归测试（2026-12-16）。

事故：助手上一轮列出 1–100 题清单，压缩时只留首尾句（80 字），后续用户说
「把答案替换之后给我全部的解析」时上下文里已没有题目清单。结构化长回答
（多条编号行）必须保留开头连续条目，而不是抽成一句。
"""

from __future__ import annotations

import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

_TMP = tempfile.mkdtemp(prefix="ctx_struct_")
os.environ.setdefault("DATA_DIR", _TMP)
os.environ.setdefault("AGENT_HUB_DB", os.path.join(_TMP, "sessions.db"))

from core import context_compress as cc  # noqa: E402


def _numbered_list(n: int = 20) -> str:
    return "\n".join(f"**{i}．第{i}题题干内容，请判断正误并说明理由。**" for i in range(1, n + 1))


def test_structured_assistant_answer_keeps_multiple_items():
    seg = cc.compress_turns(
        [
            {"role": "user", "content": "把资料里的判断题全部列出来"},
            {"role": "assistant", "content": _numbered_list(20)},
        ],
        max_chars=4000,
        assist_chars=80,
    )
    line = [ln for ln in seg.splitlines() if ln.startswith("助手: ")][0]
    # 旧口径只留首句/末句：第 1 题后直接跳到第 20 题，中间题号全丢
    assert "第1题" in line
    assert "第5题" in line, "结构化长清单必须保留连续条目，不能只剩首尾句"
    assert len(line) > 100, f"结构化回答被压得过短：{len(line)}"


def test_plain_prose_still_compressed_short():
    prose = "先写需求分析，再实现核心功能，最后补测试和文档。" * 6
    seg = cc.compress_turns(
        [{"role": "user", "content": "怎么安排"}, {"role": "assistant", "content": prose}],
        max_chars=400,
        assist_chars=80,
    )
    line = [ln for ln in seg.splitlines() if ln.startswith("助手: ")][0]
    assert len(line) <= len("助手: ") + 80 + 2


def test_structured_answer_respects_total_budget():
    many = []
    for i in range(10):
        many.append({"role": "user", "content": f"第{i}问：列一下题目"})
        many.append({"role": "assistant", "content": _numbered_list(20)})
    seg = cc.compress_turns(many, max_chars=300)
    assert len(seg) <= 300
