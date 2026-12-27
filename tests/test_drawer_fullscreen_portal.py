"""手机档抽屉/面板全屏 + portal 双保险的回归测试（2026-12-26）。

事故（用户 iPhone 16 Pro 截图，iOS 26 WebKit）：
  ① 聊天页左侧会话抽屉底部账号/头像块显示不出来、点不到；
  ② 资料库管理面板底部最后一张卡片被截断。
根因：iOS 26 WebKit 把 main（overflow-hidden + relative）后代上的 position:fixed
  锚定到 main.workbench-main 的盒子而非视口 —— bottom:12 实际落在 tabbar 之上，
  抽屉/面板最下面一段（约 84px）整体看不见。tabbar 是 .console-scroll 直接子级、
  锚定正常，这一不对称是定性证据；本地 CDP 402×874 + 安全区复现一切正常，
  排除 stale CSS / 旧构建等假设。
修法（双保险；形态保持悬浮卡，只修遮挡与锚定，用户明确「不是要全屏铺满」）：
  ① React 侧 portal：rail / KnowledgePanel / 两处 drawer-backdrop 挂到 body 下
     共享宿主 .drawer-layer（console/drawerLayer.ts），脱离 main 的包含块 ——
     修 iOS 26 WebKit 把 main 后代 fixed 锚定到 main 盒子（卡片 top 落 74 非 12、
     bottom 失效）；
  ② CSS：≤639 抽屉/面板底缘从「视口底上 12px」抬到「tabbar 上方 12px」
     （--tabbar-h + env(bottom) + 12px；收起态 --tabbar-h 已含安全区不再减），
     悬浮卡形态（12px 边距 / 264/300 宽 / 圆角 / 阴影）原样保留。
配套：workspace / study-library / scenes 中作用于抽屉内部的规则前缀扩展为
  :is(.console-shell, .drawer-layer)，portal 前后两处宿主通用。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
FX_CSS = SRC / "app" / "styles" / "fx.css"
WORKSPACE_CSS = SRC / "app" / "styles" / "workspace.css"
STUDY_LIBRARY_CSS = SRC / "app" / "styles" / "study-library.css"
SCENES_CSS = SRC / "app" / "styles" / "scenes.css"
LAYOUT = SRC / "components" / "console" / "ConsoleLayout.tsx"
PAGE = SRC / "app" / "(console)" / "page.tsx"
DRAWER_LAYER = SRC / "components" / "console" / "drawerLayer.ts"
SIDEBAR = SRC / "components" / "Sidebar.tsx"
KB_PANEL = SRC / "components" / "KnowledgePanel.tsx"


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
    raise AssertionError(f"media block not closed: {query}")


def _rule(css: str, selector: str) -> str:
    """取 selector 后第一条 {...} 的内容（css 需已剥注释）。"""
    i = css.index(selector)
    brace = css.index("{", i)
    depth = 0
    for j in range(brace, len(css)):
        if css[j] == "{":
            depth += 1
        elif css[j] == "}":
            depth -= 1
            if depth == 0:
                return css[brace + 1 : j]
    raise AssertionError(f"rule not closed: {selector}")


# ───────────────────────── portal 侧 ─────────────────────────


def test_drawer_layer_host_module():
    src = DRAWER_LAYER.read_text(encoding="utf-8")
    assert "body > .drawer-layer" in src, "宿主必须是 body 直接子级（脱离 main 包含块）"
    assert "useDrawerLayer" in src, "必须导出 useDrawerLayer hook"
    # SSR 水合前返回 null，调用方回退原地渲染
    assert "null" in src, "水合前必须返回 null 回退"


def test_console_layout_portals_rail_and_backdrop():
    src = LAYOUT.read_text(encoding="utf-8")
    assert "createPortal(rail, drawerLayer)" in src, "左栏抽屉必须 portal 到 .drawer-layer"
    assert "useDrawerLayer" in src
    # 非 chat 页遮罩也要 portal（遮罩在 main 内同样被 iOS 锚定到 main 盒子）
    m = re.search(r"createPortal\(\s*<div\s+className=\{\"drawer-backdrop\"", src, re.S)
    assert m, "非对话页遮罩必须 portal 到 .drawer-layer"


def test_chat_page_portals_kb_panel_and_backdrop():
    src = PAGE.read_text(encoding="utf-8")
    assert "createPortal(kbPanelNode, drawerLayer)" in src, "资料库面板必须 portal 到 .drawer-layer"
    # portal 只在 overlay 档发生：桌面 wide 保持网格原位
    assert 'viewport !== "wide" && drawerLayer' in src, "桌面 wide 档不得 portal（网格原位）"
    m = re.search(r"createPortal\(\s*<div\s+className=\{`drawer-backdrop", src, re.S)
    assert m, "对话页遮罩必须 portal 到 .drawer-layer"


def test_sidebar_and_kb_panel_have_no_overlay_class():
    # :not(.overlay) 守卫依赖的事实：两个组件的 className 都不带 overlay class。
    # 若将来有人加上，scenes.css 的桌面 :not(.overlay) 规则语义会翻转，必须同步排查。
    sb = SIDEBAR.read_text(encoding="utf-8")
    kb = KB_PANEL.read_text(encoding="utf-8")
    assert '"overlay"' not in sb and "'overlay'" not in sb, "Sidebar 不得引入 overlay class"
    assert '"overlay"' not in kb and "'overlay'" not in kb, "KnowledgePanel 不得引入 overlay class"


# ───────────────────────── fx.css 全屏侧 ─────────────────────────


def _media_blocks(css: str, query: str) -> list[str]:
    """query 的所有 media 块内容（css 需已剥注释）。fx.css ≤639 有多块。"""
    out = []
    for m in re.finditer(re.escape(query), css):
        brace = css.index("{", m.start())
        depth = 0
        for j in range(brace, len(css)):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    out.append(css[brace + 1 : j])
                    break
    return out


def test_fx_mobile_left_drawer_above_tabbar():
    """手机抽屉保持悬浮卡形态，但底缘必须让出 tabbar + 安全区（用户截图：账号块被导航栏盖住）。"""
    css = _strip_comments(FX_CSS.read_text(encoding="utf-8"))
    blocks = [b for b in _media_blocks(css, "@media (max-width: 639px)") if ".side-left {" in b]
    assert len(blocks) == 1, "≤639 必须恰有一块抽屉规则"
    block = blocks[0]
    rule = _rule(block, ".side-left {")
    # 悬浮卡形态保留（不是全屏）
    for prop in (
        "position: fixed",
        "top: 12px",
        "left: 12px",
        "width: 264px",
        "max-width: 84vw",
        "transform: translateX(calc(-100% - 24px))",
        "z-index: 70",
        "touch-action: pan-y",
        "overscroll-behavior: contain",
        "border: 1px solid var(--line-strong)",
        "box-shadow: 12px 0 32px rgba(0, 0, 0, 0.3)",
    ):
        assert prop in rule, f"≤639 .side-left 缺 {prop}（悬浮卡形态）"
    # ★ 底缘让位 tabbar：展开态 --tabbar-h 不含安全区，必须再减一次 env(bottom)
    assert "bottom: calc(var(--tabbar-h) + env(safe-area-inset-bottom, 0px) + 12px)" in rule, (
        "抽屉底缘必须停在 tabbar 上方 12px"
    )
    # 负向：全屏形态与旧 bottom:12 都不得出现
    assert "inset: 0" not in rule, "手机抽屉不得全屏"
    assert "\n    bottom: 12px" not in rule and rule.count("bottom: 12px") == 0, "旧 bottom:12 会再被 tabbar 盖住"
    # 收起态（--tabbar-h 已含安全区）不能再减一次
    assert 'html[data-tabbar="collapsed"]:not([data-tabbar-live="1"]) .side-left {' in block
    collapsed = _rule(block, 'html[data-tabbar="collapsed"]:not([data-tabbar-live="1"]) .side-left {')
    assert collapsed.strip() == "bottom: calc(var(--tabbar-h) + 12px);", collapsed
    # 展开态归位 + 拉手保留
    assert "transform: translateX(0)" in _rule(block, ".side-left.open {")
    assert "border-radius: 0 var(--radius-lg)" in _rule(block, ".side-left::after {")


def test_fx_mobile_right_panel_above_tabbar():
    """手机档资料库面板：形态沿用 ≤1279 悬浮卡，≤639 只覆盖底缘让位 tabbar。"""
    css = _strip_comments(FX_CSS.read_text(encoding="utf-8"))
    whole = css
    # ≤1279 悬浮卡块保持完整（平板同用）
    m1279 = _media_block(whole, "@media (max-width: 1279px)")
    rule1279 = _rule(m1279, ".side-right {")
    assert "top: 12px" in rule1279 and "right: 12px" in rule1279 and "bottom: 12px" in rule1279
    assert "width: 300px" in rule1279 and "max-width: 86vw" in rule1279
    assert "position: fixed" in rule1279
    # ≤639 覆盖块必须存在且在 ≤1279 块之后（靠源顺序覆盖）
    blocks = [b for b in _media_blocks(whole, "@media (max-width: 639px)") if ".side-right {" in b]
    assert len(blocks) == 1, "≤639 必须恰有一块面板底缘让位规则"
    idx_1279 = whole.index("@media (max-width: 1279px)")
    idx_639_right = whole.rindex("@media (max-width: 639px)")
    assert idx_1279 < idx_639_right, "≤639 .side-right 让位块必须在 ≤1279 块之后"
    block = blocks[0]
    rule = _rule(block, ".side-right {")
    assert rule.strip() == "bottom: calc(var(--tabbar-h) + env(safe-area-inset-bottom, 0px) + 12px);", rule
    assert 'html[data-tabbar="collapsed"]:not([data-tabbar-live="1"]) .side-right {' in block
    collapsed = _rule(block, 'html[data-tabbar="collapsed"]:not([data-tabbar-live="1"]) .side-right {')
    assert collapsed.strip() == "bottom: calc(var(--tabbar-h) + 12px);", collapsed
    # 负向：不得全屏
    assert "inset: 0" not in block and "width: 100%" not in block


def test_fx_backdrop_stays_unprefixed():
    css = _strip_comments(FX_CSS.read_text(encoding="utf-8"))
    rule = _rule(css, ".drawer-backdrop {")
    assert "position: fixed" in rule and "inset: 0" in rule, "遮罩本体样式不得带宿主前缀"
    assert "z-index: 60" in rule, "遮罩 z-60 必须低于抽屉 z-70"


# ───────────────────────── 选择器扩展 ─────────────────────────


def test_workspace_drawer_rules_cover_drawer_layer():
    css = _strip_comments(WORKSPACE_CSS.read_text(encoding="utf-8"))
    assert ":is(.console-shell, .drawer-layer) .side-left {" in css, "抽屉背景/边框规则必须覆盖 .drawer-layer"
    assert ":is(.console-shell, .drawer-layer) .side-left .session {" in css
    assert ":is(.console-shell, .drawer-layer) .rail-brand h1" in css
    assert ":is(.console-shell, .drawer-layer) .rail-nav .rail-item[aria-current=\"page\"]" in css
    # 负向：裸 .console-shell .side-left {（不带 is-collapsed）必须已被替换，否则 portal 后抽屉没背景
    assert ".console-shell .side-left {" not in css, "裸前缀残留 = portal 后抽屉丢背景"


def test_study_library_kb_rules_cover_drawer_layer():
    css = _strip_comments(STUDY_LIBRARY_CSS.read_text(encoding="utf-8"))
    assert ":is(.console-shell:has(.zs-home), .drawer-layer) .side-right .kb-row {" in css
    assert ":is(.console-shell:has(.zs-home), .drawer-layer) .kb-meta {" in css
    assert ":is(.console-shell:has(.zs-home), .drawer-layer) .feed-btn {" in css


def test_scenes_drawer_rules_cover_drawer_layer():
    css = _strip_comments(SCENES_CSS.read_text(encoding="utf-8"))
    # 顶层场景底（全档生效）
    assert (
        ":is(.console-shell:has(.zs-home,.zs-conversation,.library-bar), .drawer-layer) "
        "aside:is(.side-left,.side-right){"
    ) in css
    assert (
        ":is(.console-shell:has(.zs-home,.zs-conversation,.library-bar), .drawer-layer) "
        "aside.side-right{"
    ) in css
    # anime / wubaiwan ≤1023 纸底
    assert "html[data-series=anime] :is(.console-shell, .drawer-layer) aside:is(.side-left,.side-right){" in css
    assert 'html[data-special="wubaiwan"] :is(.console-shell, .drawer-layer) aside:is(.side-left,.side-right){' in css
    # anime+skin 洗涤纹理（顶层，无 media）
    assert (
        "html[data-series=anime]:is([data-skin=miku],[data-skin=madoka],[data-skin=bocchi],"
        "[data-skin=lemon],[data-skin=seabed]) :is(.console-shell, .drawer-layer) "
        "aside:is(.side-left,.side-right)::before {" in css
    )
    # 负向：桌面档（≥1024/≥1280）规则不得被扩展 —— 桌面 rail/panel 永不 portal
    assert re.search(r"@media\(min-width:1024px\)\{[^}]*\.console-shell aside\.side-left\{position:relative", css), (
        "桌面 relative 规则必须保持裸 .console-shell 前缀"
    )
