"""平板档（640–1023）侧栏展开成浮层抽屉的回归测试（2026-12-16）。

事故（用户 iPad 截图）：「这没法打开」+「点了新对话就看不到了」。
原来平板档把侧栏写死成 64px 图标轨：
  · `railCollapsed = (collapsed || tablet) && !narrow` 强制收起；
  · `onToggleCollapsed` 在平板传 undefined —— 收起态上的 › 展开键压根不渲染；
  · `.side-left.is-collapsed nav[aria-label="会话列表"]` 把会话列表 display:none；
  · 抽屉定位/浮层样式只写在 `@media (max-width: 639px)` 里，iPad 宽 768/834 用不上。
结果 iPad 上没有任何入口能打开会话列表，新建对话后旧会话只能靠首页「继续上次」找。

修法：平板档也走 sidebarPref 抽屉 —— 收起态仍是网格里的 64px 轨（正文不跳），
点展开键后侧栏脱离网格成 fixed 浮层（与手机抽屉同一形态/层级），遮罩复用现有那份。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
LAYOUT = SRC / "components" / "console" / "ConsoleLayout.tsx"
FX_CSS = SRC / "app" / "styles" / "fx.css"


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _media_block(css: str, query: str) -> str:
    i = css.index(query)
    brace = css.index("{", i)
    depth = 0
    for j in range(brace, len(css)):
        if css[j] == "{":
            depth += 1
        elif css[j] == "}":
            depth -= 1
            if depth == 0:
                return css[brace + 1 : j]
    raise AssertionError("媒体块没有闭合")


def test_tablet_can_open_the_sidebar_drawer():
    src = LAYOUT.read_text(encoding="utf-8")
    assert "drawerCapable = narrow || tablet" in src, (
        "平板档必须和手机档一样能用抽屉开合状态（sidebarPref）"
    )
    assert "const sidebarOpen = drawerCapable && sidebarPref;" in src, (
        "sidebarOpen 只认 narrow 的话，平板上点展开键不会有任何反应"
    )
    # 收起态 64px 图标轨要能点（展开键在它里面），所以 overlay/inert 只在展开时成立
    assert "railOverlay = narrow || (tablet && sidebarOpen)" in src, (
        "平板收起态若被当成 overlay，inert 会把 64px 轨连同展开键一起禁用"
    )
    assert "overlay={railOverlay}" in src
    # 展开后必须去掉 is-collapsed，否则会话列表仍被 display:none 藏住
    assert "collapsed={railCollapsed && !sidebarOpen}" in src, (
        "平板抽屉展开时还带 is-collapsed，会话列表看不到"
    )


def test_tablet_rail_expand_button_is_rendered():
    src = LAYOUT.read_text(encoding="utf-8")
    start = src.index("overlay={railOverlay}")
    block = src[start : start + 420]
    assert "tablet ?" in block and "openSidebar" in block and "closeSidebar" in block, (
        "平板档必须给侧栏展开键：收起时开抽屉、展开时关抽屉"
    )


def test_tablet_drawer_is_a_fixed_overlay_above_the_backdrop():
    css = _strip_comments(FX_CSS.read_text(encoding="utf-8"))
    block = _media_block(css, "@media (min-width: 640px) and (max-width: 1023px)")
    m = re.search(r"\.side-left\.open\s*\{([^}]*)\}", block)
    assert m, "平板档缺 .side-left.open 浮层规则：点展开键侧栏还是 64px 轨"
    rule = m.group(1)
    assert "position: fixed" in rule, "平板抽屉必须脱离网格成浮层，否则会把正文挤扁"
    assert "width: 264px" in rule, "平板抽屉宽度要容得下会话标题（与手机抽屉同宽）"
    assert "overflow-y: auto" in rule, "会话很多时抽屉自己要能滚"
    assert "z-index: 70" in rule, "抽屉层级必须高于遮罩（60）"

    backdrop = re.search(r"\.drawer-backdrop\s*\{([^}]*)\}", css)
    assert backdrop and "z-index: 60" in backdrop.group(1)
    # 会话列表吃剩余高度、自己滚（与手机抽屉同一本 flex 账）
    assert 'nav[aria-label="会话列表"]' in block and "min-height: 96px" in block, (
        "平板抽屉里会话列表要能滚动，不能被固定块压扁"
    )
