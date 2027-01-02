import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.recruit import router
from core import account, session
from core.auth import get_current_user
from core.recruit_migration import migrate_recruit
from core.recruit_schema import Submission
from service import recruit

FORM = dict(
    job="backend", contact="demo", availability="weekends", form_version=1, idempotency_key="first", channel="poster"
)


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "test.db"))
    account._ensure_tables()
    with session._get_conn() as db:
        migrate_recruit(db)
        migrate_recruit(db)
        db.execute("INSERT INTO recruit_spaces VALUES('air','Air',1),('other','Other',0)")
        db.executemany(
            "INSERT INTO recruit_members VALUES(?,?,?,'active',NULL)",
            [
                ("air", "admin", "admin"),
                ("air", "author", "admin"),
                ("air", "r", "reviewer"),
                ("air", "r2", "reviewer"),
                ("other", "outsider", "admin"),
            ],
        )
    app = FastAPI()
    app.include_router(router, prefix="/api")

    def identity(request: Request):
        return request.headers.get("test-user") or get_current_user(request)

    app.dependency_overrides[get_current_user] = identity
    with TestClient(app) as client:

        def send(user, path, body=None, method=None):
            return client.request(
                method or ("GET" if body is None else "POST"), "/api" + path, headers={"test-user": user}, json=body
            )

        yield send


def draft(call, **kwargs):
    now = int(time.time())
    data = dict(
        space_id="air",
        title="Air",
        audience="authenticated",
        opens_at=now - 120,
        closes_at=now + 3600,
        jobs={"backend": 1, "web": 2},
        purpose="招新",
        retention_days=7,
        feedback="test",
        channels=["poster"],
    )
    return call("author", "/ops/activities", data | kwargs)


def live(call, **kwargs):
    aid = draft(call, **kwargs).json()["activity_id"]
    path = f"/activities/{aid}"
    assert call("admin", "/ops" + path + "/publish", {"version": 1}).status_code == 200
    return path


def test_scope(call):
    assert call("", "/spaces").status_code == 401
    assert draft(call, purpose=" ").status_code == 422
    assert draft(call, space_id="other").status_code == 404
    path = "/activities/" + draft(call, audience="members").json()["activity_id"]
    assert call("student", path).status_code == 404
    publish = "/ops" + path + "/publish"
    assert call("author", publish, {"version": 1}).status_code == 403
    assert call("outsider", publish, {"version": 1}).status_code == 404
    assert call("admin", publish, {"version": 1}).status_code == 200
    assert call("admin", publish, {"version": 1}).status_code == 409
    assert call("student", "/spaces/air/joins", {"role": "admin"}).status_code == 422
    assert call("student", "/spaces/air/joins", {}).json() == {"status": "pending"}
    assert call("student", path).status_code == 404
    assert call("admin", "/ops/spaces/air/joins/student/approve", {}).status_code == 200
    assert call("student", path + "?channel=poster").json()["channel"] == "poster"
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET expires_at=1 WHERE user_id='student'")
    assert call("student", path + "/applications", FORM).status_code == 404


def test_receipt(call):
    path = live(call)
    post = path + "/applications"
    assert call("a", post, FORM | {"owner": "b"}).status_code == 422
    a = call("a", post, FORM).json()
    assert call("a", post, FORM | {"idempotency_key": "another"}).json() == a
    assert call("b", a["query_path"][4:]).status_code == 404
    assert call("b", "/me/applications").json() == []
    assert call("admin", "/ops" + path + "/pause", {"version": 2}).status_code == 200
    assert call("b", post, FORM).status_code == 409
    assert not call("a", path).json()["can_submit"]
    assert call("admin", "/ops" + path + "/cancel", {"version": 3}).status_code == 200
    assert call("a", path).status_code == 404
    assert call("a", post, FORM).json() == a
    assert call("a", "/me/applications").json() == [a]


def test_edit_withdraw(call):
    path = live(call) + "/applications"
    a = call("a", path, FORM).json()
    p = "/ops/applications/" + a["id"]
    assert call("admin", p + "/assign", dict(version=1, reviewer="r")).status_code == 200
    assert call("r", p).json()["form"]["contact"] == "demo"
    edit = dict(job="web", version=2, contact="updated", availability="weekends", form_version=1)
    own = a["query_path"][4:]
    assert call("a", own, edit, "PATCH").json()["version"] == 3
    assert call("r", p).status_code == 404
    assert call("a", own + "/withdraw", {"version": 2}).status_code == 409
    assert call("a", own + "/withdraw", {"version": 3}).json()["status"] == "withdrawn"
    assert call("a", path, FORM).json()["status"] == "withdrawn"
    assert call("a", path, FORM | {"idempotency_key": "new"}).json()["id"] != a["id"]


