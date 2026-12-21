"""Markdown 表格手机端排版守卫（2026-12-21 用户截图反馈）。

事故：题号/答案/解析表里，带 **加粗** 的解析格被拆成错列
（"电影 后（视觉暂留），前一 / 利用 象 画面印象未消失…"）。
根因是 ≤560 档把 `.md-table td` 设成 `display:flex; gap:10px`，
而 `inlineOf()` 返回 span / strong / 角标等**多个节点**，在 flex 容器里
各自变成独立 item 被 gap 横向拉开。纯文本格只有一个 span，所以看着正常 ——
只有含 markdown 记号的格会炸，最容易被"随手点几个表都正常"漏掉。

修法是给值包一层 `.md-cell`，让 td 里永远只有「::before 标签 + 一个值」两个 item。
这条同时守两头：wrapper 在、手机规则把它当单一 flex item、桌面规则没被连带改。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTENT_TSX = ROOT / "frontend" / "src" / "components" / "chat" / "content.tsx"
COMPONENTS_CSS = ROOT / "frontend" / "src" / "app" / "styles" / "components.css"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不存在：{p}"
    return p.read_text(encoding="utf-8")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _media_block(css: str, query: str) -> str:
    i = css.find(query)
    assert i >= 0, f"没找到媒体查询：{query}"
    brace = css.index("{", i)
    depth = 0
    for j in range(brace, len(css)):
        if css[j] == "{":
            depth += 1
        elif css[j] == "}":
            depth -= 1
            if depth == 0:
                return css[brace + 1 : j]
    raise AssertionError(f"媒体查询没有闭合：{query}")


def _rule(css: str, selector: str) -> str:
    i = css.find(selector + " {")
    assert i >= 0, f"没找到规则：{selector}"
    brace = css.index("{", i)
    depth = 0
    for j in range(brace, len(css)):
        if css[j] == "{":
            depth += 1
        elif css[j] == "}":
            depth -= 1
            if depth == 0:
                return css[brace + 1 : j]
    raise AssertionError(f"规则没有闭合：{selector}")


def test_table_cell_value_is_wrapped_in_one_node():
    """每个 td 的值必须收进单个 .md-cell，不能把 inlineOf() 的节点直接铺在 td 上。"""
    src = _strip_comments(_read(CONTENT_TSX))
    m = re.search(r"<td\b[^>]*data-label=\{[^}]*\}[^>]*>(.*?)</td>", src, re.S)
    assert m, "没找到带 data-label 的 td 渲染（手机标签可能已被误删）"
    body = m.group(1)
    assert 'className="md-cell"' in body, (
        "td 里的值没有包 .md-cell：带 **加粗** 的格子仍会被 flex gap 拆成错列"
    )
    assert "inlineOf(" in body, ".md-cell 里没有渲染行内容，表格会变空"
    # 值必须整个在 wrapper 内，不能 wrapper 里套一半、外面漏一半
    assert body.index('className="md-cell"') < body.index("inlineOf("), (
        "inlineOf() 落在 .md-cell 外面：wrapper 没起作用"
    )


def test_mobile_cell_rule_keeps_two_flex_items():
    """≤560 档里标签与值各占一个 flex item，值要能收缩并换行。"""
    css = _strip_comments(_read(COMPONENTS_CSS))
    block = _media_block(css, "@media (max-width: 560px)")
    td = _rule(block, ".md-table td")
    assert "display: flex" in td, "手机 td 不再是 flex（标签 + 值的两列结构被改掉了）"

    cell = _rule(block, ".md-table td .md-cell")
    assert re.search(r"flex:\s*1\s+1\s+auto", cell), "值没有吃掉剩余宽度，两列对不齐"
    assert "min-width: 0" in cell, (
        "值没有 min-width:0：长英文或公式会撑破 flex item，又变回横向溢出"
    )

    before = _rule(block, ".md-table td::before")
    assert re.search(r"flex:\s*0\s+0\s+68px", before), "标签列不再是固定 68px"


def test_desktop_table_layout_is_untouched():
    """桌面表格仍是原生 table 布局 —— 这次只该动手机端。"""
    css = _strip_comments(_read(COMPONENTS_CSS))
    # 基础规则（媒体块之外）里 td 不能是 flex
    outside = css.split("@media (max-width: 560px)", 1)[0]
    base = _rule(outside, ".md-table th,\n.md-table td")
    assert "display: flex" not in base, "桌面表格被改成 flex 了，列结构会散"
    assert "text-align: left" in base, "桌面表格的对齐规则被连带改掉"
