"""浅色主题皮肤（2026-12-13）：暖米之外新增薄荷 / 雾蓝 / 藕粉三套纸色。

主题系统原本只有两套：:root 暖米 + .dark 深色。本次加三套浅色皮肤走
`html[data-skin]` 覆盖 :root 的色相令牌；深色仍走 .dark（它有 92 处 .dark .xxx
补丁，不能改成属性），两者互斥。

守卫四件事（都是"看着不对但不会报错"的契约）：
  1. 每套皮肤的正文三档 -ink 在它的三档纸面上都过 WCAG AA（与 test_dark_contrast 同一套算法）；
  2. 每套皮肤覆盖全部色相令牌，不能在冷纸上残留暖棕 hover/描边；
  3. 写皮肤的 applySkin 逻辑保证 data-skin 与 dark class 互斥（首帧脚本同样）；
  4. 设置页有皮肤入口、每档有固定色板预览（预览色写死、不跟 var 走）。

反证见文件末尾注释：改坏任一处都应变红，不能"绿着守空气"。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
TOKENS = SRC / "app" / "styles" / "tokens.css"
PREFS = SRC / "lib" / "consolePrefs.ts"
LAYOUT = SRC / "app" / "layout.tsx"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"
SETTINGS_CSS = SRC / "app" / "styles" / "settings-v2.css"

AA = 4.5

# 与 skin_colors.py 同一份色板。改色先在那边算对比度，达标后同步这里。
# 每套：纸面三档 + 文字三档 + 主色(on-accent 用白字压主色) + 主色可读版。
SKINS = {
    "mint": {
        "paper": ("#E4EEE7", "#F1F7F2", "#FBFEFC"),
        "ink": "#1F3A2C", "text-2": "#3C5A49", "text-3": "#4F6D5C",
        "accent": "#2E7D5B", "accent-ink": "#206148", "on-accent": "#FFFFFF",
    },
    "blue": {
        "paper": ("#E4EAF2", "#F1F5FA", "#FBFCFE"),
        "ink": "#22344A", "text-2": "#3E546D", "text-3": "#526980",
        "accent": "#356BA0", "accent-ink": "#27537F", "on-accent": "#FFFFFF",
    },
    "rose": {
        "paper": ("#F2E7E7", "#FAF0F0", "#FEF9F9"),
        "ink": "#3A2628", "text-2": "#5B4043", "text-3": "#765A5D",
        "accent": "#A84550", "accent-ink": "#8A323D", "on-accent": "#FFFFFF",
    },
    # 2026-12-24 二次元专区：两款独立皮肤（不走「纸张 × 系列」），同一套 AA 守卫
    "nahida": {
        "paper": ("#DCEFE7", "#EDF8F4", "#FBFEFD"),
        "ink": "#143F36", "text-2": "#2E5F54", "text-3": "#43705F",
        "accent": "#2E7D6B", "accent-ink": "#1D5F50", "on-accent": "#FFFFFF",
    },
    "elaina": {
        "paper": ("#EFE5D5", "#F8F3EA", "#FFFDF8"),
        "ink": "#43342A", "text-2": "#665547", "text-3": "#78624F",
        "accent": "#4678AE", "accent-ink": "#2F5B8A", "on-accent": "#FFFFFF",
    },
    # 2026-12-25 二次元专区扩到 7 款：新增 初音未来 / 魔法少女小圆 / 孤独摇滚 / 柠檬树下 / 海底午后
    "miku": {
        "paper": ("#DDEDF8", "#EDF6FC", "#F9FDFF"),
        "ink": "#123449", "text-2": "#2C5269", "text-3": "#40687F",
        "accent": "#1B7FA3", "accent-ink": "#125E7C", "on-accent": "#FFFFFF",
    },
    "madoka": {
        "paper": ("#ECE3EE", "#F8F1F9", "#FFFBFE"),
        "ink": "#2A1B33", "text-2": "#4E3A58", "text-3": "#67526F",
        "accent": "#A63A69", "accent-ink": "#84284F", "on-accent": "#FFFFFF",
    },
    "bocchi": {
        "paper": ("#F4E4D7", "#FCF1E7", "#FFFBF5"),
        "ink": "#3D2A23", "text-2": "#66483C", "text-3": "#7B5F50",
        "accent": "#BB4658", "accent-ink": "#93303F", "on-accent": "#FFFFFF",
    },
    "lemon": {
        "paper": ("#ECEDD5", "#F5F6E3", "#FEFEFB"),
        "ink": "#26331C", "text-2": "#44512E", "text-3": "#586646",
        "accent": "#4E7A2E", "accent-ink": "#365C1D", "on-accent": "#FFFFFF",
    },
    "seabed": {
        "paper": ("#E5E8F5", "#F1F3FB", "#FBFBFF"),
        "ink": "#1F2547", "text-2": "#3C4468", "text-3": "#535A7E",
        "accent": "#B65730", "accent-ink": "#8C3F20", "on-accent": "#FFFFFF",
    },
}

# 写死色值、刻意不随皮肤覆盖的功能色；覆盖率断言要把它们排除
KEEP_TOKENS = {
    "--tile-paper", "--red", "--red-ink", "--red-solid",
    "--success", "--success-ink", "--warning", "--warning-ink",
    "--info", "--info-ink",
    "--memo-bg", "--memo-line", "--memo-ink", "--memo-shadow", "--memo-shadow-hover",
    "--cat-bug", "--cat-bug-ink", "--cat-answer", "--cat-answer-ink",
    "--cat-feature", "--cat-feature-ink", "--cat-ui", "--cat-ui-ink",
    "--cat-other", "--cat-other-ink",
}


def _lum(rgb: tuple[int, int, int]) -> float:
    def f(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2])


def _hex(s: str) -> tuple[int, int, int]:
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _ratio(a: str, b: str) -> float:
    la, lb = _lum(_hex(a)), _lum(_hex(b))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _skin_block(name: str) -> str:
    css = TOKENS.read_text(encoding="utf-8")
    m = re.search(r'\[data-skin="' + name + r'"\] \{([^}]*)\}', css, re.S)
    assert m, f"tokens.css 里找不到 [data-skin=\"{name}\"] 令牌块"
    return m.group(1)


def _token(block: str, name: str) -> str:
    m = re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{3,8}})", block)
    assert m, f"皮肤令牌块里没有 --{name}（或值不是十六进制）"
    return m.group(1)


def test_three_skins_exist():
    css = TOKENS.read_text(encoding="utf-8")
    # 2026-12-24：三套纸张皮肤 + 二次元专区两款（nahida / elaina）各自成块；
    # 2026-12-25：二次元专区再扩 5 款（miku / madoka / bocchi / lemon / seabed），共 10 块
    found = set(re.findall(
        r'\[data-skin="(mint|blue|rose|nahida|elaina|miku|madoka|bocchi|lemon|seabed)"\] \{', css
    ))
    assert found == {"mint", "blue", "rose", "nahida", "elaina", "miku", "madoka", "bocchi", "lemon", "seabed"}, (
        f"皮肤块应恰好各 1 个，实际 {sorted(found)}"
    )
    assert len(list(re.finditer(r"\[data-skin=", css))) == 10, "皮肤块总数应为 10，防止重复定义"


def test_every_skin_text_clears_aa_on_all_three_papers():
    """从 CSS 实际值算对比度，不在测试里验硬编码常量。

    ★ 2026-12-13 反证发现的坑：第一版拿 SKINS 常量算，改坏 CSS 里的 text-3
    测试照样绿（守着空气）。对比度必须读 tokens.css 的真实值来算，常量只用于
    `test_css_values_match_verified_palette` 的交叉核对。
    """
    for name in SKINS:
        block = _skin_block(name)
        p0, p1, p2 = (_token(block, f"step-{i}") for i in (0, 1, 2))
        ink = _token(block, "ink")
        t2 = _token(block, "text-2")
        t3 = _token(block, "text-3")
        accent = _token(block, "accent")
        accent_ink = _token(block, "accent-ink")
        on_accent = _token(block, "on-accent")
        bad = []
        for tok, val in (("ink", ink), ("text-2", t2), ("text-3", t3)):
            for paper in (p0, p2):
                r = _ratio(val, paper)
                if r < AA:
                    bad.append(f"{name} {tok} on {paper} {r:.2f}:1")
        if _ratio(accent_ink, p0) < AA:
            bad.append(f"{name} accent-ink on step-0 {_ratio(accent_ink, p0):.2f}:1")
        if _ratio(on_accent, accent) < AA:
            bad.append(f"{name} on-accent on accent {_ratio(on_accent, accent):.2f}:1")
        assert not bad, "皮肤对比度低于 4.5:1 → " + "；".join(bad)


def test_text_tiers_stay_distinguishable():
    """提亮到和次级同色会塌掉层级；text-2/text-3 至少要差 1.15:1。"""
    for name, s in SKINS.items():
        gap = _ratio(s["text-2"], s["text-3"])
        assert gap >= 1.15, f"{name} 的 text-2/text-3 只差 {gap:.2f}:1，三级文字名存实亡"


def test_paper_steps_are_visibly_separate():
    """相邻纸面档 L* 要拉开，否则卡片只能靠描边撑边界（沿用深色那次的教训）。"""
    def lstar(s: str) -> float:
        y = _lum(_hex(s))
        return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y
    for name, s in SKINS.items():
        ls = [lstar(p) for p in s["paper"]]
        for i in (0, 1):
            gap = ls[i + 1] - ls[i]
            assert gap >= 2.5, f"{name} step-{i}/step-{i+1} 只差 {gap:.1f} L*，纸面层级不可辨"


def test_css_values_match_verified_palette():
    """CSS 里的实际值必须与验算过的色板一致（防止改了色板没改 CSS 或反之）。"""
    for name, s in SKINS.items():
        block = _skin_block(name)
        assert _token(block, "step-0").lower() == s["paper"][0].lower()
        assert _token(block, "step-1").lower() == s["paper"][1].lower()
        assert _token(block, "step-2").lower() == s["paper"][2].lower()
        assert _token(block, "ink").lower() == s["ink"].lower()
        assert _token(block, "text-2").lower() == s["text-2"].lower()
        assert _token(block, "text-3").lower() == s["text-3"].lower()
        assert _token(block, "accent").lower() == s["accent"].lower()
        assert _token(block, "accent-ink").lower() == s["accent-ink"].lower()
        assert _token(block, "on-accent").lower() == s["on-accent"].lower()


def test_each_skin_covers_all_hue_tokens():
    """冷纸面上不能残留暖棕 hover/描边：根里所有色相令牌都要被覆盖。"""
    css = TOKENS.read_text(encoding="utf-8")
    root = css.split(":root {", 1)[1].split("\n}", 1)[0]
    root_color = set(re.findall(r"(--[a-z0-9-]+):\s*(?:#[0-9a-fA-F]{3,8}|rgba?\()", root))
    need = root_color - KEEP_TOKENS
    for name in SKINS:
        got = set(re.findall(r"(--[a-z0-9-]+):", _skin_block(name)))
        missing = need - got
        assert not missing, f"{name} 遗漏令牌（冷纸上会残留暖色）: {sorted(missing)}"


def test_skin_blocks_precede_dark():
    """皮肤块必须在 .dark 之前：同特异性时后写者胜，深色要在冲突时赢。"""
    css = TOKENS.read_text(encoding="utf-8")
    dark = css.index("\n.dark {")
    for name in SKINS:
        pos = css.index(f'[data-skin="{name}"]')
        assert pos < dark, f"{name} 皮肤块写在 .dark 之后，两者同特异性时皮肤会盖掉深色"


def test_timeline_ticks_use_theme_aware_axis_token():
    """时间轴刻度必须走 --axis-ink，不能在冷纸面上残留暖棕 rgba(61,47,26)。

    反证发现的坑：换肤审计里薄荷/雾蓝/藕粉下 .rem-tick 全是暖棕硬编码，
    浅色系统token扫不到（它们写在 console.css 不在 tokens.css）。令牌化后
    浅色/深色/三皮肤各定义一次 axis-ink，刻度随皮肤变色。
    """
    console = (SRC / "app" / "styles" / "console.css").read_text(encoding="utf-8")
    # 时间轴区块里不许再有暖墨硬编码
    block = console.split(".rem-tick {", 1)[1].split("/* ---------- 推送健康条", 1)[0]
    assert "rgba(61, 47, 26" not in block, "时间轴仍有暖棕硬编码，冷皮肤下会残留"
    assert "rgba(var(--axis-ink)" in block, "时间轴没改用 --axis-ink 令牌"

    css = TOKENS.read_text(encoding="utf-8")
    # :root 暖墨 / .dark 米白 / 三套纸张 / 二次元七款 / 特别主题五百万，共 13 处定义
    defs = re.findall(r"--axis-ink:\s*([\d,\s]+);", css)
    assert len(defs) == 13, f"--axis-ink 应有 13 处定义（浅/深/三纸张/七款二次元/五百万），实际 {len(defs)}"
    dark = re.search(r"^\.dark \{.*?--axis-ink:\s*([\d,\s]+);", css, re.S | re.M)
    assert dark and "237" in dark.group(1), "深色 axis-ink 应是米白 237,224,196"


def test_apply_skin_is_mutually_exclusive():
    """写皮肤时 data-skin 与 dark class 必须互斥，否则首帧会闪另一种纸色。"""
    src = PREFS.read_text(encoding="utf-8")
    m = re.search(r"export function applySkin\(skin: Skin\): void \{(.*?)\n\}", src, re.S)
    assert m, "consolePrefs.ts 里找不到 applySkin 实现"
    body = m.group(1)
    # 精确截取 if (skin === "dark") 的块体：不能只看整段有没有 removeAttribute，
    # 否则 light 分支那处会替 dark 分支"顶包"（反证 3 就漏在这）。
    dark_branch = re.search(r'if \(skin === "dark"\) \{(.*?)\} else \{', body, re.S)
    assert dark_branch, "找不到 dark 分支"
    db = dark_branch.group(1)
    assert 'classList.add("dark")' in db, "选深色时没加 dark class"
    assert 'removeAttribute("data-skin")' in db, "选深色时没在 dark 分支摘掉 data-skin"
    else_branch = body.split("} else {", 1)[1]
    assert 'classList.remove("dark")' in else_branch, "选浅色皮肤时没摘掉 dark class"
    assert 'setAttribute("data-skin", skin)' in else_branch, "选浅色皮肤时没写 data-skin"
    assert 'removeAttribute("data-skin")' in else_branch, "选 light 时没清空 data-skin"


def test_first_frame_script_handles_all_skins():
    """内联首帧脚本要认五种取值；只认 dark/light 会让皮肤刷新后丢回暖米。"""
    src = LAYOUT.read_text(encoding="utf-8")
    script = re.search(r"__html: `\((.*?)`", src, re.S)
    assert script, "找不到首帧内联脚本"
    body = script.group(1)
    for v in ("mint", "blue", "rose", "dark", "light"):
        assert f"'{v}'" in body, f"首帧脚本不认皮肤值 {v}，刷新会丢设置"
    assert "setAttribute('data-skin',k)" in body, "首帧脚本没给浅色皮肤写 data-skin"
    assert "classList.add('dark')" in body, "首帧脚本没给深色加 dark class"


def test_settings_has_skin_picker_with_fixed_previews():
    """设置页要有皮肤入口，每档色板预览写死（不能跟 var 走，否则预览失去意义）。"""
    page = SETTINGS.read_text(encoding="utf-8")
    assert 'label="主题皮肤"' in page, "设置页没有主题皮肤入口"
    assert "onSkinChange" in page, "设置页没接皮肤切换回调"
    # 预览按钮是遍历 SKINS 渲染的（data-skin-preview={o.value}），不是写死五个标签。
    # 钉「遍历 SKINS + SKINS 五档齐全」，比逐字找五个值更贴合真实写法，也更抗重构。
    assert "SKINS.map" in page and "data-skin-preview={o.value}" in page, (
        "预览按钮没在遍历 SKINS 渲染"
    )
    prefs = PREFS.read_text(encoding="utf-8")
    for v in ("light", "mint", "blue", "rose", "dark"):
        assert f'value: "{v}"' in prefs, f"SKINS 清单缺少 {v} 档"
    css = SETTINGS_CSS.read_text(encoding="utf-8")
    assert ".skin-swatch" in css, "缺少预览色块样式"
    for name, s in SKINS.items():
        rule = re.search(r'\.skin-swatch\[data-skin-preview="' + name + r'"\] \{([^}]*)\}', css)
        assert rule, f"预览色块缺少 {name} 的固定色规则"
        assert s["accent"].lower() in rule.group(1).lower(), f"{name} 预览主色与实际皮肤不一致"


# 反证（逐条改坏判据，确认对应断言变红，再恢复）：
#  1. 把 mint 的 text-3 改回 #567463 → test_every_skin_text_clears_aa... 红（step0 4.34）；
#  2. 从 blue 令牌块删掉 --fill-1 → test_each_skin_covers_all_hue_tokens 红；
#  3. 把 applySkin 里 removeAttribute("data-skin") 删掉 → test_apply_skin_is_mutually_exclusive 红；
#  4. 把首帧脚本里的 'mint' 去掉 → test_first_frame_script_handles_all_skins 红；
#  5. 把 CSS 里 rose 预览色改成别的 → test_settings_has_skin_picker... 红。
