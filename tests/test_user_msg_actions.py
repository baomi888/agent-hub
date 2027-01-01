"""用户消息动作排新增「复制 / 编辑」（2027-01-01）的前端守卫。

截图反馈：用户气泡下只有「删除」，缺「复制」和「编辑」。
本组守卫钉住四段链路，少任何一段按钮都会失效或静默退回旧样子：
  ① Bubble 用户消息动作排渲染 .msg-action-copy / .msg-action-edit；
  ② ChatArea 把 onEditTurn 透传给 Bubble，并在生成/多选时禁用编辑；
  ③ 页面层 editMessageTurn 先删「这条及之后的旧对话」再 sendMessage，
     不能只改本地气泡（服务端消息表才是模型上下文与刷新后的历史）；
  ④ 多选管理态把新按钮一并藏掉；行内编辑样式与移动端 16px 输入防线在位；
  ⑤ 用户气泡按内容收缩，不被下方四个操作按钮的宽度撑出右侧空白（2027-01-01 补）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

BUBBLE = SRC / "components" / "chat" / "Bubble.tsx"
CHAT = SRC / "components" / "ChatArea.tsx"
PAGE = SRC / "app" / "(console)" / "page.tsx"
LAYOUT_CSS = SRC / "app" / "styles" / "layout.css"
SELECTION_CSS = SRC / "app" / "styles" / "selection.css"


def _read(path: Path) -> str:
    assert path.exists(), f"文件不在了：{path}"
    return path.read_text(encoding="utf-8")


def test_user_message_renders_copy_and_edit_actions():
    src = _read(BUBBLE)
    assert 'className="msg-action-copy"' in src, "用户消息下没有「复制」按钮"
    assert 'className="msg-action-edit"' in src, "用户消息下没有「编辑」按钮"
    assert '<span>{copied ? "已复制" : "复制"}</span>' in src, "复制按钮没有点击后的已复制反馈"
    assert "编辑这条消息" in src, "编辑按钮缺少可读的 aria-label"

    # 负向：动作排不能退回只有删除/存库的条件（旧条件里没有复制、编辑）
    assert (
        "!m.streaming && ((m.dbId && onDeleteTurn) || (m.dbId && onSediment))"
        not in src
    ), "动作排渲染条件退回了旧版，短消息（如「你好」）会看不到复制/编辑"


def test_bubble_edit_is_inline_and_wired_to_callback():
    src = _read(BUBBLE)
    assert 'className="msg-edit"' in src and 'className="msg-edit-input"' in src, (
        "编辑没有做成气泡内的行内输入区"
    )
    # 提交必须把 dbId 与改后的文本交给上层，而不是自己改 m.content
    assert re.search(r"onEditTurn\(m\.dbId,\s*text\)", src), (
        "行内编辑没有把 dbId 和改后的文本交给上层重发"
    )
    # 空文本不允许发送；取消/发送按钮与 Esc、Ctrl/Cmd+Enter 都应有
    assert "disabled={editBusy || !editText.trim()}" in src, "空文本也能点发送"
    assert 'e.key === "Escape"' in src, "编辑态缺少 Esc 取消"
    assert "e.metaKey || e.ctrlKey" in src, "编辑态缺少 Ctrl/Cmd+Enter 快捷发送"


def test_chatarea_forwards_edit_and_disables_while_busy():
    src = _read(CHAT)
    assert "onEditTurn?: (msgDbId: number, text: string) => Promise<boolean> | boolean;" in src, (
        "ChatArea 没有声明 onEditTurn 能力位"
    )
    assert "onEditTurn={onEditTurn}" in src, "ChatArea 没有把 onEditTurn 传给 Bubble"
    assert "editDisabled={sending || selectMode}" in src, (
        "生成中/多选管理态没有禁用编辑"
    )


def test_page_edit_deletes_from_message_onward_then_resends():
    src = _read(PAGE)
    assert "onEditTurn={editMessageTurn}" in src, "控制台页没有把编辑重发接给对话区"
    m = re.search(
        r"const editMessageTurn = useCallback\((.*?)\n  \);",
        src,
        re.S,
    )
    assert m, "找不到 editMessageTurn 实现"
    body = m.group(1)
    assert re.search(r"list\s*\.slice\(idx\)", body), "没有截取「这条及之后」的旧消息"
    assert "deleteTurns(ids)" in body, "没有调用服务端删除旧轮次"
    assert "list[idx].attachments" in body, "含附件的消息编辑重发时会把附件悄悄丢掉"
    assert "deleted === null" in body, "删除失败时没有拦住后续重发"
    assert "sendMessage(text" in body, "删除旧轮次后没有用新文本重发"
    # 负向：不能绕过服务端删除，只改本地 messages 后直接发
    assert body.index("deleteTurns(ids)") < body.index("sendMessage(text"), (
        "必须先删旧对话再重发，否则服务端历史里会同时留着旧问题"
    )


def test_styles_cover_inline_edit_and_select_mode():
    css = _read(LAYOUT_CSS)
    for cls in [".msg-action-copy", ".msg-action-edit", ".msg-edit-input", ".msg-edit-send"]:
        assert cls in css, f"layout.css 缺 {cls}"
    auto = _read(SELECTION_CSS)
    m = re.search(r"\.ms-row \.msg-action-del,(.*?)\{", auto, re.S)
    assert m, "多选态隐藏规则不见了"
    hidden = m.group(1)
    assert ".ms-row .msg-action-copy" in hidden and ".ms-row .msg-action-edit" in hidden, (
        "多选管理态没有把复制/编辑藏掉，一行上会同时出现两套语义"
    )
    # 行内编辑框也吃 a11y.css 的移动端 16px 防缩放规则（textarea 通用选择器）
    a11y = _read(SRC / "app" / "styles" / "a11y.css")
    assert re.search(r"@media \(max-width: 639px\)(.*?)textarea", a11y, re.S), (
        "移动端 16px 输入防线没有覆盖 textarea"
    )


def test_user_bubble_hugs_text_instead_of_action_row_width():
    """短消息气泡的宽度不能被下方操作排（复制/编辑/存进资料库/删除）撑开。

    块级气泡会吃满外层宽度，而外层是 flex item、宽度取「气泡与操作排的
    max-content 较大者」——加了复制/编辑后操作排约 293px，八个字的气泡
    右边会空出一大片。必须显式按内容收缩并靠右，同时保留 max-width 兜长句。
    """
    css = _read(LAYOUT_CSS)
    m = re.search(r"\.zs-user-message \.bubble-user\s*\{(.*?)\}", css, re.S)
    assert m, "缺少「用户气泡按内容收缩」规则"
    block = m.group(1)
    assert re.search(r"width\s*:\s*fit-content", block), "气泡没有按内容收缩"
    assert re.search(r"max-width\s*:\s*100%", block), "气泡缺少 100% 上限，长句会溢出外层"
    assert re.search(r"margin-left\s*:\s*auto", block), "收缩后的气泡没有靠到右边缘"

