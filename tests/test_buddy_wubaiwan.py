"""第二只学习伙伴「五百万」（贴纸猫，2026-12-26）：接入产品的静态守卫。

落地范围（仅前端）：
  · 素材：public/study/wubaiwan-{greet,read,peek,peek-blink}.webp（520h，41/51/45/45KB）
  · 选择：localStorage.zs.buddy ∈ {"corn","cat"}（默认 corn），?buddy= 预览；
    与主题 zs.special 解耦（换主题不换伙伴）
  · 组件：StudyBuddy.tsx 按 data-pet 渲染两只贴纸，共用三态状态机；
    「⋯」菜单：换成另一只 / 打个招呼 / 先隐藏伙伴；「×」仍隐藏
  · 样式：workspace.css 末尾，槽位 78×78 / 58×56、right 44 / 12、压沿 6 / 4（真机实测值），
    深色只加一条滤镜（不描边、不光晕）；prefers-reduced-motion 全停
  · 设置页：使用偏好 → 学习伙伴（两张卡，点选即生效）

真实页面行为（三态、尺寸、深色）由本机真实构建 + 浏览器走查验收，这里钉住
「文件在 / 选择键在 / 尺寸数字对 / 暗色只在 .dark 里 / 猫的规则不碰小玉米」。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
STUDY = ROOT / "frontend" / "public" / "study"
BUDDY = SRC / "lib" / "buddy.ts"
COMP = SRC / "components" / "chat" / "StudyBuddy.tsx"
WS = SRC / "app" / "styles" / "workspace.css"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _rule(css: str, selector: str, nth: int = 0) -> str | None:
    """取声明块：选择器可以单独成组，也可以是逗号分组里的一项（按出现顺序取第 nth 个）。"""
    hits = []
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        parts = [p.strip() for p in sel.split(",")]
        if selector in parts:
            hits.append(decl)
    return hits[nth] if len(hits) > nth else None


def test_cat_assets_are_real_webp_with_reasonable_weight():
    # 520h WebP：太小=空图/占位，太大=没压过（上限 80KB，设计稿 41/51/45/45KB）
    for name in ("wubaiwan-greet.webp", "wubaiwan-read.webp", "wubaiwan-peek.webp", "wubaiwan-peek-blink.webp"):
        p = STUDY / name
        assert p.is_file(), f"缺学习伙伴素材 {p}"
        b = p.read_bytes()
        assert b[:4] == b"RIFF" and b[8:12] == b"WEBP", f"{name} 不是 WebP（首字节 {b[:12]!r}）"
        assert 30_000 <= len(b) <= 80_000, f"{name} 体积 {len(b)} 不在合理区间（30–80KB）"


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


def test_studybuddy_renders_two_pets_with_shared_state_machine():
    src = _read(COMP)
    assert "readBuddy" in src and "writeBuddy" in src, "组件没接 lib/buddy.ts"
    assert 'data-pet={pet}' in src and "data-pose={pose}" in src, "根节点要同时标出伙伴与姿态（CSS 靠它分家）"
    for fn in ("wubaiwan-greet.webp", "wubaiwan-read.webp", "wubaiwan-peek.webp", "wubaiwan-peek-blink.webp"):
        assert fn in src, f"猫的素材缺 {fn}"
    for fn in ("buddy-wave.svg", "buddy-read.svg", "buddy-peek.svg"):
        assert fn in src, f"小玉米的素材缺 {fn}（不能因为接猫把现役换掉）"
    # 三态文案：猫有自己的读屏名，小玉米的原话不能丢
    for s in ("和五百万打个招呼", "五百万正在查阅资料库", "五百万在打招呼"):
        assert s in src, f"缺猫的 aria-label：{s}"
    for s in ("和小玉米打个招呼", "正在查阅资料库", "让小玉米趴回框上"):
        assert s in src, f"小玉米原 aria-label 被改没了：{s}"
    # 1.8s 自动落回 + 菜单三项 + 隐藏键不改语义
    assert "1800" in src, "打招呼 1.8s 自动回落丢了"
    for s in ("换成五百万", "换回小玉米", "打个招呼", "先隐藏伙伴", "显示伙伴", "隐藏学习伙伴"):
        assert s in src, f"菜单/按钮缺文案：{s}"
    assert '"zhisui.buddy.hidden." + owner' in src, "隐藏键必须沿用 zhisui.buddy.hidden.<owner>"
    assert "aria-expanded={menu}" in src, "「⋯」按钮要有 aria-expanded"


def test_cat_slot_css_matches_measured_geometry():
    css = _read(WS)
    slot = _rule(css, '.zs-conversation .input-row .zs-buddy[data-pet="cat"]')
    assert slot, "缺猫的桌面对话页槽位规则"
    for token in ("right:44px", "bottom:calc(100% - 5px)", "width:78px", "height:78px", "top:auto"):
        assert token in slot, f"猫的桌面槽位缺 {token}（真机实测 right 44 / 压沿 6 / 槽位 78×78）"
    img = _rule(css, '.zs-buddy[data-pet="cat"] .cat-main')
    assert img, "缺猫的贴纸规则"
    for token in ("height:76px", "bottom:6px", "transform:translateX(-50%)", "transform-origin:50% 100%"):
        assert token in img, f"猫的贴纸规则缺 {token}（实测高 76、底边对齐槽位底）"
    # 手机 ≤740：槽位 58×56、贴纸高 54、right 12、压沿 4（calc(100%-3px) 已含 1px 边框）
    m = re.search(r"@media\(max-width:740px\)\s*\{(.*?)\n\}", css[css.rindex("学习伙伴 · 五百万"):], re.S)
    assert m, "找不到猫的手机断点段"
    mobile = m.group(1)
    for token in ("right:12px", "bottom:calc(100% - 3px)", "width:58px", "height:56px"):
        assert token in mobile, f"猫的手机槽位缺 {token}"
    assert "height:54px" in mobile, "猫的手机贴纸高必须是 54px"


def test_cat_rules_do_not_touch_corn_selectors():
    css = _read(WS)
    assert ".zs-buddy button:first-child" not in css, "旧的位置选择器会误伤菜单按钮，必须改成 .buddy-main / .buddy-hide 类"
    assert ".zs-buddy button:last-child" not in css, "旧的位置选择器会误伤菜单按钮，必须改成 .buddy-main / .buddy-hide 类"
    corn = _rule(css, ".zs-buddy .buddy-main")
    assert corn and "width:68px" in corn and "height:62px" in corn, "小玉米桌面尺寸（68×62）被改动了"
    # 猫的所有规则必须带 data-pet="cat"，避免溢到小玉米身上
    block_start = css.index("学习伙伴 · 五百万")
    block = css[block_start:]
    cat_rules = re.findall(r"([^{}]+)\{([^{}]*)\}", block.split("/* 设置页 · 学习伙伴选择卡")[0])
    assert cat_rules, "猫的样式段是空的"
    for sel, decl in cat_rules:
        sel = sel.strip()
        if sel.startswith("@") or sel.startswith(".") is False:
            continue
        if sel.startswith(".zs-buddy .buddy-main:focus-visible") or sel.startswith(".zs-buddy .buddy-tools button:focus-visible") or sel.startswith(".zs-buddy .buddy-menu") or sel.startswith(".buddy-menu"):
            continue
        if "keyframes" in sel:
            continue
        for part in sel.split(","):
            part = part.strip()
            if not part or part.startswith("0%") or part.startswith("30%") or part.startswith("48%") or part.startswith("66%") or part.startswith("82%") or part.startswith("100%"):
                continue
            assert 'data-pet="cat"' in part or part.endswith("%") or part in ("from", "to"), (
                f"猫的样式段里出现没限定 data-pet=cat 的选择器：{part}"
            )


def test_dark_mode_is_one_filter_scoped_to_dark_and_never_outlined():
    css = _read(WS)
    dark_rule = re.search(
        r"\.dark \.zs-buddy\[data-pet=\"cat\"\] \.cat-main,\s*\.dark \.zs-buddy\[data-pet=\"cat\"\] \.cat-blink\s*\{([^}]*)\}",
        css,
    )
    assert dark_rule, "缺深色猫贴纸的滤镜规则（.dark .zs-buddy[data-pet=cat] .cat-*）"
    decl = dark_rule.group(1)
    assert "filter:brightness(1.04) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5))" in decl, (
        "深色滤镜必须与设计稿/实测一致：brightness(1.04) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5))"
    )
    # 反证：不能把滤镜写到浅色规则里（浅色只留暖棕淡投影）
    light = _rule(css, '.zs-buddy[data-pet="cat"] .cat-main')
    assert light and "rgba(92,60,24,.10)" in light, "浅色投影被改动了"
    assert "brightness" not in light, "浅色不该有提亮（深色专属）"
    # 不加描边 / 光晕：猫的样式段里不许出现 -webkit-text-stroke / outline: 光晕类属性,
    # 也不许给 img 加 border / box-shadow 描边
    start = css.index("学习伙伴 · 五百万")
    block = css[start:]
    assert "text-stroke" not in block, "猫的贴纸不许加描边"
    cat_img_decls = [d for s, d in re.findall(r"([^{}]+)\{([^{}]*)\}", block) if ".cat-main" in s and "keyframes" not in s]
    for d in cat_img_decls:
        assert "border" not in d and "box-shadow" not in d, "猫的贴纸不许用 border/box-shadow 描边或光晕"


def test_three_states_and_reduced_motion():
    css = _read(WS)
    start = css.index("学习伙伴 · 五百万")
    block = css[start:]
    for sel, anim in (
        ('.zs-buddy[data-pet="cat"][data-pose="greet"] .cat-main', "wbGreet 1.8s"),
        ('.zs-buddy[data-pet="cat"][data-pose="read"] .cat-main', "wbRead 2.8s"),
        ('.zs-buddy[data-pet="cat"][data-pose="peek"] .cat-main', "wbBreath 4.2s"),
        ('.zs-buddy[data-pet="cat"][data-pose="peek"] .cat-main', "wbTilt 7.6s"),
        ('.zs-buddy[data-pet="cat"][data-pose="peek"] .cat-blink', "wbBlink 5.6s"),
    ):
        decl = _rule(block, sel)
        assert decl and anim in decl, f"{sel} 缺动画 {anim}"
    for name in ("wbGreet", "wbBreath", "wbTilt", "wbRead", "wbBlink"):
        assert re.search(r"@keyframes\s+" + name + r"\s*\{", block), f"缺关键帧 {name}"
    # 眨眼帧默认不可见：不当成常驻叠图
    assert ".zs-buddy[data-pet=\"cat\"] .cat-blink{opacity:0}" in block, "闭眼帧默认必须 opacity:0"
    # 减弱动效：停动画 + 藏闭眼帧
    rm = re.search(r"@media \(prefers-reduced-motion: reduce\)\s*\{(.*?)\n\}", block, re.S)
    assert rm, "缺 prefers-reduced-motion 段"
    assert ".zs-buddy[data-pet=\"cat\"] .cat-main{animation:none!important}" in rm.group(1), "减弱动效没停猫的主帧动画"
    assert ".zs-buddy[data-pet=\"cat\"] .cat-blink{display:none}" in rm.group(1), "减弱动效没藏闭眼帧"


def test_settings_has_study_buddy_picker():
    page = _read(SETTINGS)
    assert 'label="学习伙伴"' in page, "设置页没有「学习伙伴」行"
    assert "BUDDY_OPTIONS" in page and 'value: "cat"' in page and "五百万" in page, "没有两只伙伴的选项"
    assert "onBuddyChange" in page and "writeBuddy(next)" in page, "点选没写 zs.buddy"
    assert "readBuddy()" in page, "设置页没读回当前伙伴"
    assert 'data-buddy-thumb={o.value}' in page, "选择卡缺预览缩略图"
    assert 'type Panel = "font" | "skin" | "buddy"' in page, "Panel 类型里没加 buddy 面板"
    assert 'aria-pressed={buddy === o.value}' in page, "选择卡缺 aria-pressed 选中态"


def test_mascot_design_doc_assets_in_sync():
    # 产品里的 4 张 webp 必须与设计交付的 -520.webp 字节一致（别把旧版/白边版带上线）
    design = ROOT / "docs" / "design" / "五百万吉祥物设计_2026-12-25" / "assets"
    pairs = (
        ("wubaiwan-greet.webp", "wubaiwan-greet-520.webp"),
        ("wubaiwan-read.webp", "wubaiwan-read-520.webp"),
        ("wubaiwan-peek.webp", "wubaiwan-peek-520.webp"),
        ("wubaiwan-peek-blink.webp", "wubaiwan-peek-blink-520.webp"),
    )
    for prod, src in pairs:
        assert (STUDY / prod).read_bytes() == (design / src).read_bytes(), f"{prod} 与设计交付 {src} 不一致"
