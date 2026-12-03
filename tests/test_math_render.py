"""数学公式渲染守卫（对应截图里 $$ 与孤立 ** 漏成原文的事故）。

真正的渲染断言在 tools/verify_math_render.mjs：它用 React SSR 跑前端
renderMarkdown，比在 Python 里读源码字符串可靠。这里只负责：
  1) 把 Node 守卫接进 pytest；
  2) 钉住两处关键实现，防止有人把守卫需要的逻辑删掉却仍让它"绿着守空气"。

环境说明（2026-12-02 实测）：本机 DSH 沙箱里 Python **完全不能起子进程**
（连 subprocess.run(["cmd","/c","echo","hi"]) 都 WinError 5），所以 node 守卫
在本机必然 skip。能起子进程的环境（服务器 / CI / 普通终端）会真的跑。
★ skip 而不是 pass —— 没跑过就不能算绿。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "frontend" / "src" / "components" / "chat" / "content.tsx"
GUARD = ROOT / "tools" / "verify_math_render.mjs"
# 守卫断言数量下限。2026-12-02 修「\ 开头的行内公式全线漏文」时从 11 补到 30：
# 旧夹具里每条行内公式都以 $Ax 开头、不含前导反斜杠，所以这个 bug 一直测不出来。
# 调这个数字必须同时往 tools/verify_math_render.mjs 写真实用例。
MIN_ASSERTIONS = 30


def _dsh_node() -> Path:
    return (
        Path.home()
        / ".dsh/dsh-runtimes/dsh-primary-runtime/dependencies/node/bin/node.exe"
    )


def _find_node() -> str | None:
    """找一个**真能执行**的 node，找不到返回 None。

    不能只写 ["node"]：本机 node 不在 PATH；即便 which 能查到，Windows 上
    也可能是个没有执行权限的 launcher，subprocess.run 会直接抛
    PermissionError（WinError 5）。所以按顺序试，并且**实际执行一次**
    --version 确认可跑，而不是只看文件存不存在。
    """
    candidates: list[str] = []
    for probe in ("node", "node.exe"):
        hit = shutil.which(probe)
        if hit:
            candidates.append(hit)
    env_hint = os.environ.get("NODE_BIN")
    if env_hint:
        candidates.append(env_hint)
    candidates.append(str(_dsh_node()))

    for exe in candidates:
        if not os.path.isfile(exe):
            continue
        try:
            proc = subprocess.run(
                [exe, "--version"], capture_output=True, text=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError):
            continue  # WinError 5 / 无执行权限 / 超时：换下一个候选
        if proc.returncode == 0 and proc.stdout.strip().startswith("v"):
            return exe
    return None


def _skip_reason() -> str:
    """讲清楚"为什么没跑"，区分两种完全不同的情况。"""
    if _dsh_node().is_file():
        return (
            "找到 node 但本进程无法启动子进程（沙箱 WinError 5），前端渲染守卫未运行。"
            "请在能起子进程的环境执行：node tools/verify_math_render.mjs"
        )
    return "本机没有 node（PATH / NODE_BIN 均不可用），前端渲染守卫未运行"


def test_node_guard_passes() -> None:
    node = _find_node()
    if node is None:
        pytest.skip(_skip_reason())

    proc = subprocess.run(
        [node, str(GUARD.relative_to(ROOT))],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, f"数学渲染守卫失败:\n{proc.stdout}\n{proc.stderr}"
    passed = [line for line in proc.stdout.splitlines() if line.startswith("PASS ")]
    assert len(passed) >= MIN_ASSERTIONS, (
        f"守卫断言数量不足（{len(passed)} < {MIN_ASSERTIONS}）:\n{proc.stdout}"
    )
    assert "FAIL" not in proc.stdout, proc.stdout


def test_implementation_keeps_both_fixes() -> None:
    src = CONTENT.read_text(encoding="utf-8")
    # ① 块级公式必须能打断普通段落，否则 $$ 被吞进 <p>
    assert "!/^\\s*\\$\\$/.test(lines[i])" in src
    assert "!/^\\s*\\\\\\[/.test(lines[i])" in src
    # ② 公式 token 与粗体在同一层解析，不能先 splitMath 把 ** 切断
    assert "function asMathToken" in src
    assert "const MD_INLINE_RE = new RegExp" in src
    assert "return renderInlinePlain(text, keyPrefix, cites, refAnchor);" in src
    # renderContent（用户消息/引用预览）仍用 splitMath，别顺手删掉
    assert "const segs = splitMath(text);" in src
    # ③ 2026-12-02：行内公式 token 不能写成 (?![\\$])（那等于"$ 后不许是反斜杠"），
    #    也不能把内容写成非捕获组（splitMath 的 m[2] 会取空）。
    assert '(?![$])' in src, "行内公式首字符守卫被改回 (?![\\\\$])，\\ 开头的公式会全线漏文"
    assert "(?:[^$\\\\]|\\\\.)" in src, "行内公式内容必须用 ((?:[^$\\\\]|\\\\.){1,300}?) 捕获，不能走非捕获组"
    # ④ 列表必须按缩进还原层级，不能把缩进 replace 掉
    assert "collectListItems" in src, "列表缩进还原逻辑被删，层级会重新塌成平铺"