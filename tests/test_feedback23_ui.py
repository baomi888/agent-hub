"""内测反馈②③的前端守卫（2026-12-01）。

这两条反馈的共同点：**功能一旦"看起来还在"，坏掉就没人发现**。

  ② 草稿：输入框永远能打字。只要有人把 useDraft 那一行删掉、或者把
     submit 里的 clearDraft 忘了，页面照样能跑、能发，只是切页之后字没了 ——
     用户下轮再来提一遍"输的东西不见了"。整页跳转（论坛 / 资料库 / 模板广场）
     每次都会让对话区卸载，所以这条路径的覆盖率必须靠源码级断言钉住。
  ③ 多选：单个删除按钮一直在。多选入口加了但没接上 onDeleteTurns、
     或者批量端点路径拼错，UI 上只是"按钮点了没反应"。

所以这里不测行为，只钉**接线**：钩子在不在、清空有没有跟上、
入口/底栏/确认框/端点路径有没有一起改。真正的行为由
tests/test_sessions_batch_delete.py（后端 12 例）和 tsc/build 守着。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

CHAT = SRC / "components" / "ChatArea.tsx"
API = SRC / "lib" / "api.ts"
SESSIONS_HOOK = SRC / "lib" / "hooks" / "useSessions.ts"
DRAFT_HOOK = SRC / "lib" / "hooks" / "useDraft.ts"
SEL_CSS = SRC / "app" / "styles" / "selection.css"
GLOBALS = SRC / "app" / "globals.css"
CONSOLE_PAGE = SRC / "app" / "(console)" / "page.tsx"


def _read(path: Path) -> str:
    assert path.exists(), f"文件不在了：{path}"
    return path.read_text(encoding="utf-8")


# ==================== ② 草稿不丢 ====================


def test_chatarea_wires_the_draft_hook():
    """输入框必须挂在 useDraft 上，且就在 useState 之后。"""
    src = _read(CHAT)
    assert re.search(r'import \{[^}]*useDraft[^}]*\} from "@/lib/hooks/useDraft"', src), (
        "ChatArea 没引 useDraft —— 草稿一换页就蒸发"
    )
    m = re.search(r'const \[input, setInput\] = useState\(""\);(.{0,400})', src, re.S)
    assert m, "输入框那段 state 找不到了（改名了？）"
    assert "useDraft(" in m.group(1), (
        "useDraft 没紧跟在 input state 后面 —— 挂到别处等于没接上"
    )
    assert "useDraft(sessionId, input, setInput)" in src, (
        "useDraft 的入参不是（会话、值、回填），回填会失效"
    )


def test_sending_and_discarding_clear_the_draft():
    """发出去、或按 Esc 弃稿，都要把草稿一起清掉。

    少了这一条：用户发完消息、切页回来，输入框里又冒出刚发出去的那段字，
    看起来像"没发出去"。
    """
    src = _read(CHAT)
    clears = len(re.findall(r"clearDraft\(sessionId\)", src))
    assert clears >= 2, (
        f"只找到 {clears} 处 clearDraft：发送后与 Esc 弃稿都必须清"
    )


def test_draft_hook_survives_unmount_and_blank_session():
    """草稿钩子必须处理三件事：换会话落盘、卸载落盘、未建会话也有槽位。"""
    src = _read(DRAFT_HOOK)
    assert 'PREFIX = "baomi.draft:"' in src, "草稿 key 前缀变了，老草稿会读不出来"
    assert "DEBOUNCE_MS" in src, "没有防抖 —— 每个按键都写 localStorage，手机输入会卡"
    assert re.search(r"NEW_SLOT", src), (
        "没有「未建会话」的草稿槽位：首屏写一半的字换页照样丢"
    )
    # 卸载落盘必须是 effect cleanup 里同步写，不能靠防抖（跳转前那 300ms 等不到）
    assert re.search(
        r"\(\) => \(\) => \{[^}]*writeDraft\(last, valueRef\.current\)", src, re.S
    ), "卸载时没有把最后一帧写下去 —— 整页跳转会吃掉最后 300ms 的输入"


# ==================== ③ 多选删除 ====================


def test_api_exposes_batch_delete():
    """批量删除必须走 POST /batch-delete：网关会丢掉 DELETE 的请求体。"""
    src = _read(API)
    assert "deleteMessageTurns" in src, "api.ts 没有批量删除方法"
    m = re.search(r"deleteMessageTurns[\s\S]{0,400}?\)\s*,", src)
    assert m, "deleteMessageTurns 的签名解析不到"
    body = m.group(0)
    assert "/messages/batch-delete" in body, "路径不是批量端点"
    assert 'method: "POST"' in body, "批量删除必须用 POST"
    assert "msg_ids" in body, "请求体字段不是 msg_ids，端点会 422"


def test_hook_chunks_the_batch():
    """150 轮一起删时要分片：端点硬顶 200 条，一次塞超了整批 422。"""
    src = _read(SESSIONS_HOOK)
    assert "BATCH_DELETE_MAX" in src, "没有分片上限常量"
    assert re.search(r"BATCH_DELETE_MAX\s*=\s*200", src), "分片上限和端点上限对不上"
    assert "deleteTurns" in src, "useSessions 没有暴露 deleteTurns"


def test_console_page_passes_the_batch_handler():
    """入口在 ChatArea，能力在 useSessions，中间这一根线断了按钮就没反应。"""
    page = _read(CONSOLE_PAGE)
    assert "onDeleteTurns={deleteTurns}" in page, "控制台页没把批量删除接给对话区"
    assert re.search(r"deleteTurn,\s*deleteTurns|deleteTurns", page), (
        "控制台页没从 useSessions 取 deleteTurns"
    )


def test_chatarea_has_select_mode_ui():
    """管理入口 / 底栏 / 二次确认 / 勾选框四件套，缺一件这套交互就是残的。"""
    src = _read(CHAT)
    for needle, why in [
        ("ms-toggle", "顶栏没有「管理」开关，用户找不到多选入口"),
        ("ms-bar", "没有底部操作条，选完了不知道下一步点哪"),
        ("ms-mask", "没有二次确认遮罩 —— 批量删除不可撤销却一点就走"),
        ('role="dialog"', "确认框不是 dialog，读屏器不会宣布它"),
        ("ms-check", "行首没有勾选框，只看高亮猜不出选没选中"),
    ]:
        assert needle in src, why


def test_row_click_does_not_steal_inline_buttons():
    """点「复制」「存进资料库」不能被当成选中这一行。"""
    src = _read(CHAT)
    assert 'closest("a,button,input,textarea,select,[role=\'button\']")' in src, (
        "整行点击没有排除行内控件 —— 想复制却选中，是这类交互最常见的误伤"
    )


def test_select_mode_does_not_swallow_the_composer():
    """多选态收起输入区，但只是 hidden：卸载输入框会丢草稿和焦点。"""
    src = _read(CHAT)
    assert re.search(r'selectMode \? " hidden" : ""', src), (
        "输入区不是 hidden 而是条件卸载 —— 收藏栏/草稿/焦点都会跟着没"
    )


def test_selection_css_is_imported_and_scoped():
    """样式必须真的被引进来，且圆角只用三档（有守卫测试另一处在钉）。"""
    css = _read(SEL_CSS)
    for cls in [".ms-toggle", ".ms-row", ".ms-bar", ".ms-modal", ".ms-mask"]:
        assert cls in css, f"selection.css 缺 {cls}"
    assert re.search(
        r"\.ms-row \.msg-action-del,\s*\n?\s*\.ms-row \.msg-action-save", css
    ), "多选态没把单条删除/保存按钮藏起来，一行上会同时出现两套删除语义"

    g = _read(GLOBALS)
    assert 'styles/selection.css' in g, "globals.css 没 import selection.css，类名全是死的"
