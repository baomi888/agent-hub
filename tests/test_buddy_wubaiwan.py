"""第二只学习伙伴「五百万」（贴纸猫，2026-12-26 v2 六动作设定稿）：接入产品的静态守卫。

落地范围（仅前端）：
  · 素材：public/study/wubaiwan-v2.webp（1536×1024 六状态设定稿的无损 WebP，
    逐像素一致地对应设计交付 docs/design/五百万吉祥物二版_2026-12-26/五百万六状态第二版.png）
  · 渲染：CatMotion.tsx 从设定稿按六帧切片、自动抠掉纸底、耳朵/尾巴枢轴微动、
    定时眨眼，<canvas> 320×256（5:4）绘出；prefers-reduced-motion 只画静帧
  · 组件：StudyBuddy.tsx 默认仍是小玉米（三张 svg）；猫态点一下循环六个动作，
    「⋯」菜单含大小滑块 70–150%（zhisui.buddy.size.<owner>）+ 六个动作按钮 + 换伙伴/打招呼/隐藏
  · 选择：localStorage.zs.buddy ∈ {"corn","cat"}（默认 corn），?buddy= 预览不落盘
  · 样式：workspace.css 末尾，猫的槽位挂在输入框右沿（桌面 right 44 / 压沿 6，
    手机 right 12 / 压沿 4），深色只在 .dark 给 canvas 一条滤镜（不描边、不光晕）
  · 设置页：使用偏好 → 学习伙伴（两张卡，点选即生效）
  · /buddy-preview 仅 development 可看（生产 notFound）

真实页面行为（六动作、大小、深色）由本机真实构建 + 浏览器走查验收；这里钉住
「文件在 / 切片在 / 选择键在 / 位置与尺寸在 / 暗色只作用在 .dark 的 canvas 上」。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
STUDY = ROOT / "frontend" / "public" / "study"
DESIGN = ROOT / "docs" / "design" / "五百万吉祥物二版_2026-12-26"
BUDDY = SRC / "lib" / "buddy.ts"
COMP = SRC / "components" / "chat" / "StudyBuddy.tsx"
CAT = SRC / "components" / "chat" / "CatMotion.tsx"
WS = SRC / "app" / "styles" / "workspace.css"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"
PREVIEW_PAGE = SRC / "app" / "buddy-preview" / "page.tsx"
PREVIEW_UI = SRC / "app" / "buddy-preview" / "Preview.tsx"
OLD_ASSETS = (
    "wubaiwan-greet.webp",
    "wubaiwan-read.webp",
    "wubaiwan-peek.webp",
    "wubaiwan-peek-blink.webp",
    "wubaiwan-v2.png",  # 2026-12-26 起改为无损 WebP（wubaiwan-v2.webp），PNG 不再进产品
)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _cat_block(css: str) -> str:
    """workspace.css 中「学习伙伴 · 五百万」整段（先剥注释，测试只认真实规则）。

    2026-12-30：该段在「阅读区与编辑器共享剩余高度」注释处收尾（PR #71 起
    输入区/控制条的规则接在它后面），有下一个段标记就截断 —— 别把输入区
    的普通规则算进猫的样式段。
    """
    start = css.index("/* ── 学习伙伴 · 五百万")
    tail = css[start:]
    for marker in ("/* 阅读区与编辑器共享剩余高度", "/* ── 输入区控制条（2026-12-30"):
        cut = tail.find(marker)
        if cut != -1:
            tail = tail[:cut]
            break
    return re.sub(r"/\*.*?\*/", "", tail, flags=re.S)


def _rule(css: str, selector: str, nth: int = 0) -> str | None:
    """取声明块：选择器可以单独成组，也可以是逗号分组里的一项（按出现顺序取第 nth 个）。"""
    hits = []
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        parts = [p.strip() for p in sel.split(",")]
        if selector in parts:
            hits.append(decl)
    return hits[nth] if len(hits) > nth else None


def test_cat_sheet_is_lossless_webp_and_pixel_identical_to_design_source():
    # 产品里用无损 WebP（1.33MB，比设计源 PNG 的 2.21MB 小 37%）：
    # 解码后的像素必须与设计交付源图逐字节一致——无损格式，质感和清晰度不许变
    p = STUDY / "wubaiwan-v2.webp"
    assert p.is_file(), f"缺学习伙伴素材 {p}"
    b = p.read_bytes()
    assert b[:4] == b"RIFF" and b[8:12] == b"WEBP", "wubaiwan-v2.webp 不是 WebP（文件头不对）"
    assert 1_000_000 <= len(b) <= 1_600_000, f"设定稿体积 {len(b)} 不在合理区间（1.0–1.6MB，变大说明压坏了）"
    from PIL import Image

    im = Image.open(p)
    assert im.size == (1536, 1024), f"设定稿尺寸应为 1536×1024，实际 {im.size}"
    assert im.info.get("lossless") is not False and not getattr(im, "is_animated", False), (
        "设定稿必须是无损单帧 WebP"
    )
    src = DESIGN / "五百万六状态第二版.png"
    assert src.is_file(), f"设计交付缺源图 {src}"
    ours = im.convert("RGB").tobytes()
    design = Image.open(src).convert("RGB").tobytes()
    assert ours == design, "产品里的设定稿与设计交付源图像素不一致（被有损压缩/替换过？）"


def test_old_sticker_assets_and_rules_removed():
    # v1（三态 webp 贴纸）已被 v2 六动作设定稿取代：素材、旧 CSS 动画、旧引用一并清掉
    for name in OLD_ASSETS:
        assert not (STUDY / name).exists(), f"旧版贴纸素材 {name} 还留在 public/study"
    srcs = list(SRC.rglob("*.ts")) + list(SRC.rglob("*.tsx")) + list(SRC.rglob("*.css"))
    for path in srcs:
        txt = path.read_text(encoding="utf-8")
        for name in OLD_ASSETS:
            assert name not in txt, f"{path.relative_to(ROOT)} 还在引用旧贴纸 {name}"
    css = _read(WS)
    for token in (".cat-main", ".cat-blink", "wbGreet", "wbRead", "wbBreath", "wbTilt", "wbBlink"):
        assert token not in css, f"workspace.css 还留着旧版贴纸的样式/关键帧 {token}"


def test_buddy_module_owns_zs_buddy_key_and_preview_param():
    src = _read(BUDDY)
    assert 'BUDDY_KEY = "zs.buddy"' in src, "伙伴选择键必须是 zs.buddy（沿用 zs.* 偏好命名）"
    assert 'return v === "cat" ? "cat" : "corn"' in src, "非法值必须回退 corn（默认小玉米）"
    assert 'get("buddy")' in src, "缺少 ?buddy= 预览参数读取"
    assert "new URLSearchParams(window.location.search)" in src, "预览参数要从当前 URL 读"
    assert "window.localStorage.getItem(BUDDY_KEY)" in src, "要从 localStorage.zs.buddy 读回选择"
    assert "window.localStorage.setItem(BUDDY_KEY, pet)" in src, "选择要落到 localStorage.zs.buddy"
    assert "dispatchEvent(new CustomEvent(BUDDY_EVENT" in src, "改选要广播，对话页免刷新换图"
    # 预览参数优先于本地值：先看 search 再读 localStorage（顺序反了预览就失效）
    body = src.split("export function readBuddy")[1].split("export function writeBuddy")[0]
    assert body.index("URLSearchParams") < body.index("localStorage.getItem"), (
        "readBuddy 必须先看 ?buddy= 再看 localStorage，否则预览参数被本地值压住"
    )


def test_catmotion_slices_six_poses_from_sheet():
    src = _read(CAT)
    assert '"/study/wubaiwan-v2.webp"' in src, "CatMotion 没读 public/study/wubaiwan-v2.webp"
    assert 'export const poses = ["探头", "趴睡", "伸懒腰", "坐好", "飞机耳", "陪读"]' in src, (
        "六个动作的顺序/名称被改了（菜单、aria-label、验收脚本都依赖它）"
    )
    frames = src.split("const frames = [", 1)[1].split("];", 1)[0]
    assert len(re.findall(r"\[\d+,\s*\d+,\s*\d+,\s*\d+\]", frames)) == 6, (
        f"切片必须正好 6 帧（六动作各一帧），实际：{frames.strip()[:120]}"
    )
    # 抠纸底 + 只动耳朵/尾巴/眨眼，不改整张脸的比例
    assert "getImageData" in src and "putImageData" in src, "缺纸底抠图（会留下一块白纸背景）"
    assert "clip(shape)" in src and "rotate(angle)" in src, "缺枢轴局部微动（耳朵/尾巴）"
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in src, "缺减弱动效判断"
    assert "requestAnimationFrame" in src and "cancelAnimationFrame" in src, "缺 RAF 循环与卸载清理"
    assert 'aria-hidden="true"' in src, "装饰画布应 aria-hidden（读屏走按钮 aria-label）"


def test_studybuddy_renders_two_pets_with_action_controls():
    src = _read(COMP)
    assert "readBuddy" in src and "writeBuddy" in src, "组件没接 lib/buddy.ts"
    assert 'import CatMotion, { poses } from "./CatMotion"' in src, "没接 CatMotion"
    assert 'data-pet={pet}' in src, "根节点没标出伙伴（CSS 靠 data-pet 分家）"
    assert 'data-pose={pet === "cat" ? poses[catPose] : pose}' in src, (
        "根节点要标出当前动作名（猫=中文动作名，玉米=greet/read/peek）"
    )
    assert "<CatMotion pose={catPose}/>" in src, "猫态没挂 CatMotion"
    assert "const catPose = reading ? 5 : greet ? 3 : chosen" in src, (
        "陪读=5 / 打招呼=3（坐好）/ 其他=chosen 的映射被改了"
    )
    assert "(catPose+1)%poses.length" in src, "点猫应循环切换六个动作"
    for fn in ("buddy-wave.svg", "buddy-read.svg", "buddy-peek.svg"):
        assert fn in src, f"小玉米的素材缺 {fn}（不能因为接猫把现役换掉）"
    for s in ("和小玉米打个招呼", "正在查阅资料库", "让小玉米趴回框上", "五百万 · ", "点击切换动作"):
        assert s in src, f"缺读屏文案：{s}"
    # 形象大小：70–150，存 zhisui.buddy.size.<owner>；头像槽位与玉米解耦
    assert 'const sizeKey = "zhisui.buddy.size." + owner' in src, "大小键必须是 zhisui.buddy.size.<owner>"
    assert "saved >= 70 && saved <= 150" in src, "读回大小要夹在 70–150，非法值回 100"
    assert 'min="70" max="150" step="5"' in src, "滑块范围应为 70–150 步进 5"
    assert "localStorage.setItem(sizeKey,e.target.value)" in src, "拖滑块要落盘"
    assert "poses.map" in src, "菜单里要列出六个动作按钮"
    # 1.8s 自动落回 + 菜单各项 + 隐藏键不改语义
    assert "1800" in src, "打个招呼 1.8s 自动回落丢了"
    for s in ("换成五百万", "换回小玉米", "打个招呼", "先隐藏伙伴", "显示伙伴", "隐藏学习伙伴", "形象大小"):
        assert s in src, f"菜单/按钮缺文案：{s}"
    assert '"zhisui.buddy.hidden." + owner' in src, "隐藏键必须沿用 zhisui.buddy.hidden.<owner>"
    assert "aria-expanded={menu}" in src, "「⋯」按钮要有 aria-expanded"
    # Esc 必须挂在 window 捕获阶段：页面别处会在 document 捕获层吞掉 Esc（2026-12-26 实测）
    assert 'window.addEventListener("keydown", onKey, true)' in src, (
        "菜单 Esc 监听必须在 window 捕获阶段，否则被页面别处 stopPropagation 吞掉"
    )


def test_cat_slot_css_matches_layout_and_scales_with_canvas():
    css = _read(WS)
    slot = _rule(css, '.zs-conversation .input-row .zs-buddy[data-pet="cat"]')
    assert slot, "缺猫的桌面对话页槽位规则"
    for token in ("right:44px", "top:auto", "bottom:calc(100% - 5px)", "display:block"):
        assert token in slot, f"猫的桌面槽位缺 {token}（right 44 / 压沿 6）"
    # 手机 ≤740：right 12、压沿 4（calc(100%-3px) 已含 1px 边框）；宽高由内联 clamp + 5:4 自适应
    tail = _cat_block(css)
    m = re.search(r"@media\(max-width:740px\)\s*\{(.*?)\n\}", tail, re.S)
    assert m, "找不到猫的手机断点段"
    mobile = m.group(1)
    for token in ("right:12px", "bottom:calc(100% - 3px)"):
        assert token in mobile, f"猫的手机槽位缺 {token}"
    # 按钮占满整个槽位作热区，圆角走卡片档（圆角守卫要求引用令牌，不写字面量）
    btn = _rule(css, '.zs-buddy[data-pet="cat"] .buddy-main')
    assert btn, "缺猫的主按钮规则"
    for token in ("left:0", "right:0", "top:0", "bottom:0", "border-radius:var(--r-card)"):
        assert token in btn, f"猫的主按钮缺 {token}"
    # 画布铺满、浅色只有暖棕淡投影
    canvas = _rule(css, '.zs-buddy[data-pet="cat"] canvas')
    assert canvas and "display:block" in canvas, "缺猫的画布规则"
    assert "drop-shadow(0 2px 3px rgba(92,60,24,.14))" in canvas, "浅色画布投影被改动了"
    assert "brightness" not in canvas, "浅色不该有提亮（深色专属）"
    # 菜单：加宽可滚动 + 滑块 + 三列动作网格
    menu_rules = re.findall(
        r'(\.zs-buddy\[data-pet="cat"\] \.buddy-menu)\{([^}]*)\}', css
    )
    assert any("bottom:calc(100% + 30px)" in d for _, d in menu_rules), "猫菜单没抬到工具行上方"
    assert any(
        "width:218px" in d and "max-height:min(310px,45dvh)" in d and "overflow:auto" in d
        for _, d in menu_rules
    ), (
        "猫菜单需要 218px 宽、限高 45dvh 可滚动（否则小屏被裁）"
    )
    poses = _rule(css, ".zs-buddy .cat-poses")
    assert poses and "grid-template-columns:repeat(3,1fr)" in poses, "六个动作应排三列"
    assert ".zs-buddy .cat-size{" in css, "缺大小滑块布局"


def test_cat_rules_do_not_touch_corn_selectors():
    css = _read(WS)
    assert ".zs-buddy button:first-child" not in css, (
        "旧的位置选择器会误伤菜单按钮，必须用 .buddy-main / .buddy-hide 类"
    )
    assert ".zs-buddy button:last-child" not in css, (
        "旧的位置选择器会误伤菜单按钮，必须用 .buddy-main / .buddy-hide 类"
    )
    corn = _rule(css, ".zs-buddy .buddy-main")
    assert corn and "width:68px" in corn and "height:62px" in corn, "小玉米桌面尺寸（68×62）被改动了"
    # 猫的样式段里，除了共享的菜单/设置卡/滑块，所有规则选择器必须限定 data-pet="cat"
    block = _cat_block(css)
    shared = (
        ".buddy-menu",
        ".buddy-picker",
        ".buddy-thumb",
        ".dark .buddy-thumb",
        ".buddy-note",
        ".buddy-status",
        ".zs-buddy .buddy-main:focus-visible",
        ".zs-buddy .buddy-tools button:focus-visible",
        ".zs-buddy .buddy-menu button:focus-visible",
        ".zs-buddy .cat-size",
        ".zs-buddy .cat-poses",
    )
    for sel, _decl in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
        for part in (p.strip() for p in sel.split(",")):
            if not part or part.startswith("@"):
                continue
            if any(part.startswith(prefix) for prefix in shared):
                continue
            assert 'data-pet="cat"' in part, (
                f"猫的样式段里出现没限定 data-pet=cat 的选择器：{part}"
            )


def test_dark_mode_is_one_filter_scoped_to_dark_canvas():
    css = _read(WS)
    dark_rule = re.search(
        r'\.dark \.zs-buddy\[data-pet="cat"\] canvas\{([^}]*)\}', css
    )
    assert dark_rule, "缺深色猫画布的滤镜规则（.dark .zs-buddy[data-pet=cat] canvas）"
    decl = dark_rule.group(1)
    assert "filter:brightness(1.05) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5))" in decl, (
        "深色滤镜应为 brightness(1.05) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5))"
    )
    light = _rule(css, '.zs-buddy[data-pet="cat"] canvas')
    assert light and "brightness" not in light, "浅色不该有提亮（深色专属）"
    # 不加描边 / 光晕：猫的样式段里不许出现 -webkit-text-stroke / box-shadow 描边
    block = _cat_block(css)
    assert "text-stroke" not in block, "猫的贴纸不许加描边"
    for sel, d in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
        if ("canvas" in sel or ".buddy-main" in sel) and "keyframes" not in sel:
            assert "box-shadow" not in d, f"猫的 canvas/按钮不许用 box-shadow 描边或光晕：{sel.strip()}"
            for prop in re.findall(r"(?:^|;)\s*(border(?:-(?:top|right|bottom|left))?)\s*:\s*([^;]+)", d):
                assert prop[1].strip() in ("0", "none"), f"猫的 canvas/按钮不许加边框：{sel.strip()} {prop}"


def test_settings_has_study_buddy_picker():
    page = _read(SETTINGS)
    assert 'label="学习伙伴"' in page, "设置页没有「学习伙伴」行"
    assert "BUDDY_OPTIONS" in page and 'value: "cat"' in page and "五百万" in page, "没有两只伙伴的选项"
    assert "onBuddyChange" in page and "writeBuddy(next)" in page, "点选没写 zs.buddy"
    assert "readBuddy()" in page, "设置页没读回当前伙伴"
    assert 'data-buddy-thumb={o.value}' in page, "选择卡缺预览缩略图"
    assert 'type Panel = "font" | "skin" | "buddy"' in page, "Panel 类型里没加 buddy 面板"
    assert 'aria-pressed={buddy === o.value}' in page, "选择卡缺 aria-pressed 选中态"
    # 缩略图取六状态设定稿的首格（x15..447 / 1536 ≈ 28%，所以 background-size 333%）
    css = _read(WS)
    thumb = _rule(css, '.buddy-thumb[data-buddy-thumb="cat"]')
    assert thumb and "url(/study/wubaiwan-v2.webp)" in thumb and "background-size:333% auto" in thumb, (
        "设置页五百万缩略图应指向 wubaiwan-v2.webp 并放大到首格"
    )


def test_buddy_preview_is_dev_only():
    page = _read(PREVIEW_PAGE)
    assert "process.env.NODE_ENV" in page and 'notFound()' in page, "预览页生产环境必须 notFound（不能公开）"
    assert '"development"' in page, "预览页只在 development 打开"
    ui = _read(PREVIEW_UI)
    assert 'owner="local-preview"' in ui and "<Buddy owner=" in ui, "预览页没挂 StudyBuddy"
    assert "ssr:false" in ui, "预览页动态挂载应关 SSR（避免 localStorage 首屏水合差异）"