def test_review(call):
    path = live(call) + "/applications"
    p = "/ops/applications/" + call("a", path, FORM).json()["id"]
    assert call("admin", p + "/assign", dict(version=1, reviewer="r")).status_code == 200
    assert call("r2", p).status_code == 404
    review = p + "/review"
    decision = dict(version=2, target="accepted", reason="demo")
    assert call("r", review, decision).status_code == 409
    assert call("r", review, decision | dict(target="interview")).status_code == 200
    assert call("r", review, decision | dict(version=3, target="waitlisted")).status_code == 200
    assert call("b", path, FORM).status_code == 200
    assert call("r", review, decision | dict(version=4)).json()["detail"] == "full"
    with session._get_conn() as db:
        db.execute("UPDATE recruit_applications SET purge_at=0")
    assert call("r", p).status_code == 404
    recruit.purge_expired()
    with session._get_conn() as db:
        assert not db.execute("SELECT * FROM recruit_forms").fetchall()
        assert not db.execute("SELECT * FROM recruit_reviews").fetchall()


@pytest.mark.parametrize("same", [True, False])
def test_contention(call, same):
    path = live(call) + "/applications"
    barrier = Barrier(8)

    def submit(i):
        barrier.wait(timeout=10)
        return call("a" if same else str(i), path, FORM)

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(submit, range(8)))
    assert len({r.json()["id"] for r in results if r.status_code == 200}) == 1
    assert sum(r.status_code == 200 for r in results) == (8 if same else 1)
    assert all(r.status_code == 200 or r.json()["detail"] == "full" for r in results)
    with session._get_conn() as db:
        assert db.execute("SELECT count(*) FROM recruit_applications").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM recruit_audit WHERE action='submitted'").fetchone()[0] == 1


