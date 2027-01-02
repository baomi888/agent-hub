"""画图卡片（ggb_draw → 气泡卡片）链路的离线测试。

覆盖三段：
  1. core/ggb_card_marker 的嵌入 / 剥离 / 提取（幂等、多卡片、与 mindmap 标记共存）；
  2. agent/tools.py::ggb_draw 的权限分支与输出 JSON 形状；
  3. core/tool_registry 对 ggb_draw 的 META / PLAYBOOK 门禁。

不碰真实 DB / 网络：权限判定整体 monkeypatch。
"""

from __future__ import annotations

import pytest

from api.chat import _StreamDraft
from core import ggb_access, ggb_card_marker, tool_registry

# ---------- 1. 标记嵌入 / 剥离 / 提取 ----------


def test_marker_embed_strip_roundtrip():
    cards = [{"question": "画半径 3 的圆"}, {"question": "斜抛运动演示"}]
    text = ggb_card_marker.embed("回答正文。", cards)
    # 正文在前，标记在末尾
    assert text.startswith("回答正文。")
    assert text.count("<!--ggbcard:") == 1
    # 剥离后回到纯正文
    assert ggb_card_marker.strip(text) == "回答正文。"
    # 提取还原出两张卡片
    assert ggb_card_marker.extract(text) == cards


def test_marker_embed_is_idempotent():
    cards = [{"question": "q1"}]
    once = ggb_card_marker.embed("正文", cards)
    twice = ggb_card_marker.embed(once, cards)
    assert twice == once
    # 传空数组只做清理
    assert ggb_card_marker.embed(twice, []) == "正文"


def test_marker_extract_survives_broken_segment():
    text = "正文\n<!--ggbcard:[{\"question\":\"ok\"}-->（截断）<!--ggbcard:[{\"question\":\"b\"}]-->"
    # 第一段残缺被跳过，第二段正常提出
    assert ggb_card_marker.extract(text) == [{"question": "b"}]
    assert "ggbcard" not in ggb_card_marker.strip(text)


def test_marker_orders_before_mindmap_marker():
    """ggbcard 必须排在 mindmap 标记之前：mindmap 剥离正则锚定正文最末尾。"""
    draft = _StreamDraft("u1", "s1", 1)
    draft.text = "回答正文。"
    draft.ggb_cards = [{"question": "画图"}]
    draft.mindmap_tree = {"ok": True, "tree": {"text": "根"}}
    final = draft._clean_text()
    ggb_idx = final.rindex("<!--ggbcard:")
    map_idx = final.rindex("<!--mindmap:")
    assert ggb_idx < map_idx, "ggbcard 标记必须在 mindmap 标记前面，否则刷新后导图剥不掉"
    # 两套剥离函数各管各的标记，互不破坏对方
    from core import mindmap_marker

    after_map_strip = mindmap_marker.strip(final)
    assert after_map_strip == '回答正文。\n<!--ggbcard:[{"question":"画图"}]-->'
    after_ggb_strip = ggb_card_marker.strip(final)
    assert after_ggb_strip.startswith("回答正文。")
    assert "ggbcard" not in after_ggb_strip
    assert "<!--mindmap:" in after_ggb_strip


def test_history_strip_removes_card_marker():
    """喂给模型的历史必须剥掉卡片标记（_history_before 的行为等价于 strip）。"""
    raw = "正文。\n<!--ggbcard:[{\"question\":\"画图\"}]-->"
    assert ggb_card_marker.strip(raw) == "正文。"


# ---------- 2. ggb_draw 工具 ----------


def _run_tool(monkeypatch, *, uid="u1", question="画一个圆", evaluate=None):
    from agent.tools import ggb_draw

    if evaluate is not None:
        monkeypatch.setattr(ggb_access, "evaluate", evaluate)
    # config 必须走 LangChain 的注入通道（invoke 的第二参），工具内才能拿到 owner_id
    return ggb_draw.invoke(
        {"question": question},
        config={"configurable": {"owner_id": uid, "kb_id": None}},
    )


def test_ggb_draw_ok_returns_marker(monkeypatch):
    out = _run_tool(
        monkeypatch,
        evaluate=lambda uid: {"allowed": True, "reason": "vip"},
    )
    # 返回体是纯文本标记（不是 JSON）：题目不进返回体，弱模型没有可复述的内容
    assert out.startswith("[GGB_TASK_CREATED]")
    assert "画一个圆" not in out  # 题目不出现在返回体里（弱模型会复述返回体）


def test_ggb_draw_denied_without_permission(monkeypatch):
    out = _run_tool(
        monkeypatch,
        evaluate=lambda uid: {"allowed": False, "reason": "vip_required"},
    )
    assert out.startswith("[GGB_TASK_DENIED]")
    assert "画一个圆" not in out


def test_ggb_draw_admin_allowed(monkeypatch):
    from core import config as core_config

    monkeypatch.setattr(core_config, "ADMIN_UIDS", ["admin-uid"], raising=False)
    out = _run_tool(monkeypatch, uid="admin-uid")
    assert out.startswith("[GGB_TASK_CREATED]")


def test_ggb_draw_long_question_truncated(monkeypatch):
    from agent.tools import _GGB_QUESTION_MAX

    out = _run_tool(
        monkeypatch,
        question="画" * (_GGB_QUESTION_MAX + 100),
        evaluate=lambda uid: {"allowed": True},
    )
    assert out.startswith("[GGB_TASK_CREATED]")


def test_ggb_draw_empty_question_is_error(monkeypatch):
    out = _run_tool(monkeypatch, question="   ")
    assert out.startswith("[GGB_TASK_ERROR]")


# ---------- 3. 注册表门禁 ----------


def test_ggb_draw_registered_with_meta_and_playbook():
    # 导入 agent.tools 会触发 AGENT_TOOLS 与 TOOL_META 的一致性断言；
    # 这里再显式跑一次两个门禁并核对 playbook 四段齐全。
    from agent.tools import AGENT_TOOLS  # noqa: F401

    tool_registry.assert_meta_complete()
    tool_registry.assert_playbook_complete()
    meta = tool_registry.TOOL_META["ggb_draw"]
    assert meta.defer is False  # 必须常驻绑定，不能是延迟工具
    for section in tool_registry.PLAYBOOK_SECTIONS:
        assert section in tool_registry.TOOL_PLAYBOOK["ggb_draw"]


def test_ggb_draw_bound_by_default():
    """ggb_draw 不挂任何能力开关：不开检索/不开联网也能画图。"""
    from agent.builder import _tool_allowed

    assert _tool_allowed("ggb_draw", kb_bound=False, use_web=False) is True


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
