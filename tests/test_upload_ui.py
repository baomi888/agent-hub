"""上传区 UI 的两条不变量（截图反馈：文件多了看不到提交按钮）。

行为断言很难在无浏览器单测里做，这里钉住实现要点，避免样式/接线被改回
「附件无限堆高、按钮被顶出视口」或「管理员也被 9 个上限卡住」。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"


def _read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def test_chat_attachment_cap_and_notice():
    chat = _read("components/ChatArea.tsx")
    assert "maxAttachments?: number" in chat
    assert "if (maxAttachments !== undefined && next.length >= maxAttachments)" in chat
    assert "多出来的 ${overflow} 个没有加上" in chat, "超限时必须当场提示，不能等后端 400"
    page = _read("app/(console)/page.tsx")
    assert "auth.me?.is_admin ? undefined : MAX_ATTACHMENTS" in page, "管理员不能受 9 个上限"


def test_chat_accepts_doc_formats():
    # 2026-12-26：聊天框 accept 已收进 components/chat/constants.tsx（CHAT_ACCEPT），
    # 组件只引用常量；两处都查，避免重构后断言退化成看空气。
    chat = _read("components/ChatArea.tsx")
    consts = _read("components/chat/constants.tsx")
    assert "accept={CHAT_ACCEPT}" in chat, "聊天框没接 CHAT_ACCEPT 常量"
    assert ".pdf,.doc,.docx,.md,.txt" in consts, "聊天框 accept 没放开文档格式"
    panel = _read("components/KnowledgePanel.tsx")
    assert ".doc,.docx,.csv,.json,.jsonl,.xlsx,.pptx" in panel, "知识库面板 accept 没放开新格式"


def test_attachment_lists_scroll_instead_of_pushing_send_button():
    kb = _read("app/styles/kb.css")
    assert "max-height: 96px" in kb and "overflow-y: auto" in kb, (
        "聊天附件条必须有内部滚动，否则附件多了会把发送键顶出视口"
    )
    panel = _read("components/KnowledgePanel.tsx")
    assert "UploadFilesDialog" in panel, "资料库上传入口应复用上传弹窗"
    dialog = _read("components/knowledge/UploadFilesDialog.tsx")
    assert "zs-upload-filelist" in dialog, "待上传文件列表丢了内部滚动容器"
    study_css = _read("app/styles/study-library.css")
    assert ".zs-upload-dialog .zs-upload-filelist{flex:none;max-height:165px}" in study_css, (
        "上传弹窗内已选文件列表必须限制高度，否则「上传到…」按钮会被顶出视口"
    )
    ws_css = _read("app/styles/workspace.css")
    assert ".zs-upload-filelist{min-height:0;flex:1;overflow:auto;" in ws_css, (
        "已选文件列表必须内部滚动，文件多了也不能撑爆弹窗"
    )


def test_submit_clears_pending_through_ref():
    """2026-12-16 线上：发送后附件不消失、下一轮和新增文件一起发出去。

    submit 里直接 setPending([]) 不同步 pendingRef，addFiles 又从 ref 拷贝，
    旧附件就残留了。清空必须走 applyPending([])。
    """
    chat = _read("components/ChatArea.tsx")
    assert "applyPending([]);" in chat, "submit 清空附件必须同步 pendingRef"
    assert "setPending([]);" not in chat, "不能再绕过 applyPending 直接 setPending([])"
