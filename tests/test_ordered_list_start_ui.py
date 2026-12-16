"""守卫测试：有序列表序号不再全显示为 1（任务 209）。

背景：线上 100 道判断题回答原文是 1. 2. 3.… 连续编号，但每道题后的
「解析：…」段落打断了列表收集，每个 <ol> 都从 1 开始，页面显示「1. 1. 1.…」。
修复：解析原始序号并传给 <ol start>，嵌套有序列表同样处理。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "frontend" / "src" / "components" / "chat" / "content.tsx"


def _src() -> str:
    return CONTENT.read_text(encoding="utf-8")


def test_ordered_list_parses_and_passes_start():
    src = _src()
    assert "num?: number" in src, "ListNode 要记录原始序号"
    assert "num: Number(m[2])" in src, "matchListItem 要从 '2.' / '2、' / '2)' 里解析出数字"
    assert "start={collected.items[0]?.num ?? 1}" in src, (
        "顶层 <ol> 必须用首项的原始序号作为 start，否则每段都从 1 重数"
    )
    assert "start={node.children[0]?.num ?? 1}" in src, "嵌套有序列表同样要带 start"


def test_list_item_keeps_original_number_only_for_ol():
    src = _src()
    # ul 项不带 num；只有 ol 分支写入 num
    assert 'hitType === "ol" && hit.num !== undefined' in src
