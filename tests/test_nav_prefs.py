"""底部导航自定义的后端守卫 + 账号级读写（2026-12-21）。

前端校验只是体验，接口公网可达；白名单必须在后端再拦一次，否则用户可以把
desktopOnly 的 /flow（窄屏要编辑 JSON）或管理员页写进自己的底栏。
两边一致性靠解析 nav.ts 守卫 —— 前端加了新入口而后端没跟上时会红在这里。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import nav_prefs, session
from core.auth import get_current_user

ROOT = Path(__file__).resolve().parents[1]
NAV_TS = ROOT / "frontend" / "src" / "lib" / "nav.ts"
_NAV_ENTRY_RE = re.compile(r"\{[^{}]*href:\s*\"([^\"]+)\"[^{}]*\}")


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    db = tmp_path / "nav.db"
    monkeypatch.setattr(session, "_db_path", lambda: str(db))
    # 路径变了必须重建表：只靠布尔量会在同一进程切库后漏建（老坑）
    nav_prefs._READY.clear()
    session._init_db()
    return db


@pytest.fixture()
def client(fresh_db):
    from api.nav_prefs import router

    app = FastAPI()
    app.include_router(router, prefix="/api/nav-prefs")
    app.dependency_overrides[get_current_user] = lambda: "alice"
    with TestClient(app) as c:
        yield c


def test_whitelist_matches_mobile_nav_source():
    """后端白名单 == nav.ts 里移动端可见、可放中间格的项。"""
    nav = NAV_TS.read_text(encoding="utf-8")
    # 剥注释：nav.ts 里注释掉了「学习路径」，不剥会多出一条
    nav = re.sub(r"/\*.*?\*/", "", nav, flags=re.S)
    nav = re.sub(r"(?m)^\s*//.*$", "", nav)
    allowed = set()
    for m in _NAV_ENTRY_RE.finditer(nav):
        body = m.group(0)
        href = m.group(1)
        if href == "/" or "desktopOnly" in body or "adminOnly" in body:
            continue
        allowed.add(href)
    assert allowed, "nav.ts 解析失败"
    assert allowed == set(nav_prefs.ALLOWED_SLOT_HREFS), (
        f"白名单与前端不同步：前端多 {sorted(allowed - set(nav_prefs.ALLOWED_SLOT_HREFS))}，"
        f"后端多 {sorted(set(nav_prefs.ALLOWED_SLOT_HREFS) - allowed)}"
    )


def test_no_row_means_both_slots_are_default(fresh_db):
    assert nav_prefs.get_prefs("alice") == {"slot2": None, "slot3": None}


def test_round_trip_and_restore_default(fresh_db):
    nav_prefs.set_prefs("alice", "/library", "/tools")
    assert nav_prefs.get_prefs("alice") == {"slot2": "/library", "slot3": "/tools"}
    # 只改一格也必须整组传：这里显式传回另一格的现值
    nav_prefs.set_prefs("alice", "/library", None)
    assert nav_prefs.get_prefs("alice") == {"slot2": "/library", "slot3": None}
    nav_prefs.set_prefs("alice", None, None)
    assert nav_prefs.get_prefs("alice") == {"slot2": None, "slot3": None}


def test_accounts_are_isolated(fresh_db):
    nav_prefs.set_prefs("alice", "/library", "/tools")
    assert nav_prefs.get_prefs("bob") == {"slot2": None, "slot3": None}
    nav_prefs.set_prefs("bob", "/forum", "/reminders")
    assert nav_prefs.get_prefs("alice") == {"slot2": "/library", "slot3": "/tools"}


@pytest.mark.parametrize("bad", ["/flow", "/cet", "/dashboard", "/nope", "/unknown/thing"])
def test_unsafe_hrefs_are_rejected(fresh_db, bad):
    with pytest.raises(nav_prefs.NavPrefsInvalid):
        nav_prefs.set_prefs("alice", bad, None)
    with pytest.raises(nav_prefs.NavPrefsInvalid):
        nav_prefs.set_prefs("alice", None, bad)


def test_two_slots_cannot_be_the_same(fresh_db):
    with pytest.raises(nav_prefs.NavPrefsInvalid):
        nav_prefs.set_prefs("alice", "/forum", "/forum")


def test_api_read_write_and_validation(client):
    assert client.get("/api/nav-prefs").json() == {"slot2": None, "slot3": None}
    r = client.put("/api/nav-prefs", json={"slot2": "/library", "slot3": "/tools"})
    assert r.status_code == 200, r.text
    assert r.json() == {"slot2": "/library", "slot3": "/tools"}
    assert client.get("/api/nav-prefs").json() == r.json()
    assert client.put("/api/nav-prefs", json={"slot2": "/flow", "slot3": None}).status_code == 400
    # 恢复默认：两格都 null
    assert client.put("/api/nav-prefs", json={"slot2": None, "slot3": None}).json() == {
        "slot2": None,
        "slot3": None,
    }
