"""二次元专区（2026-12-24）：小草神 / 伊蕾娜 两款独立主题皮肤。

落地范围（仅前端）：
  · 素材：public/themes/{nahida,elaina}/scene.webp（首页满幅场景）与 face.webp（设置页缩略图）
  · 令牌：tokens.css 里 [data-skin=nahida|elaina] 两块（AA 对比度由 test_skins.py 同一套算法钉住）
  · 场景：scenes.css 里满幅 cover + 左侧纸色渐变 + 手机档，且根节点 data-series="anime"
    让原「系列」专属的缩放/滤镜/透明度补丁不再命中
  · 首帧：layout.tsx 内联脚本认 nahida / elaina，写 data-skin 与 data-series="anime"
  · 设置页：三个常驻系列 + 「更多」菜单（第 4 项二次元专区，带「专区」小标与选中圆点）+
    专区里两张 skin-option 卡片（沿用原卡片格式与勾选图标）
  · 海报：sharePoster 的 sceneArtUrl / HomeSnapshot 认识这两款皮肤
  · 动效：Scene.tsx 对二次元皮肤不画水彩系麦穗/花瓣/星光（避免噪点）
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
PUBLIC = ROOT / "frontend" / "public"
PREFS = SRC / "lib" / "consolePrefs.ts"
LAYOUT = SRC / "app" / "layout.tsx"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"
SETTINGS_CSS = SRC / "app" / "styles" / "settings-v2.css"
SCENES_CSS = SRC / "app" / "styles" / "scenes.css"
SCENE = SRC / "components" / "chat" / "Scene.tsx"
POSTER = SRC / "lib" / "sharePoster.ts"
TOKENS = SRC / "app" / "styles" / "tokens.css"


def test_assets_exist_and_are_real_webp():
    for skin in ("nahida", "elaina"):
        for name in ("scene.webp", "side.webp", "face.webp"):
            p = PUBLIC / "themes" / skin / name
            assert p.is_file(), f"缺素材 {p}"
            head = p.read_bytes()[:12]
            assert head[:4] == b"RIFF" and head[8:12] == b"WEBP", f"{p} 不是真正的 WebP"
            assert p.stat().st_size > 8_000, f"{p} 体积过小，像是空图/占位图"


def test_prefs_declares_anime_skins():
    src = PREFS.read_text(encoding="utf-8")
    assert "ANIME_SKINS" in src and "isAnimeSkin" in src
    assert re.search(r'type Skin\s*=\s*[^;]*"nahida"[^;]*"elaina"', src, re.S), "Skin 联合类型缺 nahida/elaina"
    for frag in (
        'value: "nahida", label: "小草神"',
        'value: "elaina", label: "伊蕾娜"',
        'hint: "二次元 · 林间薄荷与暖光"',
        'hint: "二次元 · 奶油纸与灰蓝"',
        'thumb: "/themes/nahida/face.webp"',
        'thumb: "/themes/elaina/face.webp"',
    ):
        assert frag in src, f"ANIME_SKINS 里缺少：{frag}"
    # 原 5 档纸张皮肤必须原样保留（SKINS 仍只列 5 档，专区单列）
    for v in ("light", "mint", "blue", "rose", "dark"):
        assert f'{{ value: "{v}", label:' in src, f"SKINS 清单丢了 {v}"
    # 两款二次元皮肤写 data-skin 的同时把 data-series 收口成 anime
    m = re.search(r"export function applySkin\(skin: Skin\): void \{(.*?)\n\}", src, re.S)
    assert m and 'isAnimeSkin(skin) ? "anime" : storedSeries()' in m.group(1), (
        "applySkin 没把二次元皮肤与 data-series=anime 绑定"
    )


def test_first_frame_script_knows_anime():
    body = LAYOUT.read_text(encoding="utf-8")
    script = re.search(r"__html: `\((.*?)`", body, re.S)
    assert script, "找不到首帧内联脚本"
    js = script.group(1)
    assert "'nahida'" in js and "'elaina'" in js, "首帧脚本不认两款二次元皮肤，刷新会弹回暖米"
    assert "document.documentElement.dataset.series='anime'" in js, (
        "首帧脚本没给二次元皮肤打 data-series=anime（首帧会闪出按系列的缩放/滤镜）"
    )


def test_scenes_css_uses_full_bleed_scene_and_anime_series_guard():
    css = SCENES_CSS.read_text(encoding="utf-8")
    AN = 'html:is([data-skin="nahida"],[data-skin="elaina"])'
    for skin, paper, veil in (("nahida", "#edf8f4", "238,249,245"), ("elaina", "#f8f3ea", "252,247,240")):
        # 变量表：主画 / 侧栏插画 / 全站柔光 wash / 横幅 / 纸雾底色
        assert (
            f"html[data-skin=\"{skin}\"]{{--an-scene:url('/themes/{skin}/scene.webp');"
            f"--an-side:url('/themes/{skin}/side.webp');--an-wash:url('/themes/{skin}/wash.webp');"
            f"--an-banner:url('/themes/{skin}/banner.webp');--an-band:url('/themes/{skin}/band.webp');"
            f"--an-soft:url('/themes/{skin}/soft-character.webp');"
        ) in css, f"{skin} 缺 --an-scene/--an-side/--an-wash/--an-banner/--an-band/--an-soft 变量"
        assert (PUBLIC / "themes" / skin / "wash.webp").is_file(), f"{skin} 缺全站柔光 wash.webp"
        banner = PUBLIC / "themes" / skin / "banner.webp"
        assert banner.is_file(), f"{skin} 缺全站横幅 banner.webp"
        bb = banner.read_bytes()
        assert bb[:4] == b"RIFF" and bb[8:12] == b"WEBP", f"{skin} banner 不是 WebP"
        from PIL import Image as _Img2
        # v6 宽幅横幅 2400×345（右侧完整人物+头顶留白，左侧同色柔化延展，cover 不再裁头顶）
        assert _Img2.open(banner).size == (2400, 600), f"{skin} banner 尺寸应为 2400×600 无缝宽幅头图"
        for extra in ("band.webp", "soft-character.webp"):
            f = PUBLIC / "themes" / skin / extra
            assert f.is_file() and f.read_bytes()[:4] == b"RIFF", f"{skin} 缺 {extra}"
        band_im = _Img2.open(PUBLIC / "themes" / skin / "band.webp")
        assert band_im.mode == "RGBA", f"{skin} band.webp 应是带 alpha 羽化的 RGBA"
        soft_im = _Img2.open(PUBLIC / "themes" / skin / "soft-character.webp")
        assert soft_im.mode == "RGBA", f"{skin} soft-character.webp 应是带 alpha 羽化的 RGBA"
        assert f"html[data-skin={skin}]{{--scene-art:url('/themes/{skin}/scene.webp')}}" in css, (
            f"{skin} 缺 --scene-art 映射"
        )
        assert f"#{paper[1:]}" in css or paper in css or paper.upper() in TOKENS.read_text(encoding="utf-8"), f"{skin} 缺纸色 {paper}"
    # v5 全站纸底：纸底铺到 html/body/.console-scroll，外壳透明（圆角与四周留白无色差）
    assert f"{AN}{{\n  --an-paper:" in css and "--an-artband:clamp(86px,12vh,118px)" in css
    assert f"{AN}{{background-color:var(--step-1)!important}}" in css
    assert f"{AN} body{{background:var(--an-paper)!important}}" in css
    assert f"{AN} .console-scroll{{position:relative;isolation:isolate;background:var(--an-paper)!important}}" in css
    assert f"{AN} .console-shell{{background:transparent!important}}" in css
    # 桌面首页整页一张主画（纸雾渐变在 aurora 之上，主画在最底层），高清主画 2400 宽
    home = re.search(r"html:is\(\[data-skin=\"nahida\"\],\[data-skin=\"elaina\"\]\) \.zs-home\{\n(.*?)\n  \}", css, re.S)
    assert home and "var(--an-scene)" in home.group(1) and "background-size:100% 140px,62% 100%,cover" in home.group(1), (
        "桌面首页缺整页主画铺底（多层纸雾 + var(--an-scene)）"
    )
    from PIL import Image as _Img
    im = _Img.open(PUBLIC / "themes" / "nahida" / "scene.webp")
    assert im.width >= 2300, f"小草神主画需高清重采样（当前仅 {im.width}px 宽）"
    assert (PUBLIC / "themes" / "nahida" / "scene.webp").stat().st_size > 200_000, "高清主画被压糊了"
    # 旧 .zs-scene 半张脸与 ::before 全部隐藏，避免重复人物
    assert f"{AN} .zs-home::before{{display:none!important}}" in css
    assert f"{AN} .zs-scene,\n  {AN} .zs-scroll::after{{display:none!important}}" in css
    # 伊蕾娜桌面：整页柔光 wash + 四边羽化主画出血到右缘（不再是一块矩形海报），头/脸在输入框上方完整露出
    el = re.search(r'html\[data-skin="elaina"\] \.zs-home\{(.*?)\n  \}', css, re.S)
    assert el, "缺伊蕾娜桌面整页融合规则"
    eb = el.group(1)
    assert "url('/themes/elaina/wash.webp')" in eb and "url('/themes/elaina/page.webp')" in eb, (
        "伊蕾娜桌面缺整页 wash 柔光 + 羽化主画 page.webp"
    )
    assert "auto 60%,cover" in eb and "right -10px top 12px,center center" in eb, "伊蕾娜主画没按整页比例贴右出血（wash 须在 page 之下）"
    assert eb.index("url('/themes/elaina/page.webp')") < eb.index("url('/themes/elaina/wash.webp')"), "伊蕾娜主画被 wash 盖住了"
    assert (PUBLIC / "themes" / "elaina" / "page.webp").is_file(), "缺伊蕾娜四边羽化主画 page.webp"
    # 桌面侧栏底部用横幅主画做插画带（完整脸，上下羽化）；只在 ≥1024 生效
    assert (
        f"@media(min-width:1024px){{\n  /* ★ 2026-12-25 v7：右栏在 1024~1279 是 fx.css 的浮层抽屉"
    ) in css, "侧栏插画带必须限定桌面三栏，否则手机抽屉 position:relative 会把内容顶出首屏"
    assert f"{AN} .console-shell aside.side-left{{position:relative;isolation:isolate}}" in css
    assert (
        f"@media(min-width:1280px){{\n  {AN} .console-shell aside.side-right{{position:relative;isolation:isolate}}"
    ) in css, "右栏 1024~1279 是浮层抽屉，只有 ≥1280 才进文档流"
    side_rule = re.search(re.escape(f"{AN} .console-shell aside:is(.side-left,.side-right)::before{{") + r"(.*?)\n  \}", css, re.S)
    assert side_rule and "var(--an-band)" in side_rule.group(1) and "auto 100% no-repeat" in side_rule.group(1), (
        "侧栏插画带应改用带 alpha 羽化的 band.webp（顶部/左右渐隐，不再硬边）"
    )
    assert re.search(r"@media\(max-width:1023px\)\{\n  /\*[^\n]*\*/\n  html:is\(\[data-skin=\"nahida\"\],\[data-skin=\"elaina\"\]\) \.console-shell aside:is\(\.side-left,\.side-right\)\{\n    background:var\(--an-paper\)!important;", css), (
        "手机抽屉/平板图标轨只应换主题纸底，不写定位"
    )
    # 全站通用页头图（2026-12-25 v8）：不再是独立方形横幅卡，改贴右满幅插画 + 左侧标题/按钮；+ 独立页右下整幅主画
    hero_sel = f"{AN} .console-shell:not(:has(.zs-home,.zs-conversation,.library-bar)) > .console-page:has(> .page-enter > .pg-wrap)"
    hero_rule = re.search(re.escape(f"{hero_sel}::before{{") + r"(.*?)\n\}", css, re.S)
    ambient = re.search(re.escape(f"{hero_sel}::after{{") + r"(.*?)\n\}", css, re.S)
    assert hero_rule and "var(--an-banner) right top/auto 100% no-repeat" in hero_rule.group(1) and "mask-composite:intersect" in hero_rule.group(1), (
        "通用页缺整幅头图插画层（var(--an-banner) + 遮罩羽化）"
    )
    assert ambient and "var(--an-wash) center bottom/cover no-repeat" in ambient.group(1), "通用页缺整页水彩氛围底"
    assert (
        "border-radius" not in hero_rule.group(1)
        and "box-shadow" not in hero_rule.group(1)
        and "max-width" not in hero_rule.group(1)
    ), "通用页头图应融入纸底（无边框/圆角/投影/限宽卡片）"
    assert f"{AN}{{\n  --an-hero-h:clamp(180px,23vh,240px);\n  --an-hero-fade:46%;\n}}" in css, "缺二次元头图尺寸变量"
    assert "top:0;right:0;left:24px;bottom:auto;" in hero_rule.group(1), "头图应从侧栏外侧开始，不遮挡左侧对话列表"
    assert "linear-gradient(180deg,#000 0%,#000 62%,rgba(0,0,0,.52) 82%,transparent 100%)" in hero_rule.group(1), (
        "头图顶缘不渐隐，避免顶部横向插画痕迹"
    )
    head_rule = re.search(re.escape(f"{hero_sel} .pg-head{{") + r"(.*?)\n\}", css, re.S)
    assert head_rule and "min-height:calc(var(--an-hero-h) - 36px)" in head_rule.group(1) and "justify-content:flex-start" in head_rule.group(1), (
        "通用页标题应与左侧知穗顶栏对齐（顶部起排），内容列表紧随插画下方"
    )
    assert f"{hero_sel} .pg-head .pg-actions{{\n  margin-left:0;justify-content:flex-start;\n}}" in css, "页头按钮应靠左跟标题一起"
    assert (
        f"{AN} :is(.tb-root,.lib-root,.rem-root,.fw-root,.tour,.lg-stage,.auth-stage,.dg-stage){{\n"
        f"  position:relative;isolation:isolate;background:transparent!important;"
    ) in css, "独立页根容器未透明化"
    ind = re.search(
        re.escape(f"{AN} :is(.tb-root,.lib-root,.rem-root,.fw-root,.tour,.lg-stage,.auth-stage,.dg-stage)::after{{") + r"(.*?)\n\}", css, re.S
    )
    assert ind and "position:fixed;right:-2px;bottom:-2px;width:var(--an-soft-w)" in ind.group(1) and "var(--an-soft)" in ind.group(1), (
        "独立页右下应放带 alpha 羽化的 soft-character.webp（四周渐隐、慢慢浮现）"
    )
    assert "height:auto;aspect-ratio:var(--an-soft-ar)" in ind.group(1) and "mask" not in ind.group(1).lower(), (
        "角落人物应靠素材自身 alpha 羽化，不再用硬边方块 + 短 mask"
    )
    # 对话/资料库去掉重复人物余韵，卡片玻璃化
    assert f"{AN} .zs-thread-landscape::before,\n{AN} .pg-wrap:has(.library-bar)::before{{display:none!important}}" in css
    assert f"{AN} .kbp-main,\n{AN} .kbp-side{{" in css
    # 手机档：首页主画整幅横铺（草神 63vw / 伊蕾娜 70vw，无白边）+ 左侧纸雾托住问候语
    mob = css.split("@media(max-width:740px){", 1)[1]
    assert f"{AN} .zs-scene{{" in mob and mob.index(".zs-scene{") < mob.index("/* ══════════ 特别主题"), "手机档缺 .zs-scene 覆盖"
    assert "display:block!important;position:absolute;inset:0 0 auto 0;height:min(63vw,300px)" in mob
    assert 'html[data-skin="elaina"] .zs-scene{height:min(70vw,330px)}' in mob
    assert "var(--an-scene) center top/100% auto no-repeat!important" in mob
    # 手机通用页头图：页头顶部起排、内容紧随插画，人物靠右并让开标题
    assert f"{AN}{{--an-hero-h:clamp(130px,36vw,175px);--an-hero-fade:42%}}" in mob
    assert "left:0;background-position:right top" in mob
    assert "rgba(var(--an-veil),.98) 0%" in mob, "手机档顶部应盖掉 wash 素材的深色顶边"
    assert "min-height:calc(var(--an-hero-h) - 24px);justify-content:flex-start;" in mob
    assert "padding:8px clamp(96px,32%,160px) 2px 0;gap:6px;" in mob
    assert f"{AN} .zs-home .zs-field{{background:none!important;border:0!important;box-shadow:none!important;padding-left:18px;padding-right:18px;margin:0}}" in mob


def test_settings_has_more_menu_and_anime_zone():
    page = SETTINGS.read_text(encoding="utf-8")
    for frag in (
        "const SERIES_NAMES",
        "const SERIES_MENU",
        "ANIME_SKINS",
        "isAnimeSkin",
        'className={`more${series === "anime" || series === "pet" ? " has-hidden" : ""}`}',
        'aria-label="更多主题系列"',
        'aria-haspopup="menu"',
        'role="menu"',
        "zs-more-menu",
        "二次元插画主题专区",
        'badge">专区</span>',
        "zs-anime-head",
        "二次元专区",
        "ANIME_SKINS.map",
        'data-anime-skin={o.value}',
        'setSeries("anime")',
        'if (!isAnimeSkin(skin)) onSkinChange("nahida")',
    ):
        assert frag in page, f"设置页缺：{frag}"
    # 专区时隐藏原 5 档卡片；普通皮肤时隐藏专区（只允许一个选中项）
    assert re.search(r'series === "anime" \? \(', page), "没有按 series 切换专区/五档卡"
    # 「更多」菜单里三项普通系列 + 一项二次元
    menu = page.split("const SERIES_MENU", 1)[1].split("];", 1)[0]
    for name in ("层次水彩", "淡雅水彩", "写实风景"):
        assert name in menu
    # 进专区不把 anime 写进 zs.series（普通系列存储保持合法值）
    assert 'PLAIN_SERIES.has(next) && !root.hasAttribute("data-special")' in page, "saveScene 没挡 anime / 特别主题写入 zs.series"
    # 动效勾选框在专区里只改 motion
    assert "saveScene(series, e.target.checked)" in page


def test_settings_css_for_more_menu_and_zone():
    css = SETTINGS_CSS.read_text(encoding="utf-8")
    for sel in (
        ".zs-more-wrap",
        ".scene-tabs button.more",
        ".scene-tabs button.more.has-hidden .dot",
        ".scene-tabs button.more[aria-expanded=\"true\"]",
        ".zs-more-menu",
        ".zs-more-menu .it.on",
        ".zs-more-menu .it .badge",
        ".zs-anime",
        ".zs-anime-head",
    ):
        assert sel in css, f"settings-v2.css 缺 {sel}"
    # 圆角只走三档令牌（test_radius_scale 也会全站扫，这里就近钉住新增段）
    seg = css.split("二次元专区（2026-12-24）", 1)[1]
    for m in re.finditer(r"border-radius:\s*([^;]+);", seg):
        for atom in m.group(1).strip().split():
            assert atom in ("var(--r-card)", "var(--r-ctl)", "var(--r-pill)", "0", "50%"), (
                f"新增样式用了非法圆角 {atom}"
            )


def test_scene_canvas_skips_anime_skins():
    src = SCENE.read_text(encoding="utf-8")
    assert 'skinNow === "nahida" || skinNow === "elaina"' in src, "Scene.tsx 没给二次元皮肤关掉水彩动效"
    # 必须在 requestAnimationFrame(tick) 之前就 return，不能先跑起来再清
    seg = src.split("const skinNow = readSkin();", 1)[1]
    assert seg.index("return;") < seg.index("requestAnimationFrame(tick)"), "还在二次元皮肤下启动水彩动画"


def test_poster_supports_anime_skins():
    src = POSTER.read_text(encoding="utf-8")
    assert re.search(r'skin:\s*"light"\s*\|\s*"mint"\s*\|\s*"blue"\s*\|\s*"rose"\s*\|\s*"nahida"\s*\|\s*"elaina"', src), (
        "HomeSnapshot.skin 缺 nahida/elaina"
    )
    assert 'if (s.skin === "nahida" || s.skin === "elaina") return `/themes/${s.skin}/scene.webp`;' in src, (
        "sceneArtUrl 没给二次元皮肤返回专区场景图"
    )
    assert 'skinAttr === "nahida"' in src and 'skinAttr === "elaina"' in src, (
        "collectHomeSnapshot 没采到二次元皮肤"
    )
