"""以独立库复现多空间同人去重、当前权限和历史快照。"""

import time
from datetime import timedelta

import pytest
from test_recruit import FORM, live, simultaneous
from test_recruit import call as call

from core import session
from service import coverage
from tools.manage_coverage import create_org, set_roster

REPORT = "/ops/coverage?org="
MEMBER = "/spaces/air/coverage"


def add_users(db, *ids):
    db.executemany(
        "INSERT INTO users(id,username,password_hash,created_at) VALUES(?,?,?,1)",
        [(uid, uid, "unused") for uid in ids],
    )


@pytest.fixture
def configured(call):
    with session._get_conn() as db:
        add_users(db, "r", "r2", "student1", "student2", "student3", "student4", "test", "disabled", "expired")
        db.execute("UPDATE users SET is_internal=1 WHERE id='test'")
        db.execute("UPDATE users SET status=0 WHERE id='disabled'")
        db.executemany(
            "INSERT INTO recruit_members VALUES(?,?,'member','active',?)",
            [("air", uid, None) for uid in ("student1", "student2", "student3", "test", "disabled")]
            + [("air", "expired", 1), ("other", "r", None), ("other", "student4", None)],
        )
        db.execute("INSERT INTO recruit_members VALUES('other','admin','admin','active',NULL)")
    create_org("school", ["air", "other", "air"])
    return call


def accepted(call, path, user="r2"):
    app = call(user, path + "/applications", FORM).json()["id"]
    ops = "/ops/applications/" + app
    assert call("admin", ops + "/assign", {"version": 1, "reviewer": "r"}).is_success
    for version, target in enumerate(["interview", "accepted"], 2):
        assert call("r", ops + "/review", dict(version=version, target=target, reason="ok")).is_success
    return app


def test_rollup_dedup_current_permissions_and_pending_roster(configured):
    call = configured
    assert call("", REPORT + "org:school").status_code == 401
    for actor in ["author", "r", "outsider"]:
        assert call(actor, REPORT + "org:school").status_code == 404
    assert call("outsider", MEMBER).status_code == 404
    assert call("r", "/spaces/org:school/coverage").status_code == 404
    school = call("admin", REPORT + "org:school").json()
    assert school["members"] == 6
    assert school["stage"] == "needs_roster"
    assert school["roster_size"] is None and school["coverage_percent"] is None
    set_roster("org:school", 1, coverage.today(), 10, 80)
    assert call("admin", REPORT + "org:school").json()["coverage_percent"] == 60
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET status='revoked' WHERE space_id='other' AND user_id='admin'")
    assert call("admin", REPORT + "org:school").status_code == 404


def test_scan_and_attendance_are_independent_and_dedup(configured, monkeypatch):
    call = configured
    monkeypatch.delenv("POINTS_SPACES", raising=False)
    for n in range(2):
        path = live(call, channels=["poster", "group"])
        report = "/ops" + path + "/channels"
        event = dict(channel="poster", event_id="browser")
        assert call("", path + "/scans", event).is_success
        results = simultaneous(
            lambda _, path=path, event=event: call("", path + "/scans", event | {"channel": "group"})
        )
        assert all(r.is_success for r in results)
        for _ in range(2):
            assert call("r2", path + "?channel=poster").is_success
        aid = accepted(call, path)
        stats = call("admin", report).json()
        assert stats["channels"][0] == dict(channel="poster", scans=1, visitors=1, applicants=1)
        assert stats["channels"][1]["scans"] == 0
        assert stats["verified_participants"] == 0
        proof = dict(application_id=aid, evidence_id=f"arrival{n}")
        replies = simultaneous(lambda _, path=path, proof=proof: call("admin", "/ops" + path + "/verify", proof))
        assert len({r.json()["event_id"] for r in replies}) == 1
        assert all(r.json()["status"] == "disabled" for r in replies)
        assert call("admin", report).json()["verified_participants"] == 1
    totals = call("admin", REPORT + "org:school").json()
    assert totals["activity_users"] == totals["activity_user_days"] == 1
    assert call("r2", "/me/points").json()["available"] == 0


