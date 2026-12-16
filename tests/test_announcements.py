"""更新说明：内容纪律 + 「不拦路」这条机制本身。

2026-12-16 起公告从全屏强制页降级为「可关闭小提示 + 展开详情」（B 方案，
见 AnnounceModal 顶部注释）。首屏要能直接提问，所以原先钉住"无出口/触底
解锁/Esc 无效"的测试整段换成钉住新边界；期号、预览、挂载、语气断言保留。

必须由测试钉住的两件事：

  一、期号与已读键
     已读判定是 `baomi.announce.v1.<uid>.<期号 id>`。**id 复用不会报错**，
     只是读过那一期的人再也不会看到 —— 静默失效，而且发现不了。
     所以这里把用过的 id 写成一份冻结清单，新一期必须不在里面。

  二、不拦路的三条边界
     ① 多条随时可关的出口（× / 知道了 / Esc / 预览也能关），没有一条要求滑到底；
     ② 已读键带期号，关掉后换一期会重新看到；
     ③ 新用户先读四步引导，公告顺延（不叠层）。
     任意一条丢了，用户又会被拦在首屏外面，而页面上看不出异常。

★ 假绿防护（沿用 test_chat_layout 的三条）：
  1. 断言源码前先 `_code()` 剥注释 —— 组件注释里会写「没有关闭按钮」这类
     旧机制的话，不剥的话断言会被注释骗过。
  2. 每条扫描型断言都配数量下限，正则一失效就红。
  3. 文案断言按**逐条**判，不做整文件子串 —— 一个词在注释里出现一次就够骗过整文件。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

ANN_TS = SRC / "lib" / "announcements.ts"
MODAL = SRC / "components" / "announce" / "AnnounceModal.tsx"
# 对话页 2026-11-18 搬进 (console) 路由组（合并外壳），路由组不进 URL
HOME = SRC / "app" / "(console)" / "page.tsx"
CONSOLE_LAYOUT = SRC / "components" / "console" / "ConsoleLayout.tsx"

# ★ 发布过的期号。新一期**必须**不在这个集合里（id 复用 = 老用户永远看不到）。
USED_IDS = {"2026-11", "2026-11-b"}

# 产品周报腔。公告的语气是「同学在群里跟你讲」，不是「本次更新聚焦三大方向」。
FORBIDDEN = (
    "赋能",
    "闭环",
    "一站式",
    "助力",
    "体验升级",
    "全方位",
    "本次更新聚焦",
    "生态化",
    "焕新",
)


def _read(p: Path) -> str:
    assert p.is_file(), f"文件不在了：{p}"
    return p.read_text(encoding="utf-8")


def _code(src: str) -> str:
    """剥掉块 / 行注释（注释里的话不算数）。

    ★ 只剥 `/* */` 与整行 `//`，**不做** `{/* */}` 那种花括号成对剥离 ——
      `\\{\\s*/\\*.*?\\*/\\s*\\}` 在 JSX 里会从函数签名的 `{` 一路吃到
      第一个 `*/`，一份 9.4KB 的文件剥完只剩 4KB，而症状是
      「`const key` 找不到」这种莫名其妙的报错（本文件第一版就栽在这里）。
    """
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"^\s*//.*$", "", src, flags=re.M)
    return src


def _entries() -> list[dict]:
    """把 ANNOUNCEMENTS 数组按 `id:` 切成一期一块，返回原始文本块。

    不引 JS 解析器：这里只需要「几期、每期几条、正文多长」，
    正则 + 切片足够；真正的结构由 tsc 保证。
    """
    raw = _code(_read(ANN_TS)).split("export const ANNOUNCEMENTS")[1]
    starts = [m.start() for m in re.finditer(r'^\s{4}id:\s*"', raw, flags=re.M)]
    assert len(starts) >= 3, f"只切到 {len(starts)} 期，数组结构变了"
    blocks = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(raw)
        blocks.append(raw[s:e])
    return blocks


def _str(block: str, key: str) -> str:
    """取 `key: "..."`，支持 `"a" + "b"` 这种跨行拼接。"""
    m = re.search(rf'{key}:\s*((?:"(?:[^"\\]|\\.)*"\s*\+?\s*)+)', block)
    assert m, f"这一期没有 {key}"
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
    return "".join(parts)


def _plain(s: str) -> str:
    """去掉行内标记，得到用户实际读到的字数。"""
    return s.replace("**", "").replace("==", "")


def test_issue_ids_are_never_reused():
    ids = [re.search(r'id:\s*"([^"]+)"', b).group(1) for b in _entries()]
    assert len(ids) == len(set(ids)), f"期号重复：{ids}"
    newest = ids[0]
    assert newest not in USED_IDS, f"新一期用了旧 id（{newest}），读过的人不会再弹"
    # 二期以上：确认它真的是「新的一期」而不是把上一期改了内容
    assert newest.startswith("2026-11"), f"期号命名漂了：{newest}"


def test_latest_issue_is_the_one_shipping_now():
    b = _entries()[0]
    assert re.search(r'label:\s*"第 3 期"', b), "最新一期不是第 3 期"
    assert _str(b, "date") == "2026 年 11 月 15 日"
    assert _str(b, "title").startswith("十一月更新 · "), "标题没跟上一期的写法"
    assert len(_plain(_str(b, "lead"))) >= 30, "lead 太短，等于没摘要"


def test_change_numbers_are_sequential():
    for b in _entries():
        nos = re.findall(r'no:\s*"(\d{2})"', b)
        assert nos, "这一期一条正文都没有"
        assert nos == [f"{i:02d}" for i in range(1, len(nos) + 1)], f"编号不连续：{nos}"
    # 强制读的代价是篇幅：这一期最多 5 条，多了读不完也记不住。
    # 只钉最新一期 —— 第 1 期是 6 条（历史事实，不追改），规则从这一期起生效。
    nos = re.findall(r'no:\s*"(\d{2})"', _entries()[0])
    assert len(nos) <= 5, f"正文 {len(nos)} 条，超出一期能读完的量"


def test_each_paragraph_stays_within_three_lines():
    newest = _entries()[0]
    for b in _entries():
        for chunk in b.split('no: "')[1:]:
            body = _str(chunk, "body")
            n = len(_plain(body))
            assert 10 <= n <= 130, f"正文 {n} 字，手机上超过三行：{body[:20]}…"
            # 补充条目只在 `points: [...]` 里数。按缩进数会把正文第二行也算进来 ——
            # 正文续行与条目同一个缩进，第一版就是这么误判出「5 条」的。
            sec = re.search(r"points:\s*\[(.*?)\]", chunk, re.S)
            pts = re.findall(r'"((?:[^"\\]|\\.)*)"', sec.group(1)) if sec else []
            assert len(pts) <= 6, f"补充条目 {len(pts)} 条，太多了"
            # 条目数与单条长度只钉最新一期：第 1 期有一条 88 字、有一项 5 个条目
            # （都是历史事实，不追改）。规则从这一期起生效 —— 否则断言一上线就是红的，
            # 红久了就没人看。
            if b is newest:
                assert len(pts) <= 4, f"补充条目 {len(pts)} 条，太多了"
                for p in pts:
                    assert len(_plain(p)) <= 60, f"补充条目太长：{p[:16]}…"


def test_minors_are_a_list_not_a_paragraph():
    for b in _entries():
        sec = b.split("minors: [")[1] if "minors: [" in b else ""
        n = len(re.findall(r'^\s{6}"', sec, flags=re.M))
        assert 0 < n <= 8, f"细修 {n} 条（0 说明解析失效，>8 说明在堆流水账）"


def test_inline_markup_is_balanced():
    """只支持 **加粗** 与 ==着色==。少一个符号，页面上就会露出星号。"""
    for b in _entries():
        for s in re.findall(r'"((?:[^"\\]|\\.)*)"', b):
            assert s.count("**") % 2 == 0, f"加粗没闭合：{s[:30]}"
            assert s.count("==") % 2 == 0, f"着色没闭合：{s[:30]}"


def test_no_product_weekly_speak():
    allstr = " ".join(
        re.findall(r'"((?:[^"\\]|\\.)*)"', _code(_read(ANN_TS)).split("ANNOUNCEMENTS")[1])
    )
    assert len(allstr) > 1000, "取到的文案太少，正则可能失效"
    hit = [w for w in FORBIDDEN if w in allstr]
    assert not hit, f"公告里出现了产品周报腔：{hit}"


# ---------------------------------------------------------------- 机制本身


def test_tip_has_multiple_immediate_exit_affordances():
    """B 方案：四条出口随时可关，没有一条要求「滑到底」。"""
    code = _code(_read(MODAL))
    # ① 小提示上有可见 ×（不是只有 aria-label）
    assert "ann-x" in code and 'aria-label="关闭更新提示"' in code, "小提示没有关闭按钮"
    # ② 全文详情右上角 × + 底部「知道了」
    assert 'aria-label="关闭更新说明"' in code, "全文没有关闭按钮"
    assert "知道了" in code, "全文底部没有关闭按钮"
    # ③ 点开看全文的入口还在（否则降级成了纯通知，读不到内容）
    assert "看看改了啥" in code, "没有展开详情的入口"
    # ④ 旧强制机制必须彻底消失：一旦回来就是首屏拦路
    assert "unlocked" not in code, "触底解锁机制又回来了"
    assert "BOTTOM_EPS" not in code, "触底判定又回来了"
    assert not re.search(r"disabled=\{!unlocked\}", code), "按钮又被锁住了"


def test_esc_closes_immediately():
    """Esc 随时能关 —— 旧版「没解锁时吃掉 Esc」是首屏拦路的一部分。"""
    code = _code(_read(MODAL))
    assert re.search(r'if\s*\(e\.key\s*!==\s*"Escape"\)\s*return;', code)
    esc = code.split('e.key !== "Escape"')[1][:200]
    assert "close()" in esc, "Esc 关不掉公告"
    assert "if (!unlocked)" not in esc, "Esc 又被触底锁拦住了"


def test_preview_can_be_closed_in_session():
    """?ann= 预览的 open 恒为真，必须靠本地 closed 状态才能关掉当次面板。

    2026-12-16 真机走查抓到的 bug：只写 useDismissed 时预览点 × 没反应。
    """
    code = _code(_read(MODAL))
    assert "const [closed, setClosed]" in code, "没有本地关闭状态，预览关不掉"
    assert re.search(r"!closed\s*&&\s*\(isDebug", code), "closed 没进 open 条件"
    assert re.search(r"setClosed\(true\)", code), "close() 没设置 closed"
    # 反证：三个出口都走同一个 close，不能有人漏用 dismiss 导致预览关不掉
    assert code.count("onClick={close}") >= 3, "有关闭按钮没走 close()"


def test_tip_is_not_modal_and_does_not_steal_focus():
    """首屏要能直接提问：提示是 role=status、详情不宣称 aria-modal、不抢焦点。"""
    code = _code(_read(MODAL))
    assert 'className="ann-tip" role="status"' in code, "小提示不是 status，会被读屏当弹窗"
    assert 'role="dialog"' in code, "全文没有 dialog 语义"
    assert 'aria-modal="true"' not in code, "全文声明了模态，读屏会屏蔽背景输入框"
    # 旧版的 focusin 守卫会把焦点从输入框抢回公告，必须彻底消失
    assert "onFocusIn" not in code, "焦点守卫还在，会抢走输入框焦点"


def test_guide_goes_first_for_new_users():
    """新用户先撞四步引导。两个都弹会叠成两层，所以公告要顺延。"""
    code = _code(_read(MODAL))
    assert "guideDone" in code
    assert re.search(r"!dismissed\s*&&\s*guideDone", code), "公告没有给引导让路"


def test_preview_link_is_the_only_way_in_without_login():
    code = _code(_read(MODAL))
    assert re.search(r"isDebug\s*\|\|", code), "?ann= 预览走不通了"
    assert re.search(r"if \(!open \|\| !ann\) return null", code)


def test_read_mark_carries_the_issue_id():
    """期号不进 key，换一期就不会重弹 —— 这是整个机制的地基。"""
    code = _code(_read(MODAL))
    m = re.search(r"const key = `([^`]+)`", code)
    assert m, "读不到已读键的拼法"
    assert "${ann?.id" in m.group(1) or "${ann.id" in m.group(1), (
        f"已读键里没有期号：{m.group(1)}"
    )


def test_modal_is_mounted_on_both_landing_pages():
    """首页与控制台各自挂一次。少挂一处，从那一处进来的人就看不到公告。"""
    home = _code(_read(HOME))
    console = _code(_read(CONSOLE_LAYOUT))
    assert "AnnounceModal" in home, "首页没挂公告"
    assert "AnnounceModal" in console, "控制台没挂公告"
    # 挂载点必须传 userId：没有 uid 记不住已读，未登录用户每次进来都会被拦
    assert re.search(r"<AnnounceModal[^>]*userId=", home + console), "没传 userId"


def test_copy_never_tells_users_posting_needs_no_login():
    """2026-11-15 16:42 用户要求：**这是实现细节，用户不需要知道**。

    当时公告第 01 条写的是「没登录也能发 —— 认的是你这台设备」，论坛右栏侧卡
    第一句是「不用注册，也不用登录」。两处都清掉了，并且不许以别的说法回来。

    ★ 论坛页的注释里有 5 处「免登录」（给维护者看的），必须先 `_code()` 剥掉，
      否则这条断言要么恒红、要么为了绿而放宽成永远不匹配。
    """
    forum = _code(_read(SRC / "app" / "forum" / "page.tsx"))
    ann = _code(_read(ANN_TS))
    assert len(forum) > 5000, "论坛页代码没读到，断言等于没跑"
    assert len(ann) > 1000, "公告代码没读到"
    banned = ("免注册", "不用注册", "不注册", "无需注册", "免登录发布", "不用登录也能", "没登录也能")
    for src, name in ((forum, "app/forum/page.tsx"), (ann, "announcements.ts")):
        hit = [w for w in banned if w in src]
        assert not hit, f"{name} 又出现了「不登录也能发」的说法：{hit}"


# ---------------------------------------------------------------- 语气本身


# 口语助词 + 口语短语。前两期就是按「像同学在群里讲话」写的，是历史事实；
# 这条**只钉最新一期**，规则从第 3 期起生效。
COLLOQUIAL = (
    "呀",
    "哟",
    "啦",
    "嘛",
    "哈",
    "诶",
    "都行",
    "随便",
    "顺手",
    "不用",
    "想说的",
    "一下子",
)


def test_copy_reads_like_a_release_note_not_a_chat():
    """2026-11-15 17:50 用户要求：太口语，要 App Store 那种版本说明的严谨感。

    判据是**可数的**，不是"读着像不像"：
      · 不用语气助词（呀 / 啦 / 嘛 / 哈）；
      · 不用口语短语（都行 / 随便 / 顺手 / 不用 / 想说的）；
      · 小标题是名词短语而不是带情绪的句子（这条交给人工看，不写成正则 ——
        情绪没有词表，"想说的话有地方放了"能凑出十条同义句）。

    ★ 数量下限两条：正则失效与「这一期变短了」要分开。段数 < 30 或字数 ≤ 500，
      都说明取到的不是整期，此时断言等于没跑（本仓库栽过三次）。
      ★ 下限不是拍脑袋：这版实测 42 段 / 778 字，砍掉一半条目会掉到 ~32 段 / ~478 字，
      必须至少有一条拦住它（第一版把字数下限定成 400，反证 3 就漏了）。
    """
    newest = _entries()[0]
    strs = re.findall(r'"((?:[^"\\]|\\.)*)"', newest)
    assert len(strs) >= 30, f"只取到 {len(strs)} 段文案，解析可能失效"
    text = "".join(_plain(s) for s in strs)
    assert len(text) > 500, f"整期只有 {len(text)} 字，取到的不是完整一期"
    hit = [w for w in COLLOQUIAL if w in text]
    assert not hit, f"最新一期出现了口语写法：{hit}"
