import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.recruit import router
from core import session
from core.auth import get_current_user
from core.recruit_migration import migrate_recruit
from core.recruit_schema import Submission
from service import recruit

FORM = dict(
    job="backend", contact="demo", availability="weekends", form_version=1, idempotency_key="first", channel="poster"
)


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "test.db"))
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
    assert call("student", "/spaces/air/joins", {"role": "admin"}).json() == {"status": "pending"}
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
        db.execute("CREATE TABLE users(id TEXT PRIMARY KEY,status INTEGER)")
        db.execute("INSERT INTO users VALUES('x',1),('y',1),('z',1)")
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
