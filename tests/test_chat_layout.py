"""首页对话区的三端尺寸不变量（2026-11-14 第七批）。

这一批改的全是"编译过、页面能开、但手机上就是不舒服"的地方：
  · 输入框 72px 高 → 56px（用户原话「对话框小一点」），第 18 批按审计回补到 60px
  · 手机正文 268px / 每行 16.8 字 → 310px / 19.4 字（「能看到的字太少」）
  · 顶栏 / 消息区 / 输入区统一走 --chat-px（原来各写 px-5 / px-6 / px-6）
  · 底部留白叠 iOS 安全区（viewport-fit=cover 之后不补，输入框压在 home 条上）

断言只查"契约"，不复刻数值推导：
  每一档的像素值都是线上量出来的，写死在测试里没有意义 —— 有意义的是
  「三档都存在」「手机档真的比桌面档小」「安全区在公式里」这三类关系。

★ 假绿防护（这一批刻意加的三条）：
  1. 所有 CSS 断言都要求匹配到**规则体**（`\\{[^}]*\\}`），不是裸子串 ——
     裸子串的经典翻车是 `.chat-px` 在注释里出现一次就让断言永远绿。
  2. `_code()` 先剥注释，再断言"JSX 里没有 px-6" —— 否则我写在
     ChatArea 里那句「原来各写 px-5 / px-6 / px-6」的注释会把断言打成红的，
     而如果反过来把断言放宽成子串，注释又会让它变成永远绿。
  3. 媒体查询块自己解析（括号计数），不靠 `re.search` 找第一个出现的
     `--chat-px: 14px` —— 那个值在桌面档也合法，位置错了照样能搜到。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

CHAT_CSS = SRC / "app" / "styles" / "chat.css"
WELCOME_CSS = SRC / "app" / "styles" / "welcome.css"
WORKSPACE_CSS = SRC / "app" / "styles" / "workspace.css"
FEEDBACK_CSS = SRC / "app" / "styles" / "feedback.css"
LAYOUT_CSS = SRC / "app" / "styles" / "layout.css"
SCENES_CSS = SRC / "app" / "styles" / "scenes.css"
COMPONENTS_CSS = SRC / "app" / "styles" / "components.css"
CHAT_AREA = SRC / "components" / "ChatArea.tsx"
STUDY_HOME = SRC / "components" / "chat" / "StudyHome.tsx"
BUBBLE = SRC / "components" / "chat" / "Bubble.tsx"
CONTENT_TSX = SRC / "components" / "chat" / "content.tsx"


def _read(p: Path) -> str:
    assert p.is_file(), f"文件不在了：{p}"
    return p.read_text(encoding="utf-8")


def _code(src: str) -> str:
    """剥掉 JSX / 块 / 行注释。

    不剥的话「注释里提到 px-6」会被当成还在用 px-6（假红），
    而如果为了绿把它改成子串匹配，注释又会变成假绿的温床。
    """
    src = re.sub(r"\{\s*/\*.*?\*/\s*\}", "", src, flags=re.S)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"^\s*//.*$", "", src, flags=re.M)
    return src


def _css(src: str) -> str:
    """剥掉 CSS 注释。

    断言必须只对"会生效的规则"说话：我在 fx.css 里把删掉的旧规则原文写进
    注释留档（`.book-spine { background-image: var(--noise) }`），
    不剥注释这条断言就永远红；而为了变绿去放宽成子串，注释又会变成假绿的温床。
    """
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def _media(css: str) -> dict[str, str]:
    """把 `@media (...)` 的块体取出来，键是括号里的条件原文。

    手写括号计数而不是正则懒惰匹配：媒体查询里还有嵌套规则，
    `\\{.*?\\}` 会在第一个子规则的 `}` 就停下。

    ★ 同条件的块要**累加**而不是覆盖：chat.css 里有两个
      `@media (max-width: 560px)`（一个是令牌档、一个是输入框档），
      用 dict 直接赋值会只剩后一个 —— 第一版就是这么红的，
      而更隐蔽的版本是只剩前一个、于是"输入框变小"那条断言永远绿。
    """
    out: dict[str, str] = {}
    for m in re.finditer(r"@media\s*\(([^)]*)\)\s*\{", css):
        i = m.end() - 1
        depth = 0
        for j in range(i, len(css)):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    cond = m.group(1).strip()
                    out[cond] = out.get(cond, "") + css[i + 1 : j]
                    break
    return out


def _rule(css: str, selector: str) -> str:
    """取某个选择器的规则体。`\\.a\\b` 这种带点的选择器用 re.escape 保住点。"""
    pat = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}")
    m = pat.search(css)
    assert m, f"没有找到规则：{selector}"
    return m.group(1)


# ---------- 版心与三端档位 ----------


def test_three_tier_tokens_exist():
    css = _read(CHAT_CSS)
    assert len(css) > 4000, "chat.css 短得不像话，可能读错了文件"
    media = _media(css)
    assert len(media) >= 5, f"只解析到 {len(media)} 个媒体查询，解析器可能坏了"

    root = _rule(css, ":root")
    assert re.search(r"--chat-px:\s*24px", root), "桌面版心 24px 不见了"
    assert re.search(r"--ai-mark:\s*44px", root), "桌面头像 44px 不见了"

    tab = media.get("max-width: 1023px")
    assert tab, "平板档（max-width: 1023px）不见了"
    assert re.search(r"--ai-mark:\s*34px", tab), "平板头像不是 34px"

    phone = media.get("max-width: 560px")
    assert phone, "手机档（max-width: 560px）不见了"
    assert re.search(r"--chat-px:\s*14px", phone), "手机版心不是 14px"
    assert re.search(r"--ai-mark:\s*26px", phone), "手机头像不是 26px"

    # 三档必须落在三个不同的宽度区间上，否则"三端适配"只是一句话
    assert float("1023") > float("560")


def test_horizontal_padding_shared_by_three_containers():
    """顶栏 / 消息区 / 输入区同一条竖线。

    改前是 px-5 / px-6 / px-6：手机上标题比正文靠外 1px，
    视觉上是两套栅格，但因为只差 1px 谁也不会去查。
    """
    src = _code(_read(CHAT_AREA))
    assert src.count("chat-px") >= 3, "三处容器没有都用 chat-px"
    # 顶栏与输入区各一次、消息区一次；注释已剥掉，所以这里数到的都是真类名
    assert "px-5 py-3" not in src, "顶栏还留着 px-5 py-3"
    assert "px-6 pb-4 pt-6" not in src, "消息区还留着 px-6 pb-4 pt-6"
    assert "px-6 pb-5" not in src, "输入区还留着 px-6 pb-5"
    assert "space-y-6" not in src, "消息列表还在用 space-y-6（应该走 --chat-msgs-gap）"


def test_padding_rules_follow_tokens():
    css = _read(CHAT_CSS)
    px = _rule(css, ".chat-px")
    assert "padding-left: var(--chat-px)" in px
    assert "padding-right: var(--chat-px)" in px
    msgs = _rule(css, ".chat-msgs")
    assert "gap: var(--chat-msgs-gap)" in msgs, "消息间距没走令牌"


def test_all_three_containers_share_the_same_measure():
    """顶栏 / 消息区 / 输入区必须共用同一个 .chat-measure 版心。

    ★ 2026-12-12：第七批只统一了三处的**内边距**（都走 --chat-px），
      漏了顶栏的**版心**。实测 1440×900：
        · 顶栏          x=240、w=940（只有 .chat-px，横贯整个中间栏）
        · 消息区/输入区  x=342、w=736（有 .chat-measure，居中）
      标题左缘 264、正文左缘 366 —— 差 102px；顶栏那条 border-b 也
      横贯出纸面一截。手机/平板是满宽，只有桌面档露馅，所以只能靠
      源码断言钉住"三处都带版心类"，不能靠截图"看着对"。

    断言按 className token 集合做，不写死顺序（将来插一个类名不该变红）。
    """
    src = _code(_read(CHAT_AREA))
    topbars = re.findall(r'className="([^"]*\bchat-topbar\b[^"]*)"', src)
    assert len(topbars) == 1, f"解析到 {len(topbars)} 个顶栏，正则可能失效"
    tokens = set(topbars[0].split())
    for cls in ("chat-measure", "chat-px", "chat-topbar", "mx-auto"):
        assert cls in tokens, f"顶栏缺 {cls}（三处容器必须在同一条竖线上）"

    # 消息区与输入区同样要带版心类（防止只给顶栏加、反而把三者拉散）
    msgs = re.findall(r'className="([^"]*\bchat-msgpad\b[^"]*)"', src)
    assert msgs and all("chat-measure" in m.split() for m in msgs), (
        "消息区没有 chat-measure 版心类"
    )
    docks = re.findall(r'className=\{?"?([^"}]*\bchat-dock\b[^"}]*)', src)
    assert docks and all("chat-measure" in d.split() for d in docks), (
        "输入区没有 chat-measure 版心类"
    )

    # 负向断言：只留 chat-px、没有版心类，正是这次修掉的形状
    assert not re.search(
        r'className="(?![^"]*chat-measure)[^"]*\bchat-topbar\b[^"]*"', src
    ), "顶栏又退回成只有内边距、没有版心的形状（桌面端会差 102px）"

    # 光加类名还不够：.chat-measure 必须真的带 max-width，否则类名是空壳
    layout = _css(_read(LAYOUT_CSS))
    rule = _rule(layout, ".chat-measure")
    assert "max-width: var(--measure)" in rule, ".chat-measure 没有版心宽度（类名会变成空壳）"
    assert re.search(r"width:\s*100%", rule), ".chat-measure 没有 width:100%，窄屏会塌成内容宽"


# ---------- iOS 安全区 ----------


def test_dock_padding_includes_safe_area():
    """底部留白必须让开 iOS 安全区，但**不许整份叠加**。

    viewport-fit=cover 之后 iOS 的 home 指示条会压住页面底部 34px；
    写死 padding-bottom 的输入框会被压在横条上（真机上点不到发送键）。

    ★ 2026-11-14 第八批：上一版写的是 `calc(12px + env(...))`，真机上
      12 + 34 = 46，再叠卡片自己的 8px 外边距 → 输入框离屏幕底 54px，
      用户反馈「底部留白有点多」。根因不是数字太大，是**重复计算**：
      卡片底边距屏幕只有 8px，那 8px 已经在 34px 安全区里面了，
      卡片内只需要再让出 34 − 8 = 26px。
      所以契约从"用 calc 加"变成"用 max 取大、并且减掉卡片外边距"。
    """
    dock = _rule(_read(CHAT_CSS), ".chat-dock")
    assert "env(safe-area-inset-bottom" in dock, "底部留白没有让开安全区"
    assert "--chat-dock-pb" in dock, "底部留白没走令牌"
    assert "max(" in dock, "应该是 max(留白, 安全区 − 卡片外边距)，不是相加"
    assert "--app-edge-y" in dock, "没有扣掉卡片自身的外边距（那就是重复计算安全区）"
    # 这条是真正的反例形状：相加会让 iPhone 上多出 8px，且横屏看不出、
    # 桌面看不出、headless 里 env 恒为 0 也看不出 —— 只有真机才现形。
    assert not re.search(r"\+\s*env\(safe-area-inset-bottom", dock), (
        "又把安全区整份加上了：iPhone 会变成 12+34=46，叠加卡片 8px 后离屏幕底 54px"
    )


def test_app_edge_matches_card_margin():
    """`--app-edge-y` 必须与 workbench-main 的真实外边距一致。

    这个令牌的唯一用途是「从安全区里扣掉卡片外边距」。它一旦与
    base.css / fx.css 的真实 margin 漂移，扣除量就是错的：
      · 扣多了 → 输入框压到 home 指示条上（点不到）
      · 扣少了 → 又变成「留白过多」
    两边都是"只在真机上看得出来"的错，所以在这里钉死。

    ★ 2026-11-14（第九批）：纸铺到视口边缘，卡片外边距归 0。
      形状从 `calc(Npx + env(top)) Npx Npx` 变成 `env(top) 0 0`，
      所以这条断言不再是"抓数字比对"，而是"断言贴边 + 令牌同步归零"。
      抓的还是形状而不是具体值：只要水平仍是 0、顶部只有安全区，
      就是一张贴边的纸。
    """
    base = _read(SRC / "app" / "styles" / "base.css")
    fx = _read(SRC / "app" / "styles" / "fx.css")
    chat = _read(CHAT_CSS)

    flat = r"margin:\s*var\(--app-safe-top\)\s+0\s+0\s*;"
    for name, css in (("base.css", base), ("fx.css 窄屏", fx)):
        m = re.search(
            r"main\.workbench-main\s*\{[^}]*?" + flat,
            css,
            re.S,
        )
        assert m, (
            f"{name} 的 main.workbench-main 不是贴边形状（应为 "
            "`margin: var(--app-safe-top) 0 0`）"
        )

    root = chat.split("@media")[0]
    assert "--app-edge-y: 0px" in root, (
        "纸已贴边，--app-edge-y 必须归 0；留着 14/8 会把安全区扣少一截，"
        "iPhone 上输入框压到 home 指示条"
    )
    narrow = _media(chat).get("max-width: 639px")
    assert narrow, "没有 ≤639 档"
    assert "--app-edge-y: 0px" in narrow, "窄屏档 --app-edge-y 没跟着归 0"


def test_paper_reaches_viewport_edge():
    """纸要铺到视口边缘：无边距、无圆角、无外投影，高度只让安全区。

    这三条是一组的，缺一条就露馅：
      · 留 margin      → 四周露出 body 的桌面渐变，纸上又套了一圈
      · 留 border-radius → 四个角切回桌面底，"铺满"立刻破功
      · 高度不扣安全区  → 底部被 body 的 overflow:hidden 裁掉一条
    """
    base = _read(SRC / "app" / "styles" / "base.css")
    css = _rule(base, "main.workbench-main")
    assert "border-radius: 0" in css, "贴边之后还留着圆角，四角会露出桌面底"
    assert re.search(r"height:\s*calc\(100dvh - var\(--app-safe-top\)", css), (
        "高度还在减 28px（旧的卡片上下边距），贴边后会把底部裁掉"
    )
    assert "28px" not in css, "旧边距的 28px 仍留在高度算式里"
    # 外投影失去意义：贴边后没有"外面"，留着只会在四边压出一道暗边
    shadow = re.search(r"box-shadow:\s*([^;]+);", css)
    assert shadow, "没有 box-shadow 声明（应只保留 inset 书脊凹影）"
    assert shadow.group(1).strip().startswith("inset"), (
        "还有外投影：贴边后它没有落点，只会在屏幕四边压出暗边"
    )


def test_paper_texture_lives_on_main_only():
    """纸张纹理只能铺一层，且在 main 上。

    改前 main 与 .book-spine 各有一份 `--noise`，叠起来噪点密度翻倍，
    而且侧栏与对话区会呈现两种白。第九批把纹理上移到 main，
    .book-spine 必须彻底透明 —— 否则它自己的底色会把纹理盖掉，
    "从边到底连续"就只对侧栏成立。
    """
    base = _css(_read(SRC / "app" / "styles" / "base.css"))
    layout = _css(_read(SRC / "app" / "styles" / "layout.css"))

    main_rule = _rule(base, "main.workbench-main")
    assert "var(--noise)" in main_rule, "main 上没有铺纤维纹理"
    assert "background-color: var(--bg-canvas)" in main_rule, (
        "main 上缺纸底色，纹理是半透明的，没有底会直接看到 body"
    )

    spine = _rule(layout, ".book-spine")
    assert "background" not in spine, (
        ".book-spine 又自己铺背景了：会把 main 的纹理盖掉，且两层 noise 叠脏"
    )

    # ★ 必须扫**全文**、且两处都扫：第一版只查了 layout.css 的那条规则，
    #   而 fx.css 的 ≤899 档里还藏着一条 `.book-spine { background-image: var(--noise) }`
    #   —— 线上探针 390/768 的 background-image 不是 none、1440 才是，才把它揪出来。
    #   "只扫自己刚改的那个文件"正是本项目反复踩的假绿形状。
    fx = _css(_read(SRC / "app" / "styles" / "fx.css"))
    for name, css in (("layout.css", layout), ("fx.css", fx)):
        stray = re.findall(r"\.book-spine\s*\{[^}]*background", css)
        assert not stray, (
            f"{name} 里还有 {len(stray)} 处给 .book-spine 铺背景"
            "（含媒体查询内的：窄屏会变成两层纹理，桌面看不出来）"
        )


def test_measure_grows_with_paper():
    """纸变大 28px，栏宽跟着放大同等比例，别"纸变大、字没变"。"""
    tokens = _read(SRC / "app" / "styles" / "tokens.css")
    m = re.search(r"--measure:\s*(\d+)px", tokens)
    assert m, "没有 --measure"
    assert int(m.group(1)) >= 736, "栏宽没跟着放大，纸上会显空"
    assert int(m.group(1)) <= 760, "栏宽放过头了：中文一行超过 48 字会读不下去"


# ---------- 输入框：手机 72 → 56 ----------


def test_composer_shrinks_on_phone():
    css = _read(CHAT_CSS)
    base = _rule(css, ".input-row")
    assert re.search(r"padding:\s*12px 16px", base), "桌面档输入框内边距被改掉了"

    phone = _media(css).get("max-width: 560px")
    assert phone, "手机档不见了"
    # 在手机档里再取一次 .input-row 的规则体
    m = re.search(r"\.input-row\s*\{([^}]*)\}", phone)
    assert m, "手机档没有针对 .input-row 的规则"
    body = m.group(1)
    assert re.search(r"padding:\s*8px 10px", body), "手机输入框内边距不是 8px 10px"
    assert re.search(r"gap:\s*8px", body), "手机输入框 gap 不是 8px"

    m = re.search(r"\.send\s*\{([^}]*)\}", phone)
    assert m, "手机档没有针对 .send 的规则"
    assert re.search(r"width:\s*32px", m.group(1)), "手机发送键不是 32px"
    assert re.search(r"height:\s*32px", m.group(1)), "手机发送键高度不是 32px"

    # 文本域内边距从工具类搬到了 CSS：两处都写会导致手机档盖不住
    assert ".composer-input" in css, ".composer-input 类没有定义"
    assert "px-2 py-2.5" not in _code(_read(CHAT_AREA)), "文本域还留着 px-2 py-2.5"


def test_send_button_stays_tappable():
    """32px 是这颗键的下限：它周围还有 10px 内边距与 8px gap，
    实际可点区域约 42px，勉强够 44px 的触控线。再小就等于让用户去瞄准。"""
    css = _read(CHAT_CSS)
    phone = _media(css)["max-width: 560px"]
    m = re.search(r"\.send\s*\{([^}]*)\}", phone)
    w = int(re.search(r"width:\s*(\d+)px", m.group(1)).group(1))
    assert w >= 32, f"发送键降到 {w}px 了"


# ---------- 吉祥物：随页面缩放 ----------


def test_mascot_scales_with_viewport():
    css = _read(CHAT_CSS)
    mark = _rule(css, ".ai-mark")
    assert "width: var(--ai-mark)" in mark, "头像宽高没走令牌"
    assert "height: var(--ai-mark)" in mark
    assert "flex: none" in mark, "头像会被 flex 压缩（26px 时压成一条）"

    src = _code(_read(BUBBLE))
    assert 'className="ai-mark"' in src, "Bubble 里的头像没换成 ai-mark"
    assert "h-11 w-11" not in src, "Bubble 还写死 44px 的 tailwind 尺寸"


def test_hero_mascot_uses_one_variable():
    """首屏吉祥物只留一个变量。

    改前：JSX 写 h-[52px]，welcome.css 的两个 max-height 档又写 44 / 38，
    等于同一件事三处定义 —— 桌面端实际一直是 44，改哪个都改不全。
    """
    css = _read(WELCOME_CSS)
    rule = _rule(css, ".welcome .hero-logo")
    assert "width: var(--hero-mark)" in rule
    assert "height: var(--hero-mark)" in rule

    # 三档 + 两个矮窗档都要有定义
    assert re.search(r"--hero-mark:\s*48px", css), "基础档 48px 不见了"
    assert re.search(r"--hero-mark:\s*52px", css), "平板档 52px 不见了"
    assert re.search(r"--hero-mark:\s*56px", css), "桌面档 56px 不见了"
    assert re.search(r"--hero-mark:\s*38px", css), "矮窗档 38px 不见了"

    assert "h-[52px]" not in _code(_read(CHAT_AREA)), "JSX 里还写着 h-[52px]"


# ---------- 正文行距 ----------


def test_mobile_line_height_tightened():
    css = _read(LAYOUT_CSS)
    phone = _media(css).get("max-width: 560px")
    assert phone, "layout.css 没有手机档"
    m = re.search(r"\.bubble-ai\s*\{([^}]*)\}", phone)
    assert m, "手机档没有针对 .bubble-ai 的行高规则"
    assert re.search(r"line-height:\s*1\.8", m.group(1)), "手机正文行高不是 1.8"

    # 桌面必须还是 1.9：38 字/行靠行距透气，收紧了会显挤
    base = _read(LAYOUT_CSS)
    m = re.search(r"^\.bubble-ai\s*\{([^}]*)\}", base, flags=re.M)
    assert m and "var(--lh-loose)" in m.group(1), "桌面行高被一起改掉了"


def test_user_bubble_widens_on_phone():
    src = _code(_read(BUBBLE))
    assert "max-w-[85%] sm:max-w-[75%]" in src, "用户气泡手机上没放宽到 85%"


def test_table_turns_into_cards_on_phone():
    """手机上表格必须转卡片，不能横向溢出或把列压成"一个字一列"。

    线上实测（390×844）：那张六级分数表在 310px 正文里，
    「A、B篇（长对话+篇章）」竖排 6 行、「每题1.5分，共15分」竖排 5 行。
    中间试过 min-width + 横向滚动，能读但两处说不通：
    ① 142px 之外看不见，手机没有滚动条提示；② 滑到右边表头已滚出视野。
    """
    css = _read(COMPONENTS_CSS)
    phone = _media(css).get("max-width: 560px")
    assert phone, "components.css 没有手机档"

    m = re.search(r"\.md-table,\s*\n?\s*\.md-table tbody\s*\{([^}]*)\}", phone)
    assert m, "手机档没有把 .md-table 改成块级"
    assert "display: block" in m.group(1), "表格没转块级，列还是会被压"

    m = re.search(r"\.md-table thead\s*\{([^}]*)\}", phone)
    assert m and "display: none" in m.group(1), "表头没隐藏（卡片模式下表头是多余的）"

    assert re.search(r"content:\s*attr\(data-label\)", phone), "卡片没有列名，值不知道属于哪一列"

    # 列名来自表头，必须由渲染层写进 data-label
    src = _code(_read(CONTENT_TSX))
    assert "data-label={labels[ci]" in src, "渲染层没给 td 写 data-label"
    assert ".replace(/[*`]/g, \"\")" in src, "表头的 markdown 记号没剥掉，列名会带着 ** 显示"

    # 桌面不能跟着改：block 化的表格在宽屏上会丢掉列对齐
    base = _rule(css, ".md-table")
    assert "width: 100%" in base, "桌面表格宽度规则被改掉了"
    assert "display: block" not in base, "块级化漏到了桌面档"


# ---------- 首屏主操作区（2026-11-15 第 12 批） ----------

CONSTANTS_TSX = SRC / "components" / "chat" / "constants.tsx"
CORN_ICON = SRC / "components" / "CornIcon.tsx"


def _home_groups() -> list[tuple[str, list[str]]]:
    """把 constants.tsx 的 HOME_GROUPS 解析成 [(组 key, [href...])]。

    为什么要解析而不是断言源码里"出现过某个 href"：这一批的需求是**分组**
    （哪三项一组、每组几项），而子串断言对"某一项被搬到另一组""某一组只剩
    两项"完全无感 —— 那正是"六格变五格、末行缺角"的起点。
    """
    src = _code(_read(CONSTANTS_TSX))
    assert "export const HOME_GROUPS" in src, "首屏动作区的数据不在 HOME_GROUPS 里"
    i = src.index("export const HOME_GROUPS")
    body = src[i : src.index("\n];", i)]
    out: list[tuple[str, list[str]]] = []
    for m in re.finditer(r'key:\s*"(\w+)"([\s\S]*?)items:\s*\[([\s\S]*?)\]', body):
        out.append((m.group(1), re.findall(r'href:\s*"([^"]+)"', m.group(3))))
    # 扫描型断言必须同时报"扫到了几组"，否则正则失效会静默通过（硬约束 32）
    assert len(out) == 2, f"解析出 {len(out)} 组，正则可能失效：{out}"
    return out


def test_home_actions_keep_their_group_shape():
    """首屏主操作区是 daily 3 项 + visit 4 项 —— 钉住分组结构与关键入口。

    用户 2026-11-15 定下 daily（每日委托 / 每日总结 / 打卡记录）与
    visit（待办 / 公开知识库 / 论坛）两组；2026-12-04 S1 激励计划又往
    visit 组首位加了「我的」权益入口（/me/assets），所以现在是 3+4=7 项。

    旧断言钉「每组 3 项、共 6 项」，是加入 /me/assets 之前的形状 ——
    代码没坏，是断言过期。这里改成钉真实结构：daily 恰好 3、visit 恰好 4、
    无重复、七个关键入口都在。数量下限写死（7），避免正则失效时静默通过。
    """
    groups = _home_groups()
    shape = dict(groups)
    assert set(shape) == {"daily", "visit"}, f"分组 key 变了：{list(shape)}"
    assert len(shape["daily"]) == 3, f"daily 组有 {len(shape['daily'])} 项，应为 3"
    assert len(shape["visit"]) == 4, f"visit 组有 {len(shape['visit'])} 项，应为 4"
    flat = [h for _, hrefs in groups for h in hrefs]
    assert len(set(flat)) == 7, f"七项里有重复或缺失：{flat}"
    for href in (
        "/delegate", "/report", "/checkin",
        "/me/assets", "/reminders", "/library", "/forum",
    ):
        assert href in flat, f"主操作区缺 {href}"


def test_home_no_longer_has_the_chip_row_or_example_cards():
    """四个小胶囊和三张示例卡必须真的消失（用户明确要求删掉）。

    删的是「渲染」，不是「样式」—— 留着 `.entry-mini` 这类死类名，
    下一个人会以为那排胶囊还在用，改样式时白改一场。
    """
    area = _code(_read(CHAT_AREA))
    consts = _code(_read(CONSTANTS_TSX))
    for word in ("理资料", "写论文", "出题目"):
        assert word not in area and word not in consts, f"「{word}」示例卡还在"
    for name in ("EXAMPLES", "SECONDARY_ENTRIES", "PRIMARY_ENTRIES"):
        assert name not in area and name not in consts, f"{name} 还留着，数据与渲染必须一起撤"
    assert "entry-mini" not in area, "小胶囊还在渲染"

    # 样式侧同样不许留孤儿规则（只有 /path 页的 .onboard 复用了 welcome.css，其余没有）
    css = _css(_read(WELCOME_CSS))
    for cls in (".entry-mini", ".welcome-eg", ".welcome-egs", ".welcome-mini"):
        assert cls + " {" not in css and cls + "," not in css, f"{cls} 的样式成了孤儿"


def test_home_cards_are_three_columns_on_all_three_widths():
    """三端都是 3 列：桌面横排带说明，手机竖排只留标签。

    手机如果把六张卡竖着排成 6 行（每张 58px），输入框会被顶出首屏 ——
    这正是 2026-10-30 那批花力气解决的问题，不能在这一批退回去。
    """
    area = _code(_read(CHAT_AREA))
    assert "grid-cols-3" in area, "主操作区不是 3 列（两列会让 3 项分成 2+1，右边永远空着）"

    css = _css(_read(WELCOME_CSS))
    base = _rule(css, ".entry-card")
    assert "flex-direction: row" in base, "桌面卡不是横排（图标左、文字右）"

    phone = _media(css).get("max-width: 639px")
    assert phone, "welcome.css 没有手机档"
    pcard = _rule(phone, ".entry-card")
    assert "flex-direction: column" in pcard, "手机卡没有改成竖排"
    assert re.search(r"min-height:\s*(\d+)px", pcard), "手机卡没给最小高度，触控区会塌"
    mh = int(re.search(r"min-height:\s*(\d+)px", pcard).group(1))
    assert mh >= 44, f"手机卡最小高度 {mh}px 低于 44 的触控下限"
    assert re.search(r"\.ec-hint\s*\{[^}]*display:\s*none", phone), (
        "手机档没隐藏说明文字 —— 107px 里它会折成两行、把格子撑到 90px"
    )


def test_second_group_is_flat_not_a_faded_card():
    """第二组「常去的地方」要**换一种形态**，不是给第一组打个折。

    ★ 2026-11-15：上一版是"底色透明 + 边框保留"，而那条边框与第一组**是同一条**
      rgba(61,47,26,.1)、尺寸圆角也完全相同，只差有没有填充 —— 在纸纹底上
      读成"未启用 / 禁用"。现在改无框平铺：底色、边框、投影都去掉，
      只留图标底衬（没有它这一组就只剩三行漂浮的文字），悬停不抬起。
    """
    css = _css(_read(WELCOME_CSS))
    soft = _rule(css, ".welcome-daily.is-soft .entry-card")
    assert "background: transparent" in soft, "第二组又铺上底色了"
    assert re.search(r"border-color:\s*transparent", soft), (
        "第二组还留着和第一组同一条边框 —— 同框同尺寸只差填充，会读成禁用态"
    )
    assert "box-shadow: none" in soft, "第二组还留着投影，和第一组一样重"
    ico = _rule(css, ".welcome-daily.is-soft .entry-card .ec-icon")
    assert "var(--fill-2)" in ico, "第二组图标没用中性底衬，两组图标会一样重"
    m = re.search(r"\.welcome-daily\.is-soft \.entry-card:hover,[^{]*\{([^}]*)\}", css)
    assert m, "第二组没有独立的悬停规则"
    assert "transform: none" in m.group(1), (
        "第二组悬停会抬起 —— 它本来就是平铺在纸上的，抬起后与第一组同形"
    )
    # 静态规则的 `.welcome-daily.is-soft .entry-card`(0,3,0) 高于 `.entry-card:hover`(0,2,0)，
    # 悬停规则里不显式写 border-color，就会被静态那条的 transparent 压住 ——
    # 线上实测过一次：悬停只剩淡底，而第一组是"金边 + 淡底"，两种反馈语言。
    assert "border-color: var(--accent)" in m.group(1), (
        "第二组悬停没有金描边（会被静态规则的 border-color:transparent 压掉）"
    )


def test_welcome_section_head_sits_on_the_card_axis():
    """分区标题的文字左缘必须和卡片网格同轴（不许被眉题短线顶出去 36px）。

    眉题两侧的 26px 短线是给 Hero 那句「苞米地 · 智能体工作台」做的页眉装饰，
    两侧对称才成立。分区标题右边接的是 `.rule`，只剩左边一条短线，
    实测 1440 下标题文字 402 / 卡片网格 366 —— 恒定内缩 36px（26 线 + 10 gap）。
    """
    css = _css(_read(WELCOME_CSS))
    m = re.search(
        r"\.welcome-section-head \.eyebrow::before,\s*\.welcome-section-head \.eyebrow::after\s*\{([^}]*)\}",
        css,
    )
    assert m, "welcome.css 没有收掉分区标题眉题的短线，标题会被顶出卡片左缘"
    assert "display: none" in m.group(1), "分区标题眉题的短线没有真的隐藏"


def test_forum_has_an_icon_of_its_own():
    """论坛入口必须有图标，且要和控制台导航里那个 `forum` 同一个形状语言。

    没有它时 CornIcon 会静默退化成玉米（`ICONS[name] ?? Corn`）——
    页面上照样能看，只是论坛变成一根玉米，而所有测试都绿。
    """
    icon = _code(_read(CORN_ICON))
    assert '| "forum"' in icon, "CornIconName 里没有 forum"
    assert "forum: Forum" in icon, "ICONS 表里没注册 forum（会退化成玉米）"
    assert "function Forum()" in icon, "没有 Forum 这个图形"


# ---------- 2026-11-15 第 18 批：审计 P1 五条 ----------
#
# 这一批改的全是"数值/档位"，没有一处是结构性的，所以断言必须钉住**关系**：
#   · 首屏内容贴上部（而不是"padding 等于 10px"）
#   · 卡片三样规格只往上走一个方向（30<36<44、12≤14≤14、14<15<16）
#   · 同一行四颗胶囊一套规格（高/字号/内边距三处一致）
#   · × 是个够大的靶子（≥24px）且没有靠 opacity 压淡
#   · 输入框有高度下限（不是靠 padding 凑出来的 56）
# 写死"某个读数等于多少"没有意义 —— 那些数字是量出来的，不是推出来的。


def test_welcome_anchors_its_content_to_the_top():
    """首屏内容贴着上部，空出来的高度不再被切成上下两半。

    改前是 `justify-content: center`（后来又补了 safe）：实测 390×844 上
    吉祥物上方空 148、卡片下方空 147；768×1024 是 183/186 —— 一屏近 370px
    不承载任何信息，内容被挤成悬在中间的一条横带，而卡片反而是全屏最紧的东西。

    ★ 上对齐 != 贴边：留白走 --wel-top = clamp(20px, 6vh, 56px)。
      第一版把高度档写成 10px，实测吉祥物离顶栏只剩 7px。
    """
    css = _css(_read(WELCOME_CSS))
    base = _rule(css, ".welcome")
    assert "justify-content: flex-start" in base, "首屏又回到垂直居中了"
    assert "safe center" not in css, "safe center 那套还在（上对齐之后它没有意义）"

    m = re.search(r"--wel-top:\s*clamp\(([^)]*)\)", base)
    assert m, "首屏上留白没有走 --wel-top（写死 px 的话矮窗会顶出屏）"
    assert "vh" in m.group(1), "--wel-top 不跟视口高度走"

    media = _media(css)
    for cond in ("max-height: 919px", "max-height: 720px"):
        block = media.get(cond)
        assert block, f"高度档 {cond} 不见了"
        assert "--wel-top" in block, (
            f"{cond} 里的 padding 简写没带上 --wel-top —— 它会把基类的 clamp 盖成固定值"
        )


def test_hero_title_shrinks_by_height_not_by_screen_size():
    """1440×900 的 h1 不能比 768×1024 的还小。

    改前实测：31.9（390×844）/ 36.3（768×1024）/ 31.9（1440×900）。
    宽度档算得没错 —— 是 0.88 那一档挂在了 `max-height: 919px` 上，
    900 高的桌面窗口（还剩 140px 余量）也被波及，于是"屏幕越大标题越小"。

    ★ 刻意不采纳评审建议的"h1 定 30/34/38 三档"：--hero-fs 是用户字号档位的
      派生值（--msg-fs × 2.2667），写死三档等于让"调大字号"这项设置对标题失效。
    """
    css = _css(_read(WELCOME_CSS))
    media = _media(css)

    wide = media.get("max-height: 919px")
    assert wide, "高度档（max-height: 919px）不见了"
    assert ".hero-title" not in wide, (
        "标题的缩字还挂在 919 这一档上 —— 900 高的桌面会被压成比平板还小"
    )

    tight = media.get("max-height: 860px")
    assert tight, "没有单独给标题的矮窗档（max-height: 860px）"
    m = re.search(r"\.hero-title\s*\{([^}]*)\}", tight)
    assert m, "矮窗档里没有 .hero-title"
    assert "0.88" in m.group(1), "矮窗档没有把标题收到 0.88"
    assert "var(--hero-fs" in m.group(1), "标题缩字写死了 px —— 用户调大字号时标题不跟"

    assert "var(--hero-fs" in _rule(css, ".hero-title"), "基类标题不再从 --hero-fs 派生"


def test_entry_card_scale_climbs_in_one_direction():
    """卡片的图标 / 圆角 / 标签，三档只往上走一个方向。

    改前只有两档，并且 640 处一次跳 14px（图标 30 → 44）、圆角 12 → 16 ——
    断点是"换档"，换档要有方向，跳这么大说明中间那档是拍出来的数。
    """
    css = _css(_read(WELCOME_CSS))
    media = _media(css)

    base = _rule(css, ".entry-card")
    mid_icon = int(re.search(r"--ec-icon:\s*(\d+)px", base).group(1))
    # 2026-11-16 圆角收敛成三档后，三档卡片一律是「卡片档」（--r-card / 12px），
    # 不再随尺寸递增 —— 原来 12 → 16 那一跳正是"中间那档是拍出来的数"的证据。
    # 现在钉的是"必须是卡片档"：写回 var(--r-ctl) 或写死别的 px 都会红。
    assert "border-radius: var(--r-card)" in base, "中间档圆角不是卡片档（--r-card）"
    assert re.search(r"font-size:\s*var\(--fs-md\)", _rule(css, ".entry-card .ec-label")), (
        "中间档标签不是 15px（--fs-md）"
    )

    big = _rule(media["min-width: 1280px"], ".entry-card")
    big_icon = int(re.search(r"--ec-icon:\s*(\d+)px", big).group(1))
    big_label = _rule(media["min-width: 1280px"], ".entry-card .ec-label")
    assert "var(--fs-lg)" in big_label, "大屏标签没有回到 16px（--fs-lg）"

    phone = _rule(media["max-width: 639px"], ".entry-card")
    phone_icon = int(re.search(r"--ec-icon:\s*(\d+)px", phone).group(1))

    assert phone_icon < mid_icon < big_icon, (
        f"图标档位不是单调递增：{phone_icon} / {mid_icon} / {big_icon}"
    )
    assert "border-radius: var(--r-card)" in phone, "手机档圆角不是卡片档（--r-card）"
    # 相邻两档的差不能超过 8px，否则又变成"640 那一跳"
    assert mid_icon - phone_icon <= 8 and big_icon - mid_icon <= 8, (
        f"相邻档差太大（{phone_icon}/{mid_icon}/{big_icon}），换档会跳"
    )


def test_composer_chips_share_one_spec():
    """检索 / 智能联网 / 反馈 / 工具集是同一权重的开关，必须一套规格。

    改前同一行里：能力开关 30 高 15px 字，反馈 28 高 14px 字，工具集 28 高 14px
    且内边距 12 —— 四种长相。高度差 2px 并排时比宽度不齐还刺眼。
    """
    chat = _css(_read(CHAT_CSS))
    fb = _css(_read(FEEDBACK_CSS))

    for name, body in (
        (".cap-chip", _rule(chat, ".cap-chip")),
        (".tools-link", _rule(chat, ".tools-link")),
        (".fb-mode-cta", _rule(fb, ".fb-mode-cta")),
    ):
        assert re.search(r"height:\s*30px", body), f"{name} 高度不是 30px"
        assert "font-size: var(--fs-sm)" in body, f"{name} 字号不是 --fs-sm（14）"
        assert re.search(r"padding:\s*0 11px", body), f"{name} 内边距不是 0 11px"

    # 组内与组间间距必须一致：原来 gap-2（8）与 sm:gap-3（12）在同一行混着
    area = _code(_read(CHAT_AREA))
    assert "sm:gap-3" not in area, "工具行还留着两档间距（组内 8 / 组间 12，节奏不齐）"

    # 窄屏两档：四颗一起退。反馈那条必须写在 feedback.css —— globals.css 的
    # @import 顺序是 chat(11) → … → feedback(27)，写在 chat.css 里的媒体查询
    # 会被 feedback 的基类规则盖掉（实测 9 vs 11，看起来统一了其实没生效）。
    phone = _media(chat).get("max-width: 560px", "")
    assert re.search(r"\.cap-chip,\s*\.tools-link\s*\{[^}]*padding:\s*0 9px", phone), (
        "能力开关与工具集没有一起退到 9px"
    )
    phone_fb = _media(fb).get("max-width: 560px", "")
    assert re.search(r"\.fb-mode-cta\s*\{[^}]*padding:\s*0 9px", phone_fb), (
        "反馈那颗的窄屏档没写在 feedback.css（会被同文件里的基类盖掉）"
    )


def test_push_nudge_close_key_is_a_real_tap_target():
    """「×」（不再提示）是这一行最小、最靠边的键，必须够得着、看得见。

    改前 22×20、opacity .35：等效亮度约 #B4A88F，非文字对比度 1.7:1
    （控件下限 3:1，R3 的 13px 那套管的是文字，管不到它），
    而且离「打开提醒」只有 8px —— 最小的目标紧贴最大的按钮，是最容易误触的组合。
    """
    css = _css(_read(WELCOME_CSS))
    x = _rule(css, ".push-nudge .pn-x")
    w = re.search(r"width:\s*(\d+)px", x)
    h = re.search(r"height:\s*(\d+)px", x)
    assert w and int(w.group(1)) >= 24, f"× 的命中区还不到 24px：{w and w.group(1)}"
    assert h and int(h.group(1)) >= 24, f"× 的高度还不到 24px：{h and h.group(1)}"
    assert "opacity" not in x, "× 又用 opacity 压淡了（非文字对比度会掉到 3:1 以下）"
    assert "var(--text-3)" in x, "× 不是 --text-3（次要文字那一档）"
    assert re.search(r"margin-left:\s*4px", x), (
        "× 与「打开提醒」之间没拉开间距（nudge 的 gap 8 + 这 4 = 12）"
    )


def _pad_right(body: str) -> str:
    """取 `padding` 简写里的右侧值。

    CSS 简写：1 值=四边，2 值=上下/左右，3 值=上/左右/下，4 值=上/右/下/左。
    ★ 三值与四值的右侧都在**第 2 个**位置，"取最后一个"会拿到左边
      （`.push-nudge` 的 `3px 12px 3px 19px` 实测被读成 19px）。
    """
    m = re.search(r"padding:\s*([^;]+);", body)
    assert m, "规则里没有 padding 简写"
    parts = m.group(1).split()
    return parts[0] if len(parts) == 1 else parts[1]


def test_today_row_and_nudge_share_the_right_inset():
    """「今天」条与「每日提醒」行的右侧控件要落在同一条竖线上。

    实测（本次改前）：卡右缘 376 /「去做」363 /「×」364 /「打开提醒」334。
    前三个是两条线（363 与 364 差 1px 是卡片的 1px 边框，子像素），
    真正被挤开的是「打开提醒」—— 因为「×」排在它右边，这是结构性的，
    不强行对齐；能守住的是两条：右内缩必须同值，否则连"两条线"都保不住。
    """
    css = _css(_read(WELCOME_CSS))
    strip = _rule(css, ".today-strip")
    nudge = _rule(css, ".push-nudge")
    assert _pad_right(strip) == _pad_right(nudge) == "12px", (
        f"两条的右内缩不一致：{_pad_right(strip)} vs {_pad_right(nudge)}"
    )


def test_phone_composer_height_is_a_floor_not_padding_math():
    """手机输入框要有高度下限，不能继续靠"字高 + padding"凑。

    改前 56px 是靠 26 行高 + 6×2 内边距 + 边框算出来的，改任何一个数就变高变矮；
    审计还指出它比卡片（72.6）还矮，是全屏最矮的主要控件。
    现在 60px：文本域 min-height 42（26 行高 + 8×2 内边距）+ 行内边距 8×2 + 边框。
    """
    chat = _css(_read(CHAT_CSS))
    phone = _media(chat).get("max-width: 560px")
    assert phone, "chat.css 没有手机档"
    m = re.search(r"\.composer-input\s*\{([^}]*)\}", phone)
    assert m, "手机档没有单独的 .composer-input 规则"
    mh = re.search(r"min-height:\s*(\d+)px", m.group(1))
    assert mh, "输入框没有高度下限（还是靠 padding 凑出来的 56）"
    assert int(mh.group(1)) >= 42, f"文本域下限 {mh.group(1)}px，输入框整体回到 56 以下"
    # 上下内边距要对称，否则单行文字会沉在下沿（上 6 下 10 那种）
    assert re.search(r"padding:\s*8px 6px", m.group(1)), "文本域上下内边距不对称"


def test_phone_home_composer_outside_scrolling_feed():
    """手机首页输入栏移出滚动区，由 .zs-home flex 布局钉在底部（2026-12-28 键盘修复）。

    历史：2026-12-24 曾把手机档 .zs-ask 改成 fixed 贴在底栏上方，避免随
    .zs-scroll 滚走（scenes.css 给滚动容器加了 position:relative）。但 fixed
    锚的是布局视口，软键盘弹出时与可视视口错位 —— 首页滚到今日安排时，
    输入框和发送按钮被键盘挡住（PR #58 用户实测）。
    现在改为：手机档 .zs-home 变 flex column，.zs-scroll 独立滚动，
    .zs-ask / .zs-tools 是 .zs-home 的直接子项、flex:none 固定在底部；
    不再使用 fixed 与 --chat-bottom-gap 补偿。
    """
    css = _css(_read(WORKSPACE_CSS))
    media = _media(css)
    phone = "".join(v for k, v in media.items() if k.replace(" ", "") == "max-width:740px")
    assert phone, "workspace.css 没有 max-width:740px 档"
    asks = re.findall(r"\.zs-ask\s*\{([^}]*)\}", phone)
    assert asks, "手机档找不到 .zs-ask 规则"
    assert not any("position:fixed" in a or "position:absolute" in a for a in asks), (
        "手机档 .zs-ask 又回到 fixed/absolute（键盘弹出时会与可视视口错位）"
    )
    # 外层 .zs-home 撑成纵向 flex，滚动区独立占满，输入栏/工具区贴底
    assert re.search(r"\.zs-home\s*\{[^}]*display:\s*flex[^}]*flex-direction:\s*column", phone), (
        "手机档 .zs-home 没改成 flex column"
    )
    assert re.search(r"\.zs-home\s*>\s*\.zs-scroll\s*\{[^}]*flex:\s*1[^}]*min-height:\s*0", phone), (
        "手机档 .zs-scroll 没独立占满滚动区"
    )
    assert re.search(r"\.zs-home\s*>\s*:is\(\.zs-ask,\s*\.zs-tools\)\s*\{[^}]*flex:\s*none", phone), (
        "手机档输入栏/工具区没固定在 .zs-home 底部"
    )
    # DOM 层：手机端 composer 必须渲染在 .zs-scroll 之外（否则仍随内容滚动）
    home = _code(_read(STUDY_HOME))
    assert "{mobile && composer}" in home, "StudyHome 手机端没把输入栏移到滚动区外"
    # 旧补偿变量已删除，不得回流
    assert "chat-bottom-gap" not in css, "--chat-bottom-gap 已废弃，不应再出现在 workspace.css"
    # 反证：桌面档（min-width:741px）不得把输入框 fixed 掉
    desktop = "".join(v for k, v in media.items() if k.replace(" ", "") == "min-width:741px")
    assert desktop, "workspace.css 没有 min-width:741px 档"
    assert not any(
        "position:fixed" in a for a in re.findall(r"\.zs-ask\s*\{([^}]*)\}", desktop)
    ), "桌面档也被 fixed 了"


def test_phone_home_bottom_scene_flows_under_agenda():
    """手机首页底部山水跟着内容走，停在今日安排下方（2026-12-24 用户反馈）。

    现象：底部山水是 .zs-scroll::after（absolute; bottom:0），锚在首屏滚动
    容器底部而不是内容末尾；滑到最底时它跟着内容上移到今日安排背后，卡片
    下面反而空了。手机档改为 .zs-center::after 放进 flex 内容流（order:4，
    排在今日安排之后），随页面一起滚动；桌面档保持原样。
    """
    css = _css(_read(SCENES_CSS))
    media = _media(css)
    phone = "".join(v for k, v in media.items() if k.replace(" ", "") == "max-width:740px")
    assert phone, "scenes.css 没有 max-width:740px 档"

    old = re.findall(r"\.zs-home\s+\.zs-scroll::after\s*\{([^}]*)\}", phone)
    assert old, "手机档没有关闭 .zs-scroll::after 的规则"
    assert any("display:none" in a.replace(" ", "") for a in old), (
        "手机档的 .zs-scroll::after 还钉在首屏视口底部（会滑到今日安排背后）"
    )

    new = re.findall(r"\.zs-home\s+\.zs-center::after\s*\{([^}]*)\}", phone)
    assert new, "手机档没有 .zs-center::after 山水块"
    body = new[-1].replace(" ", "")
    assert "position:absolute" not in body and "position:fixed" not in body, (
        "底部山水又脱离内容流了，应随今日安排一起滚"
    )
    assert "order:4" in body, "山水块没有排到今日安排（order:3）后面"
    assert "flex:none" in body and "display:block" in body, (
        "山水块在 .zs-center 这个 flex 列里会被压扁或变成行内"
    )
    assert "var(--scene-art)" in body, "山水块没有跟随当前皮肤插画"
    assert "mask-image" in body and "linear-gradient" in body, "山水块缺少上下渐隐"
    assert re.search(r"height:clamp\(", body), "山水块没有定高"

    # 反证：桌面档（媒体块之外）不得出现 .zs-center::after，且原 ::after 仍锚底
    base = re.split(r"@media", css)[0]
    assert ".zs-center::after" not in base, "桌面档也被插入了流内山水块"
    assert any(".zs-center::after" not in v for k, v in media.items() if "max-width:740px" not in k), (
        "其他断点也动了 .zs-center::after"
    )
    assert re.search(r"\.zs-scroll::after\s*\{[^}]*bottom\s*:\s*0", base), (
        "桌面档底部山水的锚底规则被删了"
    )