def test_snapshot_versions_fall_back_and_preserve_first_lit(configured, monkeypatch):
    call = configured
    day = coverage.today()
    set_roster("air", 1, day, 5, 80)
    with session._get_conn() as db:
        db.execute(
            """INSERT INTO space_kb_grants VALUES
                   ('g','air','r','kb','source','v',1,1,?,'active','admin',1)""",
            (int(time.time()) + 3600,),
        )
        coverage.learning(db, "air", "r2")
        coverage.learning(db, "air", "r2")
    assert coverage.run_job(coverage.JOB_KEY, 0)["snapshots"] == 3
    assert coverage.snapshot_all() == 3
    first = call("admin", REPORT + "air&roster_version=1").json()
    assert first["stage"] == "lit" and first["first_lit_day"] == day.isoformat()
    assert first["learning_user_days"] == 1
    set_roster("air", 2, day, 10, 80)
    assert call("admin", REPORT + "air").json()["stage"] == "building"
    assert call("admin", REPORT + "air&roster_version=1").json() == first

    monkeypatch.setattr(coverage, "today", lambda: day + timedelta(days=1))
    set_roster("air", 3, coverage.today(), 5, 80)
    with session._get_conn() as db:
        db.execute("UPDATE space_kb_grants SET status='revoked'")
    assert call("r", MEMBER).json()["stage"] == "building"
    coverage.snapshot_all()
    current = call("admin", REPORT + "air&roster_version=3").json()
    assert current["first_lit_day"] == day.isoformat() and current["stage"] == "building"
    assert call("admin", REPORT + f"air&day={day}").json() == first
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET status='revoked' WHERE user_id='student1'")
    assert set(call("r", MEMBER).json()) == {"scope", "day", "stage", "first_lit_day"}


def test_learning_activity_ages_out_on_beijing_calendar(configured):
    call = configured
    day = coverage.today()
    set_roster("air", 1, day, 5, 80)
    with session._get_conn() as db:
        db.execute(
            """INSERT INTO space_kb_grants VALUES
                   ('g','air','r','kb','source','v',1,1,?,'active','admin',1)""",
            (int(time.time()) + 3600,),
        )
        db.execute(
            "INSERT INTO coverage_learning_days VALUES('air','r',?)",
            ((day - timedelta(days=coverage.WINDOW)).isoformat(),),
        )
    data = call("admin", REPORT + "air").json()
    assert data["learning_user_days"] == 0 and data["stage"] == "building"


def test_real_login_member_journey(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from registration_support import register_verified

    import main
    from core import config
    from tools.init_badge import Badge, provision

    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "journey.db"))
    session._init_db()
    monkeypatch.setenv("POINTS_SPACES", "air")
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    monkeypatch.setattr(config, "_AUTH_SECRET_FILE", str(tmp_path / "auth.secret"))
    admin, author, reviewer, student, outsider = [TestClient(main.app) for _ in range(5)]
    clients = dict(admin=admin, author=author, r=reviewer, r2=student, outsider=outsider)
    ids = {}
    for name, client in clients.items():
        password = "Recruit-Test!6207"
        response = register_verified(client, "journey_" + name, password)
        assert response.is_success, response.text
        client.cookies.clear()
        login = client.post("/api/auth/login/", json=dict(username="journey_" + name, password=password))
        assert login.is_success and client.cookies, login.text
        ids[name] = login.json()["id"]

    with session._get_conn() as db:
        db.execute("INSERT INTO recruit_spaces VALUES('air','Air',0),('other','Other',0)")
        db.executemany(
            "INSERT INTO recruit_members VALUES(?,?,?,'active',NULL)",
            [
                ("air", ids["admin"], "admin"),
                ("air", ids["author"], "admin"),
                ("air", ids["r"], "reviewer"),
                ("other", ids["outsider"], "admin"),
            ],
        )

    def call(actor, path, body=None):
        client = clients[actor]
        return client.get("/api" + path) if body is None else client.post("/api" + path, json=body)

    path = live(call, audience="members")
    assert call("r2", path + "?channel=poster").status_code == 404
    code = call("admin", "/ops/spaces/air/invites", {"ttl_hours": 1}).json()["code"]
    assert call("r2", "/spaces/air/invites/preview", {"code": code}).is_success
    assert call("r2", "/spaces/air/joins", {"code": code}).is_success
    assert call("outsider", "/spaces/air/joins", {"code": code}).status_code == 404
    assert call("r2", path + "?channel=poster").is_success
    app = call("r2", path + "/applications", FORM).json()
    assert call("r2", path + "/applications", FORM).json() == app
    assert call("outsider", app["query_path"][4:]).status_code == 404
    ops = "/ops/applications/" + app["id"]
    assert call("admin", ops + "/assign", {"version": 1, "reviewer": ids["r"]}).is_success
    for v, target in enumerate(["interview", "accepted"], 2):
        assert call("r", ops + "/review", dict(version=v, target=target, reason="ok")).is_success
    proof = dict(application_id=app["id"], evidence_id="check-in")
    assert call("admin", "/ops" + path + "/verify", proof).json()["status"] == "credited"
    provision(Badge(sku="journey", title="春穗", price=4, stock=1))
    body = dict(sku="journey", count=1, idempotency_key="retry")
    order = call("r2", "/me/redemptions", body).json()
    assert call("r2", "/me/redemptions", body).json() == order
    assert call("r2", "/me/points").json()["available"] == 6
    assert call("outsider", REPORT + "air").status_code == 404
    assert call("r2", MEMBER).is_success
    assert call("r2", "/spaces/air/leave", {}).is_success
    assert call("r2", MEMBER).status_code == 404
    assert call("r2", path).status_code == 404
    assert call("r2", "/me/badges").json()[0]["order_id"] == order["order_id"]


