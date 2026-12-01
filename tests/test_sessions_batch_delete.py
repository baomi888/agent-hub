"""批量删除多轮对话（多选删除）的服务层 + HTTP 层测试。

覆盖的边界：
  · 只勾一条，删的是它所在的**整轮**（user 提问 + 回答一起走）；
  · 勾了同一条两次 / 勾了同轮的两条，展开后不重复；
  · 一条 id 不属于本会话 → 整批 404，**一条都不删**（不能出现部分删除）；
  · 空数组、超过 200 条 → 422；
  · 别人的会话 id 一律 404（不区分「不存在」与「无权」，不给探测口）。

隔离方式与 tests/test_checkin.py 一致：把 core.session._db_path 指到临时库，
monkeypatch 在用例结束后自动还原。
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
    tmp = tempfile.mkdtemp(prefix=f"batchdel_{tag}_")
    db = os.path.join(tmp, "sessions.db")
    monkeypatch.setattr(core.session, "_db_path", lambda: db)
    core.session._init_db()
    core.account._ensure_tables()  # 登录鉴权要 users 表


def _seed(owner: str, tag: str = "s") -> str:
    """建一个三轮对话：每轮 user + assistant。返回会话 id。"""
    conv = store.create_conversation(owner, title=f"{tag}会话")
    sid = conv["id"]
    for i in (1, 2, 3):
        store.add_message(owner, sid, "user", f"问题 {i}")
        store.add_message(owner, sid, "assistant", f"回答 {i}")
    return sid


def _ids(owner: str, sid: str) -> list[int]:
    return [m["id"] for m in store.get_messages(owner, sid)]


def _login(c: TestClient, username: str, password: str = "pw123456") -> str:
    # 2026-11 起注册要先验邮箱（api/auth.py 的 email_grant），走 tests/registration_support.py
    # 的统一准备，别再自己发裸 register —— 少了 grant 会静默 422，随后登录一律 401。
    register_verified(c, username, password)
    r = c.post("/api/auth/login/", json={"username": username, "password": password})
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()["id"]


# ==================== 服务层 ====================


def test_bulk_selects_whole_turn_from_user(monkeypatch):
    _prep_db(monkeypatch, "svc_user")
    sid = _seed("u1")
    ids = _ids("u1", sid)  # [q1, a1, q2, a2, q3, a3] 升序
    # 勾第一条（user 提问）→ 整轮两条
    got = store.find_turn_ids_bulk("u1", sid, [ids[0]])
    assert got == ids[0:2], got


def test_bulk_selects_whole_turn_from_assistant(monkeypatch):
    _prep_db(monkeypatch, "svc_ast")
    sid = _seed("u2")
    ids = _ids("u2", sid)
    # 勾回答也要带走它的提问，否则历史里会留下一条没人回答的问题
    got = store.find_turn_ids_bulk("u2", sid, [ids[3]])
    assert got == ids[2:4], got


def test_bulk_dedups_and_merges_multiple_turns(monkeypatch):
    _prep_db(monkeypatch, "svc_multi")
    sid = _seed("u3")
    ids = _ids("u3", sid)
    # 同一轮勾两条 + 重复同一条 + 另一轮勾一条 → 只应得到两轮共 4 条
    got = store.find_turn_ids_bulk("u3", sid, [ids[0], ids[1], ids[0], ids[5]])
    assert sorted(got) == sorted([*ids[0:2], *ids[4:6]]), got
    assert len(got) == len(set(got)), "同一 id 不能出现两次"


def test_bulk_ignores_foreign_owner(monkeypatch):
    _prep_db(monkeypatch, "svc_owner")
    sid = _seed("owner_a")
    ids = _ids("owner_a", sid)
    assert store.find_turn_ids_bulk("owner_b", sid, ids) == []
    assert store.owned_message_ids("owner_b", sid, ids) == set()


def test_owned_message_ids_filters_partial(monkeypatch):
    _prep_db(monkeypatch, "svc_own")
    sid = _seed("u4")
    other = _seed("u4", tag="另一个")
    ids, other_ids = _ids("u4", sid), _ids("u4", other)
    got = store.owned_message_ids("u4", sid, [*ids[:1], *other_ids[:1], 999999])
    assert got == {ids[0]}


def test_bulk_empty_input(monkeypatch):
    _prep_db(monkeypatch, "svc_empty")
    sid = _seed("u5")
    assert store.find_turn_ids_bulk("u5", sid, []) == []
    assert store.owned_message_ids("u5", sid, []) == set()


# ==================== HTTP 层 ====================


def test_http_requires_login():
    with TestClient(main.app) as c:
        r = c.post("/api/sessions/any/messages/batch-delete", json={"msg_ids": [1]})
        assert r.status_code == 401


def test_http_batch_delete_removes_turns(monkeypatch):
    _prep_db(monkeypatch, "http_ok")
    with TestClient(main.app) as c:
        uid = _login(c, "bd_a")
        sid = _seed(uid)
        ids = _ids(uid, sid)
        r = c.post(f"/api/sessions/{sid}/messages/batch-delete", json={"msg_ids": [ids[0], ids[4]]})
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "deleted": 4}
        left = _ids(uid, sid)
        assert left == ids[2:4], left  # 只剩第二轮


def test_http_batch_delete_is_all_or_nothing(monkeypatch):
    """混进一条别人的 id：整批 404，**当前会话一条都不能少**。"""
    _prep_db(monkeypatch, "http_atomic")
    with TestClient(main.app) as c:
        uid = _login(c, "bd_b")
        sid = _seed(uid)
        other_sid = _seed(uid, tag="旁支")
        ids = _ids(uid, sid)
        foreign = _ids(uid, other_sid)

        r = c.post(
            f"/api/sessions/{sid}/messages/batch-delete",
            json={"msg_ids": [ids[0], foreign[0]]},
        )
        assert r.status_code == 404, r.text
        assert _ids(uid, sid) == ids, "整批拒绝时不允许删掉任何一条"
        assert _ids(uid, other_sid) == foreign

        # 不存在的 id 走同一条路
        r2 = c.post(
            f"/api/sessions/{sid}/messages/batch-delete",
            json={"msg_ids": [ids[0], 987654321]},
        )
        assert r2.status_code == 404, r2.text
        assert _ids(uid, sid) == ids


def test_http_batch_delete_unknown_session(monkeypatch):
    _prep_db(monkeypatch, "http_404")
    with TestClient(main.app) as c:
        uid = _login(c, "bd_c")
        _seed(uid)
        r = c.post("/api/sessions/nope/messages/batch-delete", json={"msg_ids": [1]})
        assert r.status_code == 404


def test_http_batch_delete_validates_payload(monkeypatch):
    _prep_db(monkeypatch, "http_422")
    with TestClient(main.app) as c:
        uid = _login(c, "bd_d")
        sid = _seed(uid)
        assert c.post(f"/api/sessions/{sid}/messages/batch-delete", json={"msg_ids": []}).status_code == 422
        too_many = list(range(1, 202))
        r = c.post(f"/api/sessions/{sid}/messages/batch-delete", json={"msg_ids": too_many})
        assert r.status_code == 422, r.text
        assert _ids(uid, sid), "参数不合法时不应动数据"


def test_http_batch_delete_cross_user(monkeypatch):
    """B 拿 A 的会话 id：404，且 A 的数据完好。"""
    _prep_db(monkeypatch, "http_cross")
    with TestClient(main.app) as c:
        uid_a = _login(c, "bd_e")
        sid = _seed(uid_a)
        ids = _ids(uid_a, sid)

        with TestClient(main.app) as c2:
            _login(c2, "bd_f")
            r = c2.post(f"/api/sessions/{sid}/messages/batch-delete", json={"msg_ids": [ids[0]]})
            assert r.status_code == 404, r.text
        assert _ids(uid_a, sid) == ids
