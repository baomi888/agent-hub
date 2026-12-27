"""特别主题「五百万」（2026-12-24）：萌宠类别的第 16 款独立主题。

落地范围（仅前端）：
  · 素材：public/themes/wubaiwan/{hero-desktop,hero-mobile,rest,face}.webp（由原画直出）
  · 存储：localStorage.zs.special=wubaiwan；根节点 html[data-special=wubaiwan]
    —— 不写 theme / zs.series / zs.motion，退出或刷新能回到上次普通组合
  · 令牌：tokens.css 的 html[data-special="wubaiwan"] 块（纸 #FCF6EB、卡 #FFFCF6、
    墨 #403329、主按钮 #403329/#FFFDF8、强调文字 #80501F、细线 #E7D9C6）
  · 场景：scenes.css 整页水彩床铺（首页主画 + 左侧镜像 + 床单铺底 + 对话/资料库睡猫）
  · 首帧：layout.tsx 内联脚本认 zs.special，且显式 URL ?theme= 预览优先、不落存储
  · 设置页：更多 → 萌宠专区（五百万卡片 + 恢复上次主题组合）
  · 动效：Scene.tsx 特别态停水彩画布，仅挂 12s 周期的 .zs-ambient（动效关/减弱动效时移除）
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
PUBLIC = ROOT / "frontend" / "public" / "themes" / "wubaiwan"
TOKENS = SRC / "app" / "styles" / "tokens.css"
SCENES = SRC / "app" / "styles" / "scenes.css"
SETTINGS_CSS = SRC / "app" / "styles" / "settings-v2.css"
PREFS = SRC / "lib" / "consolePrefs.ts"
LAYOUT = SRC / "app" / "layout.tsx"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"
SCENE = SRC / "components" / "chat" / "Scene.tsx"
POSTER = SRC / "lib" / "sharePoster.ts"

AA = 4.5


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


def test_original_assets_exported_as_real_webp():
    # 三张原画 + 一张右侧猫脸缩略图；尺寸与体积下限防止空图/占位图
    floors = {
        "hero-desktop.webp": 150_000, "hero-mobile.webp": 120_000,
        "rest.webp": 150_000, "face.webp": 20_000, "bed.webp": 50_000,
    }
    for name, floor in floors.items():
        p = PUBLIC / name
        assert p.is_file(), f"缺原画素材 {p}"
        b = p.read_bytes()
        assert b[:4] == b"RIFF" and b[8:12] == b"WEBP", f"{name} 不是真正的 WebP"
        assert len(b) > floor, f"{name} 体积过小（{len(b)}），像是空图或低清占位"
    # 原画母版（真人/原始图片）不进仓库：public 下只应有 webp
    assert not list(PUBLIC.glob("*.png")), "原始 PNG 不得进入前端资源目录"


def test_tokens_block_and_contrast():
    css = TOKENS.read_text(encoding="utf-8")
    m = re.search(r'html\[data-special="wubaiwan"\] \{([^}]*)\}', css, re.S)
    assert m, 'tokens.css 缺 html[data-special="wubaiwan"] 令牌块'
    block = m.group(1)

    def tok(name: str) -> str:
        mm = re.search(rf"--{name}:\s*(#[0-9A-Fa-f]{{6}})", block)
        assert mm, f"五百万令牌缺 --{name}"
        return mm.group(1)

    steps = [tok(f"step-{i}") for i in (0, 1, 2)]
    assert [s.upper() for s in steps] == ["#F5EDDF", "#FCF6EB", "#FFFCF6"]
    assert tok("ink").upper() == "#403329"
    assert tok("text-2").upper() == "#786653"
    assert tok("text-3").upper() == "#6F5E4B"
    assert tok("solid").upper() == "#403329"
    assert tok("solid-text").upper() == "#FFFDF8"
    assert tok("accent").upper() == "#B98243"
    assert tok("accent-ink").upper() == "#80501F"
    assert tok("line").upper() == "#E7D9C6"
    assert tok("on-accent").upper() != "#FFFDF8", "白字压 #B98243 只有 3.26:1，on-accent 必须用深墨"

    bad = []
    for name in ("ink", "text-2", "text-3", "accent-ink"):
        val = tok(name)
        for paper in steps:
            if _ratio(val, paper) < AA:
                bad.append(f"{name} {val} on {paper} = {_ratio(val, paper):.2f}")
    if _ratio(tok("solid-text"), tok("solid")) < AA:
        bad.append("主按钮字压 #403329 不足 4.5:1")
    if _ratio(tok("on-accent"), tok("accent")) < AA:
        bad.append("on-accent 压 #B98243 不足 4.5:1")
    assert not bad, "五百万令牌对比度不足：\n" + "\n".join(bad)


def test_special_storage_and_state_isolation():
    src = PREFS.read_text(encoding="utf-8")
    assert 'export type SpecialTheme = "wubaiwan"' in src
    assert 'SPECIAL_KEY = "zs.special"' in src
    assert 'label: "五百万"' in src
    assert 'hint: "窗边有只猫，陪你读一会儿。"' in src
    assert 'thumb: "/themes/wubaiwan/face.webp"' in src
    # 特别态只写 zs.special；摘掉 dark/data-skin/data-series，且不写 theme / zs.series
    m = re.search(r"export function applySpecialTheme\(.*?\n\}", src, re.S)
    assert m, "缺 applySpecialTheme"
    body = m.group(0)
    for frag in (
        'el.classList.remove("dark")',
        'el.removeAttribute("data-skin")',
        'el.removeAttribute("data-series")',
        'el.setAttribute("data-special", value)',
        "localStorage.setItem(SPECIAL_KEY, value)",
    ):
        assert frag in body, f"applySpecialTheme 缺 {frag}"
    assert "setItem(THEME_KEY" not in body and 'setItem("zs.series"' not in body, (
        "激活特别主题不许改写原来的 theme / zs.series"
    )
    # 选普通皮肤会退出特别态
    skin = re.search(r"export function applySkin\(skin: Skin\): void \{(.*?)\n\}", src, re.S)
    assert skin and "leaveSpecial();" in skin.group(1), "applySkin 没退出特别态"
    # 恢复上次普通组合
    restore = re.search(r"export function restoreStoredTheme\(.*?\n\}", src, re.S)
    assert restore and "storedSkin()" in restore.group(0) and "applySkin(skin)" in restore.group(0)


def test_first_frame_script_special_and_url_preview_priority():
    js = re.search(r"__html: `\((.*?)`", LAYOUT.read_text(encoding="utf-8"), re.S)
    assert js, "找不到首帧内联脚本"
    body = js.group(1)
    for frag in (
        "'wubaiwan'",
        "localStorage.getItem('zs.special')",
        "root.setAttribute('data-special','wubaiwan')",
        "root.classList.remove('dark')",
        "root.removeAttribute('data-skin')",
        "root.removeAttribute('data-series')",
    ):
        assert frag in body, f"首帧脚本缺：{frag}"
    # 显式合法 URL ?theme= 预览优先于已存的特别主题；且脚本不写 storage（预览不改存储）
    assert "var fOk=!!f&&ok.indexOf(f)>=0" in body
    assert "var special=fOk?f==='wubaiwan':sp==='wubaiwan'" in body
    assert "localStorage.setItem" not in body.split("var p=")[0], "首帧脚本不许写 localStorage"
    # 原有二次元与普通皮肤仍保留
    assert "document.documentElement.dataset.series='anime'" in body
    for skin in ("'mint'", "'blue'", "'rose'", "'nahida'", "'elaina'"):
        assert skin in body


def test_scenes_css_uses_real_wubaiwan_assets_and_warm_gold_only():
    css = SCENES.read_text(encoding="utf-8")
    seg = css.split('html[data-special="wubaiwan"] ::selection', 1)
    assert len(seg) == 2, "scenes.css 缺五百万主题段"
    wbw = seg[1]
    # v6：角落/侧栏改用带 alpha 羽化的 soft-* / band-* 素材；hero-desktop 仅作源图不再直接引用
    for name in (
        "hero-mobile.webp", "hero-mirror.webp", "room.webp", "console-hero.webp",
        "rest.webp", "band-rest.webp", "band-sit.webp", "soft-rest.webp", "soft-sit.webp",
    ):
        assert f"/themes/wubaiwan/{name}" in wbw, f"五百万 CSS 没引用 {name}"
    # v7：整页卧室底图 room.webp 与镜像晨光 hero-mirror.webp 必须真的存在（首页不再露纸底靠它们）
    for name in ("room.webp", "hero-mirror.webp", "bed.webp"):
        f = PUBLIC / name
        assert f.is_file() and f.read_bytes()[:4] == b"RIFF", f"五百万缺素材 {name}"
    from PIL import Image as _ImgW
    assert _ImgW.open(PUBLIC / "hero-mirror.webp").size == (1672, 941), "镜像晨光应是主画水平翻转（1672×941）"
    assert _ImgW.open(PUBLIC / "room.webp").size[0] >= 1600, "整页卧室底图分辨率偏低"
    from PIL import Image as _ImgW
    for name, mode in (
        ("band-rest.webp", "RGBA"), ("band-sit.webp", "RGBA"),
        ("soft-rest.webp", "RGBA"), ("soft-sit.webp", "RGBA"),
    ):
        f = PUBLIC / name
        assert f.is_file() and f.read_bytes()[:4] == b"RIFF" and _ImgW.open(f).mode == mode, f"五百万缺羽化素材 {name}"
    assert _ImgW.open(PUBLIC / "banner.webp").size == (2400, 345), (
        "五百万横幅应为 2400×345 宽幅（右侧整猫+耳+头顶留白）"
    )
    assert _ImgW.open(PUBLIC / "console-hero.webp").size == (2400, 900), (
        "五百万通用页整幅头图应为 2400×900（左侧晨光墙 + 右侧整猫）"
    )
    _hero_arr = __import__("numpy").asarray(_ImgW.open(PUBLIC / "console-hero.webp").convert("RGB"))
    assert _hero_arr[0, :1200].astype(int).max() <= 254 and abs(int(_hero_arr[0, 0, 0]) - 251) <= 2, (
        "头图顶缘/左缘应与纸底 #FBE8CE 同色，避免顶部横线与竖向插画接缝"
    )
    # v7：整页卧室底图（晨光 + 蓝花被褥）铺满视口，首页比侧栏/主画的地方看到的都是画而不是白纸
    room = re.search(r'html\[data-special="wubaiwan"\] \.console-scroll:has\(\.zs-home\)::before\{([^}]*)\}', wbw, re.S)
    assert room and "/themes/wubaiwan/room.webp" in room.group(1) and "/ cover" in room.group(1), (
        "首页缺整页卧室底图（侧栏四周/主画边缘会重新露出白纸）"
    )
    assert "312.5%" not in wbw, "床铺底纹不许再靠 hero-mobile 放大 312.5%"
    # 右侧睡猫在 <1600px 隐藏（右栏收起后不再露出半只猫）
    assert re.search(
        r"@media\(max-width:1599px\)\{\s*html\[data-special=\"wubaiwan\"\] "
        r"\.pg-wrap:has\(\.library-bar\)::before\{display:none\}",
        wbw,
    )
    # 资料库卡片用暖色渐变玻璃 + 柔和阴影消除与底色的硬切
    assert "linear-gradient(180deg,rgba(255,253,248,.97) 0%,rgba(253,248,239,.93) 100%)" in wbw
    # 「继续学习」两张课程卡改为比纸底稍重的淡黄卡面（对齐海洋灯塔参考的浅蓝卡）
    assert "background:linear-gradient(160deg,#FAF0DC 0%,#F3E4CB 100%)" in wbw
    # 全站纸底：v7 与主画晨光同色（实测主画纯光区 #FCE9CF），纸与画之间不再有台阶/白边
    assert ("radial-gradient(1100px 780px at 96% -12%,#FCE5C5 0%" in wbw
            and "linear-gradient(180deg,#FCEAD2 0%,#FBE8CE 56%,#F7E2C5 100%)" in wbw)
    assert 'html[data-special="wubaiwan"]{background-color:#FBE8CE!important}' in wbw
    # 侧栏面板去掉 inset 白色高光描边（那圈 1px 白线就是“白边”的主要来源），main 的 inset 暗影也撤掉
    assert "inset 0 1px 0 rgba(255,255,255,.42)" not in wbw
    assert 'html[data-special="wubaiwan"] .console-shell main.workbench-main{box-shadow:none!important}' in wbw
    assert (
        'html[data-special="wubaiwan"] .console-page,\n'
        '  html[data-special="wubaiwan"] .workbench-main{background:transparent!important}'
    ) in wbw
    # 所有页面外壳透明、纸底统一在 html/body/.console-scroll
    assert (
        'html[data-special="wubaiwan"] .console-shell{' in wbw
        and 'html[data-special="wubaiwan"] body,\nhtml[data-special="wubaiwan"] '
            '.console-scroll{background:var(--wbw-paper)!important}' in wbw
    )
    assert (
        'html[data-special="wubaiwan"] '
        ':is(.tb-root,.lib-root,.rem-root,.fw-root,.tour,.lg-stage,.auth-stage,.dg-stage){\n'
        '  position:relative;isolation:isolate;background:transparent!important;'
    ) in wbw, "独立页根容器未透明化（论坛/资料库/模板/登录…）"
    # v5 全站横幅 + 侧栏插画带限定桌面三栏（手机抽屉不写 position:relative，否则整页被顶出首屏）
    banner = PUBLIC / "banner.webp"
    assert banner.is_file() and banner.read_bytes()[:4] == b"RIFF", "缺横幅素材 banner.webp"
    assert "/themes/wubaiwan/console-hero.webp" in wbw
    # v9：通用页整页铺卧室底 + 整幅窗边猫头图（左侧晨光墙延续到页面中部），左侧标题/按钮
    hero_sel = (
        'html[data-special="wubaiwan"] .console-shell'
        ':not(:has(.zs-home,.zs-conversation,.library-bar)) '
        '> .console-page:has(> .page-enter > .pg-wrap)'
    )
    assert f"{hero_sel}::before{{" in wbw, "通用控制台页缺整幅头图插画层"
    hero = re.search(re.escape(f"{hero_sel}::before{{") + r"(.*?)\n\}", wbw, re.S)
    ambient = re.search(re.escape(f"{hero_sel}::after{{") + r"(.*?)\n\}", wbw, re.S)
    assert (
        "linear-gradient(180deg,rgba(254,243,228,.88) 0%,rgba(252,239,221,.82) 55%,"
        "rgba(250,234,212,.86) 100%)!important"
    ) in wbw, (
        "侧栏应有足够实度，不能在暖底上淡到看不见左边对话列表"
    )
    assert "border:1px solid rgba(214,183,146,.52)!important" in wbw, "侧栏右缘应有清晰但柔和的分界线"
    assert hero and "url('/themes/wubaiwan/console-hero.webp') right top/auto 100% no-repeat" in hero.group(1), (
        "头图应是整幅窗边猫（自带左侧晨光墙），不再是一小块贴右横幅"
    )
    assert ambient and "url('/themes/wubaiwan/room.webp') center bottom / cover no-repeat" in ambient.group(1), (
        "通用页应铺整页卧室底，和首页融成同一间屋子"
    )
    assert (
        "border-radius" not in hero.group(1)
        and "box-shadow" not in hero.group(1)
        and "max-width" not in hero.group(1)
        and "mask-composite:intersect" in hero.group(1)
    ), "头图应是融入卧室底的羽化插画（无边框/圆角/投影/限宽，靠遮罩羽化）"
    assert "--wbw-hero-h:clamp(180px,23vh,240px)" in wbw and "--wbw-hero-fade:48%" in wbw, "缺五百万整幅头图尺寸变量"
    assert "top:0;right:0;left:24px;bottom:auto;" in hero.group(1), "头图应从侧栏外侧 24px 才开始，不遮挡左侧对话列表"
    assert "linear-gradient(180deg,#000 0%,#000 62%,rgba(0,0,0,.52) 82%,transparent 100%)" in hero.group(1), (
        "头图顶缘不应渐隐，避免顶部出现横向色阶/插画痕迹"
    )
    head_rule = re.search(re.escape(f"{hero_sel} .pg-head{{") + r"(.*?)\n\}", wbw, re.S)
    assert head_rule and (
        "min-height:calc(var(--wbw-hero-h) - 36px)" in head_rule.group(1)
        and "justify-content:flex-start" in head_rule.group(1)
    ), (
        "通用页标题应与左侧知穗顶栏对齐（顶部起排），内容列表紧随插画下方"
    )
    assert (
        f"{hero_sel} .pg-head .pg-actions{{\n"
        "  margin-left:0;justify-content:flex-start;\n}"
    ) in wbw, "页头按钮应靠左跟标题一起"
    assert "--wbw-hero-h:clamp(130px,36vw,175px);--wbw-hero-fade:36%" in wbw, (
        "手机通用页头图高度应让内容紧随插画"
    )
    assert "min-height:calc(var(--wbw-hero-h) - 24px);justify-content:flex-start;" in wbw, "手机页头也应顶部起排"
    assert "padding:8px clamp(96px,32%,160px) 2px 0;gap:6px;" in wbw, "手机页头右侧应让开猫插画"
    assert "linear-gradient(180deg,rgba(252,234,210,.94) 0%" in wbw, (
        "手机主页顶部应有与知穗顶栏同色的淡黄，延续到猫耳上方"
    )
    # v6 侧栏底部插画带 & 独立页角落改用带 alpha 羽化的素材（不再 CSS mask 硬边）
    assert "background:url('/themes/wubaiwan/band-rest.webp') center bottom/100% auto no-repeat" in wbw
    assert "background-image:url('/themes/wubaiwan/band-sit.webp')" in wbw
    assert "background:url('/themes/wubaiwan/soft-rest.webp') right bottom/100% 100% no-repeat" in wbw
    assert "background:url('/themes/wubaiwan/soft-sit.webp') left bottom/100% 100% no-repeat" in wbw
    assert "height:auto;aspect-ratio:880/563" in wbw and "height:auto;aspect-ratio:880/595" in wbw
    assert "mask-image" not in wbw.split("@media(min-width:1024px){", 1)[1].split("/* 通用控制台页", 1)[0], (
        "侧栏插画带不应再用 mask-image（羽化在素材 alpha 中）"
    )
    assert (
        '@media(min-width:1024px){\n  /* ★ 2026-12-25 v7：右栏在 1024~1279 仍是 fx.css 的浮层抽屉'
    ) in wbw, "侧栏插画带必须只在桌面三栏生效"
    assert 'html[data-special="wubaiwan"] .console-shell aside.side-left{position:relative;isolation:isolate}' in wbw
    assert (
        '@media(min-width:1280px){\n'
        '  html[data-special="wubaiwan"] .console-shell aside.side-right'
        '{position:relative;isolation:isolate}'
    ) in wbw, (
        "右栏 1024~1279 是浮层抽屉，只有 ≥1280 才进文档流（否则首页被挤窄、右侧空一条）"
    )
    # ★ 2026-12-26：抽屉/面板 overlay 态 portal 到 .drawer-layer，纸底规则前缀扩展两处宿主
    assert (
        '@media(max-width:1023px){\n'
        '  /* ★ 2026-12-26：抽屉/面板 overlay 态已 portal 到 .drawer-layer，前缀扩展两处宿主通用 */\n'
        '  html[data-special="wubaiwan"] :is(.console-shell, .drawer-layer) '
        'aside:is(.side-left,.side-right){\n'
        '    background:var(--wbw-paper)!important;'
    ) in wbw, "手机抽屉/平板图标轨只应换纸底（宿主含 .drawer-layer）"
    # 手机首页不再被实色 #FCF6EB 盖住床单底纹
    assert 'html[data-special="wubaiwan"] .zs-home{background:transparent!important}' in wbw
    # 详情面板独立纸卡明确描边，上方课程卡区透明，不再和详情连成一片
    assert (
        'html[data-special="wubaiwan"] .kbp-main{' in wbw
        and "border:1px solid rgba(223,204,178,.82)!important" in wbw
    )
    assert re.search(
        r"html\[data-special=\"wubaiwan\"\] \.zs-library-layout "
        r"\.kbp-side\{\s*background:transparent!important",
        wbw,
    )
    assert "/__wbw/" not in wbw and "/__wbw/" not in css, "残留了效果图阶段的调试路由"
    assert "hero-mobile.png" not in wbw and "rest.png" not in wbw, "引用了原始 PNG，应走导出的 webp"
    # 用户明确要求：对话/资料库背景的冷蓝渐变换成淡金色，不再有冷蓝 rgb
    for blue in ("198,208,232", "203,217,232", "203, 217, 232", "198, 208, 232"):
        assert blue not in wbw, f"五百万段仍残留冷蓝渐变 {blue}"
    assert "rgba(250,226,182" in wbw or "rgba(252,234,196" in wbw, "缺淡金色径向渐变"
    # 手机档恢复 ::after 左右渐隐（桌面段用 !important 移除过）
    mob = wbw.split("@media(max-width:740px){", 1)[1]
    assert "html[data-special=\"wubaiwan\"] .zs-scene::after" in mob
    # 主画与镜像层同一张原画、同一高度变量；高度跟随视口（42vh，保证任何宽屏猫脸完整露出在输入框上方）
    assert "--wbw-h:clamp(300px,42vh,640px)" in wbw and "--wbw-r:12px" in wbw
    assert "--wbw-w:calc(var(--wbw-h) * 1672 / 941)" in wbw
    # v7：左侧镜像晨光改成整页层（hero-mirror.webp），只取原画左侧无猫晨光段（≤0.45 画宽，
    # 遮罩止于 1.45w / 1.55w），超宽屏也不会冒出第二只猫；右缘按 --wbw-rs（右栏占位）对齐
    assert "hero-mirror.webp') right calc(var(--wbw-rs) + var(--wbw-r) + var(--wbw-w)) top" in wbw
    assert "var(--wbw-w) * 1.45" in wbw and "var(--wbw-w) * 1.55" in wbw
    assert "--wbw-rs:0px" in wbw and "--wbw-rs:272px" in wbw and "--wbw-rs:300px" in wbw
    assert "html[data-special=\"wubaiwan\"] .zs-home::after{content:none!important;display:none!important}" in wbw, (
        "旧的在 .zs-home 里的镜像层要关掉，否则与整页镜像叠出重影"
    )
    assert "scaleX(-1)" not in wbw, "镜像改走预翻转素材 hero-mirror.webp，CSS 不再做 scaleX 翻转"
    # 圆角走三档令牌（test_radius_scale 也会全站扫一遍，这里就近钉住新段没有 20px 字面量）
    assert "border-radius:20px" not in wbw


def test_settings_has_pet_zone_and_restore_action():
    page = SETTINGS.read_text(encoding="utf-8")
    for frag in (
        "SPECIAL_THEMES",
        "applySpecialTheme",
        "readSpecial",
        "restoreStoredTheme",
        'series === "pet"',
        "萌宠专区",
        "特别主题 · 窗边有只猫",
        ">萌宠</b>",
        "萌宠",
        "恢复上次主题组合",
        "data-special-thumb={o.value}",
        "aria-pressed={special === o.value}",
    ):
        assert frag in page, f"设置页缺：{frag}"
    # 只允许一个选中项：萌宠专区时原 5 档纸张卡不渲染，二选一分支
    assert re.search(r'series === "anime" \? \(', page)
    assert re.search(r'\) : series === "pet" \? \(', page)
    # 普通系列白名单才写 zs.series；特别态（data-special 存在）绝不写 data-series
    assert 'const PLAIN_SERIES = new Set(["layer", "wash", "real"])' in page
    assert 'PLAIN_SERIES.has(next) && !root.hasAttribute("data-special")' in page
    css = SETTINGS_CSS.read_text(encoding="utf-8")
    assert ".zs-special-restore" in css and ".zs-pet .scene-thumb" in css


def test_scene_stops_canvas_and_mounts_ambient_only_when_allowed():
    src = SCENE.read_text(encoding="utf-8")
    assert 'root.getAttribute("data-special")==="wubaiwan"' in src, "Scene.tsx 没在五百万态停掉 canvas 动画"
    seg = src.split("function update(){", 1)[1]
    assert seg.index("data-special") < seg.index("requestAnimationFrame(tick)"), "还没停动画就先启动了 rAF"
    # ambient 层：仅 特别主题 + motion 未关 + 未 requested reduced motion
    assert 'r.getAttribute("data-special") === "wubaiwan"' in src
    assert 'r.dataset.motion !== "off"' in src
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in src
    assert '{ambient && <div className="zs-ambient" aria-hidden="true" />}' in src, "ambient 层不是条件挂载"
    css = SCENES.read_text(encoding="utf-8")
    anim = re.search(r"\.zs-scene \.zs-ambient\{(.*?)\}", css, re.S)
    assert anim, "缺 .zs-ambient 样式"
    assert "pointer-events:none" in anim.group(1) and "12s" in anim.group(1)
    kf = re.search(r"@keyframes wbw-glow\{(.*?)\n\}", css, re.S)
    assert kf, "缺 wbw-glow 关键帧"
    ops = [float(x) for x in re.findall(r"opacity:\s*([0-9]*\.?[0-9]+)", kf.group(0))]
    assert ops and max(ops) - min(ops) <= 0.04 + 1e-9, f"光影透明度差超过 0.04：{ops}"
    assert "prefers-reduced-motion:reduce" in css.split("@keyframes wbw-glow", 1)[1].split("}", 1)[1]


def test_poster_knows_special_theme():
    src = POSTER.read_text(encoding="utf-8")
    assert 'special?: "wubaiwan" | null' in src
    assert 'if (s.special === "wubaiwan") return "/themes/wubaiwan/hero-mobile.webp";' in src
    assert 'root?.getAttribute("data-special") === "wubaiwan"' in src
