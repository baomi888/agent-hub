"""跨路由生成不中断：会话域与流控制句柄必须挂在根布局（2026-12-12）。

用户场景：在对话页问一个问题，回答还在流式输出时切到论坛 / 资料库 /
设置页，再切回来 —— 回答必须还在继续（或在回来时已完整），且「停止生成」
按钮仍然按得动。

坏起来的样子全是「编译过、页面能开、桌面看着正常」，只有切页那一下露馅：
  · ChatProvider 只挂 (console)/layout → 切到 forum/library 整个卸载，
    messages 连同会话列表一起丢；
  · 流控制句柄（sending / abortRef / playerRef）住在首页 page.tsx →
    离开对话页 page 卸载，SSE 还在写但没人对中止器/播放器负责。

所以修复是两层：Provider 上提到**根布局**，句柄上浮进 **Provider 的 store**，
page 只借用。这一文件把这两层钉死在源码契约上。

★ 假绿防护（沿用本项目约定）：
  · 断言前先 _code() 剥注释 —— 我在这几个文件里写了大段「原来挂在 X、
    现在移到 Y」的注释，直接子串匹配会命中注释，红的/绿的都不是行为；
  · 「不该在某处」要配一条「该在另一处」，否则把整段删掉也是绿的。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
APP = SRC / "app"

ROOT_LAYOUT = APP / "layout.tsx"
CONSOLE_LAYOUT = APP / "(console)" / "layout.tsx"
CHAT_PAGE = APP / "(console)" / "page.tsx"
PROVIDER = SRC / "components" / "shell" / "ChatProvider.tsx"


def _read(p: Path) -> str:
    assert p.is_file(), f"文件不存在：{p}"
    return p.read_text(encoding="utf-8")


def _code(p: Path) -> str:
    """剥注释：先剥行注释，再剥块注释。

    ★ 顺序不能反：page.tsx 第 4 行是 `// ...lib/hooks/*，` —— 行注释里
      带着一个 `/*`。若先按 `/\\*.*?\\*/` 剥块注释，这个假开头会一路吞到
      后面第一个真的 `*/`，把整段解构代码一起吃掉（实测剥完 sessions_
      count=0），断言就变成对着空字符串说话。先剥行注释可去掉这个假 `/*`。
    """
    s = _read(p)
    s = re.sub(r"(?<![:\w])//[^\n]*", "", s)
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    return s


# ---------- 第一层：Provider 挂在根布局，不在 (console) ----------


def test_chat_provider_mounted_in_root_layout():
    """ChatProvider 必须挂在根布局，并真正包住 children。"""
    code = _code(ROOT_LAYOUT)
    assert "ChatProvider" in code, "根布局没有引入 ChatProvider"
    assert re.search(r"import\s+ChatProvider\s+from", code), (
        "根布局没有 import ChatProvider（可能只出现在注释里）"
    )
    # 必须包住 children，不是随便 import 一下就算挂上
    assert re.search(r"<ChatProvider>\s*\{children\}\s*</ChatProvider>", code), (
        "根布局里 ChatProvider 没有包住 {children}，会话域不会覆盖所有路由"
    )


def test_chat_provider_not_mounted_in_console_layout():
    """(console)/layout 不得再挂 ChatProvider —— 否则 forum/library 切页仍会卸载。"""
    code = _code(CONSOLE_LAYOUT)
    assert "ChatProvider" not in code, (
        "(console)/layout 里还有 ChatProvider：切到 forum/library 时它会被卸载"
    )
    # 负向断言要配正向：确认这一层还在渲染 ConsoleLayout，不是整段被删空
    assert re.search(r"<ConsoleLayout>\s*\{children\}\s*</ConsoleLayout>", code), (
        "(console)/layout 不再渲染 ConsoleLayout，dual 断言失去意义"
    )


# ---------- 第二层：流控制句柄在 Provider 的 store 里 ----------


def test_provider_owns_flow_handles():
    """sending / abortRef / playerRef 必须由 Provider 持有并暴露到 store。"""
    code = _code(PROVIDER)
    # 三个句柄都要在 Provider 内部创建
    assert re.search(r"\[sending,\s*setSending\]\s*=\s*useState\(false\)", code), (
        "Provider 没有自己持有 sending 状态"
    )
    assert re.search(r"const\s+abortRef\s*=\s*useRef<AbortController", code), (
        "Provider 没有持有 abortRef"
    )
    assert re.search(r"const\s+playerRef\s*=\s*useRef<Typewriter", code), (
        "Provider 没有持有 playerRef"
    )
    # 且都要进 store（否则 page 从 store 解构会拿到 undefined）
    for key in ("sending", "setSending", "abortRef", "playerRef"):
        assert re.search(rf"\b{key}\s*,", code), f"store 里没有暴露 {key}"


# ---------- 第三层：page 从 store 借用，不再自己 new ----------


def test_chat_page_borrows_handles_from_store():
    """首页要从 useChatStore 解构流句柄，且不得再自己声明一份。

    这是最容易假绿的一条：如果 page 仍是本地 useRef，编译照过、
    流也照跑，直到切页那一刻才断 —— 所以必须有负向断言堵住「两份并存」。
    """
    code = _code(CHAT_PAGE)
    # 正向：从 store 解构
    assert re.search(r"sending,\s*setSending,\s*abortRef,\s*playerRef", code), (
        "首页没有从 useChatStore 解构出流控制句柄"
    )
    # 负向：不得再本地 new 一份（否则 Provider 那份是空气）
    assert not re.search(r"const\s+abortRef\s*=\s*useRef<AbortController", code), (
        "首页还在自己 new abortRef —— 切页后这个引用随 page 卸载失效"
    )
    assert not re.search(r"const\s+playerRef\s*=\s*useRef<Typewriter", code), (
        "首页还在自己 new playerRef —— 播放器句柄没上浮"
    )
    assert not re.search(r"\[sending,\s*setSending\]\s*=\s*useState\(false\)", code), (
        "首页还在自己持有 sending —— 生成中状态会在切页时丢"
    )
