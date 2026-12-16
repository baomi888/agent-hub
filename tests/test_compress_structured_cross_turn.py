"""跨轮次回归：结构化长清单被压进摘要后，必须保留全部题号骨架（任务 217）。

事故复盘：助手上一轮列出 1–100 题，用户隔几轮说「把答案替换后给我全部解析」。
此时那条 100 题回答已被 compress_turns 压进摘要段——旧实现 flat[:1200]
只留开头约 8 题，摘要里既没有题号范围也没有条目数，模型只能重编题。

修复目标：结构化清单在限长内**按条保留题号骨架**（覆盖首尾），并标注总数。
"""

from __future__ import annotations

import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

_TMP = tempfile.mkdtemp(prefix="ctx_cross_")
os.environ.setdefault("DATA_DIR", _TMP)
os.environ.setdefault("AGENT_HUB_DB", os.path.join(_TMP, "sessions.db"))

from core import context_compress as cc  # noqa: E402


def _quiz(n: int = 100) -> str:
    lines = []
    for i in range(1, n + 1):
        lines.append(
            f"**{i}．第{i}题：关于注意与记忆关系的说法是否正确？**\n"
            f"解析：注意是记忆编码的前提，第{i}题把二者关系说反了，"
            f"正确说法见教材第{i}章第二节，复述是长时记忆进入的必要条件。"
        )
    return "\n".join(lines)


def test_compressed_segment_covers_all_item_numbers():
    seg = cc.compress_turns(
        [
            {"role": "user", "content": "把复习资料里的判断题全部列出来"},
            {"role": "assistant", "content": _quiz(100)},
        ],
        max_chars=4000,
        assist_chars=80,
    )
    line = [ln for ln in seg.splitlines() if ln.startswith("助手: ")][0]
    # 旧实现只留开头：第 50/100 题不会出现
    assert "第50题" in line, f"摘要段丢掉了中段题号：{line[:200]}"
    assert "第100题" in line, f"摘要段丢掉了末尾题号：{line[-200:]}"
    assert "共" in line and "条" in line, "摘要段必须标注条目总数，提示模型完整内容在原文"


def test_compressed_segment_respects_budget():
    seg = cc.compress_turns(
        [
            {"role": "user", "content": "列题"},
            {"role": "assistant", "content": _quiz(100)},
        ],
        max_chars=2000,
        assist_chars=80,
    )
    assert len(seg) <= 2000, f"结构化清单撑爆压缩预算：{len(seg)}"


def test_summary_block_keeps_numbers_after_append():
    """压缩段进入 SummaryBlock 后，题号骨架仍然在（append 阶段不丢）。"""
    seg = cc.compress_turns(
        [
            {"role": "user", "content": "列题"},
            {"role": "assistant", "content": _quiz(100)},
        ],
        max_chars=4000,
        assist_chars=80,
    )
    block = cc.SummaryBlock()
    rendered = block.append(seg)
    assert "第100题" in rendered, "摘要块渲染后末尾题号丢失"