def test_manageable_scope_discovery_and_snapshot_pagination(configured):
    call = configured
    root = "/ops/coverage"
    orgs = root + "/organizations"
    dates = root + "/dates?org=org:school"
    assert call("", orgs).status_code == 401
    assert call("r", orgs).json() == []
    assert {item["scope"] for item in call("author", orgs).json()} == {"air"}
    assert {item["scope"] for item in call("admin", orgs).json()} == {"air", "other", "org:school"}
    assert call("author", dates).status_code == 404
    assert call("admin", dates).json() == {"items": [], "next_before": None}
    coverage.snapshot_all()
    day = coverage.today()
    set_roster("org:school", 1, day, 10, 80)
    coverage.snapshot_all()
    history = call("admin", dates).json()
    assert history["items"] == [{"day": day.isoformat(), "roster_versions": [1, 0]}]
    assert call("admin", root + f"?org=org:school&day={day}&roster_version=0").json()["roster_version"] is None
    assert call("admin", root + f"?org=org:school&day={day}&roster_version=1").json()["roster_version"] == 1
    earlier = (day - timedelta(days=1)).isoformat()
    with session._get_conn() as db:
        db.execute("INSERT INTO coverage_snapshots VALUES('org:school',?,0,'{}')", (earlier,))
    page = call("admin", dates + "&limit=1").json()
    assert page["next_before"] == day.isoformat()
    assert call("admin", dates + "&before=" + page["next_before"]).json()["items"] == [
        {"day": earlier, "roster_versions": [0]}
    ]
    with session._get_conn() as db:
        db.execute("UPDATE recruit_members SET expires_at=1 WHERE space_id='other' AND user_id='admin'")
    assert {item["scope"] for item in call("admin", orgs).json()} == {"air"}
    assert call("admin", dates).status_code == 404


def test_main_openapi_documents_recruit_response_contracts():
    import main

    spec = main.app.openapi()
    routes = spec["paths"]
    schemas = spec["components"]["schemas"]
    tags = {"空间与招新", "空间资料"}
    tagged = [op for methods in routes.values() for op in methods.values() if tags.intersection(op.get("tags", []))]
    assert tagged
    for op in tagged:
        body = op["responses"]["200"]["content"]["application/json"]["schema"]
        assert {"type", "$ref", "anyOf"} & body.keys(), op["operationId"]
    assert routes["/api/activities"]["get"]["responses"]["200"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/ActivityPage")
    assert "roster_versions" in schemas["SnapshotDate"]["properties"]
    assert "members" in schemas["CoverageReport"]["properties"]
    assert "members" not in schemas["CoverageStatus"]["properties"]
    assert "order_id" in schemas["PointEntry"]["properties"]
    assert "citations" in schemas["SpaceSearch"]["properties"]
