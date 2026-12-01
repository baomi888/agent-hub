"""iOS 内测（PWA 装到主屏）的结构性约束。

这组断言守的是三件**改坏了不会报错、只会在真机上难看**的事：

1. `viewportFit: "cover"` —— 缺了它，全站 30 多处 `env(safe-area-inset-*)` 恒为 0。
   在桌面浏览器里完全看不出来（桌面本来就没有安全区），只有 iPhone 上才会
   表现为「内容压在 Home 指示条底下」。

2. `statusBarStyle: "black-translucent"` 与「顶部安全区」的**配套关系**。
   这是这组断言里最要紧的一条：黑透模式下内容会铺到状态栏底下，
   每一个占满视口的容器都必须自己让出 `env(safe-area-inset-top)`。
   单看任何一处 CSS 都是对的，漏一处也只有漏的那一页会坏 ——
   典型的「测试全绿、真机翻车」。所以这里做成联动断言：
   只有当状态栏真的是黑透时，才要求那些容器全都有；改回 default 就不要求。

3. 启动屏的 9 张图必须真的存在，且 link 数量与尺寸表一致。
   少一张不会报错，只会有一款 iPhone 在启动时闪白 —— 而那台恰好可能是你自己的。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
LAYOUT = FE / "src" / "app" / "layout.tsx"
SPLASH_DIR = FE / "public" / "splash"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不存在: {p}"
    return p.read_text(encoding="utf-8")


def _block(css: str, selector: str) -> str:
    """取出一条规则块（含嵌套的媒体查询里那一份也算）。

    用「从选择器开始到第一个右花括号」而不是全文 `in`：
    后者会让 `.console-page` 命中 `.console-scroll` 的 padding，
    断言就变成永真式了（本项目踩过这个坑）。
    """
    # 允许选择器前面有组合符（例如 media query 里的 "  main.workbench-main {"）
    pat = re.compile(re.escape(selector) + r"\s*\{([^{}]*)\}", re.S)
    hits = pat.findall(css)
    assert hits, f"{selector} 在 CSS 里找不到"
    return "\n".join(hits)


# ==================== ① viewport-fit 与状态栏 ====================


def test_viewport_fit_is_cover():
    src = _read(LAYOUT)
    assert 'viewportFit: "cover"' in src, (
        "layout.tsx 的 viewport 里没有 viewportFit: cover —— "
        "iOS 上所有 env(safe-area-inset-*) 会全部退化成 0"
    )


def test_status_bar_style_is_black_translucent():
    src = _read(LAYOUT)
    assert 'statusBarStyle: "black-translucent"' in src, (
        "状态栏不是 black-translucent。default 模式下深色背景配黑字，"
        "深色模式里状态栏会什么都看不见"
    )
    assert 'statusBarStyle: "default"' not in src, "两处 statusBarStyle 互相矛盾"


# ==================== ② 黑透模式下的顶部安全区（联动） ====================

# (CSS 文件, 选择器, 说明) —— 每一个都是「占满视口的滚动容器或整屏外壳」
TOP_SAFE_CONTAINERS = [
    ("src/app/styles/console.css", ".console-scroll", "控制台 14 个页面共用外壳"),
    ("src/app/styles/forum-tb.css", ".tb-top", "论坛顶栏（sticky top:0）"),
    ("src/app/styles/base.css", "main.workbench-main", "首页工作台卡片（桌面）"),
    ("src/app/styles/fx.css", "main.workbench-main", "首页工作台卡片（≤899 覆盖）"),
    ("src/app/styles/install-tour.css", ".tour", "/install 与 /reminder 共用外壳"),
    ("src/app/styles/auth.css", ".auth-stage", "登录门"),
    ("src/app/styles/library.css", ".lib-top", "资料库顶栏"),
]


def test_every_fullscreen_shell_reserves_top_safe_area():
    """黑透状态栏 → 每个整屏容器都必须让出刘海高度。

    状态栏是 default 时跳过：那时 safe-area-inset-top 恒为 0，不需要。
    """
    if 'statusBarStyle: "black-translucent"' not in _read(LAYOUT):
        pytest.skip("状态栏不是黑透模式，容器无需顶部安全区")

    missing = []
    for rel, selector, why in TOP_SAFE_CONTAINERS:
        css = _read(FE / rel)
        block = _block(css, selector)
        if "var(--app-safe-top)" not in block:
            missing.append(f"{rel} 的 {selector}（{why}）")

    assert not missing, (
        "这些容器没有让出 --app-safe-top（顶部安全区唯一入口），"
        "iPhone 上会被刘海/状态栏压住，iPad 主屏 PWA 上会被玻璃条糊住：\n  "
        + "\n  ".join(missing)
    )


def test_chat_variant_applies_safe_top_once_per_column():
    """对话页左右两栏各吃一次顶部安全区；外层不许统一再补一次。

    2026-12-01 真机上连着踩了两个反向的坑：
      ① .console-scroll--chat 写 padding:0 → 左栏 logo 顶进玻璃带（左糊右清）；
      ② 改成在外层补 padding-top → 右栏 main.workbench-main 本来就有一次，
         两遍变成 112px，顶栏被推下去、和左边不齐，还空出一大条。
    所以判据不是「有没有让位」，而是「每栏恰好一次、外层为 0」。
    """
    css = _read(FE / "src" / "app" / "styles" / "console.css")

    # 剥注释再扫：这里要写"曾在这里补过 padding-top"的历史，直接 in 会误红（坑 53）
    scroll = re.sub(r"/\*.*?\*/", "", _block(css, ".console-scroll--chat"), flags=re.S)
    assert "app-safe-top" not in scroll, (
        "外层 .console-scroll--chat 又补了安全区 —— 右栏 main.workbench-main "
        "本来就有一次，两遍会把顶栏推下去、和左栏不齐"
    )
    assert re.search(r"padding:\s*0\s*;", scroll), (
        ".console-scroll--chat 应把让位交给左右两栏，不能靠外层 padding"
    )

    shell = _block(css, ".console-shell--chat")
    assert re.search(r"height:\s*100dvh\s*;", shell), (
        ".console-shell--chat 不该再扣安全区 —— 两栏自己会扣，这里再扣底部会空一条"
    )

    # 剥注释再扫：注释里会写"写死 100dvh"这种历史，直接 in 会误红（坑 53）
    rail = re.sub(r"/\*.*?\*/", "", _block(css, ".console-shell--chat > .side-left"), flags=re.S)
    assert "margin-top: var(--app-safe-top)" in rail, (
        "左栏没给自己补安全区 —— logo 会顶进玻璃带"
    )
    # 行首锚定：max-height 里也含 "height: calc(...)" 子串，直接 in 会假绿
    assert re.search(
        r"(?m)^\s*height:\s*calc\(100dvh - var\(--app-safe-top\)\)\s*;", rail
    ), "左栏补了 margin 却没扣 height，底边会被 overflow:hidden 裁掉"

    # 右栏唯一让位来源必须还在，否则外层 cleared 之后右栏会贴顶
    base = _block(_read(FE / "src" / "app" / "styles" / "base.css"), "main.workbench-main")
    assert "margin: var(--app-safe-top) 0 0" in base, (
        "右栏的让位来源没了 —— base.css 的 main.workbench-main 必须有顶部 margin"
    )


def test_console_scroll_keeps_bottom_safe_area():
    """顶部安全区不能把底部的挤掉 —— 改 padding 简写最容易犯这个错。"""
    block = _block(_read(FE / "src" / "app" / "styles" / "console.css"), ".console-scroll")
    assert "safe-area-inset-bottom" in block, "控制台的底部安全区没了"


def test_workbench_margin_and_height_move_together():
    """首页卡片：上边距加多少，高度就得减多少。

    只加上边距不减高度的话，卡片会高出视口一截，被 body 的 overflow:hidden
    裁掉底边（当初 h-screen + margin 那个 bug 就是这么来的）。
    """
    for rel in ("src/app/styles/base.css", "src/app/styles/fx.css"):
        block = _block(_read(FE / rel), "main.workbench-main")
        assert "var(--app-safe-top)" in block, f"{rel} 的首页容器没有顶部安全区"
        # margin 与 height 里都要出现，缺一边就会错位
        margin_line = next((ln for ln in block.splitlines() if "margin:" in ln), "")
        height_lines = [ln for ln in block.splitlines() if "height: calc(" in ln]
        assert "var(--app-safe-top)" in margin_line, f"{rel}: margin 没算安全区"
        assert height_lines, f"{rel}: 找不到 height: calc(...)"
        for ln in height_lines:
            assert "var(--app-safe-top)" in ln, (
                f"{rel}: height 没减安全区 —— {ln.strip()}"
            )


# ---- ①.5 顶部安全区的唯一入口与 iPad 兜底（2026-12-01） ----
#
# 起因：用户 iPad 主屏 PWA 截图，页面顶端被状态栏那条玻璃糊住一截。
# 根因不是漏了某一处 safe-area，而是**这条线上 env() 本身给的是 0**：
# iPad 没有刘海，WebKit 不报顶部安全区；iPadOS 26 的 PWA 又把状态栏做成
# 叠在 webview 之上的浮层。所以 iPhone 那套（读 env）在 iPad 上恒等于没写。
#
# 现在顶部让位只走一个变量 --app-safe-top，iPad 上由 tokens.css 兜到 24px。
# 下面三条守的就是这个结构：默认值、iPad 覆盖、以及「不许有人绕开变量」。

STYLES = FE / "src" / "app" / "styles"


def test_app_safe_top_defaults_to_env():
    """默认值必须还是 env()：iPhone 的 47/59px 是真值，不能被写死覆盖。"""
    block = _block(_read(STYLES / "tokens.css"), ":root")
    assert "--app-safe-top: env(safe-area-inset-top, 0px)" in block, (
        "tokens.css 里 --app-safe-top 的默认值不是 env(safe-area-inset-top, 0px) —— "
        "写死 px 的话 iPhone 上刘海高度会跟着一起错"
    )


def test_ipad_pwa_raises_safe_top_to_status_bar():
    """iPad 主屏 PWA：必须在系统真值之上**再叠加**一段玻璃补偿。

    2026-12-01 真机更正：iPadOS 26 的 env(safe-area-inset-top) 是 32px 真值，
    不是 0。旧版写 max(env,24) 在真机上等于没补（用户截图里 logo 仍被糊）。
    玻璃条是系统安全区之外的覆盖，必须是加法；只留 max() 就算回归。
    """
    css = _read(STYLES / "tokens.css")
    block = _block(css, 'html[data-safe-top="ipad"]')
    assert "env(safe-area-inset-top" in block, "iPad 覆盖里丢了 env() 系统真值"
    # 必须是 max + 补偿的形状；单独一个 max 就是旧版那个无效补丁
    assert re.search(
        r"calc\(max\(env\(safe-area-inset-top,\s*0px\),\s*\d+px\)"
        r"\s*\+\s*var\(--ipad-glass-extra\)\)",
        block,
    ), (
        "iPad 覆盖不是「系统真值 + 玻璃补偿」的形状 —— "
        "只写 max() 的话在真机 32px 上完全不生效（这正是上一版翻车的原因）: " + block
    )
    extra = re.search(r"--ipad-glass-extra:\s*(\d+)px", block)
    assert extra, "没有可调的 --ipad-glass-extra 旋钮"
    assert 8 <= int(extra.group(1)) <= 64, (
        f"玻璃补偿 {extra.group(1)}px 不在合理区间（8-64px）"
    )


def test_both_ipad_channels_share_the_same_compensation():
    """JS 标记通道与 CSS display-mode 通道必须补偿同值，否则真机命中哪条不确定。"""
    css = _read(STYLES / "tokens.css")
    js_block = _block(css, 'html[data-safe-top="ipad"]')
    media = re.search(r"@media \(display-mode: standalone\)\s*\{(.*)\}\s*\}", css, re.S)
    assert media, "CSS 的 display-mode 兜底通道没了"
    css_block = media.group(1)
    for name, block in (("JS 标记通道", js_block), ("CSS 媒体通道", css_block)):
        assert "--ipad-glass-extra" in block, f"{name} 没有玻璃补偿变量"
        assert "calc(max(env(safe-area-inset-top, 0px)" in block, f"{name} 丢了系统真值"
    a = re.search(r"--ipad-glass-extra:\s*(\d+)px", js_block).group(1)
    b = re.search(r"--ipad-glass-extra:\s*(\d+)px", css_block).group(1)
    assert a == b, f"两条通道的补偿量不一致：{a}px vs {b}px"


def test_layout_flags_ipad_standalone_before_first_paint():
    """标记必须写在 head 的内联脚本里（晚一帧就会看到页面往下跳一次）。"""
    src = _read(LAYOUT)
    head_script = src.split("</head>")[0]
    assert "maxTouchPoints" in head_script, (
        "head 脚本没有 iPad 判据（iPadOS 13+ 的 UA 伪装成 Mac，只能靠触点数区分）"
    )
    assert "data-safe-top" in head_script, "head 脚本没有打 data-safe-top 标记"
    assert "data-ipad" in head_script, (
        "head 脚本没有打 data-ipad —— CSS 那条 display-mode 兜底通道拿不到它"
    )
    assert "standalone" in head_script, (
        "没判 standalone —— iPad 的 Safari 里补 24px 会凭空多一条白边"
    )


def test_css_has_display_mode_fallback():
    """JS 判据之外，CSS 自己也要能认出「装到主屏了」。

    navigator.standalone 在部分 WebKit 版本上读不到（iPadOS 26 的窗口化 PWA
    尤其可疑），而 display-mode 媒体查询由样式引擎判定，不依赖 JS 时序。
    """
    css = _read(STYLES / "tokens.css")
    assert "@media (display-mode: standalone)" in css, (
        "tokens.css 里没有 display-mode 兜底通道"
    )
    assert 'html[data-ipad="1"]' in css, (
        "display-mode 那条通道没有绑 html[data-ipad]，等于对所有设备生效"
    )


def test_no_container_bypasses_shared_safe_top_variable():
    """所有顶部让位都必须经过变量。

    这条是防复发的闸门：以后谁再写一处裸 env(safe-area-inset-top)，
    iPad 上那一页就会单独坏掉 —— 而单看那一行 CSS 完全正确，
    只有真机才会露馅。允许的例外只有两个：
      · tokens.css —— 变量的定义处
      · diag.css   —— 诊断页要显示系统真值，读变量就看不出原始数据了
    """
    allowed = {"tokens.css", "diag.css"}
    offenders = []
    for p in sorted(STYLES.glob("*.css")):
        if p.name in allowed:
            continue
        # 去注释再扫：注释里写 env(...) 说明历史不算违规
        body = re.sub(r"/\*.*?\*/", "", _read(p), flags=re.S)
        if "env(safe-area-inset-top" in body:
            offenders.append(p.name)
    assert not offenders, (
        "这些样式表绕开了 --app-safe-top 直接写 env(safe-area-inset-top)，"
        "iPad 主屏 PWA 上会漏掉兜底：" + "、".join(offenders)
    )


# ==================== ③ 启动屏 ====================


def test_splash_links_cover_all_devices():
    src = _read(LAYOUT)
    assert "apple-touch-startup-image" in src, "head 里没有启动屏 link"
    # 尺寸表里的每一条都要有对应的 media + href
    media = re.findall(r"device-width: \$\{s\.w\}px", src)
    assert media, "SPLASH 表不在了，或者 map 渲染被删了"
    n = len(re.findall(r'\{ w: \d+, h: \d+, dpr: \d+, file: "', src))
    assert n >= 9, f"启动屏尺寸只有 {n} 个，iPhone 主力机型至少要 9 个"


def test_splash_files_exist():
    src = _read(LAYOUT)
    files = re.findall(r'file: "([^"]+\.png)"', src)
    assert files, "尺寸表里没有文件名"
    missing = [f for f in files if not (SPLASH_DIR / f).exists()]
    assert not missing, f"启动屏图片缺失: {missing}（跑 tools/make_ios_splash.py 生成）"


def test_splash_media_has_all_three_parts():
    """media 必须同时有宽/高/像素比。

    只写宽度的话，同宽不同代（SE 的 375x667 与 12 mini 的 375x812）会互相抢，
    被命中的那张会被拉伸成另一个比例。
    """
    src = _read(LAYOUT)
    # 必须按 -webkit-device-pixel-ratio 定位那一行：
    # 只找 device-width 会命中 viewport 配置里的 width: "device-width"（那行没有 height，
    # 断言就假红了 —— 这条自己踩过一次）
    lines = [ln for ln in src.splitlines() if "-webkit-device-pixel-ratio" in ln]
    assert lines, "layout.tsx 里找不到带 -webkit-device-pixel-ratio 的 media"
    line = lines[0]
    assert "device-width" in line and "device-height" in line, line
    assert "-webkit-device-pixel-ratio" in line, line


# ==================== ④ 图片尺寸与文件名自洽 ====================


def test_splash_pixel_size_matches_filename():
    """文件名写的物理像素，必须等于 逻辑尺寸 × 像素比。

    这条防的是「改了尺寸表忘了重新生成图片」—— 那时 link 指向旧图，
    系统按 media 命中了但图片比例不对，启动屏会被裁掉一块。
    """
    from PIL import Image

    src = _read(LAYOUT)
    rows = re.findall(r"\{ w: (\d+), h: (\d+), dpr: (\d+), file: \"(\d+x\d+\.png)\"", src)
    assert rows, "尺寸表解析失败"
    for w, h, dpr, file in rows:
        pw, ph = int(w) * int(dpr), int(h) * int(dpr)
        assert file == f"{pw}x{ph}.png", f"文件名 {file} 与 {w}x{h}@{dpr}x 不符"
        im = Image.open(SPLASH_DIR / file)
        assert im.size == (pw, ph), f"{file} 实际尺寸 {im.size}，应为 {(pw, ph)}"
