"""3D 画图卡片模式推断与标记持久化的离线测试（不调用任何真实模型接口）。"""

from __future__ import annotations

from core import ggb_access, ggb_card_marker


def test_resolve_ggb_app_mode_explicit_and_keyword_fallback():
    from agent.tools import resolve_ggb_app_mode

    assert resolve_ggb_app_mode("画一个圆", "3d") == "3d"
    assert resolve_ggb_app_mode("画一个球体和圆柱", "2d") == "3d"  # 关键词兜底纠正漏判
    assert resolve_ggb_app_mode("画圆锥（底面半径 3，高 4）", "") == "3d"
    assert resolve_ggb_app_mode("画三维旋转抛物面 z=x^2+y^2", "") == "3d"
    assert resolve_ggb_app_mode("画半径 2 的圆及切线", "") == "2d"
    assert resolve_ggb_app_mode("演示平抛运动轨迹", "2d") == "2d"


def test_card_marker_roundtrip_with_3d_cards():
    cards = [
        {"question": "画三维正方体与内切球", "appMode": "3d"},
        {"question": "画平面圆", "appMode": "2d"},
    ]
    text = ggb_card_marker.embed("已创建两张画板。", cards)
    assert ggb_card_marker.extract(text) == cards
    assert ggb_card_marker.strip(text) == "已创建两张画板。"


def test_ggb_draw_accepts_explicit_3d_mode(monkeypatch):
    from agent.tools import ggb_draw

    monkeypatch.setattr(ggb_access, "evaluate", lambda uid: {"allowed": True, "reason": "vip"})
    out = ggb_draw.invoke(
        {"question": "画一个底面半径 3 高 4 的圆锥", "app_mode": "3d"},
        config={"configurable": {"owner_id": "u-3d", "kb_id": None}},
    )
    assert out.startswith("[GGB_TASK_CREATED]")
    assert "圆锥" not in out
