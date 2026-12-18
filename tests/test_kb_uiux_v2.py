"""知识库/公开库 UI/UX v2 的源码级守卫（2026-12-18）。

这一批解决的是"看不看得清、办不办得成、断了能不能续"。这些约定的失效方式
都是静默的 —— 文案改回去、确认条删掉、收起后不留入口，页面照常渲染、
接口也不红，所以在这里钉住。

依据边界：术语统一（设计稿 01）被用户 2026-11-15 明确否决、且由
test_naming_consistency 钉死，本批**不改命名**，故本文件不碰术语。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
PLAZA = SRC / "components" / "library" / "PlazaPane.tsx"
DETAIL = SRC / "app" / "library" / "[kbId]" / "page.tsx"
HOME = SRC / "app" / "(console)" / "page.tsx"
KNOW = SRC / "app" / "(console)" / "knowledge" / "page.tsx"
LIB_CSS = SRC / "app" / "styles" / "library.css"
CONSOLE_CSS = SRC / "app" / "styles" / "console.css"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不见了，检查路径：{p}"
    return p.read_text(encoding="utf-8")


# ---------- 04 内嵌 tab 裁剪 ----------

def test_embedded_plaza_drops_hero_and_leads():
    """资料库页内嵌的「公开资料库」tab 不应再套独立广场的 hero/引导/分享按钮。

    否则就是「标题套标题、页头套页头」：外壳已有资料库标题，tab 里又是一个
    公开知识库 hero + 两段自证说明 + 分享按钮。独立广场（embedded=false）保留。
    """
    s = _read(PLAZA)
    assert "export default function PlazaPane({ embedded = false }" in s
    # hero、两段 lead 都要在 embedded 条件里裁掉
    assert "{!embedded && (" in s, "没有用 embedded 条件裁剪内嵌态内容"
    # hero 紧跟在 embedded 条件之后（允许注释/空白间隔）
    hero_i = s.index('<section className="lib-hero">')
    cond_i = s.rfind("{!embedded && (", 0, hero_i)
    assert cond_i >= 0 and s[cond_i:hero_i].strip().startswith("{!embedded && ("), (
        "hero 没被 embedded 条件包住"
    )
    # 两段 lib-sec-lead 也要在条件里（数一下裁掉的次数）
    assert s.count("{!embedded && (") >= 3, "hero + 两段 lead 应各有一次 embedded 裁剪"
    # 内嵌态裁掉分享按钮（hero 内的那个）后，分享仍可从"我的资料库"进入，
    # 但空态里那条分享按钮是唯一出口，必须保留
    assert "分享我的资料库" in s, "分享入口被整体删掉了"


# ---------- 02 广场卡片统计重排（三端） ----------

def test_mobile_card_stats_clamped():
    """手机端卡片统计要精简，避免 6 项挤成乱行（真机量过）。"""
    css = _read(LIB_CSS)
    # 定位 640 断点块
    blocks = []
    start = 0
    while True:
        i = css.find("@media (max-width: 640px)", start)
        if i < 0:
            break
        end = css.find("@media", i + 6)
        blocks.append(css[i : end if end > 0 else len(css)])
        start = i + 6
    joined = "\n".join(blocks)
    assert ".lib-card-m" in joined, "640 断点里没有处理卡片统计行"
    assert ".lib-card-m > span:nth-child(2)" in joined, "圆点分隔符没隐藏，会留「· ·」"
    assert ".lib-card-m > span:nth-child(5)" in joined, "「人看过」没收起"
    assert ".lib-card-acts .lib-open" in joined, "手机端主按钮没升样式"
    assert "flex-basis: 100%" in joined, "主按钮没有独占一行"
    assert "min-height: 44px" in joined, "主按钮热区不足 44px"


# ---------- 03 详情页复制按钮矛盾 ----------

def test_detail_fork_disabled_state_tells_truth():
    """0 资料的库复制按钮是禁用的，文案不能许诺「0 份资料一起带过去」。"""
    s = _read(DETAIL)
    assert "data.files.length === 0" in s, "没有按 0 资料分支文案"
    assert "暂时不能复制" in s, "禁用态没讲真话"
    assert "等分享者放入资料后" in s, "没说清什么时候能复制"
    # 真有资料时才保留原来的复制承诺
    assert "份资料一起带过去" in s, "有资料时的正常文案被误删"


# ---------- 05 挂到对话确认闭环 ----------

def test_attach_to_chat_carries_kb_name():
    """挂库跳转要带库名，让新对话能显示「已挂上 XX」的一次性确认。"""
    for path in (DETAIL, PLAZA):
        s = _read(path)
        assert "&kbname=" in s, f"{path.name} 的 openInChat 没带 kbname"
        assert "encodeURIComponent" in s, f"{path.name} 库名没做 URL 编码"


def test_home_shows_one_time_attach_notice():
    """对话页读到 kbname 后要显示可关闭的一次性确认条。"""
    s = _read(HOME)
    assert 'sp.get("kbname")' in s, "没读 kbname 参数"
    assert "justAttached" in s, "没有确认条状态"
    assert "已挂上" in s, "确认条文案没说明办成了"
    assert "下面的提问会优先查它" in s, "确认条没说清后果（会检索这个库）"
    assert "换个库" in s, "没有换库的真实入口"
    assert "setJustAttached(null)" in s, "确认条不可关闭"
    # 不能显示假确认：必须等会话真绑了库才显示确认
    assert "justAttached && boundKb" in s, "没等会话真正绑库就显示确认，URL 造假会误导"
    # 库名显示：优先真实绑定的 kbNameMap，再回退 URL 库名，最后才是 id（不显示裸 id）
    assert "kbNameMap?.[boundKb] || justAttached || boundKb" in s, "库名显示没有真名优先+兜底链"
    # 反向：清 query 后刷新不该再弹（沿用既有 history.replaceState 机制）
    assert 'window.history.replaceState({}, "", "/")' in s, "query 没清，刷新会重复弹确认"


# ---------- 06 上传中断恢复 ----------

def test_knowledge_pending_upload_entry():
    """收起/刷新后要留一个固定的「查看结果」入口，不用靠数文件猜。"""
    s = _read(KNOW)
    assert '"kb_pending_upload"' in s, "没把后台任务记到 localStorage"
    assert "pendingJob" in s, "没有待查看任务状态"
    assert "查看结果" in s, "没有查看结果入口"
    assert "checkPendingJob" in s, "没有复查逻辑"
    assert 'job.status === "processing"' in s, "没处理「还在跑」分支"
    assert 'job.status === "done"' in s, "没处理「已完成」分支"
    assert "clearPendingUpload" in s, "完成后没清掉入口"
    # 诚实边界：不硬造逐文件重试（后端没有明细接口）
    assert "warnings" in _read(SRC / "lib" / "api.ts"), "warnings 字段应来自真实接口"

    css = _read(CONSOLE_CSS)
    assert ".kb-pending" in css, "待查看入口缺样式"
    assert "flex-wrap: wrap" in css, "待查看入口没做三端自适应"
