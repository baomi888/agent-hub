"""资料库收藏与折叠的**源码级**不变量。

为什么用源码断言而不是端到端：这几条都是"结构约定"，不需要渲染就能判定，
跑一次几十毫秒。它们共同的失效方式是**静默**：

  · 有人把「全站公开库」改回默认展开 → 页面完全正常，只是用户自己的库被挤下去；
  · 有人把星标塞进官方卡那个 `<a>` 里 → 桌面端看着没问题，手机上点收藏会连带跳转
    （<a> 里放 <button> 是非法嵌套，各浏览器自行修正 DOM）；
  · 有人删掉"来源"那一行 → 收藏列表变成一堆没有出处的库名，用户分不清是官方还是同学的。

这三件事都不会报错、接口也不会红，所以只能在这里钉住。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
PANEL = SRC / "components" / "KnowledgePanel.tsx"
# ★ 2026-11-23：广场主体搬进 components/library/PlazaPane（/library 与
#   资料库页的「公开资料库」tab 共用），页面文件只剩薄壳。
LIBRARY = SRC / "components" / "library" / "PlazaPane.tsx"
DETAIL = SRC / "app" / "library" / "[kbId]" / "page.tsx"
LIB_CSS = SRC / "app" / "styles" / "library.css"
BOARD = SRC / "components" / "library" / "KbBoard.tsx"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不见了，检查路径：{p}"
    return p.read_text(encoding="utf-8")


def test_panel_public_group_is_collapsed_by_default():
    """资料库面板的「全站公开库」默认收起。

    用户原话："一开始不要在这设置所有全站公开库，因为不是每个用户都需要全部"。
    默认展开的话，9 门官方课 + 同学分享会把 280px 侧栏顶满，
    用户自己那几个库得滚半天才看得见 —— 而这一点不会有任何报错。
    """
    s = _read(PANEL)
    assert "const [pubOpen, setPubOpen] = useState(false)" in s, (
        "全站公开库改回默认展开了？用户自己的库会被挤到看不见"
    )
    assert "aria-expanded={pubOpen}" in s, "折叠按钮丢了 aria-expanded，读屏用户不知道它能不能点"


def test_panel_lists_favorites_before_all_public():
    """「我的收藏库」必须排在「全站公开库」前面。

    收藏是用户自己挑的、日常要挂的那几个；全站列表是"逛"的。
    顺序反了，每次都要先略过一排自己不需要的库才能点到常用的。
    """
    s = _read(PANEL)
    fav = s.index("我的收藏库")
    # 用折叠按钮的类名定位，而不是"全站公开库"这个词：
    # 那个词在 Props 注释里也出现过，按词找会定位到文件前几行，断言变得永远成立。
    pub = s.index("kb-pub-toggle")
    assert fav < pub, "「我的收藏库」被排到「全站公开库」后面了"


def test_panel_favorite_rows_carry_source():
    """收藏行要写出来源（官方课程库 / 某某 的库）。"""
    s = _read(PANEL)
    assert "来源{k.source}" in s, "收藏行丢了来源署名，用户分不清官方还是同学的库"


def test_favorite_star_is_not_nested_in_link():
    """官方课程卡上的星标不能落在 `<a>` 里，整卡又必须可点。

    `<a>` 里放 `<button>` 是非法嵌套：桌面端点了可能只收藏，
    手机上会连带跳进详情页 —— 用户以为自己只点了个星。

    2026-11-13 晚改成了「覆盖层链接」：内容正常排在 `<div.lib-course>` 里，
    再盖一层自闭合的 `<Link className="lib-course-hit" />` 当点击膜，星标用
    z-index 抬到它上面。这条断言钉的就是"链接必须是自闭的"——
    一旦有人为了方便把内容重新包进 `<Link>`，按钮就又进 `<a>` 了。
    """
    s = _read(LIBRARY)
    i = s.index("lib-course-hit")
    j = s.rindex("<Link", 0, i)
    tag = s[j : s.index("/>", i) + 2]
    assert "</Link>" not in tag, "覆盖层链接把卡片内容包起来了 → 星标又落进 <a> 里了"
    assert "lib-course-tags" in s, "星标与「官方」徽标应该在同一组里排，靠 gap 控制间距"


def test_course_star_is_not_absolutely_positioned():
    """官方卡的星标不能再靠绝对定位 + margin 硬推位置。

    旧写法是 `right: 7px; margin-right: 36px`：位置写死，收藏数一变宽
    就往「官方」徽标上贴，用户在广场上看到的是"星和后面那个标叠在一起"。
    间距应该由 flex 的 gap 给，宽度由内容自己决定。
    """
    css = _read(LIB_CSS)
    assert ".lib-course-wrap .lib-fav-btn" not in css, (
        "星标又被绝对定位回右上角了 —— 带收藏数时会压到「官方」徽标"
    )
    tags = css.index(".lib-course-tags {")
    block = css[tags : css.index("}", tags)]
    assert "gap:" in block, "星标与徽标的间距必须由 gap 给，不要再用 margin 反着算"


def test_favorite_star_reacts_to_hover():
    """星标要有悬浮反馈：抬起来 + 放大，不能只换颜色。

    用户原话："点击的时候不是有那个悬浮吗？然后星星它是没有悬浮的，
    然后就很死板"。16px 的图标只变颜色，肉眼几乎看不出来。
    """
    css = _read(LIB_CSS)
    i = css.index(".lib-fav-btn:hover:not(:disabled) {")
    block = css[i : css.index("}", i)]
    assert "transform:" in block, "星标的 hover 只剩颜色变化了，看起来像块死图标"


def test_library_page_shows_source_and_upload_date():
    """收藏列表要同时有来源、上传日期、浏览数。"""
    s = _read(LIBRARY)
    assert "来源{k.source}" in s
    assert "上传</span>" in s or "}上传" in s, "收藏行丢了上传日期"
    assert "lib-src-tag" in s, "来源标样式丢了"


def test_detail_page_offers_fork_only_for_others():
    """详情页的「复制成我的库」只给别人的库；自己的库给了也没有意义。"""
    s = _read(DETAIL)
    assert "forkPublicKb" in s, "复制入口没了 —— 用户没法在官方库基础上加自己的资料"
    # 两处（收藏 + 复制）都要被 !data.mine 守住
    assert s.count("{!data.mine &&") >= 2, "自己的库应该既不能收藏也不能复制"
    assert "份资料" in s and "data.files.length" in s, "详情页丢了资料数量概况"


def test_detail_page_explains_fork_is_a_copy():
    """复制按钮旁边必须说明"复制一份"，不能只写"加入"。

    用户以为是往官方库里加东西，实际上改的是自己名下那一份 ——
    说不清的话，他会以为同学也能看到他加的资料，或者反过来以为官方库被他改了。
    """
    s = _read(DETAIL)
    assert "复制一份到你名下" in s, "复制入口的说明丢了，用户会误解成往官方库里加东西"


def test_unfav_star_is_hollow_and_faved_is_filled():
    """未收藏的星必须是空心、已收藏才填金。

    ★ 这里踩过一次坑：Star 图标的 path 上带着 fill="#F5B840"（presentation
    attribute，优先级最低）。原来的 CSS 只写了 `.on svg { fill: currentColor }`
    —— 作用在 <svg> 上，被 path 自己的 fill 挡掉，**从来没生效过**。
    结果是未收藏也显示成金色实心星，用户看到满屏星星，根本分不清自己收过哪些。
    所以按 path 收口，这条断言钉的就是"必须是 path 选择器"。
    """
    css = _read(LIB_CSS)
    base = css.index(".lib-fav-btn svg path {")
    block = css[base : css.index("}", base)]
    assert "fill: none" in block, "未收藏的星标记被填成实心了 —— 用户看不出自己收过哪些"
    assert "stroke: currentColor" in block, "空心星没有描边就什么都看不见"

    on = css.index(".lib-fav-btn.on svg path {")
    on_block = css[on : css.index("}", on)]
    assert "#f5b840" in on_block.lower(), "收藏后的星标没填金色，跟未收藏分不出来"


def test_board_reply_button_shows_on_own_posts():
    """留言板的「回复」不能只在别人的留言上渲染。

    用户第一次打开留言板时，看到的往往正好是自己发的那一条；
    条件写成 !p.mine 的话，他会以为"回复"这个功能根本没上线（实际发生过）。
    """
    s = _read(BOARD)
    seg = s[s.index("kb-post-acts") : s.index("kb-post-del")]
    assert "!p.mine" not in seg, "回复按钮又被限制成只能回别人，自己的那条看不到入口"
    assert "startReply(p)" in seg, "回复按钮的点击处理丢了"
    assert "kb-post-act-ico" in seg, "回复按钮的图标丢了，两个灰字挤在名字后面发现不了"


def test_start_reply_does_not_block_own_posts():
    """`startReply` 里不能再用 `p.mine` 提前 return。

    上面那条只钉住了**渲染**。第四批放开渲染条件时，这一处拦截漏了：
    自己的留言上「回复」按钮好好地在，点下去毫无反应 —— 比不渲染更像"功能坏了"。
    两处是两个独立的闸门，只开一个等于没开。
    """
    s = _read(BOARD)
    seg = s[s.index("const startReply = ") : s.index("const send = ")]
    # 注释里明写了"曾经这么拦过"，所以要剔掉行注释再断言 —— 断的是代码，不是说明文字
    code = "\n".join(ln for ln in seg.splitlines() if not ln.lstrip().startswith("//"))
    assert ".mine" not in code, "startReply 又把「自己的留言」挡掉了，点了没反应"
    assert "setReplyTo(" in code, "startReply 没有真的设置回复对象"


def test_preview_locks_background_scroll():
    """预览弹层打开时必须锁住背景滚动（真机复现 2026-12-17）。

    /library 是独立路由，html/body 为普通文档流可滚。CDP 实测：弹层打开后
    body/html 的 overflow 仍是 visible，滚轮/ scrollTo 能把背后的资料清单
    滚走，关闭后位置丢失。这里钉住 FileViewer 里的滚动锁 effect。

    必须两处都锁：真正的滚动容器是 documentElement，只锁 body 在独立路由
    上拦不住。cleanup 要恢复原值而非写死 ""。
    """
    s = _read(DETAIL)
    # 取 FileViewer 组件段落（Esc effect 之后的滚动锁）
    assert "document.documentElement" in s, "没有锁 html —— 独立路由上背景照样能滚"
    assert "html.style.overflow" in s, "没有设置 html 的 overflow"
    assert 'html.style.overflow = "hidden"' in s, "html 没被锁成 hidden"
    assert 'document.body.style.overflow = "hidden"' in s, "body 没被锁成 hidden"
    # cleanup 必须恢复 prev，不能写死空串抹掉外层设置
    assert "prevHtmlOverflow" in s and "prevBodyOverflow" in s, "没有保存原 overflow 值"
    assert "html.style.overflow = prevHtmlOverflow" in s, "cleanup 没恢复 html 原值"
    assert "document.body.style.overflow = prevBodyOverflow" in s, "cleanup 没恢复 body 原值"


def test_mobile_official_courses_keep_ten_row_screen():
    """手机端官方课程是 72px 白卡封皮书行：一屏 10 行，第 11/12 行往下滑。

    用户 2026-12-24 明确口径："不用 12 个挤一屏，显示 10 个，剩下两个往下拉，
    大小和之前一样"。行高 = 上下 10px 内边距 + 52px 封皮 = 72px；
    390×844 实测 listTop≈115，10 行正好一屏（(844-115)/72≈10.1）。
    """
    css = _read(LIB_CSS)
    block_start = css.rindex("@media (max-width: 640px)")
    block = css[block_start:]
    for piece, why in [
        (".lib-course-card {", "官方课程行样式缺失"),
        ("padding: 10px 14px", "行内边距变了，行高不再是一屏 10 行那档"),
        ("height: 72px", "行高不在 72px，一屏放不下 10 行"),
        ("width: 46px", "封皮书宽度不在 46px"),
        ("height: 55px", "封皮书高度不在 55px"),
        ("font-size: 16px", "课程名字号不在 16px"),
        (".lib-course-card .lib-ccov", "手机端没把书皮缩成行首小号"),
        (".lib-cc-foot", "桌面更新日期没在手机端收起"),
    ]:
        assert piece in block, f"{why}（手机端官方课程列表）"
    # 反证：桌面三列渐变卡不能在没有媒体查询的情况下把手机端也变成三列
    assert ".lib-courses {\n    display: block;" in block, "手机端官方课程没切成单列白卡列表"


def test_official_courses_share_light_cover_and_derive_card_gradient():
    """官方课程五版：书皮是浅色 KbCover（卡片右侧/手机行首/详情页头同一本），
    卡片底色按书皮底色 --c-bg 派生渐变；旧深色 CourseCover 与硬编码色卡变量不能复活。

    用户 2026-12-24 口径：手机公开知识库官方课恢复浅色书皮白卡列表；详情页书皮
    同前；桌面每张卡右侧换成同款浅色书皮，卡片底色按书皮颜色做渐变适配。
    """
    plaza = _read(LIBRARY)
    detail = _read(DETAIL)
    css = _read(LIB_CSS)
    # 三处同一本：官方卡与详情页都用 KbCover，且官方课按主题传 palette / label / art
    assert "CourseCover" not in plaza and "CourseCover" not in detail, "旧深色书皮组件又被引回来了"
    assert '<KbCover' in plaza and 'className="lg lib-ccov"' in plaza, (
        "桌面/手机官方卡没用 KbCover 浅色书皮"
    )
    for prop in ("palette={theme.palette}", "label={theme.label}", "art={theme.art}"):
        assert prop in plaza, f"官方卡书皮没跟课程主题绑定（缺 {prop}）"
    assert "officialCourseTheme(data.name)" in detail, "详情页官方书皮没取课程主题，会和外面那本对不上"
    assert 'className="lg lib-hero-cover"' in detail, "详情页封面尺寸类丢了"

    # 桌面卡：底色由 --c-bg 派生，描边/徽标用 --c-acc（旧的 --c-bg1/--c-light 已删）
    for gone in ("--c-bg1", "--c-bg2", "--c-light", "--c-mid", "--c-accent"):
        assert gone not in plaza and gone not in css, f"旧主题色变量 {gone} 还残留"
    card_start = css.index(".lib-course-card {")
    card_block = css[card_start : css.index("}", card_start)]
    assert "color-mix(in srgb, var(--c-bg) 40%, #fff)" in card_block, "桌面卡片渐变没有按书皮底色派生"
    assert "color-mix(in srgb, var(--c-bg) 72%, #fff)" in card_block, "桌面卡片渐变缺少第二档色阶"
    assert "var(--c-acc)" in card_block, "桌面卡片描边没跟书皮主色走"

    # 桌面右侧 76×94、手机行首 46×55、详情页头 92×112（手机 70×86）
    desk = css[css.index(".lib-course-card .lib-ccov") :]
    desk = desk[: desk.index("}")]
    assert "order: 2" in desk and "width: 76px" in desk and "height: 94px" in desk, (
        "桌面卡片右侧书皮尺寸/顺序不对"
    )
    mob = css.rindex("@media (max-width: 640px)")
    mobile = css[mob:]
    mob_cov = mobile[mobile.index(".lib-course-card .lib-ccov") :]
    mob_cov = mob_cov[: mob_cov.index("}")]
    assert "order: -1" in mob_cov, "手机端书皮没挪到行首"
    lg = css[css.index(".kbcov.lg {") :]
    lg = lg[: lg.index("}")]
    assert "width: 92px" in lg and "height: 112px" in lg, "详情页头书皮尺寸不在 92×112"
    hero_mob = css[css.index(".lib-course-hero-h .kbcov.lg {") :]
    hero_mob = hero_mob[: hero_mob.index("}")]
    assert "width: 70px" in hero_mob and "height: 86px" in hero_mob, "手机详情页头书皮尺寸不在 70×86"


def test_text_mode_explains_formula_gap():
    """文字版所含图片公式只能出占位，必须在切之前/看的时候说明白。

    后端 rag_core 明确写 Word 公式是 OLE/WMF 图片对象，抽文字只有〔公式〕占位，
    前端渲染救不回来。所以不硬造渲染，而是：切换按钮 title 预先告知 +
    正文检测到占位后给出「回原版/下载原件」的明确指引。
    """
    s = _read(DETAIL)
    # 检测占位符，命中才提示（没公式的资料不该看到这条）
    assert 'text.includes("〔公式〕")' in s, "没有检测公式占位符，无公式的资料也会误报"
    assert "hasFormulaGap" in s, "没有把检测结果收成状态变量"
    # 切换按钮预先告知
    assert "图片公式请看原版" in s, "切文字版之前没在按钮上说清公式看不了"
    # 正文指引：两条出口都要有（有原版切原版，没有就下载）
    assert "显示为「〔公式〕」占位" in s, "正文没解释占位是什么意思"
    assert "请点上方「原版」" in s, "有原版时没指引切回原版"
    assert "请下载原件" in s, "没原版时没指引下载原件"
    # 样式存在（紧凑提示块，不是空态 40px 大留白）
    css = _read(LIB_CSS)
    assert ".lib-viewer-formula-note.lib-viewer-tip" in css, "公式提示缺专用样式"
    assert "color-mix(in srgb, var(--warning)" in css, "提示没用 warning 色系"


def test_preview_manages_focus_like_usage_panel():
    """预览 dialog 打开后焦点必须进弹层、Tab 锁在内、关闭归还触发按钮。

    此前只有 aria-modal=true 和 Esc，焦点还留在背景清单，Tab 能走到背后，
    关闭也不归还 —— 键盘用户被扔在原地。照搬 UsagePanel 的成熟做法。
    """
    s = _read(DETAIL)
    # useRef 已导入（按 import 行查，别钉死第 24 行 —— 头部多一行注释就假红）
    head = "\n".join(s.splitlines()[:40])
    assert re.search(r'import \{[^}]*\buseRef\b[^}]*\} from "react"', head), "没有导入 useRef"
    # 记住触发元素
    assert "document.activeElement" in s, "没有记录打开预览前的焦点元素"
    # 打开时把焦点移进弹层容器
    assert "viewerRef.current?.focus()" in s, "打开预览后没有把焦点移进弹层"
    # 关闭归还
    assert "opener instanceof HTMLElement" in s and "opener.focus()" in s, "关闭后没有归还焦点"
    # Tab 锁定：查询可聚焦元素 + 首尾循环
    assert "querySelectorAll<HTMLElement>" in s, "没有枚举弹层内可聚焦元素"
    assert "e.shiftKey" in s and "last.focus()" in s and "first.focus()" in s, "Tab 没有在弹层内循环"
    # 容器可程序化聚焦且不会被 Tab 命中
    assert "tabIndex={-1}" in s, "弹层容器不可程序化聚焦"
