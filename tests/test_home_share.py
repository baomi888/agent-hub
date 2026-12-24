"""首页「分享我的主页」：入口 / 弹层 / 海报合成的静态契约。

2026-12-24 用户确认设计稿（.oil-ui/theme-share-1224/design/entry.html +
entry-wide.html）后落地：
- 手机 ≤740：首页右上角原头像位（/me/assets）换成 36×36 圆形分享按钮，
  点开底部面板；
- 宽屏 ≥741：资料库开关左侧 40×40 图标按钮（默认只有图标，悬停/聚焦才
  浮出「分享主页」气泡），点开居中弹窗（桌面 760 / iPad 600）；
- 三端同一张海报（当前主页截图 + 二维码指向 myzhisui.cn/?from=share）、
  同样三个动作（保存图片 / 复制主页链接 / 发给朋友）。

全部是源码级断言，浏览器端到端行为另有 Playwright 脚本验收。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
STUDY_HOME = SRC / "components" / "chat" / "StudyHome.tsx"
SHARE_HOME = SRC / "components" / "chat" / "ShareHome.tsx"
POSTER = SRC / "lib" / "sharePoster.ts"
SHARE_CSS = SRC / "app" / "styles" / "share-home.css"
GLOBALS = SRC / "app" / "globals.css"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _css(text: str) -> str:
    """剥掉注释再断言：注释里写着「不要 position: absolute」也会命中字面量"""
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _media_blocks(css: str) -> dict[str, str]:
    """按顶层 @media 拆块；简单括号计数，够本项目手写 CSS 的深度"""
    out: dict[str, str] = {}
    i = 0
    while True:
        m = re.search(r"@media\s*([^{]+)\{", css[i:])
        if not m:
            break
        head = m.group(1).strip()
        start = i + m.end()
        depth = 1
        j = start
        while j < len(css) and depth:
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
            j += 1
        out[head.replace(" ", "")] = css[start : j - 1]
        i = j
    return out


def _without_media(css: str) -> str:
    """去掉所有 @media 块，只留基础档规则"""
    out = css
    while True:
        m = re.search(r"@media\s*[^{]+\{", out)
        if not m:
            break
        depth = 1
        j = m.end()
        while j < len(out) and depth:
            if out[j] == "{":
                depth += 1
            elif out[j] == "}":
                depth -= 1
            j += 1
        out = out[: m.start()] + out[j:]
    return out


def _block(css: str, selector_pattern: str) -> str:
    """取某个选择器规则体（支持选择器在规则链里的简写）"""
    m = re.search(selector_pattern + r"\s*\{([^}]*)\}", css, flags=re.S)
    return m.group(1).replace(" ", "").replace("\n", "") if m else ""


# ── 入口 ─────────────────────────────────────────────────────────────


def test_home_header_uses_share_entry_instead_of_avatar():
    home = _read(STUDY_HOME)
    assert 'from "./ShareHome"' in home, "StudyHome 没有引入 ShareHome"
    assert "<ShareHome" in home and "greeting={p.greeting}" in home, (
        "首页页头没有挂分享入口"
    )
    # 原右上角头像（/me/assets）入口已被分享按钮替换
    assert "/me/assets" not in home, "首页页头还留着原头像入口，会和分享按钮抢位置"
    assert 'aria-label="我的"' not in home, "首页仍渲染「我的」头像链接"
    # 入口必须在 <header> 内、跟着资料库开关
    header = re.search(r"<header>(.*?)</header>", home, flags=re.S)
    assert header, "StudyHome 的 <header> 结构变了"
    body = header.group(1)
    assert "zs-library" in body and "<ShareHome" in body, (
        "分享入口没有和资料库开关一起放在首页页头"
    )
    # 负向：分享入口不得挂到对话页或其它区域（只此一处）
    assert home.count("<ShareHome") == 1, "StudyHome 里应只有一处分享入口"


def test_share_entry_precedes_library_on_wide_screens():
    css = _css(_read(SHARE_CSS))
    media = _media_blocks(css)
    wide = media.get("(min-width:741px)", "")
    assert wide, "缺少宽屏（min-width:741px）档"
    assert ".zs-home .zs-share" in wide and "order:1" in _block(wide, r"\.zs-home \.zs-share"), (
        "宽屏分享按钮没有排到资料库开关前（order:1）"
    )
    lib = _block(wide, r"\.zs-home \.zs-scroll > header \.zs-library")
    assert "order:2" in lib, f"宽屏资料库开关没有跟着排到分享按钮之后（order:2），实际 {lib!r}"
    assert "width:40px" in _block(wide, r"\.zs-home \.zs-share"), "宽屏按钮应为 40×40"
    assert "height:40px" in _block(wide, r"\.zs-home \.zs-share"), "宽屏按钮应为 40×40"
    assert "border-radius:var(--r-card)" in _block(wide, r"\.zs-home \.zs-share"), (
        "宽屏按钮应为圆角方形（卡片档 12px），不是圆形"
    )


def test_share_entry_is_round_36_and_tooltip_is_hover_only_on_wide():
    css = _css(_read(SHARE_CSS))
    media = _media_blocks(css)
    phone = media.get("(max-width:740px)", "")
    assert phone, "缺少手机（max-width:740px）档"

    btn = _block(phone, r"\.zs-home \.zs-share")
    assert "width:36px" in btn and "height:36px" in btn, "手机分享按钮应为 36×36（原头像位）"
    assert "border-radius:50%" in btn, "手机分享按钮应为圆形"
    assert "display:none" in _block(phone, r"\.zs-share-tip"), "手机不应显示悬停文字气泡"

    # 默认不可见：opacity 0 + visibility hidden（不是只把字变淡）
    tip = _block(_without_media(css), r"\.zs-share-tip")
    assert "opacity:0" in tip and "visibility:hidden" in tip, "提示气泡默认必须真的不可见"

    wide = media.get("(min-width:741px)", "")
    hover_rule = re.search(
        r"\.zs-home \.zs-share:hover \.zs-share-tip[^{]*\{([^}]*)\}", wide, flags=re.S
    )
    assert hover_rule, "宽屏缺少悬停显示提示气泡的规则"
    body = hover_rule.group(1).replace(" ", "").replace("\n", "")
    assert "opacity:1" in body and "visibility:visible" in body, "悬停/聚焦没有让气泡显形"
    assert ":focus-visible" in hover_rule.group(0), "键盘聚焦也要能看见提示文字"
    # 负向：不在默认规则里直接显示
    assert "visibility:visible" not in tip, "气泡默认规则不能直接 visible"


# ── 弹层与动作 ───────────────────────────────────────────────────────


def test_share_sheet_is_dialog_with_three_actions_and_fallbacks():
    code = _read(SHARE_HOME)
    assert 'role="dialog"' in code and 'aria-modal="true"' in code, "分享面板缺 dialog 语义"
    assert 'aria-labelledby="zs-share-title"' in code and 'id="zs-share-title"' in code
    assert 'aria-label="分享主页"' in code, "入口按钮缺可读名称"
    assert 'aria-label="关闭分享"' in code, "关闭按钮缺可读名称"
    for label in ("保存图片", "复制主页链接", "发给朋友"):
        assert label in code, f"分享面板缺动作「{label}」"
    assert "分享我的主页" in code, "弹窗标题应为「分享我的主页」"
    # Esc 关闭 + Tab 焦点圈在弹层内 + 关闭后焦点回到入口
    assert '"Escape"' in code and 'e.key !== "Tab"' in code
    assert "triggerRef.current?.focus()" in code
    assert 'document.body.style.overflow = "hidden"' in code, "打开弹层没有锁背景滚动"
    # 系统分享：文件优先，其次网页分享，最后退回复制链接
    assert "navigator.canShare" in code and "navigator.share" in code
    assert "files: [file]" in code
    assert 'from "@/lib/useCopy"' in code and "copyText(SHARE_URL)" in code, (
        "复制链接必须走项目统一 copyText（兼容 http 降级）"
    )
    assert "clipboard.writeText" not in code, "不要自己另写一份剪贴板逻辑"
    assert "AbortError" in code, "用户取消系统分享不应报失败提示"
    # 面板内容来自实时快照；每次打开重新合成
    assert "renderHomePoster(collectHomeSnapshot(greeting, name))" in code
    assert "URL.revokeObjectURL" in code, "海报 objectURL 用后要回收"
    # 负向：不新增后端接口 / 不依赖外部截图库
    assert "fetch(" not in code and "/api/" not in code, "分享功能不应新增后端调用"
    pkg = _read(ROOT / "frontend" / "package.json")
    for banned in ("html2canvas", "html-to-image", "dom-to-image"):
        assert f'"{banned}"' not in pkg, f"package.json 不应新增截图依赖 {banned}"
        assert not re.search(rf'from\s+["\']{banned}["\']|require\(["\']{banned}', code + _read(POSTER)), (
            f"代码不应 import 外部截图库 {banned}"
        )


def test_share_css_switches_between_bottom_sheet_and_centered_dialog():
    css = _css(_read(SHARE_CSS))
    media = _media_blocks(css)
    base = _without_media(css)

    panel = _block(base, r"\.zs-share-panel")
    assert "width:760px" in panel, "桌面弹窗应为 760 宽"
    assert "border-radius:var(--r-card)" in panel, "桌面弹窗应为居中圆角弹窗（卡片档）"

    ipad = media.get("(min-width:741px)and(max-width:1023px)", "")
    assert ipad, "缺少 iPad（741–1023）档"
    assert "width:600px" in _block(ipad, r"\.zs-share-panel"), "iPad 弹窗应收到 600 宽"

    phone = media.get("(max-width:740px)", "")
    assert ".zs-share-layer{align-items:flex-end" in phone.replace("\n", "").replace(" ", "") or (
        "align-items:flex-end" in _block(phone, r"\.zs-share-layer")
    ), "手机弹层应贴底弹出"
    phone_panel = _block(phone, r"\.zs-share-panel")
    assert "width:100%" in phone_panel, "手机面板应为全宽抽屉"
    assert "border-radius:var(--r-card)var(--r-card)00" in phone_panel, "手机面板应只圆上两角（贴底）"
    # 手机：保存图片 + 发给朋友并排，复制链接单独成行；宽屏：保存图片整行
    assert "order:1" in _block(phone, r"\.zs-share-save"), "手机保存图片应排第一格"
    assert "order:2" in _block(phone, r"\.zs-share-send"), "手机发给朋友应和保存图片并排"
    copy_rule = _block(phone, r"\.zs-share-copy")
    assert "order:3" in copy_rule and "grid-column:1/-1" in copy_rule, (
        "手机复制链接应单独占一行文字按钮"
    )
    assert "grid-column:1/-1" in _block(base, r"\.zs-share-save"), "宽屏保存图片应独占一行"
    # 海报预览尺寸：手机 196 / iPad 200 / 桌面 296
    assert "width:196px" in _block(phone, r"\.zs-share-preview")
    assert "width:200px" in _block(ipad, r"\.zs-share-preview")
    assert "width:296px" in _block(base, r"\.zs-share-preview")


def test_share_css_is_imported_last_and_motion_safe():
    globals_css = _read(GLOBALS)
    assert '@import "./styles/share-home.css";' in globals_css
    order = [m.group(1) for m in re.finditer(r'@import "\./styles/([^"]+)";', globals_css)]
    assert order.index("share-home.css") > order.index("workspace.css"), (
        "share-home.css 必须排在 workspace.css 之后才能覆盖 .zs-home button 的基础样式"
    )
    css = _read(SHARE_CSS)
    assert "@keyframes" not in css, "分享面板不引入多余动画，避免和全局动效叠层抢焦点"


# ── 海报合成 ─────────────────────────────────────────────────────────


def test_poster_module_contract():
    code = _read(POSTER)
    assert 'https://myzhisui.cn/?from=share' in code, "二维码必须指向带分享标记的主页地址"
    assert 'errorCorrectionLevel: "H"' in code, "二维码要用 H 级纠错（中心有 logo）"
    assert "QRCode.create" in code, "二维码应复用现有 qrcode 依赖"
    assert "POSTER_W = 900" in code and "POSTER_H = 1500" in code, "海报版式应与设计稿同为 900×1500"
    assert "EXPORT_SCALE = 2" in code and "canvas.toBlob" in code and '"image/png"' in code, (
        "导出应为 2× PNG Blob，微信里才发得出去"
    )
    # 当前皮肤插画映射与 scenes.css 同一套
    assert 's.series === "layer" ? "wash" : "real"' in code
    assert "`/scenes/${kind}-${s.skin}.webp`" in code
    assert "real-light.webp" not in code  # 不写死单张插画
    # 主页快照取的是当前页面真实内容
    for probe in ('.zs-day .zs-task', ".zs-recent .zs-courses button", ".zs-field time"):
        assert probe in code, f"海报没有读取当前主页的 {probe}"
    assert 'document.documentElement' in code and "dataset.skin" in code
    assert "document.fonts.load" in code, "canvas 画字前要先确保离线字体加载完成"
    # 二维码尺寸是为了「缩到 390 宽仍能扫」定的（236 盒只剩 2.4px/格，扫不出）
    assert "qrSize = 280" in code and "boxS = 318" in code, "二维码 280 / 白盒 318 不能缩回去"
    assert "ctx.roundRect" not in code, "不要用新版 ctx.roundRect（iOS 旧版不支持）"
