"""对话输入区体验优化（2026-12-30，含当晚第四版方案①+②）的前端守卫。

改动都是"CSS/JSX 少一行就退回旧样子"的类型，界面上不容易一眼看出来：
  ① 紧凑态常显「检索 / 智能联网」   ② 底部居中「回到最新」胶囊
  ③ 阅读态「展开输入框」移进对话背景 ④ 删除「工具 ·」与能力行「⋯」更多菜单
  ⑤ 收起入口挪到顶栏右侧「专注阅读」图标（.zs-focus-toggle）
  ⑥ 控制条只留拖动把手（横框无文字），收起并进手势：往下拖到底 / 双击；
     首次提示气泡讲清新手势（zs.dock.hint.v2）
另外钉住：手机档把手在胶囊与吉祥物之间居中（胶囊靠左、把手占剩余空间居中），
吉祥物贴输入框上沿；360 级小屏再收一档不折行。桌面端猫的槽位规则保持不变
（test_buddy_wubaiwan.py 也守着那几条）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

CHAT_TSX = SRC / "components" / "ChatArea.tsx"
DOCK_TS = SRC / "components" / "chat" / "useReadingDock.ts"
WS_CSS = SRC / "app" / "styles" / "workspace.css"


def _read(path: Path) -> str:
    assert path.exists(), f"文件不在了：{path}"
    return path.read_text(encoding="utf-8")


# ==================== ① 紧凑态常显能力行 ====================


def test_compact_no_longer_hides_mobile_capabilities():
    css = _read(WS_CSS)
    # 负向：紧凑态隐藏名单里不能再有 .zs-mobile-capabilities
    assert "[data-compact] :is(.composer-bar,.zs-mobile-capabilities" not in css, (
        "紧凑态又把 .zs-mobile-capabilities 藏了 —— 「检索 / 智能联网」会再次消失"
    )
    # 正向：桌面输入行里的 composer-bar 与定位按钮仍然按紧凑态隐藏（没把整条规则删掉）
    assert ".zs-conversation[data-compact] :is(.composer-bar,.geo-btn)," in css, (
        "紧凑态仍应隐藏 .composer-bar 与 .geo-btn，不能连带删掉整条规则"
    )


# ==================== ④ 删除「工具 ·」与「⋯」更多菜单 ====================


def test_tool_compact_button_removed():
    src = _read(CHAT_TSX)
    assert "工具 ·" not in src, "「工具 ·」按钮文案还在 —— 紧凑态多一个含糊入口"
    assert "展开输入工具" not in src, "「工具 ·」按钮的 aria-label 还在"


def test_input_capability_more_menu_removed():
    """2026-12-30：能力行右侧的「⋯」更多菜单整体下架，六项入口不再从这里出现。"""
    src = _read(CHAT_TSX)
    # 能力行只留 CapToggles，不再挂 InputToolsMenu
    cap_block = src[src.index('className="zs-mobile-capabilities"'):]
    cap_block = cap_block[:cap_block.index("</div>") + 6]
    assert "InputToolsMenu" not in cap_block, "能力行还挂着 InputToolsMenu（⋯ 菜单）"
    assert "<CapToggles" in cap_block, "能力行应保留 检索 / 智能联网 两颗胶囊"
    # inputTools 变量与六项文案已删除（顶栏「对话选项」菜单不受影响）
    assert "const inputTools" not in src, "inputTools 菜单项数组还在"
    for label in ("检索参数设置", "语音输入", "开启定位", "工具集 ↗", "提交反馈", "解绑资料库"):
        assert f">{label}<" not in src, f"输入区更多菜单项「{label}」仍残留在 ChatArea"
    # 正向：顶栏的对话选项菜单（label="对话选项"）保留
    assert '<InputToolsMenu label="对话选项">' in src, "顶栏对话选项菜单不能误删"


# ==================== ⑤ 收起入口：顶栏「专注阅读」图标 ====================


def test_collapse_button_moved_from_dock_to_topbar():
    src = _read(CHAT_TSX)
    css = _read(WS_CSS)
    # 负向：输入区控制条里的「收起」按钮已整体下架（JSX 与 CSS 都不留残骸）
    assert "zs-dock-collapse" not in src, "输入区里还残留「收起」按钮"
    assert "zs-dock-collapse" not in css, "workspace.css 里还残留 .zs-dock-collapse 规则"
    # 正向：顶栏区间内出现 .zs-focus-toggle（在 chat-topbar 与 AnnounceSlot 之间）
    topbar_at = src.index("chat-topbar")
    slot_at = src.index("<AnnounceSlot />")
    toggle_at = src.index("icon-btn zs-focus-toggle")
    assert topbar_at < toggle_at < slot_at, (
        "「专注阅读」切换按钮必须渲染在顶栏里（chat-topbar 结束之前）"
    )
    assert 'title={reading.height ? "专注阅读：收起输入框" : "展开输入框"}' in src, (
        "顶栏按钮要有收起/展开双态文案"
    )
    assert 'aria-label={reading.height ? "收起输入框，专注阅读" : "展开输入框"}' in src
    assert "if (reading.height) { reading.change(0); return; }" in src, (
        "顶栏按钮点一下应收起输入框（reading.change(0)）"
    )
    assert "restore();" in src, "阅读态再点顶栏按钮要恢复输入框高度"
    # 按钮只在有消息、非多选、非录音时出现（与输入区控制条同口径）
    toggle_block = src[toggle_at - 260: toggle_at + 60]
    assert "!home && !selectMode && voice.phase !== \"recording\"" in toggle_block, (
        "顶栏切换按钮缺少显示条件（首页/多选/录音时不该出现）"
    )
    # 样式：收起态高亮 + 图标尺寸
    assert ".chat-topbar .zs-focus-toggle.is-on {color:var(--accent-ink)}" in css
    assert ".chat-topbar .zs-focus-toggle svg {width:18px;height:18px}" in css


# ==================== ⑥ 控制条只剩把手 + 手势收起 ====================


def test_grip_only_and_gesture_collapse():
    src = _read(CHAT_TSX)
    css = _read(WS_CSS)
    dock_ts = _read(DOCK_TS)
    # 控制条里只有 separator（把手），没有别的按钮
    dock_start = src.index('className="zs-dock-controls"')
    dock_block = src[dock_start: dock_start + 1800]
    assert 'role="separator"' in dock_block
    assert "<button" not in dock_block, "控制条里不应该再有任何按钮（收起已搬去顶栏）"
    # 把手：旧伪元素下架，改由 .zs-grip 绘制 64×5 横框；无常驻文字
    assert ".zs-dock-controls [role=separator]::after {display:none}" in css
    assert ".zs-grip {display:block;width:64px;height:5px" in css, "桌面把手应为 64×5 横框"
    assert "zs-grip-label" not in css and "zs-grip-label" not in src, (
        "把手的常驻文字应已删除，只留横框"
    )
    assert "双击恢复标准高度" not in src, "旧的双击复位 112 文案还在（双击现在改为收起）"
    # 双击 = 收起（不再是恢复 112）；键盘 ↑/↓ 微调保留
    assert "onDoubleClick={() => reading.change(0)}" in src, "双击把手应收起输入框"
    assert "reading.change(112)" in src  # 紧凑态点输入框自动展开用
    assert "reading.change(reading.height + (e.key === \"ArrowUp\" ? 16 : -16))" in src, (
        "键盘 ↑/↓ 微调高度的无障碍入口不能丢"
    )
    assert "上下拖动调整高度；拖到底或双击收起输入框" in src, "把手 title 未更新为新手势"
    # 首次提示气泡：文案讲清手势 + 只弹一次（v2 键，老用户也会再看一次新手势）
    assert "zs-dock-hint" in src and ".zs-dock-hint {position:absolute;left:50%;bottom:calc(100% + 6px)" in css
    assert "按住上下拖动调高度，拖到底或双击收起" in src
    assert 'const DOCK_HINT_KEY = "zs.dock.hint.v2"' in src
    assert "localStorage.setItem(DOCK_HINT_KEY, \"1\")" in src
    assert "dismissDockHint(); reading.handle.onPointerDown(e);" in src, (
        "按下把手时要顺手收掉提示气泡"
    )
    # 拖到底手势：raw <= 24 判定，松手提交时 change(0)；拖动中有 is-collapsing 视觉反馈
    assert "const raw = d.start + d.y - e.clientY;" in dock_ts
    assert "d.collapse = raw <= 24;" in dock_ts, "拖到底的阈值（比最小高度 52 再下 28px）改动了"
    assert "if (d.collapse) { change(0); return; }" in dock_ts, "松手时未按手势收起输入框"
    assert 'd.dock.classList.toggle("is-collapsing", d.collapse);' in dock_ts
    assert "d.dock.classList.remove(\"is-collapsing\");" in dock_ts, "结束拖动要清掉手势态"
    assert ".chat-dock.is-collapsing .zs-grip {background:var(--accent-ink);opacity:.55}" in css
    # 负向：拖动过程中输入框仍不会跌到 52 以下（视觉先停在最小高度，多拉一截才算收起）
    assert "d.next = Math.min(limit, Math.max(52, raw));" in dock_ts
    # 紧凑条只是临时收起：点输入框自动回到标准高度（112）
    assert "if (!home && reading.height > 0 && reading.height < 100) reading.change(112);" in src, (
        "紧凑态点输入框应自动展开到标准高度"
    )


# ==================== ② 回到最新：底部居中胶囊 ====================


def test_latest_button_moved_from_topbar_to_thread_bottom():
    src = _read(CHAT_TSX)
    css = _read(WS_CSS)
    thread_at = src.index('className="zs-thread-landscape')
    topbar_at = src.index("chat-topbar")
    latest_at = src.index('className="zs-latest"')
    assert topbar_at < thread_at < latest_at, (
        "「回到最新」必须渲染在 .zs-thread-landscape 里面，不能留在顶栏"
    )
    topbar_block = src[topbar_at:thread_at]
    assert "zs-latest" not in topbar_block, "顶栏里还残留 zs-latest"
    # 胶囊样式回到消息区底部居中
    assert ".zs-thread-landscape > .zs-latest {position:absolute;left:50%;bottom:14px;transform:translateX(-50%)" in css
    assert "border-radius:var(--r-pill)" in css
    # 手机上文字不再被藏掉（旧 media 规则 .zs-latest span{display:none} 要被盖过）
    assert ".zs-thread-landscape > .zs-latest span {display:inline}" in css
    # 文案固定「回到最新」，生成中用呼吸点表达（不再把文案换成「生成中」）
    assert ">回到最新<" in src
    assert "zs-latest-dot" in src and "m.streaming" in src
    assert '"生成中" : "最新"' not in src, "旧的「生成中/最新」双文案写法还在"


# ==================== ③ 阅读态按钮移进对话背景 ====================


def test_reading_footer_floats_inside_thread():
    src = _read(CHAT_TSX)
    css = _read(WS_CSS)
    thread_at = src.index('className="zs-thread-landscape')
    footer_at = src.index('className="zs-reading-footer"')
    outline_at = src.index("<TurnOutline")
    assert thread_at < footer_at < outline_at, (
        "阅读态「展开输入框，继续提问」必须挂在 .zs-thread-landscape 内、TurnOutline 之前"
    )
    assert "{!hiddenDock && dock}" in src, "dock 的渲染条件应保持为 !hiddenDock"
    # 悬浮按钮贴底，底部安全区由导航容器处理。
    assert ".zs-reading-footer {\n  position:absolute;inset:auto 0 0;" in css
    assert "pointer-events:none" in css and "pointer-events:auto" in css
    assert ".zs-conversation[data-reading] .chat-scroll {padding-bottom:56px}" in css, (
        "阅读态需要给悬浮按钮留出底部滚动余量，否则最后一行被盖住"
    )


# ==================== 手机档：把手并进能力行居中 + 吉祥物贴输入框上沿 ====================


def test_mobile_controls_merge_into_cap_row():
    css = _read(WS_CSS)
    assert ".zs-conversation .chat-dock:not(.hidden) {display:flex;flex-wrap:wrap;align-items:flex-start}" in css, (
        "手机档 chat-dock 要用 flex-wrap 让能力行与控制条并排同一行"
    )
    assert "display:flex;flex-wrap:wrap" in css and ":not(.hidden)" in css, (
        "不能用裸 .chat-dock{display:flex} —— selectMode 下的 .hidden 会被压过"
    )
    assert ">.zs-mobile-capabilities {order:-2}" in css, "能力胶囊应排在合并行左侧"
    assert (
        ">.zs-dock-controls {order:-1;flex:1 1 auto;margin:0 102px 9px "
        "0;padding:0;gap:0;justify-content:center;align-items:center}"
    ) in css, (
        "控制条应占满胶囊与吉祥物之间的剩余空间，把手在其中居中；右侧留 102px 给吉祥物"
    )
    # 手机档把手回到文档流，在剩余空间里居中，宽 72px（比桌面 64 略宽，好按）
    assert (
        ".zs-conversation .chat-dock .zs-dock-controls [role=separator] "
        "{position:static;left:auto;top:auto;transform:none;"
        "width:96px;min-width:0;height:36px;flex:none;padding:0}"
    ) in css
    assert ".zs-conversation .chat-dock .zs-dock-controls .zs-grip {width:72px;height:5px}" in css
    # 负向：旧版"收起 + 把手靠右聚拢"的补丁已经下架
    assert "margin:0 102px 9px auto" not in css, "旧的靠右聚拢（margin-left:auto）还在"
    # 胶囊缩一档，390 一行能放下（原 169 → 157）
    assert ".zs-conversation .chat-dock .zs-mobile-capabilities .cap-chip {padding:0 6px;gap:4px;height:28px}" in css
    # 360 级小屏再收一档，避免折行（折一行会多占 36px）
    assert ".zs-conversation .chat-dock:not(.hidden)>.zs-dock-controls {margin-right:98px}" in css
    assert ".zs-conversation .chat-dock .zs-dock-controls [role=separator] {width:84px}" in css
    assert ".zs-conversation .chat-dock .zs-dock-controls .zs-grip {width:60px}" in css


def test_mascot_attached_to_input_top_on_phone():
    css = _read(WS_CSS)
    blocks = re.findall(r"@media\(max-width:639px\)\s*\{(.*?)\n\}", css, re.S)
    block = next((b for b in blocks if "zs-buddy" in b), "")
    assert block, "找不到手机档（≤639）的吉祥物定位规则"
    assert '.zs-conversation .chat-dock .input-row .zs-buddy[data-pet="cat"]' in block, (
        "手机档吉祥物规则要同时覆盖小玉米和五百万（猫的旧规则优先级更高）"
    )
    assert "right:8px;left:auto;top:auto;bottom:calc(100% - 5px)" in block, (
        "手机档吉祥物要贴 Input 框上沿（bottom:calc(100% - 5px)，与桌面同款），不再悬空"
    )
    assert (
        ".zs-conversation .chat-dock .input-row .zs-restore "
        "{right:8px;left:auto;top:auto;bottom:calc(100% - 5px)}"
    ) in block
    # 负向：挂控制条上方的旧定位已下架
    assert "bottom:calc(100% + 45px)" not in css, "旧的 +45px 悬空定位还在"
    # 能力行定高：容器高度不能再随内容漂
    assert ".zs-mobile-capabilities{display:flex;align-items:center;gap:8px;height:36px;margin-bottom:9px}" in css
    # 负向：旧的 ≤480 顶右角补丁必须下架（同时保留 left/right 会把绝对定位元素拉满整行）
    assert ".input-row .zs-buddy {right:4px}" not in css, "旧的 ≤480 right:4px 还在，会把吉祥物拉宽"
    # 桌面端猫的槽位规则保持不变
    assert '.zs-conversation .input-row .zs-buddy[data-pet="cat"]{right:44px;top:auto;bottom:calc(100% - 5px)' in css
