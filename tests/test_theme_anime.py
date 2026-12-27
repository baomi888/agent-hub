"""二次元专区（2026-12-24 首版两款；2026-12-25 扩到七款）：小草神 / 伊蕾娜 / 初音未来 /
魔法少女小圆 / 孤独摇滚 / 柠檬树下 / 海底午后。

落地范围（仅前端）：
  · 素材：public/themes/{skin}/ 七件套（scene / wash / face / side / banner / band / soft-character）
  · 令牌：tokens.css 里 [data-skin=<skin>] 七块（AA 对比度由 test_skins.py 同一套算法钉住）
  · 场景：scenes.css 统一走 html[data-series="anime"]（不再只认 nahida/elaina 两款）——
    满幅 cover + 左侧纸色渐变 + 手机档，各皮肤只在变量行里提供 --an-* 与 --an-scene-pos
  · 首帧：layout.tsx 内联脚本认七款，写 data-skin 与 data-series="anime"
  · 设置页：所有二次元皮肤都由 ANIME_SKINS 驱动（名称 / 提示 / 缩略图 / data-anime-skin）
  · 海报：sharePoster 的 sceneArtUrl / HomeSnapshot 认全部二次元皮肤，并带七套纸色 / 墨色
  · 动效：Scene.tsx 对二次元皮肤不画水彩粒子；新 5 款另挂 .zs-anime-fx 轻量环境动效层
    （低透明度、长周期、只动 transform/opacity；关「首页动效」或减弱动效时隐藏）
  · 与「纸张 × 系列」正交：applySkin 同时把 data-series 收口成 anime
"""

from __future__ import annotations

import hashlib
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

ANIME = {
    "nahida": {"label": "小草神", "hint": "二次元 · 林间薄荷与暖光"},
    "elaina": {"label": "伊蕾娜", "hint": "二次元 · 奶油纸与灰蓝"},
    "miku": {"label": "初音未来", "hint": "二次元 · 晴空青与雪白", "artist": "シャオ"},
    "madoka": {"label": "魔法少女小圆", "hint": "二次元 · 星夜羽与蔷薇粉", "artist": "鵺こころ（nueco）"},
    "bocchi": {"label": "孤独摇滚", "hint": "二次元 · 夕阳电车与暖红", "artist": "中柴"},
    "lemon": {"label": "柠檬树下", "hint": "二次元 · 柠檬黄与叶影绿", "artist": "Ashima"},
    "seabed": {"label": "海底午后", "hint": "二次元 · 靛蓝海水与橘色晚霞", "artist": "いちご"},
}
NEW_SKINS = ("miku", "madoka", "bocchi", "lemon", "seabed")
# 五张原画的像素宽高比（2520×1280 / 2270×1280 / 3640×2048 / 1500×792 / 1810×1280）
_ART_SRC_AR = {
    "miku": 2520 / 1280, "madoka": 2270 / 1280, "bocchi": 3640 / 2048,
    "lemon": 1500 / 792, "seabed": 1810 / 1280,
}
AN = "html[data-series=anime]"
_ASSETS = ("scene.webp", "wash.webp", "face.webp", "side.webp", "banner.webp", "band.webp", "soft-character.webp")


