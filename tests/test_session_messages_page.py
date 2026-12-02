"""「加载更早」分页的服务层 + HTTP 层测试。

背景（2026-12-02 的内测反馈）：会话详情只回最近 MAX_HISTORY_TURNS（30）轮，
更早的问答在界面上翻不回去 —— 用户翻到顶上就是"没有更多"的错觉。
这里补的是 `GET /api/sessions/{sid}/messages/?before_id=…` 与 `has_more`。

覆盖的边界：
  · 一页翻完能拼回完整历史，且不重复（游标是 id < before_id，天然排他）；
  · 第一页 has_more=True、翻到底 has_more=False（否则按钮永远亮着，点了没反应）；
  · limit_turns 会被夹在 1..100，0 与负数回落到默认轮数；
  · 别人的会话 / 不存在的会话一律 404（与详情接口同口径，不给探测口）。
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from registration_support import register_verified  # noqa: E402

import core.account  # noqa: E402
import core.session  # noqa: E402
import core.session as store  # noqa: E402
import main  # noqa: E402


def _prep_db(monkeypatch, tag: str) -> None:
    tmp = tempfile.mkdtemp(prefix=f"msgpage_{tag}_")
    db = os.path.join(tmp, "sessions.db")
    monkeypatch.setattr(core.session, "_db_path", lambda: db)
    core.session._init_db()
    core.account._ensure_tables()


def _seed(owner: str, turns: int, tag: str = "s") -> str:
    conv = store.create_conversation(owner, title=f"{tag}会话")
    sid = conv["id"]
    for i in range(1, turns + 1):
        store.add_message(owner, sid, "user", f"题目 {i}")
        store.add_message(owner, sid, "assistant", f"解析 {i}")
    return sid


def _ids(owner: str, sid: str) -> list[int]:
    return [m["id"] for m in store.get_messages(owner, sid, limit_turns=100)]


def _login(c: TestClient, username: str, password: str = "pw123456") -> str:
    register_verified(c, username, password)
    r = c.post("/api/auth/login/", json={"username": username, "password": password})
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()["id"]


# ==================== 服务层 ====================


def test_count_messages_before_counts_only_older(monkeypatch):
    _prep_db(monkeypatch, "svc_count")
    sid = _seed("u1", 4)
    ids = _ids("u1", sid)  # 8 条
    # 从头数到第 4 条（index 3）之前：正好 3 条
    assert store.count_messages_before("u1", sid, ids[3]) == 3
    # 最早那条之前没有东西
    assert store.count_messages_before("u1", sid, ids[0]) == 0


def test_count_messages_before_is_scoped_to_owner(monkeypatch):
    _prep_db(monkeypatch, "svc_scope")
    sid = _seed("u2", 2)
    ids = _ids("u2", sid)
    # 别人的会话：JOIN 上 owner_id，数出来必须是 0，不能靠调用方自觉
    assert store.count_messages_before("someone-else", sid, ids[3]) == 0


def test_get_messages_before_id_returns_previous_page(monkeypatch):
    _prep_db(monkeypatch, "svc_page")
    sid = _seed("u3", 5)
    ids = _ids("u3", sid)  # 10 条
    page = store.get_messages("u3", sid, limit_turns=2, before_id=ids[6])
    # before_id=ids[6] → 只要 6 之前的，2 轮 = 4 条
    assert [m["id"] for m in page] == ids[2:6], page


# ==================== HTTP 层 ====================


def test_endpoint_pages_backward_until_exhausted(monkeypatch):
    _prep_db(monkeypatch, "http_page")
    with TestClient(main.app) as c:
        owner = _login(c, "pager1")
        # 35 轮 = 70 条 > 默认 30 轮（60 条）→ 详情天然只给后 30 轮，头部必须能翻出来
        sid = _seed(owner, 35)
        all_ids = _ids(owner, sid)
        assert len(all_ids) == 70

        first = c.get(f"/api/sessions/{sid}/")
        assert first.status_code == 200, first.text
        detail = first.json()
        assert detail["has_more"] is True, "超过 30 轮的会话必须说清楚上面还有"
        assert [m["id"] for m in detail["messages"]] == all_ids[10:]

        # 用 limit_turns 模拟"一次只给一页"
        page2 = c.get(f"/api/sessions/{sid}/messages/", params={"limit_turns": 2})
        assert page2.status_code == 200, page2.text
        body2 = page2.json()
        assert body2["has_more"] is True
        assert [m["id"] for m in body2["messages"]] == all_ids[66:70]

        cursor = body2["messages"][0]["id"]
        page3 = c.get(
            f"/api/sessions/{sid}/messages/",
            params={"before_id": cursor, "limit_turns": 2},
        )
        assert page3.status_code == 200, page3.text
        body3 = page3.json()
        assert [m["id"] for m in body3["messages"]] == all_ids[62:66]
        assert body3["has_more"] is True

        cursor = body3["messages"][0]["id"]
        page4 = c.get(
            f"/api/sessions/{sid}/messages/",
            params={"before_id": cursor, "limit_turns": 2},
        )
        body4 = page4.json()
        assert [m["id"] for m in body4["messages"]] == all_ids[58:62]

        # 一路翻到最早：has_more 必须变 False，否则按钮永远亮着
        cursor = body4["messages"][0]["id"]
        page5 = c.get(
            f"/api/sessions/{sid}/messages/",
            params={"before_id": cursor, "limit_turns": 100},
        )
        body5 = page5.json()
        assert body5["has_more"] is False
        # 游标之前的全部（前 58 条）一次拿回来，再往前就是真的没有了
        assert [m["id"] for m in body5["messages"]] == all_ids[:58]


def test_endpoint_has_more_false_for_short_session(monkeypatch):
    _prep_db(monkeypatch, "http_short")
    with TestClient(main.app) as c:
        owner = _login(c, "pager2")
        sid = _seed(owner, 2)
        detail = c.get(f"/api/sessions/{sid}/").json()
        assert detail["has_more"] is False
        body = c.get(f"/api/sessions/{sid}/messages/").json()
        assert body["has_more"] is False
        assert len(body["messages"]) == 4


def test_endpoint_clamps_limit_turns(monkeypatch):
    _prep_db(monkeypatch, "http_clamp")
    with TestClient(main.app) as c:
        owner = _login(c, "pager3")
        sid = _seed(owner, 3)
        # 0 / 负数 / 超大值都不该 422：调用方传什么都不会把库拉爆
        for bad in (0, -5, 999):
            r = c.get(f"/api/sessions/{sid}/messages/", params={"limit_turns": bad})
            assert r.status_code == 200, (bad, r.text)
            assert len(r.json()["messages"]) == 6


def test_endpoint_404_for_unknown_session(monkeypatch):
    _prep_db(monkeypatch, "http_404")
    with TestClient(main.app) as c:
        _login(c, "pager4")
        r = c.get("/api/sessions/nope/messages/")
        assert r.status_code == 404, r.text


def test_endpoint_404_for_other_users_session(monkeypatch):
    _prep_db(monkeypatch, "http_other")
    with TestClient(main.app) as c:
        owner = _login(c, "pager5")
        sid = _seed(owner, 2)
        # 换一个人登录：同一个 sid 必须 404，不能把别人的历史分页出去
        c.cookies.clear()
        _login(c, "pager6")
        r = c.get(f"/api/sessions/{sid}/messages/")
        assert r.status_code == 404, r.text


def test_endpoint_requires_auth(monkeypatch):
    _prep_db(monkeypatch, "http_auth")
    with TestClient(main.app) as c:
        sid = _seed("whoever", 1)
        r = c.get(f"/api/sessions/{sid}/messages/")
        assert r.status_code == 401, r.text
