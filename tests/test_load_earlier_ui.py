"""「加载更早」的接线守卫（源码级）。

为什么用源码断言而不是渲染测试：这个仓库没有前端测试框架
（frontend/package.json 只有 dev/build/start/lint），而这几处接线断掉时
表现是"按钮不出现 / 点了没反应 / 翻到别人的会话里"，靠人工点很难覆盖。
同一套做法见 tests/test_feedback23_ui.py。
"""

from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND = os.path.join(ROOT, "frontend", "src")


def _read(*parts: str) -> str:
    with open(os.path.join(FRONTEND, *parts), encoding="utf-8") as f:
        return f.read()


def test_api_has_paged_messages_with_cursor():
    src = _read("lib", "api.ts")
    assert "getMessages:" in src
    # 游标名必须和后端 query 参数一致，否则分页永远从第一页开始
    assert "before_id" in src
    assert "/messages/" in src
    # 详情接口要带 has_more，前端才知道要不要显示按钮
    assert "has_more?: boolean" in src


def test_use_sessions_exposes_load_earlier():
    src = _read("lib", "hooks", "useSessions.ts")
    assert "const [hasMore, setHasMore]" in src
    assert "loadingEarlier" in src
    assert "const loadEarlier = useCallback" in src
    # await 期间切了会话就整页丢弃：否则旧会话的历史被拼到新会话头上
    assert "activeSidRef.current !== sid" in src
    # 游标取第一条**已落库**的消息：本地乐观插入的行没有 dbId
    assert 'typeof m.dbId === "number"' in src


def test_chat_area_renders_the_button_and_keeps_scroll():
    src = _read("components", "ChatArea.tsx")
    assert "加载更早的对话" in src
    assert "handleLoadEarlier" in src
    # 插到上方后必须补 scrollTop，否则视口被顶着跳走
    assert "scrollHeight" in src
    assert "hasMore" in src


def test_scroll_to_top_autoloads_one_page():
    src = _read("components", "ChatArea.tsx")
    # 滚到顶自动续一页：观察哨兵，不监听 scroll（scroll 每次位移都触发，太吵）
    assert "IntersectionObserver" in src
    assert "earlierSentinelRef" in src
    # 只在「还有更早 + 没在加载」时挂观察器，否则连环拉取
    assert "!hasMore || loadingEarlier" in src
    assert 'rootMargin: "96px 0px 0px 0px"' in src


def test_console_page_wires_the_three_props():
    src = _read("app", "(console)", "page.tsx")
    assert "hasMore, loadingEarlier, loadEarlier" in src
    assert "onLoadEarlier={loadEarlier}" in src


def test_style_exists_for_the_button():
    src = _read("app", "styles", "chat.css")
    assert ".chat-earlier-btn" in src
    assert ".chat-earlier-sentinel" in src
    # 圆角必须走令牌（tests/test_radius_scale.py 只认三档）
    assert "var(--r-pill)" in src
