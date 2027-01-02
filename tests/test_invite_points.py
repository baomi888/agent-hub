"""核验真实注册与首次学习，并发入群保留三空间上限。"""

import sqlite3
import time

import pytest
from test_recruit import call as call
from test_recruit import simultaneous

from core import session
from service import coverage, growth_points
from service.recruit_spaces import transaction

REFERRED = "/api/me/points/referral"
BALANCE = "/me/points"


def test_verified_referral_settles_after_first_valid_learning(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from registration_support import register_verified

    import main
    from api.auth import signup_service
    from core import config

    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "referrals.db"))
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    monkeypatch.setattr(config, "_AUTH_SECRET_FILE", str(tmp_path / "auth.secret"))
    session._init_db()
    inviter, learner, duplicate = [TestClient(main.app) for _ in range(3)]
    password = "Invite-Test!6829"
    assert register_verified(inviter, "invite_author", password, email="teacher.mail@gmail.com").is_success
    link = inviter.post(REFERRED).json()
    assert inviter.post(REFERRED).json() == link
    code = link["path"].split("=")[1]
    with monkeypatch.context() as context:
        context.setitem(main.app.dependency_overrides, signup_service, lambda: None)
        response = duplicate.post(
            "/api/auth/register/",
            json={"username": "unverified", "password": password, "referral_code": code},
        )
    assert response.status_code == 422
    own_alias = register_verified(
        duplicate, "author_alias", password, email="teachermail+test@googlemail.com", referral_code=code
    )
    assert own_alias.status_code == 409 and own_alias.json()["detail"] == "referral_self_invite"

    registered = register_verified(
        learner, "invite_learner", password, email="learner.mail@gmail.com", referral_code=code
    )
    assert registered.is_success, registered.text
    uid = registered.json()["id"]
    assert inviter.post(REFERRED).json()["pending"] == 1
    assert inviter.get("/api" + BALANCE).json()["available"] == 20
    alias = register_verified(
        duplicate, "learner_alias", password, email="learnermail+test@gmail.com", referral_code=code
    )
    assert alias.status_code == 409 and alias.json()["detail"] == "referral_already_registered"
    sid = session.create_conversation(uid, "learning")["id"]
    no_reference = session.add_message(uid, sid, "assistant", "hi")
    growth_points.track_turn(uid, "kb", no_reference, "no source")
    assert inviter.post(REFERRED).json()["rewarded"] == 0

    message = session.add_message(uid, sid, "assistant", "Grounded answer", refs="source")
    simultaneous(lambda _: growth_points.track_turn(uid, "kb", message, "what is this?"))
    assert inviter.post(REFERRED).json() == dict(link, pending=0, rewarded=1)
    ledger = inviter.get("/api" + BALANCE).json()
    assert [row["kind"] for row in ledger["items"]] == ["referral", "welcome"]
    assert ledger["available"] == 40
    assert learner.get("/api" + BALANCE).json()["available"] == 20


def seed_space(db, space, *, target=100, roster=1):
    db.execute("INSERT INTO recruit_spaces VALUES(?,?,1)", (space, space))
    db.execute("INSERT INTO recruit_members VALUES(?,'admin','admin','active',NULL)", (space,))
    today = coverage.today().isoformat()
    now = int(time.time())
    db.execute("INSERT INTO coverage_rosters VALUES(?,1,?,?,?)", (space, today, roster, target))
    db.execute("INSERT INTO coverage_learning_days VALUES(?,'admin',?)", (space, today))
    db.execute(
        """INSERT INTO space_kb_grants VALUES(?,?,'admin','kb','source','v',1,1,?,'active','reviewer',?)""",
        (space, space, now + 3600, now),
    )


def test_join_duplicates_and_parallel_spaces_are_limited(call, monkeypatch):
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    with transaction(True) as db:
        for uid in ["admin", "learner", "tester"]:
            db.execute("INSERT INTO users(id,username,password_hash,created_at) VALUES(?,?,?,1)", (uid, uid, "unused"))
        db.execute("UPDATE users SET is_internal=1 WHERE id='tester'")
        for number in range(5):
            seed_space(db, f"lab{number}")

    def invite(space):
        return call("admin", f"/ops/spaces/{space}/invites", {"ttl_hours": 1}).json()["code"]

    code = invite("lab0")
    path = "/spaces/lab0/joins"
    results = simultaneous(lambda _: call("learner", path, {"code": code}))
    assert sum(r.is_success for r in results) == 1
    assert call("learner", "/spaces/lab0/leave", {}).is_success
    assert call("learner", path, {"code": invite("lab0")}).is_success
    assert call("learner", BALANCE).json()["available"] == 10
    spaces = [f"lab{i}" for i in range(1, 5)]
    codes = [invite(space) for space in spaces]
    replies = simultaneous(lambda i: call("learner", f"/spaces/{spaces[i]}/joins", {"code": codes[i]}), 4)
    assert all(r.is_success for r in replies)
    ledger = call("learner", BALANCE).json()
    assert ledger["available"] == 30
    assert [row["kind"] for row in ledger["items"]] == ["lit_join"] * 3
    assert call("tester", "/spaces/lab1/joins", {"code": invite("lab1")}).is_success
    assert call("tester", BALANCE).json()["available"] == 0


def test_approval_checks_lit_before_join_and_rolls_back_with_payment(call, monkeypatch):
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    with transaction(True) as db:
        for uid in ["admin", "learner", "newcomer"]:
            db.execute("INSERT INTO users(id,username,password_hash,created_at) VALUES(?,?,?,1)", (uid, uid, "unused"))
        seed_space(db, "near", roster=2)
        seed_space(db, "lit")
    assert call("learner", "/spaces/near/joins", {}).json()["status"] == "pending"
    assert call("admin", "/ops/spaces/near/joins/learner/approve", {}).is_success
    assert call("learner", BALANCE).json()["available"] == 0
    assert call("admin", "/ops/coverage?org=near").json()["stage"] == "lit"
    assert call("newcomer", "/spaces/lit/joins", {}).is_success
    approval = "/ops/spaces/lit/joins/newcomer/approve"
    with transaction(True) as db:
        db.execute("""CREATE TRIGGER fail_points BEFORE INSERT ON point_entries
                      BEGIN SELECT RAISE(ABORT,'payment failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="payment failed"):
        call("admin", approval, {})
    assert call("admin", "/ops/spaces/lit/joins").json() == ["newcomer"]
    with transaction(True) as db:
        db.execute("DROP TRIGGER fail_points")
    assert call("admin", approval, {}).is_success
    assert call("admin", approval, {}).status_code == 404
    assert call("newcomer", BALANCE).json()["available"] == 10