def test_rollback_and_cutoff(call):
    path = live(call)
    with session._get_conn() as db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON recruit_forms
            BEGIN SELECT RAISE(ABORT,'test'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        recruit.submit("a", path.split("/")[-1], Submission(**FORM))
    assert call("a", "/me/applications").json() == []
    with session._get_conn() as db:
        db.execute("DROP TRIGGER fail")
        db.execute("""UPDATE recruit_activities SET body=json_set(body,'$.closes_at',?)""", (int(time.time()),))
    assert call("a", path + "/applications", FORM).json()["detail"] == "closed"


def test_setup_and_queues(call):
    from tools.init_recruit_space import Setup, provision

    with session._get_conn() as db:
        db.execute("""INSERT INTO users(id,username,password_hash,created_at)
                      VALUES('x','x','unused',1),('y','y','unused',1),('z','z','unused',1)""")
    setup = Setup(space="lab", name="Lab", admin="x", editor="y", reviewer="z")
    provision(setup)
    with pytest.raises(ValueError):
        provision(setup)
    assert call("a", "/spaces/lab/joins", {}).status_code == 404
    call("a", "/spaces/air/joins", {})
    assert call("admin", "/ops/spaces/air/joins").json() == ["a"]
    assert call("outsider", "/ops/spaces/air/joins").status_code == 404
    path = live(call)
    app_id = call("a", path + "/applications", FORM).json()["id"]
    assert call("admin", "/ops" + path).json()["queue"][0]["id"] == app_id
    call("admin", "/ops/applications/" + app_id + "/assign", dict(version=1, reviewer="r"))
    assert call("r", "/ops/spaces/air/assignments").json()[0]["id"] == app_id
    assert call("r2", "/ops/spaces/air/assignments").json() == []


INVITES = "/ops/spaces/air/invites"
MEMBERS = "/ops/spaces/air/members"
JOIN = "/spaces/air/joins"


def test_private_invite(call):
    private = "/ops/spaces/other/invites"
    code = call("outsider", private, {}).json()["code"]
    assert call("a", JOIN, {"code": code}).status_code == 404
    assert call("a", "/spaces/other/joins", {}).status_code == 404
    assert call("a", "/spaces/other/joins", {"code": code}).json() == {"status": "active"}
    assert call("a", "/spaces").json()[-1]["role"] == "member"
    assert call("a", private, {}).status_code == 404
    assert call("b", "/spaces/other/joins", {"code": code}).status_code == 404


def test_invite_lifecycle(call):
    assert call("admin", INVITES, {"ttl_hours": 0}).status_code == 422
    assert call("r", INVITES, {}).status_code == 404
    invite = call("admin", INVITES, {"ttl_hours": 1}).json()
    code = invite["code"]
    assert code not in call("admin", INVITES).text
    with session._get_conn() as db:
        assert code not in db.execute("SELECT digest FROM recruit_invites").fetchone()[0]
        assert code not in str([tuple(r) for r in db.execute("SELECT * FROM recruit_audit")])
    path = INVITES + "/" + invite["id"]
    assert call("outsider", path, method="DELETE").status_code == 404
    assert call("admin", path, method="DELETE").status_code == 200
    assert call("a", JOIN, {"code": code}).status_code == 404
    code = call("admin", INVITES, {}).json()["code"]
    with session._get_conn() as db:
        db.execute("UPDATE recruit_invites SET expires_at=1")
    assert call("a", JOIN, {"code": code}).status_code == 404
    recruit.purge_expired()
    assert call("admin", INVITES).json() == []


def test_invite_race(call):
    code = call("admin", INVITES, {}).json()["code"]
    barrier = Barrier(8)

    def redeem(i):
        barrier.wait(timeout=10)
        return call(str(i), JOIN, {"code": code}).status_code

    with ThreadPoolExecutor(8) as pool:
        assert sorted(pool.map(redeem, range(8))) == [200] + [404] * 7
    assert len(call("admin", MEMBERS).json()) == 5


def test_revoke_restore(call):
    path = live(call, audience="members")
    assert call("a", JOIN, {}).json()["status"] == "pending"
    code = call("admin", INVITES, {}).json()["code"]
    assert call("a", JOIN, {"code": code}).json()["status"] == "active"
    assert call("a", path).status_code == 200
    assert call("a", MEMBERS).status_code == 404
    assert call("outsider", MEMBERS + "/a/revoke", {}).status_code == 404
    assert call("admin", MEMBERS + "/admin/revoke", {}).status_code == 409
    assert call("admin", MEMBERS + "/a", {"role": "editor"}, "PATCH").status_code == 200
    assert call("admin", MEMBERS + "/a/revoke", {}).status_code == 200
    assert call("a", path).status_code == 404
    assert call("a", path + "/applications", FORM).status_code == 404
    code = call("admin", INVITES, {}).json()["code"]
    assert call("a", JOIN, {"code": code}).status_code == 404
    assert call("a", JOIN, {}).status_code == 404
    assert call("admin", MEMBERS + "/a/restore", {}).json()["role"] == "member"
    assert call("a", path).status_code == 200
    assert call("b", JOIN, {"code": code}).status_code == 200


def test_admin_demotion_invalidates_codes(call):
    code = call("author", INVITES, {}).json()["code"]
    assert call("admin", MEMBERS + "/author", {"role": "member"}, "PATCH").status_code == 200
    assert call("author", INVITES, {}).status_code == 404
    assert call("admin", MEMBERS + "/author", {"role": "admin"}, "PATCH").status_code == 200
    assert call("a", JOIN, {"code": code}).status_code == 404


def test_review_access_does_not_revive(call):
    path = live(call)
    app_id = call("a", path + "/applications", FORM).json()["id"]
    p = "/ops/applications/" + app_id
    assert call("admin", p + "/assign", dict(version=1, reviewer="r")).status_code == 200
    assert call("r", p).status_code == 200
    assert call("admin", MEMBERS + "/r/revoke", {}).status_code == 200
    assert call("r", p).status_code == 404
    assert call("r", p + "/review", dict(version=2, target="interview", reason="demo")).status_code == 404
    assert call("admin", MEMBERS + "/r/restore", {}).status_code == 200
    assert call("admin", MEMBERS + "/r", {"role": "reviewer"}, "PATCH").status_code == 200
    assert call("r", p).status_code == 404
    entry = call("admin", "/ops" + path).json()["queue"][0]
    assert entry["reviewer"] is None and entry["version"] == 3
    assert call("admin", p + "/assign", dict(version=3, reviewer="r")).status_code == 200
    assert call("r", p).status_code == 200


def test_expiry_is_not_reset_by_restore(call):
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET expires_at=1 WHERE user_id='r'")
    assert call("admin", MEMBERS + "/r/revoke", {}).status_code == 200
    assert call("admin", MEMBERS + "/r/restore", {}).json()["detail"] == "membership_expired"
    assert call("r", "/ops/spaces/air/assignments").status_code == 404


def test_channel_attribution_and_report(call):
    assert draft(call, channels=["poster", "poster"]).status_code == 422
    path = live(call, channels=["poster", "group"])
    report = "/ops" + path + "/channels"
    event = {"channel": "poster", "event_id": "one"}
    for _ in range(2):
        assert call("", path + "/scans", event).json() == {"ok": True}
    assert call("", path + "/scans", event | {"channel": "unknown"}).status_code == 200
    assert call("", "/activities/missing/scans", event).json() == {"ok": True}
    assert call("a", path + "?channel=bad").json()["channel"] is None
    assert call("a", path + "?channel=poster").json()["channel"] == "poster"
    assert call("a", path + "?channel=group").json()["channel"] == "poster"
    form = FORM | {"channel": "group"}
    a = call("a", path + "/applications", form).json()
    assert call("a", path).json()["receipt"] == a
    assert call("b", path).json()["receipt"] is None
    assert call("a", a["query_path"][4:] + "/withdraw", {"version": 1}).status_code == 200
    assert call("a", path + "/applications", form | {"idempotency_key": "retry"}).status_code == 200
    assert call("outsider", report).status_code == 404
    assert call("r", report).status_code == 404
    assert call("admin", report).json()["channels"] == [
        dict(channel="poster", scans=1, visitors=1, applicants=1),
        dict(channel="group", scans=0, visitors=0, applicants=0),
        dict(channel=None, scans=0, visitors=1, applicants=0),
    ]


def test_inaccessible_activity_does_not_count_visits(call):
    path = live(call, audience="members")
    assert call("student", path + "?channel=poster").status_code == 404
    assert call("admin", "/ops" + path + "/cancel", dict(version=2)).status_code == 200
    assert call("admin", path + "?channel=poster").status_code == 404
    assert call("", path + "/scans", dict(channel="poster", event_id="one")).status_code == 200
    assert call("admin", "/ops" + path + "/channels").json()["channels"][0] == dict(
        channel="poster", scans=0, visitors=0, applicants=0
    )


@pytest.mark.parametrize("loss", ["leave", "remove", "expire"])
def test_member_application_loss(call, loss):
    restricted = live(call, audience="members") + "/applications"
    public = live(call) + "/applications"
    a = call("r", restricted, FORM).json()
    other = call("r", public, FORM).json()
    ops = "/ops/applications/" + a["id"]
    assert call("admin", ops + "/assign", dict(reviewer="r2", version=1)).status_code == 200
    assert call("r2", ops + "/review", dict(target="interview", version=2, reason="ok")).status_code == 200
    if loss == "expire":
        with session._get_conn() as db:
            db.execute("UPDATE recruit_members SET expires_at=1 WHERE user_id='r'")
    elif loss == "remove":
        assert call("admin", MEMBERS + "/r/revoke", {}).status_code == 200
    else:
        assert call("r", "/spaces/air/leave", {}).status_code == 200
    assert call("r2", ops + "/review", dict(target="accepted", version=3, reason="ok")).status_code == 404
    assert call("r2", ops).status_code == 404
    assert call("admin", ops + "/assign", dict(reviewer="r2", version=3)).status_code == 404
    assert call("author", restricted, FORM).status_code == 200
    assert call("r", a["query_path"][4:]).json()["status"] == "withdrawn"
    assert call("r", other["query_path"][4:]).json()["status"] == "submitted"


def test_direct_signup_freezes_attribution(call):
    path = live(call)
    call("a", path)
    first = call("a", path + "/applications", FORM | {"channel": None}).json()
    assert call("a", path + "?channel=poster").json()["channel"] is None
    assert call("a", first["query_path"][4:] + "/withdraw", {"version": 1}).status_code == 200
    call("a", path + "/applications", FORM | {"idempotency_key": "new"})
    rows = call("admin", "/ops" + path + "/channels").json()["channels"]
    assert [(r["visitors"], r["applicants"]) for r in rows] == [(0, 0), (1, 1)]


@pytest.mark.parametrize("hours", [1, 24, 168, 37])
def test_invite_ttl(call, hours, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(time, "time", lambda: now)
    invite = call("admin", INVITES, {"ttl_hours": hours}).json()
    assert invite["expires_at"] == now + hours * 3600
    now = invite["expires_at"]
    assert call("a", JOIN, {"code": invite["code"]}).status_code == 404


def test_invite_preview_is_private_and_does_not_use_code(call):
    result = call("admin", INVITES, {})
    assert result.headers["cache-control"] == "no-store"
    code = result.json()["code"]
    body = {"code": code}
    path = "/spaces/air/invites/preview"
    assert call("", path, body).status_code == 401
    assert call("a", "/spaces/other/invites/preview", body).status_code == 404
    assert call("a", path, body).json() == {"name": "Air", "expires_at": result.json()["expires_at"]}
    assert call("a", JOIN, body).json()["status"] == "active"
    assert call("b", path, body).status_code == 404
    assert call("b", JOIN, body).status_code == 404
    for hours in (0, -1, 169, 1.5, True):
        assert call("admin", INVITES, {"ttl_hours": hours}).status_code == 422


def test_channel_report_reconciles_legacy_visits(call):
    path = live(call)
    call("a", path)
    call("a", path + "/applications", FORM | {"channel": None})
    with session._get_conn() as db:
        db.execute("UPDATE recruit_visits SET channel='poster' WHERE user_id='a'")
    call("b", path + "?channel=poster")
    rows = call("admin", "/ops" + path + "/channels").json()["channels"]
    assert [(r["visitors"], r["applicants"]) for r in rows] == [(1, 0), (1, 1)]


def test_preview_obeys_shorter_issuer_expiry(call):
    end = int(time.time()) + 300
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET expires_at=? WHERE user_id='admin'", (end,))
    code = call("admin", INVITES, {"ttl_hours": 168}).json()
    assert code["expires_at"] == end
    call("admin", INVITES + "/" + code["id"], method="DELETE")
    assert call("student", "/spaces/air/invites/preview", {"code": code["code"]}).status_code == 404


CONFIRM = "/ops/spaces/air/corrections/confirm"
FIX = dict(user_id="r", issue_id="issue1", evidence_id="proof1")


def simultaneous(send, count=8):
    barrier = Barrier(count)

    def run(i):
        barrier.wait(timeout=10)
        return send(i)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_completion_requires_evidence_and_only_pays_once(call, monkeypatch):
    monkeypatch.setenv("POINTS_SPACES", "air")
    path = live(call)
    verify = "/ops" + path + "/verify"
    aid = call("a", path + "/applications", FORM).json()["id"]
    proof = dict(application_id=aid, evidence_id="attendance")
    assert call("admin", verify, proof).status_code == 409
    ops = "/ops/applications/" + aid
    assert call("admin", ops + "/assign", dict(version=1, reviewer="r")).is_success
    for version, target in enumerate(["interview", "accepted"], 2):
        assert call("r", ops + "/review", dict(version=version, target=target, reason="ok")).is_success
    assert call("a", "/me/points").json()["available"] == 0
    assert call("admin", verify, proof | {"amount": 500}).status_code == 422
    for actor in ("r", "outsider", "a"):
        assert call(actor, verify, proof).status_code == 404
    assert call("admin", "/ops" + live(call) + "/verify", proof).status_code == 404

    results = simultaneous(lambda _: call("admin", verify, proof))
    assert all(r.is_success for r in results)
    assert len({r.json()["event_id"] for r in results}) == 1
    assert call("admin", verify, proof | {"evidence_id": "other"}).status_code == 409
    ledger = call("a", "/me/points").json()
    assert ledger["available"] == ledger["contribution"] == 10
    assert [item["delta"] for item in ledger["items"]] == [10]


def test_correction_first_wins_and_reversal_is_append_only(call, monkeypatch):
    monkeypatch.setenv("POINTS_SPACES", "air")
    assert call("", "/me/points").status_code == 401
    assert call("admin", CONFIRM, FIX | {"user_id": "admin"}).status_code == 403
    assert call("admin", CONFIRM, FIX | {"user_id": "outsider"}).status_code == 404
    assert call("r2", CONFIRM, FIX).status_code == 404
    results = simultaneous(lambda i: call("admin", CONFIRM, FIX | {"user_id": ["r", "r2"][i % 2]}))
    assert sorted(r.status_code for r in results) == [200] * 4 + [409] * 4
    winner = "r" if results[0].is_success else "r2"
    body = FIX | {"user_id": winner}
    eid = call("admin", CONFIRM, body).json()["event_id"]
    assert call("admin", CONFIRM, body | {"issue_id": "other"}).status_code == 409
    assert call("author", "/me/points?user_id=" + winner).json()["items"] == []
    assert call(winner, "/me/points").json()["available"] == 5
    path = f"/ops/rewards/{eid}/reverse"
    assert call("outsider", path, {"reason": "error"}).status_code == 404
    assert call("admin", path, {"reason": " "}).status_code == 422
    assert all(r.is_success for r in simultaneous(lambda _: call("admin", path, {"reason": "error"})))
    assert call("admin", CONFIRM, body).json()["status"] == "reversed"
    first = call(winner, "/me/points?limit=1").json()
    assert first["available"] == first["contribution"] == 0
    assert first["items"][0]["delta"] == -5
    second = call(winner, "/me/points?before=" + str(first["next_before"])).json()
    assert [item["delta"] for item in second["items"]] == [5]
    assert second["next_before"] is None


def test_disabled_and_paused_rewards(call, monkeypatch):
    monkeypatch.delenv("POINTS_SPACES", raising=False)
    assert call("admin", CONFIRM, FIX).json()["status"] == "disabled"
    monkeypatch.setenv("POINTS_SPACES", "air")
    assert call("admin", CONFIRM, FIX).json()["status"] == "disabled"
    monkeypatch.setenv("POINTS_PAUSED", "1")
    pending = call("admin", CONFIRM, FIX | dict(issue_id="two", evidence_id="two")).json()
    assert pending["status"] == "pending"
    assert call("r", "/me/points").json()["pending"] == 5
    queue = "/ops/spaces/air/rewards/pending"
    assert call("outsider", queue).status_code == 404
    assert call("admin", queue).json()[0]["event_id"] == pending["event_id"]
    path = "/ops/rewards/" + pending["event_id"]
    assert call("admin", path + "/reverse", {"reason": "error"}).status_code == 409
    assert call("outsider", path + "/settle", {}).status_code == 404
    monkeypatch.delenv("POINTS_PAUSED")
    assert all(r.is_success for r in simultaneous(lambda _: call("admin", path + "/settle", {})))
    ledger = call("r", "/me/points").json()
    assert ledger["pending"] == 0 and ledger["available"] == 5
    assert call("admin", queue).json() == []


def test_credit_failure_rolls_back_and_distinct_rewards_add_up(call, monkeypatch):
    monkeypatch.setenv("POINTS_SPACES", "air")
    with session._get_conn() as db:
        db.execute("""CREATE TRIGGER stop_credit BEFORE INSERT ON point_entries
                      BEGIN SELECT RAISE(ABORT,'stop credit'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="stop credit"):
        call("admin", CONFIRM, FIX)
    with session._get_conn() as db:
        assert not db.execute("SELECT 1 FROM reward_events").fetchone()
        db.execute("DROP TRIGGER stop_credit")

    def confirm(i):
        return call("admin", CONFIRM, FIX | dict(issue_id=f"issue{i}", evidence_id=f"proof{i}"))

    assert all(r.is_success for r in simultaneous(confirm))
    assert call("r", "/me/points").json()["available"] == 40


def test_activity_discovery_respects_visibility_and_does_not_count_visits(call):
    assert call("", "/activities").status_code == 401
    hidden=draft(call,audience="members").json()["activity_id"]
    restricted=live(call,audience="members").rsplit("/",1)[-1]
    opened=live(call,audience="authenticated").rsplit("/",1)[-1]
    cancelled=live(call).rsplit("/",1)[-1]
    assert call("admin",f"/ops/activities/{cancelled}/cancel",{"version":2}).is_success
    assert call("r","/activities/missing").status_code==404
    assert [row["activity_id"] for row in call("outsider","/activities").json()["items"]]==[opened]
    for space in ("air","missing"):
        assert call("outsider",f"/ops/activities?space_id={space}").status_code==404
    assert call("r","/ops/activities?space_id=air").status_code==404
    page=call("r","/activities?space_id=air&limit=1").json()
    second=call("r","/activities?space_id=air&offset="+str(page["next_offset"])).json()
    assert {row["activity_id"] for row in page["items"]+second["items"]}=={restricted,opened}
    assert second["next_offset"] is None
    assert set(page["items"][0])=={
        "activity_id","space_id","title","audience","opens_at","closes_at","state","version","can_submit",
    }
    states={row["activity_id"]:row["state"] for row in call("admin","/ops/activities?space_id=air").json()["items"]}
    assert states=={hidden:"draft",restricted:"published",opened:"published",cancelled:"cancelled"}
    with session._get_conn() as db:
        assert db.execute("SELECT count(*) FROM recruit_visits").fetchone()[0]==0
    assert call("r","/spaces/air/leave",{}).is_success
    assert [row["activity_id"] for row in call("r","/activities").json()["items"]]==[opened]
