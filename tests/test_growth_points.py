import sqlite3

from test_recruit import call as call
from test_recruit import simultaneous

from core import session
from core.recruit_migration import migrate_recruit
from service import growth_points

TASKS = "/me/points/tasks"
CHECKIN = "/me/points/check-in"


def test_welcome_and_checkin_are_idempotent(call, monkeypatch):
    monkeypatch.delenv("POINTS_GROWTH_ENABLED", raising=False)
    growth_points.welcome("r")
    assert call("r", CHECKIN, {}).status_code == 409
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    simultaneous(lambda _: growth_points.welcome("r"))
    assert call("", CHECKIN, {}).status_code == 401
    monkeypatch.setattr(growth_points, "day_key", lambda: "2026-12-31")
    responses = simultaneous(lambda _: call("r", CHECKIN, {}))
    assert all(r.is_success for r in responses)
    assert len({r.json()["event_id"] for r in responses}) == 1
    ledger = call("r", "/me/points").json()
    assert ledger["available"] == 21
    assert [r["kind"] for r in ledger["items"]] == ["checkin", "welcome"]
    assert call("r", TASKS).json()["checked_in"]
    monkeypatch.setattr(growth_points, "day_key", lambda: "2027-01-01")
    assert not call("r", TASKS).json()["checked_in"]
    assert call("r", CHECKIN, {}).is_success
    assert call("r", "/me/points").json()["available"] == 22
    assert call("r2", "/me/points").json()["available"] == 0


def test_kb_turns_need_one_kb_and_persisted_grounded_answers(call, monkeypatch):
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    session._init_db()
    sid = session.create_conversation("r", "test")["id"]

    def turn(kb_id, question, **opts):
        options = {"refs": "[1] reference", **opts}
        msg = session.add_message("r", sid, "assistant", "answer", **options)
        growth_points.track_turn("r", kb_id, msg, question)
        return msg

    for i in range(4):
        turn("kb-a", f"question {i}")
        turn("kb-b", f"question {i}")
    turn("kb-a", " question 0？ ")
    turn("kb-a", "without refs", refs="")
    turn("kb-a", "incomplete", status=session.MSG_STATUS_INTERRUPTED)
    growth_points.track_turn("r", "kb-a", 9999, "missing")
    assert call("r", TASKS).json()["kb_rounds"] == 4
    msg = session.add_message("r", sid, "assistant", "done", refs="[1] reference")
    simultaneous(lambda _: growth_points.track_turn("r", "kb-a", msg, "new question"))
    assert call("r", TASKS).json()["kb_daily_claimed"]
    assert call("r", "/me/points").json()["available"] == 5
    assert call("r2", TASKS).json()["kb_rounds"] == 0
    turn("kb-b", "new question")
    assert call("r", "/me/points").json()["available"] == 5


def test_upgrade_preserves_existing_event_and_reward_references():
    from core.recruit_migration import _REWARD_TABLE

    with sqlite3.connect(":memory:") as db:
        legacy_types = "('activity','material','correction')"
        start = _REWARD_TABLE.index("('activity'")
        end = _REWARD_TABLE.index("))", start) + 1
        legacy_schema = _REWARD_TABLE[:start] + legacy_types + _REWARD_TABLE[end:]
        db.execute(legacy_schema.format(table="reward_events"))
        db.execute("INSERT INTO reward_events VALUES('e','air','r','activity','k','proof','admin',10,1,1)")
        db.executescript("""
            CREATE TABLE point_entries(seq INTEGER PRIMARY KEY, event_id TEXT REFERENCES reward_events(id),
                order_id TEXT, delta INTEGER, actor TEXT, reason TEXT, created_at INTEGER);
            CREATE TABLE point_disputes(event_id TEXT PRIMARY KEY REFERENCES reward_events(id), actor TEXT,
                reason TEXT, created_at INTEGER);
            CREATE VIEW point_history AS SELECT p.seq,e.user_id,p.delta
                FROM point_entries p JOIN reward_events e ON p.event_id=e.id;
        """)
        db.execute("INSERT INTO point_entries(seq,event_id,delta,actor,created_at) VALUES(8,'e',10,'admin',1)")
        db.execute("INSERT INTO point_disputes VALUES('e','admin','reason',1)")
        migrate_recruit(db)
        assert db.execute("SELECT kind,amount FROM reward_events WHERE id='e'").fetchone() == ("activity", 10)
        assert db.execute("SELECT user_id,seq,delta FROM point_history").fetchone() == ("r", 8, 10)
        assert db.execute("SELECT event_id FROM point_disputes").fetchone() == ("e",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        migrate_recruit(db)
        assert db.execute("SELECT count(*) FROM reward_events").fetchone() == (1,)


def test_real_login_grants_existing_user_only_once(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from registration_support import register_verified

    import main
    from core import config

    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "login.db"))
    monkeypatch.delenv("POINTS_GROWTH_ENABLED", raising=False)
    monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    monkeypatch.setattr(config, "_AUTH_SECRET_FILE", str(tmp_path / "auth.secret"))
    session._init_db()
    client = TestClient(main.app)
    password = "Growth-Test!6207"
    assert register_verified(client, "growth_existing", password).is_success
    assert client.get("/api/me/points").json()["available"] == 0
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    for _ in range(2):
        response = client.post("/api/auth/login/", json={"username": "growth_existing", "password": password})
        assert response.is_success
    ledger = client.get("/api/me/points").json()
    assert ledger["available"] == 20
    assert len(ledger["items"]) == 1
