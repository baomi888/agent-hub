"""绑定知识库后自动打开检索开关的回归测试（2026-12-16）。

事故：useKb 默认 false，绑完资料库后开关仍是关的，用户以为绑了库 AI 就会查，
体感是"绑了知识库还是不用资料答"。bindKb 成功且绑的是非空 kb 时必须顺手打开。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "frontend" / "src" / "app" / "(console)" / "page.tsx"


def test_bind_kb_enables_kb_search_switch():
    src = PAGE.read_text(encoding="utf-8")
    start = src.index("const bindKb = async")
    block = src[start : start + 1400]
    assert "if (kbId) setUseKb(true);" in block, "绑定资料库成功后必须打开知识库检索开关"
    # 解绑不应把用户开关强行关掉（避免影响其它会话的使用习惯）
    assert "setUseKb(false)" not in block


def test_bound_session_auto_enables_kb_when_user_never_touched_switch():
    """换设备/刷新/上线前绑的库：localStorage 里没有 useKb 时也要自动开检索。

    用户手动关过（localStorage 存过 useKb=false，或本次点过开关）则尊重用户选择。
    """
    src = PAGE.read_text(encoding="utf-8")
    assert "kbTouchedRef" in src
    assert "savedRef.current.useKb" in src, "要识别用户是否显式设置过检索开关"
    assert "conv?.kb_id" in src and "setUseKb(true)" in src, (
        "切到已绑库的会话、且用户没动过开关时要自动打开检索"
    )
    assert "kbTouchedRef.current = true" in src, "用户手动动过开关后要记为已触碰"
    # 自动开启的 effect 必须放在 sessions / activeSid 解构之后，避免 TDZ
    assert src.index("const sessions_ = useChatStore()") < src.index("conv?.kb_id")
