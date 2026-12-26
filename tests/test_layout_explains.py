"""「让布局自己解释」的四条不变量（2026-11-14 第二批）。

第一批是纯删（眉题、复述型说明）。这一批换一种做法：**把文字变成结构**。
文字删干净之后，剩下的信息缺口要靠布局补，否则就是"删完变空"。

四条规则，每条对应一个真实发生过的问题：

1. **指标卡不挂括号**（dashboard）。八张卡里原来有四处括号在解释"这个数跟随筛选吗、
   口径怎么算"，另有第五处直接写在标签里。同一类事实在五个地方各说一遍，卡面被塞满。
   现在：不跟随筛选的卡挂一个「全量」角标（`.stat-scope`），规则在页头说一次。

2. **一页不许有两个同名 h2**（reminders）。整页标题叫「待办」，分区标题也叫「待办」，
   读屏按标题跳转时分不清层级。分区改成「任务」——「任务 / 提醒」是同层的对象名。

3. **小标题不许复述上面的 tab**（reminders）。tab 写着「今天」，主区小标题又写「今天」。
   根因是 `showTaskSub` 把「今天完成」也算进了分段数：只要有一条已完成，单段主区
   就冒出标题。判据改成只看主区自己分了几段。

4. **同一事实只写一处**（tools）。页头与本页某张卡讲同一件事（本机存储 + 登录同步），
   两种措辞。留信息更全的那处（多了"清浏览器会丢"的后果），页头只说价值。

★ 每条都按"故意改坏一次必须变红"验证过（output/_counterproof_batch2.py）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend" / "src" / "app"
CONSOLE = APP / "(console)"

DASH = CONSOLE / "dashboard" / "page.tsx"
REM = CONSOLE / "reminders" / "page.tsx"
TOOLS = CONSOLE / "tools" / "page.tsx"
SETTINGS = CONSOLE / "settings" / "page.tsx"

# 注释：块注释 `/* ... */`（含 JSX 里的 `{/* ... */}`）与整行 `//`。
# ★ 必须先剥注释再查文案：注释里会引用被删掉的句子做解释（"原来这里写的是…"），
#   不剥就会把说明性注释当成页面上真实渲染的字，于是"已经删干净了"的断言永远为假。
#   JSX 注释原来单独写过一条正则，后来发现 JSDoc 同样会把原句抄一遍，就统一按块注释剥了。
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_LINE_COMMENT = re.compile(r"^[ \t]*//.*$", re.M)
_TAG = re.compile(r"<[^>]+>")


def _code(path: Path) -> str:
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", path.read_text(encoding="utf-8")))


# ==================== ① 指标卡不挂括号 ====================

_STAT_LABEL = re.compile(r'<div className="l">(.*?)</div>', re.S)
# 这五句是第二批从卡片标签里搬走的东西。留在这里当黑名单：
# 它们只要重新出现在标签里，说明"括号解释"又长回来了。
CARD_RULE_BLACKLIST = (
    "不随筛选",
    "不受筛选",
    "当前快照",
    "均值，非 p95",
    "不含未登录",
)


def test_metric_cards_hold_a_label_not_a_rule():
    """指标卡的标签只能是名词，不能带括号解释。

    括号里那类话（口径怎么算、跟不跟随筛选）属于一屏一次的规则，
    应该是页头一句 + 一个角标，不该在八张卡里各挂一句。
    """
    labels = [t for t in (_TAG.sub("", m.group(1)).strip() for m in _STAT_LABEL.finditer(_code(DASH)))]
    assert len(labels) >= 8, f"只读到 {len(labels)} 张指标卡的标签，结构可能变了：{DASH}"

    bad = [
        f"「{t}」"
        for t in labels
        if "（" in t or "(" in t or any(w in t for w in CARD_RULE_BLACKLIST)
    ]
    assert not bad, (
        "指标卡标签里又出现了解释性括号：" + "、".join(bad) + "\n"
        "口径这类一屏说一次的规则放页头；不跟随筛选的卡挂「全量」角标。"
    )


def test_scope_badge_marks_exactly_the_unfiltered_cards():
    """「全量」角标必须恰好标在**不跟随筛选**的那几张卡上，多一个少一个都是错。

    ★ 从「数个数」改成「按卡片绑定含义」（2026-11-15 第 22 批改）：
      原来断言 `len(badges) == 2`，于是每加一张快照卡就得改数字，
      改数字比想清楚"这张卡到底跟不跟随筛选"容易得多 —— 断言就退化成计数器。
      现在把标签和角标绑起来查：多一张卡没标、标错一张、给跟随筛选的卡标「全量」，
      都会指名道姓地红。
    """
    src = _code(DASH)
    blocks = [m.group(1) for m in _STAT_LABEL.finditer(src)]

    # 每张指标卡的标签块 → 它挂了什么角标（没挂为空）
    got: dict[str, str] = {}
    for block in blocks:
        badge = re.search(r'<span className="stat-scope">([^<]*)</span>', block)
        # 先把角标整段（含文字）摘掉再取标签，否则标签会变成「注册用户全量」
        text = _TAG.sub("", re.sub(r'<span className="stat-scope">[^<]*</span>', "", block))
        label = text.strip().replace(" ", "")
        if badge:
            got[label] = badge.group(1)

    # 不跟随筛选的卡：注册用户（账号总数）、待处理反馈（队列长度）、
    # 用过对话的真实账号（日志保留期内的快照）
    expect = {"注册用户": "全量", "待处理反馈": "全量", "用过对话的真实账号": "全量"}
    assert got == expect, (
        "「全量」角标挂错了位置。\n"
        f"  期望：{expect}\n  实际：{got}\n"
        "规则：只有不随上方时间范围变化的卡才挂「全量」；跟随筛选的卡什么都不挂"
        "（页头已经写明「不标的是当前区间」）。"
    )

    # 2026-12-24（56f3606a）：用户反馈看板页头说明占地方，整块移除（不走 InfoNote）；
    # 口径改由卡片自身的「全量」角标 + 标题表达，这里不再要求页头有那句话。
    assert "全量" in src and src.count('className="stat-scope">全量') == len(expect), (
        "「全量」角标应恰好挂在三张快照卡上"
    )


def test_no_reference_to_a_file_the_reader_cannot_open():
    """页面文案里不许出现仓库文件名。

    dashboard 页头原来写着「口径见 口径与数据字典.md」——那是仓库里的一个 md，
    线上用户点不开、站内也搜不到，只对开发者有意义。真正的口径应该写成一句话。
    """
    bad = []
    for f in sorted(APP.rglob("page.tsx")):
        for line in _code(f).splitlines():
            if re.search(r"[\w\u4e00-\u9fff]+\.md\b", line) and "口径" in line:
                bad.append(f"{f.relative_to(ROOT).as_posix()}: {line.strip()}")
    assert not bad, (
        "页面文案里引用了仓库文件名（线上点不开）：\n  " + "\n  ".join(bad)
    )


# ==================== ②③ 标题层级 ====================

_H2 = re.compile(r"<h2[^>]*>([^<{]+)</h2>")


def test_no_page_has_two_headings_with_the_same_text():
    """一页之内不许出现两个同名 h2。

    读屏用户靠标题跳转，两个「待办」会让他不知道该跳到哪一个；
    而且第二个看起来像第一个的子节，实际是同级的两个区。
    """
    bad = []
    for f in sorted(APP.rglob("page.tsx")):
        texts = [t.strip() for t in _H2.findall(_code(f))]
        dups = {t for t in texts if texts.count(t) > 1}
        if dups:
            bad.append(f"{f.relative_to(ROOT).as_posix()}: {sorted(dups)}")
    assert not bad, "同一页出现同名 h2：\n  " + "\n  ".join(bad)


def test_reminders_section_is_named_task_not_todo():
    """待办页的分区标题是「任务」，整页标题仍是「待办」。

    「任务 / 提醒」是一对同层的对象名；「待办 / 提醒」不是 ——
    一个是待办事项，一个是通知方式，不在同一根轴上。
    """
    src = _code(REM)
    assert re.search(r'rem-sect-title">任务<', src), "任务区的标题不见了"
    assert not re.search(r'rem-sect-title">待办<', src), "分区标题又写回「待办」，与页标题同名"
    assert 'aria-label="任务"' in src, "任务区的 aria-label 没跟着改，读屏仍会念「待办」"
    assert re.search(r'title="待办"', src), "整页标题被改了 —— 它要和侧栏的「待办」对齐"


def test_sub_section_heading_does_not_repeat_the_tab():
    """主区小标题只在主区自己分段时才出现，不许把「今天完成」算进分段数。

    ★ 这是第二批的根因修复：`showTaskSub` 原来写作
      `taskBlocks.length + (doneTail.length > 0 ? 1 : 0) > 1`，
      于是今天 tab 只要有一条已完成，单段主区就冒出小标题「今天」——
      而上面的 tab 正写着「今天」。删掉 doneTail 这一项即可，不是删标题本身。
    """
    src = _code(REM)
    assert re.search(r"const showTaskSub = taskBlocks\.length > 1;", src), (
        "showTaskSub 又把 doneTail 算进去了 —— 今天 tab 会在 tab 下面重复一个「今天」"
    )
    assert not re.search(r"showTaskSub\s*=[^;]*doneTail", src), "showTaskSub 里仍有 doneTail"


# ==================== ④ 同一事实只写一处 ====================

def test_tools_header_has_no_explanation_left():
    """工具集页头一个字都不解释（2026-11-17）：连「不用连教务」也删了。

    上一轮（11-14）的做法是"去重"：页头留短的那半句、GPA 卡留信息更全的那份。
    评审这次划掉的正是这半句 —— 点开就发现不用连教务，写出来只是把标题挤小。
    所以现在断言的是**没有 sub**，而不是"sub 里恰好没有某个词"。
    """
    src = _code(TOOLS)
    assert not re.search(r'\bsub=', src), "工具集页头又有说明文了"
    assert not re.search(r'\bdetail=', src), "工具集页头又挂 ⓘ 了"

    # 反过来：GPA 卡里那句必须还在 —— 页头退场不等于把唯一的说明也删了。
    gpa = (ROOT / "frontend" / "src" / "campus" / "tools" / "gpa" / "GpaTool.tsx").read_text(
        encoding="utf-8"
    )
    assert "清理浏览器数据会一并清掉本地那份" in gpa, (
        "GPA 卡底部那句被删了 —— 页头可以退场，但「清了浏览器数据就没了」这个后果得留着"
    )


# ==================== ⑤ 提示句要挨着它解释的东西 ====================

def test_settings_hint_sits_beside_the_account_card():
    """「改登录名要先验证一次密码」必须夹在账号卡与上手说明按钮之间。

    它解释的是账号卡里的「登录名」。排在「上手说明」按钮之后时，
    位置本身在说"这句话是在解释那个按钮"——而按钮讲的是别的事。

    ★ 2026-12-12：按钮文案后来拆成了 `label="上手说明"` + `value="再看一次"`，
    原来按整句「再看一次上手说明」找会得到 -1，测试红在"按钮不见了"上 ——
    实际按钮好好在那儿。这里改按 label 认，文案再拆也不会假红。
    """
    src = _code(SETTINGS)
    i_card = src.find("<AccountCard")
    i_hint = src.find("改登录名要先验证一次密码")
    i_button = src.find('label="上手说明"')
    assert min(i_card, i_hint, i_button) >= 0, "账号卡 / 提示句 / 上手说明按钮有一个不见了"
    assert i_card < i_hint < i_button, (
        "提示句不在账号卡与上手说明按钮之间 —— 它读起来会像在解释那个按钮"
    )


# ==================== 第三批：把说明变成控件 ====================
#
# 前两批做的是「删」和「挪」。这批换个思路：**说明之所以要写，是因为控件不说话**。
# 让控件自己说话，那段说明就不必存在了。

GPA_TOOL = ROOT / "frontend" / "src" / "campus" / "tools" / "gpa" / "GpaTool.tsx"
GPA_LOGIC = ROOT / "frontend" / "src" / "campus" / "logic" / "gpa.ts"
PWD_DIALOG = ROOT / "frontend" / "src" / "components" / "settings" / "PasswordDialog.tsx"


def test_gpa_scale_is_collapsed_and_derived_from_the_real_table():
    """换算表默认收起，且档位必须从 logic 的 TABLES 派生，不许在组件里再手写一份。

    原来那张表是一段手写字符串（「90=4.0、85=3.7……」），和 `logic/gpa.ts` 的
    阈值表各活各的：改了一个忘了另一个，就会出现"说明写 85、代码按 84 算"。
    更直接的问题是它在窄屏把卡片撑高 —— 390 宽下切换算法，整块高度差 48px。

    这条断言守两件事：① 手写串不能回来；② 表只能从 `gpaScale()` 来。
    """
    tool = _code(GPA_TOOL)
    logic = _code(GPA_LOGIC)

    assert "export function gpaScale" in logic, "logic 层没有导出的换算表投影函数"
    derived = tool.count("scale: gpaScale(")
    assert derived == 2, (
        f"换算表派生调用有 {derived} 处，应为 2 处（标准 / 北大）；"
        "加权均分没有档位表，只有一句口径"
    )

    # 手写串不许回来。这三段是原来那段 desc 的特征片段。
    for frag in ("90=4.0", "85=3.7", "63 与 60 均记 1.0"):
        assert frag not in tool, f"手写的换算说明又回来了：「{frag}」"

    # 必须是可展开的 details，且摘要说明是哪套算法的表（否则用户不知道点开看的是什么）
    assert re.search(r"<details[^>]*campus-details", tool), "换算表没有收进 <details>"
    assert "<summary>" in tool and "activeAlgo.label" in tool.split("<summary>")[1][:80], (
        "details 的摘要里没有带算法名"
    )

    # 「加权均分」那档没有表，但它那一句必须和收起态 summary 同高 ——
    # 否则 select 一改，整张卡矮 5px，下面的成绩单跟着跳。
    # 判据：用专门的 .campus-scale-note（CSS 里四个量对齐 summary），
    # 不许退回通用的 .campus-card-note（15px / 1.6 / margin-top 10）。
    assert 'className="campus-scale-note"' in tool, (
        "口径句没有用与 summary 同高的类 —— 切算法时卡片会跳"
    )
    css = _code(ROOT / "frontend/src/campus/styles/campus.css")
    # ★ 必须带 `{`：只查子串的话，把规则改名成 `.campus-scale-note-removed`
    #   也能通过（它包含 `.campus-scale-note`），断言就成了一点用没有的摆设。
    assert re.search(r"\.campus-scale-note\s*\{", css), "CSS 里没有 .campus-scale-note 的规则"


def test_password_rule_speaks_only_when_it_has_something_to_say():
    """密码规则不许常显，改成随输入给反馈。

    原来是输入框下面一行常驻灰字「至少 8 位。别用生日和学号，那是最先被试的几个。」
    —— 没输之前先把规则念一遍，输了之后也不告诉他还差多少。

    现在：没有输入 → 什么都不显示；不足 8 位 → 报差额；够了但形状弱 → 说为什么弱；
    够了且不弱 → 闭嘴（「还差 N 位」消失本身就是可以提交的信号）。
    """
    src = _code(PWD_DIALOG)

    assert "至少 8 位。别用生日和学号" not in src, "常显的静态规则又回来了"
    assert "pwdHint" in src, "实时反馈函数不见了"
    assert re.search(r"\{hint &&", src), "提示不是按条件渲染的 —— 空输入时也会占一行"
    assert 'role="status"' in src, "变化中的提示需要 role=status，否则读屏不会播报"

    # 三条判据各守一件事：硬条件（位数）、形状（纯数字 / 同字符 / 连号）
    for marker in ("还差 ", "纯数字", "连号"):
        assert marker in src, f"弱口令判据少了一条：「{marker}」"

    # 硬条件必须仍然挡住提交 —— 前端的 8 位校验不能改成只提示不拦
    assert re.search(r"newPwd\.length < 8", src), "提交前的 8 位校验被删了"


def test_gpa_empty_state_is_a_row_not_a_lecture():
    """成绩单空态是一行状态，不是虚线框里的一段教程。

    原来：「还没有课程。点「添加课程」手动录入，或「载入示例」先看看效果。」
    两个按钮就在上方 20px 处，这句话在念它们的名字。表头在场，
    本身已经说明「这里会列课程」，缺的是数据不是说明。
    """
    src = _code(GPA_TOOL)
    assert "campus-row-empty" in src, "空态没有收进表格行"
    assert "还没有课程" in src, "空态文字丢了 —— 表头在场也要有一句状态"

    for frag in ("点「添加课程」", "「载入示例」先看看效果"):
        assert frag not in src, f"空态又在念按钮名：「{frag}」"