def _webp_ok(p: Path) -> bool:
    head = p.read_bytes()[:12]
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def test_assets_exist_and_are_real_webp():
    from PIL import Image

    digests = set()
    for skin in ANIME:
        for name in _ASSETS:
            p = PUBLIC / "themes" / skin / name
            assert p.is_file(), f"缺素材 {p}"
            assert _webp_ok(p), f"{p} 不是真正的 WebP"
            assert p.stat().st_size > 8_000, f"{p} 体积过小，像是空图/占位图"
        # 七张主画必须各不相同（防止复制同一张糊弄过存在性检查）
        raw = (PUBLIC / "themes" / skin / "scene.webp").read_bytes()
        digests.add(hashlib.md5(raw).hexdigest())
    assert len(digests) == len(ANIME), "七套主题的 scene.webp 有重复文件"

    # 新 5 款的主画规格：2400×1500，够清晰且尺寸一致（桌面 cover / 手机 63vw 正好整幅）
    for skin in NEW_SKINS:
        im = Image.open(PUBLIC / "themes" / skin / "scene.webp")
        assert im.size == (2400, 1500), f"{skin} scene 应为 2400×1500，实际 {im.size}"
        face = Image.open(PUBLIC / "themes" / skin / "face.webp")
        assert face.size == (1200, 400), f"{skin} face 缩略图应为 1200×400（3:1）"
        # 宽幅横幅：2400×600 RGBA，顶缘 / 左缘 alpha=0，融入页面不出现矩形接缝
        bp = PUBLIC / "themes" / skin / "banner.webp"
        bim = Image.open(bp)
        assert bim.size == (2400, 600) and bim.mode == "RGBA", f"{skin} banner 需 2400×600 RGBA"
        a = bim.getchannel("A")
        assert a.crop((0, 0, 2400, 1)).getextrema()[1] == 0, f"{skin} banner 顶缘应完全透明（无横线）"
        assert a.crop((0, 0, 1, 600)).getextrema()[1] == 0, f"{skin} banner 左缘应完全透明（无竖缝）"
        # 侧栏底部插画带 / 角落人物都要带 alpha 羽化
        for extra in ("band.webp", "soft-character.webp"):
            im2 = Image.open(PUBLIC / "themes" / skin / extra)
            assert im2.mode == "RGBA", f"{skin} {extra} 应是带 alpha 羽化的 RGBA"
            ext = im2.getchannel("A").getextrema()
            assert ext[0] == 0 and ext[1] > 180, f"{skin} {extra} alpha 应四周渐隐、中间渐显，实际 {ext}"

        # 完整原画 art.webp（2026-12-26 首页主画）：RGBA、边缘透明收口、中间完整保留原画
        ap = PUBLIC / "themes" / skin / "art.webp"
        assert _webp_ok(ap), f"{skin} art.webp 不是 WebP"
        art = Image.open(ap)
        assert art.mode == "RGBA", f"{skin} art.webp 需 RGBA（边缘透明过渡才能融进 wash）"
        aa = art.getchannel("A")
        w, h = art.size
        # 四条外缘必须完全透明 → 放在 wash 上不会出现矩形硬边
        for box in ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h)):
            assert aa.crop(box).getextrema()[1] == 0, f"{skin} art.webp 外缘未完全透明（{box}）"
        # 几乎整幅可见：不透明主体面积占比要够高（只允许最外 4.5% 渐隐），且原图比例不得被拉伸/裁方
        a_px = aa.load()
        step = max(1, min(w, h) // 120)
        total = opaque = 0
        for yy in range(0, h, step):
            for xx in range(0, w, step):
                total += 1
                if a_px[xx, yy] >= 245:
                    opaque += 1
        frac = opaque / total
        assert frac > 0.78, f"{skin} art.webp 不透明主体只占 {frac:.2%}，完整插画被裁/羽化过多"
        src_ar = _ART_SRC_AR[skin]
        assert abs((w / h) - src_ar) < 0.01, f"{skin} art.webp 比例 {w}/{h} 与原画 {src_ar:.4f} 不符（被裁切或拉伸）"


def test_new_anime_home_uses_panoramic_scene_hero():
    """2026-12-26：新 5 款首页改为「整页纸张底 + 满幅环境 wash + 右侧 65% 主画（art.webp）+ 左缘渐隐」。
    守卫：①每款声明 --an-art；②首页底是纸张色（不再整页铺 wash/scene）；
    ③主画挂在 .zs-home .zs-scene::before（右对齐 65% 宽、cover、左缘渐隐），且不被 display:none 关掉；
    ④.scene 绝对定位定高 var(--an-hero-h)（clamp 255..490），底部渐隐；
    ⑤旧通用 .zs-home::before/::after 与 .zs-center::after 全关掉，避免两套主画叠加；
    ⑥手机档主画重新定宽/改渐变，不沿用桌面 65%。"""
    css = SCENES_CSS.read_text(encoding="utf-8")
    s5 = (
        "html[data-series=anime]:is([data-skin=miku],[data-skin=madoka],"
        "[data-skin=bocchi],[data-skin=lemon],[data-skin=seabed])"
    )

    def block(sel: str, nth: int = 0) -> str:
        """按精确选择器取规则块（花括号平衡；CSS 里没有嵌套规则声明）。"""
        hits = list(re.finditer(re.escape(sel) + r"\s*\{", css))
        assert len(hits) > nth, f"找不到规则 {sel} 第 {nth} 个（实现与测试脱节）"
        i = hits[nth].end()
        depth = 1
        while depth:
            c = css[i]
            depth += (c == "{") - (c == "}")
            i += 1
        return css[hits[nth].end(): i - 1]

    for skin in NEW_SKINS:
        var = re.search(rf'html\[data-skin="{skin}"\]\{{([^}}]*)\}}', css).group(1)
        assert f"--an-art:url('/themes/{skin}/art.webp')" in var, f"{skin} 缺 --an-art 完整原画变量"

    # 首页底色：只用纸张令牌，整页 wash 铺底会盖住右侧主画
    home_blocks = [
        d for sel, d in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if sel.strip() == s5 + " .zs-home"
    ]
    assert len(home_blocks) >= 2, "缺新 5 款 .zs-home 的高度变量块或底色块"
    assert "--an-hero-h:clamp(255px,min(40cqi,42dvh),490px)" in home_blocks[0], (
        "首屏主画高度应随视口自适应 clamp(255px,min(40cqi,42dvh),490px)"
    )
    assert "background:var(--step-1)!important" in home_blocks[1], "首页底色应为纸张色 var(--step-1)"
    assert "--an-artband:0px" in block(s5), "新 5 款不再用底部 artband 插画带（应归零）"

    # 主画层：右 65% 宽、右对齐、cover、左缘渐隐；必须可见
    before = block(s5 + " .zs-home .zs-scene::before")
    assert 'content:""' in before, "主画伪元素没有 content"
    assert "position:absolute" in before and "inset:0 0 0 auto" in before, "主画应贴右铺开（inset:0 0 0 auto）"
    assert "width:65%" in before, "桌面主画宽应为 65%（手机档另设）"
    assert "background:var(--an-art) var(--an-scene-pos)/cover no-repeat!important" in before, (
        "主画层必须用 --an-art + --an-scene-pos + cover"
    )
    assert "mask-image:linear-gradient(90deg,transparent,#000 36%)!important" in before, (
        "主画左缘缺渐隐（会看到硬边）"
    )
    assert "display:none" not in before, "主画伪元素被关掉了（首页只剩底色）"

    # 场景层：铺满宽、定高 var(--an-hero-h)、wash 底 + 左侧纸雾、底部渐隐
    scene = block(s5 + " .zs-home .zs-scene")
    for token in (
        "display:block!important", "position:absolute", "inset:0 0 auto",
        "height:var(--an-hero-h)", "z-index:-1",
    ):
        assert token in scene, f"首页 .zs-scene 缺 {token}（主画层定位/层级依赖它）"
    assert "var(--an-wash) center/cover no-repeat" in scene, "场景底色应为 wash（环境），不是被裁切的 scene"
    assert "var(--an-art)" not in scene, "art 应只在 ::before 里，避免同一张画铺两层"
    assert "mask-image:linear-gradient(black 68%,transparent)!important" in scene, "场景层底部渐隐被改动了"

    # 旧通用主画层与新层不能同时出现（两套主画叠在一起会重影）
    assert re.search(
        re.escape(s5) + r" \.zs-home::before,\s*" + re.escape(s5) + r" \.zs-home::after\s*\{display:none!important\}",
        css,
    ), "新 5 款的 .zs-home::before/::after 必须 display:none!important"
    assert re.search(
        re.escape(s5) + r" \.zs-home \.zs-center::after\s*\{display:none!important\}", css
    ), "新 5 款要关掉通用 .zs-center::after 插画带"
    assert "var(--an-art) right 30px center/contain no-repeat" not in css, "旧版 contain 主画规则残留"

    # 页面底部 wash 余光：.zs-scroll::after 改回 wash 铺底，不再铺 scene
    scroll_after = block(s5 + " .zs-home .zs-scroll::after")
    assert "background:var(--an-wash) center bottom/cover no-repeat" in scroll_after and "opacity:.26" in scroll_after

    # 手机档：主画重定宽（68% / madoka,bocchi,seabed 80% / seabed 78%），场景层 clamp 高度
    assert s5 + " .zs-home .zs-scene {height:clamp(210px,60vw,315px)}" in css, "手机档主画高度丢了"
    assert (
        s5 + " .zs-home .zs-scene::before {width:68%;"
        "mask-image:linear-gradient(90deg,transparent,black 43%)!important}"
    ) in css, (
        "手机档主画宽度/渐隐被改坏"
    )
    assert (
        "html[data-series=anime][data-skin=seabed] .zs-home .zs-scene::before {width:78%;" in css
    ), "海底午后手机主画宽 78%"
    # 通用旧规则 html[data-series=anime] .zs-scene::before 仍服务老两款，但新 5 款必须被上方更具体的选择器覆盖
    assert s5 + " .zs-home .zs-scene::before" in css and css.index(s5 + " .zs-home .zs-scene::before") > css.index(
        "html[data-series=anime] .zs-scene::before"
    ), "新 5 款的主画覆盖规则必须排在通用二次元规则之后（层叠顺序）"


def test_prefs_declares_all_anime_skins():
    src = PREFS.read_text(encoding="utf-8")
    assert "ANIME_SKINS" in src and "isAnimeSkin" in src
    union = re.search(r"export type Skin\s*=\s*(.*?);", src, re.S)
    assert union, "找不到 Skin 联合类型"
    for skin in ANIME:
        assert f'"{skin}"' in union.group(1), f"Skin 联合类型缺 {skin}"
    for skin, info in ANIME.items():
        for frag in (
            f'value: "{skin}", label: "{info["label"]}"',
            f'hint: "{info["hint"]}"',
            f'thumb: "/themes/{skin}/face.webp"',
        ):
            assert frag in src, f"ANIME_SKINS 里缺少：{frag}"
        assert (PUBLIC / "themes" / skin / "face.webp").is_file(), f"{skin} 缩略图文件不存在"
    # 原 5 档纸张皮肤必须原样保留（SKINS 仍只列 5 档，专区单列）
    for v in ("light", "mint", "blue", "rose", "dark"):
        assert f'{{ value: "{v}", label:' in src, f"SKINS 清单丢了 {v}"
    # 二次元皮肤写 data-skin 的同时把 data-series 收口成 anime
    m = re.search(r"export function applySkin\(skin: Skin\): void \{(.*?)\n\}", src, re.S)
    assert m and 'isAnimeSkin(skin) ? "anime" : storedSeries()' in m.group(1), (
        "applySkin 没把二次元皮肤与 data-series=anime 绑定"
    )
    # isAnimeSkin 必须由 ANIME_SKINS 派生（加新皮肤只改一处清单），不能退回写死两款
    assert "const ANIME_VALUES: string[] = ANIME_SKINS.map((o) => o.value)" in src, (
        "isAnimeSkin 没从 ANIME_SKINS 派生，新增皮肤会被判成非二次元"
    )
    assert 'skin === "nahida" || skin === "elaina"' not in src, "isAnimeSkin 仍是写死的两款旧实现"


def test_first_frame_script_knows_all_anime_skins():
    body = LAYOUT.read_text(encoding="utf-8")
    script = re.search(r"__html: `\((.*?)`", body, re.S)
    assert script, "找不到首帧内联脚本"
    js = script.group(1)
    ok = re.search(r"var ok=\[(.*?)\];", js)
    assert ok and "wubaiwan" in ok.group(1), "首帧脚本缺合法主题白名单"
    for skin in ANIME:
        assert f"'{skin}'" in js, f"首帧脚本不认二次元皮肤 {skin}"
        assert f"'{skin}'" in ok.group(1), f"URL 预览白名单 ok[] 缺 {skin}"
    assert "document.documentElement.dataset.series='anime'" in js, (
        "首帧脚本没给二次元皮肤打 data-series=anime（首帧会闪出按系列的缩放/滤镜）"
    )
    m = re.search(r"else if\(\[([^\]]+)\]\.indexOf\(k\)>=0\)\{", js)
    assert m, "首帧脚本的二次元分支没按清单判断"
    for skin in ANIME:
        assert f"'{skin}'" in m.group(1), f"首帧二次元分支缺 {skin}"


def test_scenes_css_uses_full_bleed_scene_and_anime_series_guard():
    css = SCENES_CSS.read_text(encoding="utf-8")
    # 统一选择器：不再为 nahida / elaina 两款单独写一份（否则新皮肤吃不到全站规则）
    assert 'html:is([data-skin="nahida"],[data-skin="elaina"])' not in css, (
        "scenes.css 仍残留只认 nahida/elaina 的旧选择器"
    )
    assert css.count(AN) >= 80, f"html[data-series=anime] 规则数量异常（{css.count(AN)}），统一重构不完整"
    for skin in ANIME:
        # 变量表：主画 / 侧栏插画 / 全站柔光 wash / 横幅 / 插画带 / 角落人物 / 纸雾底色
        assert (
            f"html[data-skin=\"{skin}\"]{{--an-scene:url('/themes/{skin}/scene.webp');"
            f"--an-side:url('/themes/{skin}/side.webp');--an-wash:url('/themes/{skin}/wash.webp');"
            f"--an-banner:url('/themes/{skin}/banner.webp');--an-band:url('/themes/{skin}/band.webp');"
            f"--an-soft:url('/themes/{skin}/soft-character.webp');"
        ) in css, f"{skin} 缺 --an-scene/--an-side/--an-wash/--an-banner/--an-band/--an-soft 变量"
        assert f"html[data-skin={skin}]{{--scene-art:url('/themes/{skin}/scene.webp')}}" in css, (
            f"{skin} 缺 --scene-art 映射"
        )
        assert "--an-veil:" in re.search(rf'html\[data-skin="{skin}"\]\{{([^}}]*)\}}', css).group(1), (
            f"{skin} 缺 --an-veil 纸雾 RGB"
        )
    # 新 5 款各自的首页取景位置（--an-scene-pos）必须真的被背景规则用上
    assert "background-position:center top,left top,var(--an-scene-pos,0% 0%);" in css, (
        "首页主画背景没消费 --an-scene-pos，各主题取景参数失效"
    )
    for skin in NEW_SKINS:
        block = re.search(rf'html\[data-skin="{skin}"\]\{{([^}}]*)\}}', css).group(1)
        assert re.search(r"--an-scene-pos:\d+(\.\d+)?% \d+(\.\d+)?%", block), f"{skin} 缺 --an-scene-pos"
    for skin in ANIME:
        assert (PUBLIC / "themes" / skin / "wash.webp").is_file(), f"{skin} 缺全站柔光 wash.webp"
        banner = PUBLIC / "themes" / skin / "banner.webp"
        assert _webp_ok(banner), f"{skin} banner 不是 WebP"
    # 手机档的软宽度上限走统一选择器，7 款都吃得到
    assert f"{AN}{{--an-soft-w:min(210px,48vw)}}" in css, "手机档缺二次元角落人物宽度收敛"
    # 全站纸底：纸底铺到 html/body/.console-scroll，外壳透明（圆角与四周留白无色差）
    assert f"{AN}{{\n  --an-paper:" in css and "--an-artband:clamp(86px,12vh,118px)" in css
    assert f"{AN}{{background-color:var(--step-1)!important}}" in css
    assert f"{AN} body{{background:var(--an-paper)!important}}" in css
    assert f"{AN} .console-scroll{{position:relative;isolation:isolate;background:var(--an-paper)!important}}" in css
    assert f"{AN} .console-shell{{background:transparent!important}}" in css
    # 桌面首页整页一张主画（纸雾渐变在 aurora 之上，主画在最底层），高清主画 2400 宽
    home = re.search(r"html\[data-series=anime\] \.zs-home\{\n(.*?)\n  \}", css, re.S)
    assert home and "var(--an-scene)" in home.group(1), "桌面首页缺整页主画铺底（多层纸雾 + var(--an-scene)）"
    assert "background-size:100% 140px,62% 100%,cover" in home.group(1)
    assert "background-position:center top,left top,var(--an-scene-pos,0% 0%)" in home.group(1)
    from PIL import Image as _Img
    im = _Img.open(PUBLIC / "themes" / "nahida" / "scene.webp")
    assert im.width >= 2300, f"小草神主画需高清重采样（当前仅 {im.width}px 宽）"
    assert (PUBLIC / "themes" / "nahida" / "scene.webp").stat().st_size > 200_000, "高清主画被压糊了"
    # 旧 .zs-scene 半张脸与 ::before 全部隐藏，避免重复人物
    assert f"{AN} .zs-home::before{{display:none!important}}" in css
    assert f"{AN} .zs-scene,\n  {AN} .zs-scroll::after{{display:none!important}}" in css
    # 伊蕾娜桌面：整页柔光 wash + 四边羽化主画出血到右缘（不再是一块矩形海报）
    el = re.search(r'html\[data-skin="elaina"\] \.zs-home\{(.*?)\n  \}', css, re.S)
    assert el, "缺伊蕾娜桌面整页融合规则"
    eb = el.group(1)
    assert "url('/themes/elaina/wash.webp')" in eb and "url('/themes/elaina/page.webp')" in eb, (
        "伊蕾娜桌面缺整页 wash 柔光 + 羽化主画 page.webp"
    )
    assert "auto 60%,cover" in eb and "right -10px top 12px,center center" in eb, "伊蕾娜主画没按整页比例贴右出血"
    assert eb.index("url('/themes/elaina/page.webp')") < eb.index("url('/themes/elaina/wash.webp')"), (
        "伊蕾娜主画被 wash 盖住了"
    )
    # 桌面侧栏底部用横幅主画做插画带（完整脸，上下羽化）；只在 ≥1024 生效
    assert (
        "@media(min-width:1024px){\n  /* ★ 2026-12-25 v7：右栏在 1024~1279 是 fx.css 的浮层抽屉"
    ) in css, "侧栏插画带必须限定桌面三栏，否则手机抽屉 position:relative 会把内容顶出首屏"
    assert f"{AN} .console-shell aside.side-left{{position:relative;isolation:isolate}}" in css
    assert (
        f"@media(min-width:1280px){{\n  {AN} .console-shell aside.side-right{{position:relative;isolation:isolate}}"
    ) in css, "右栏 1024~1279 是浮层抽屉，只有 ≥1280 才进文档流"
    side_rule = re.search(
        re.escape(f"{AN} .console-shell aside:is(.side-left,.side-right)::before{{") + r"(.*?)\n  \}",
        css, re.S,
    )
    assert side_rule and (
        "var(--an-band)" in side_rule.group(1) and "auto 100% no-repeat" in side_rule.group(1)
    ), (
        "侧栏插画带应改用带 alpha 羽化的 band.webp（顶部/左右渐隐，不再硬边）"
    )
    # ★ 2026-12-26：抽屉/面板 overlay 态 portal 到 .drawer-layer，纸底规则前缀扩展两处宿主
    _drawer_head = (
        f"@media(max-width:1023px){{\n"
        f"  /* 手机抽屉 / 平板图标轨：只换主题纸底，定位完全交还 fx.css / console.css。\n"
        f"     ★ 2026-12-26：抽屉/面板 overlay 态已 portal 到 .drawer-layer，前缀扩展两处宿主通用 */\n"
        f"  {AN} :is(.console-shell, .drawer-layer) aside:is(.side-left,.side-right){{\n"
        f"    background:var(--an-paper)!important;"
    )
    assert re.search(re.escape(_drawer_head), css), (
        "手机抽屉/平板图标轨只应换主题纸底，不写定位（宿主含 .drawer-layer）"
    )
    # 全站通用页头图：贴右满幅插画 + 左侧标题/按钮；+ 独立页右下整幅主画
    hero_sel = (
        f"{AN} .console-shell:not(:has(.zs-home,.zs-conversation,.library-bar)) "
        "> .console-page:has(> .page-enter > .pg-wrap)"
    )
    hero_rule = re.search(re.escape(f"{hero_sel}::before{{") + r"(.*?)\n\}", css, re.S)
    ambient = re.search(re.escape(f"{hero_sel}::after{{") + r"(.*?)\n\}", css, re.S)
    assert hero_rule and (
        "var(--an-banner) right top/auto 100% no-repeat" in hero_rule.group(1)
        and "mask-composite:intersect" in hero_rule.group(1)
    ), (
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
    assert head_rule and (
        "min-height:calc(var(--an-hero-h) - 36px)" in head_rule.group(1)
        and "justify-content:flex-start" in head_rule.group(1)
    ), (
        "通用页标题应与左侧知穗顶栏对齐（顶部起排），内容列表紧随插画下方"
    )
    assert (
        f"{hero_sel} .pg-head .pg-actions{{\n"
        "  margin-left:0;justify-content:flex-start;\n}"
    ) in css, "页头按钮应靠左跟标题一起"
    assert (
        f"{AN} :is(.tb-root,.lib-root,.rem-root,.fw-root,.tour,.lg-stage,.auth-stage,.dg-stage){{\n"
        f"  position:relative;isolation:isolate;background:transparent!important;"
    ) in css, "独立页根容器未透明化"
    ind = re.search(
        re.escape(
            f"{AN} :is(.tb-root,.lib-root,.rem-root,.fw-root,.tour,.lg-stage,.auth-stage,.dg-stage)::after{{"
        ) + r"(.*?)\n\}",
        css, re.S,
    )
    assert ind and (
        "position:fixed;right:-2px;bottom:-2px;width:var(--an-soft-w)" in ind.group(1)
        and "var(--an-soft)" in ind.group(1)
    ), (
        "独立页右下应放带 alpha 羽化的 soft-character.webp（四周渐隐、慢慢浮现）"
    )
    assert "height:auto;aspect-ratio:var(--an-soft-ar)" in ind.group(1) and "mask" not in ind.group(1).lower(), (
        "角落人物应靠素材自身 alpha 羽化，不再用硬边方块 + 短 mask"
    )
    # 对话/资料库去掉重复人物余韵，卡片玻璃化
    assert (
        f"{AN} .zs-thread-landscape::before,\n{AN} .pg-wrap:has(.library-bar)::before"
        "{display:none!important}"
    ) in css
    assert f"{AN} .kbp-main,\n{AN} .kbp-side{{" in css
    # 手机档：首页主画整幅横铺 + 左侧纸雾托住问候语
    mob = css.split("@media(max-width:740px){", 1)[1]
    assert f"{AN} .zs-scene{{" in mob, "手机档缺 .zs-scene 覆盖"
    assert "display:block!important;position:absolute;inset:0 0 auto 0;height:min(63vw,300px)" in mob
    assert 'html[data-skin="elaina"] .zs-scene{height:min(70vw,330px)}' in mob
    assert "var(--an-scene) center top/100% auto no-repeat!important" in mob
    # 手机通用页头图：页头顶部起排、内容紧随插画，人物靠右并让开标题
    assert f"{AN}{{--an-hero-h:clamp(130px,36vw,175px);--an-hero-fade:42%}}" in mob
    assert "left:0;background-position:right top" in mob
    assert "rgba(var(--an-veil),.98) 0%" in mob, "手机档顶部应盖掉 wash 素材的深色顶边"
    assert "min-height:calc(var(--an-hero-h) - 24px);justify-content:flex-start;" in mob
    assert "padding:8px clamp(96px,32%,160px) 2px 0;gap:6px;" in mob
    assert (
        f"{AN} .zs-home .zs-field{{background:none!important;border:0!important;"
        "box-shadow:none!important;padding-left:18px;padding-right:18px;margin:0}"
    ) in mob


def test_new_anime_themes_have_subtle_ambient_motion():
    """5 款新主题都要有主题动效，但不能抢眼、不能影响注意力。

    守卫：每款都有独立的粒子规则；透明度上限 ≤ 0.40（不出现大亮块）；动画只动
    transform / opacity；周期都 ≥ 5s；关「首页动效」或系统减弱动效时整层隐藏。"""
    css = SCENES_CSS.read_text(encoding="utf-8")
    src = SCENE.read_text(encoding="utf-8")
    # 每款皮肤都有自己的 环境动效规则（不是只给第一款做）
    for skin in NEW_SKINS:
        assert f'html[data-skin="{skin}"] .zs-anime-fx i' in css, f"{skin} 缺主题动效粒子规则"
    # 容器：只在 5 款新皮肤下显示，且只在新 5 款的 :is(...) 清单里（旧两款不被动效打扰）
    assert (
        "html:is([data-skin=miku],[data-skin=madoka],[data-skin=bocchi],"
        "[data-skin=lemon],[data-skin=seabed]) .zs-anime-fx{\n"
        "  display:block;"
    ) in css, "缺 .zs-anime-fx 显示容器（仅新 5 款）"
    for kf in ("@keyframes an-fx-rise", "@keyframes an-fx-fall", "@keyframes an-fx-drift",
               "@keyframes an-fx-twinkle", "@keyframes an-fx-breathe"):
        assert kf in css, f"缺主题动效关键帧 {kf}"
    # 不抢眼：所有粒子透明度变量 ≤ .34；周期 ≥ 5s（不闪）
    seg = css.split("/* ── 二次元专区新 5 款的轻量环境动效", 1)[1].split("/* ══════════ 特别主题「五百万」", 1)[0]
    keyframes = seg.split("@media(max-width:740px)", 1)[0]
    # 只看粒子/光晕规则段（不含通用页呼吸底与媒体查询里的停帧说明）
    rules = keyframes.split(".zs-anime-fx,\n.zs-anime-fx i", 1)[1]
    opacities = [float("0." + x) for x in re.findall(r"--o:\s*\.(\d+)", rules)]
    assert opacities and max(opacities) <= 0.34, f"粒子透明度太抢眼：max={max(opacities) if opacities else None}"
    halos = [float("0." + x) for x in re.findall(r"--o\d:\s*\.(\d+)", rules)]
    assert halos and max(halos) <= 0.34, f"呼吸光晕透明度过高：max={max(halos) if halos else None}"
    durations: list[float] = []
    for m in re.finditer(r"an-fx-[a-z]+\s+([\d.]+)s", rules):
        durations.append(float(m.group(1)))
    for m in re.finditer(r"animation-duration:\s*([\d.]+)s", rules):
        durations.append(float(m.group(1)))
    assert durations and min(durations) >= 5.0, f"动效周期过短（会闪）：min={min(durations) if durations else None}"
    # 关键帧只动 transform / opacity（不动布局属性，避免闪烁和重排）
    for block in re.findall(r"@keyframes an-fx-[a-z]+\{(.*?)\n\}", seg, re.S):
        props = set(re.findall(r"([a-z-]+)\s*:", block))
        assert props <= {"transform", "opacity"}, f"关键帧动了不该动的属性：{props - {'transform', 'opacity'}}"
    # 两层保护：设置页「首页动效」关闭 + 系统减弱动效
    assert 'html[data-motion="off"] .zs-anime-fx{display:none!important}' in seg, "关首页动效后粒子层没隐藏"
    assert re.search(r"@media\(prefers-reduced-motion:reduce\)\{\n  \.zs-anime-fx\{display:none!important\}", seg), (
        "系统减弱动效时粒子层没隐藏"
    )
    # 通用页柔光底呼吸也存在，且动效关闭时停帧
    assert "animation:an-fx-breathe 16s ease-in-out infinite" in seg
    assert (
        'html[data-motion="off"] .console-shell:not(:has(.zs-home,.zs-conversation,.library-bar)) '
        "> .console-page:has(> .page-enter > .pg-wrap)::after{\n  animation:none!important;"
    ) in seg
    # 挂载层：Scene.tsx 渲染 .zs-anime-fx + 8 个粒子位（属装饰，aria-hidden）
    assert 'className="zs-anime-fx"' in src and "aria-hidden" in src, "Scene.tsx 没挂 .zs-anime-fx 粒子层"
    assert "Array.from({ length: 8 }" in src, "粒子位数量应为 8（各皮肤按 nth-child 取用/隐藏）"
    # 粒子位默认隐藏，只有皮肤规则里显式 display:block 的才显示（不会在别的主题冒出杂点）
    assert ".zs-anime-fx,\n.zs-anime-fx i{display:none}" in css, "粒子位默认应隐藏"
    for skin in NEW_SKINS:
        part = css.split(f'html[data-skin="{skin}"] .zs-anime-fx i', 1)[1][:600]
        assert "display:block" in part, f"{skin} 的粒子位没有显式 display:block"


def test_scene_canvas_skips_anime_skins():
    src = SCENE.read_text(encoding="utf-8")
    assert "isAnimeSkin(skinNow)" in src and 'from "@/lib/consolePrefs"' in src, (
        "Scene.tsx 没对二次元皮肤关掉水彩粒子（isAnimeSkin）"
    )
    # 必须在 requestAnimationFrame(tick) 之前就 return，不能先跑起来再清
    seg = src.split("const skinNow = readSkin();", 1)[1]
    assert seg.index("isAnimeSkin(skinNow)") < seg.index("return;") < seg.index("requestAnimationFrame(tick)"), (
        "还在二次元皮肤下启动水彩动画"
    )


def test_poster_supports_anime_skins():
    src = POSTER.read_text(encoding="utf-8")
    assert 'import { isAnimeSkin } from "./consolePrefs"' in src, "海报没复用 isAnimeSkin（会漏新皮肤）"
    union = re.search(r"skin:\s*\n?\s*((?:\|\s*\"[a-z]+\"\s*)+);", src)
    assert union, "HomeSnapshot.skin 类型找不到"
    for skin in ANIME:
        assert f'"{skin}"' in union.group(1), f"HomeSnapshot.skin 缺 {skin}"
    assert "if (isAnimeSkin(s.skin)) return `/themes/${s.skin}/scene.webp`;" in src, (
        "sceneArtUrl 没给二次元皮肤返回专区场景图"
    )
    for skin in ANIME:
        assert f'skinAttr === "{skin}"' in src, f"collectHomeSnapshot 没采到二次元皮肤 {skin}"
    # 七套二次元皮肤的纸色 / 墨色 / 次级文字必须与 tokens.css 一致
    tokens = TOKENS.read_text(encoding="utf-8")
    assert "ANIME_SKIN_TONES" in src, "海报缺二次元皮肤配色表"
    for skin in ANIME:
        block = re.search(rf'\[data-skin="{skin}"\] \{{([^}}]*)\}}', tokens, re.S).group(1)
        paper = re.search(r"--step-1:\s*(#[0-9A-Fa-f]{6})", block).group(1)
        ink = re.search(r"--ink:\s*(#[0-9A-Fa-f]{6})", block).group(1)
        sub = re.search(r"--text-2:\s*(#[0-9A-Fa-f]{6})", block).group(1)
        row = re.search(
            rf'{skin}:\s*\{{ bg: "(#[0-9A-Fa-f]{{6}})", ink: "(#[0-9A-Fa-f]{{6}})", '
            rf'sub: "(#[0-9A-Fa-f]{{6}})" \}}',
            src,
        )
        assert row, f"海报配色表缺 {skin} 行"
        assert row.group(1).lower() == paper.lower(), f"{skin} 海报纸色与 tokens 不一致"
        assert row.group(2).lower() == ink.lower(), f"{skin} 海报墨色与 tokens 不一致"
        assert row.group(3).lower() == sub.lower(), f"{skin} 海报次级文字与 tokens 不一致"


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
        "{ANIME_SKINS.length} 款主题",
        "ANIME_SKINS.map",
        'data-anime-skin={o.value}',
        'setSeries("anime")',
        'if (!isAnimeSkin(skin)) onSkinChange("nahida")',
    ):
        assert frag in page, f"设置页缺：{frag}"
    # 专区时隐藏原 5 档卡片；普通皮肤时隐藏专区（只允许一个选中项）
    assert re.search(r'series === "anime" \? \(', page), "没有按 series 切换专区/五档卡"
    # 专区卡片由 ANIME_SKINS 驱动：7 款都在清单里，标签 / 提示 / 缩略图各就各位
    prefs_text = PREFS.read_text(encoding="utf-8")
    for info in ANIME.values():
        assert info["label"] in prefs_text, f"设置页专区缺 {info['label']}"
    # 画师署名（2026-12-25）：新 5 款必须逐条写入 artist，并在设置页逐卡渲染 + 专区底部声明版权
    for skin in NEW_SKINS:
        artist = ANIME[skin]["artist"]
        assert f'artist: "{artist}"' in prefs_text, f"consolePrefs 缺 {skin} 的画师署名"
        assert f'value: "{skin}", label:' in prefs_text
    assert "skin-option-artist" in page and "画师 · {o.artist}" in page, "设置页没渲染每款主题的画师署名"
    assert 'className="zs-anime-credit"' in page and "版权归原作者所有" in page, "二次元专区缺版权声明"
    credits = (ROOT / "frontend" / "public" / "themes" / "CREDITS.md")
    assert credits.is_file(), "缺 themes/CREDITS.md 署名清单"
    ctext = credits.read_text(encoding="utf-8")
    for skin in NEW_SKINS:
        assert ANIME[skin]["artist"] in ctext and ANIME[skin]["label"] in ctext, f"CREDITS.md 缺 {skin} 的署名"
    # 进专区不把 anime 写进 zs.series（普通系列存储保持合法值）
    assert 'PLAIN_SERIES.has(next) && !root.hasAttribute("data-special")' in page, (
        "saveScene 没挡 anime / 特别主题写入 zs.series"
    )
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
        ".zs-anime-credit",
        ".skin-option-meta",
        ".skin-option-artist",
    ):
        assert sel in css, f"settings-v2.css 缺 {sel}"
    # 新 5 款也有固定色块预览规则（与 tokens 主色一致，供 test_skins 交叉核对）
    tokens = TOKENS.read_text(encoding="utf-8")
    for skin in NEW_SKINS:
        block = re.search(rf'\[data-skin="{skin}"\] \{{([^}}]*)\}}', tokens, re.S).group(1)
        accent = re.search(r"--accent:\s*(#[0-9A-Fa-f]{6})", block).group(1)
        assert f'.skin-swatch[data-skin-preview="{skin}"]' in css, f"settings-v2.css 缺 {skin} 色块预览"
        rule = re.search(rf'\.skin-swatch\[data-skin-preview="{skin}"\] \{{([^}}]*)\}}', css).group(1)
        assert accent.lower() in rule.lower(), f"{skin} 色块预览主色与 tokens 不一致"
    # 圆角只走三档令牌（test_radius_scale 也会全站扫，这里就近钉住新增段）
    seg = css.split("二次元专区（2026-12-24）", 1)[1]
    for m in re.finditer(r"border-radius:\s*([^;]+);", seg):
        for atom in m.group(1).strip().split():
            assert atom in ("var(--r-card)", "var(--r-ctl)", "var(--r-pill)", "0", "50%"), (
                f"新增样式用了非法圆角 {atom}"
            )
