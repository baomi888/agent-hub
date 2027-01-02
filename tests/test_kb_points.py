"""知识库权益复用积分流水，覆盖 HTTP 权限、重试和试用并发。"""

import io
import sqlite3
from zipfile import ZipFile

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from test_recruit import simultaneous

from api import kb, recruit
from core import session
from core.auth import get_current_user
from service import growth_points

KID = "course"
ROOT = "/api/kb"
PUBLIC = ROOT + "/public/" + KID
POINTS = ROOT + "/" + KID + "/points"
LEDGER = "/api/me/points"
ARCHIVE = ROOT + "/" + KID + "/archive"


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "test.db"))
    session._init_db()
    monkeypatch.setenv("POINTS_KB_ENABLED", "1")
    monkeypatch.setenv("POINTS_GROWTH_ENABLED", "1")
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    flags = {"public": True, "access": "download", "official": True}
    file = tmp_path / "note.txt"
    file.write_text("spring note", encoding="utf8")
    records = [{"name": "note.txt", "chunks": 1}]
    pipeline = type("Pipe", (), {"answer": lambda *_: ("answer", "refs")})()
    monkeypatch.setattr(kb.pipelines, "owner_of", lambda kid: "author" if kid == KID else None)
    monkeypatch.setattr(kb.pipelines, "is_public", lambda kid: kid == KID and flags["public"])
    monkeypatch.setattr(kb.pipelines, "public_meta", lambda _: dict(flags))
    monkeypatch.setattr(kb.pipelines, "get_files", lambda *_: records)
    monkeypatch.setattr(kb.pipelines, "list_files_view", lambda *_: records)
    monkeypatch.setattr(kb.pipelines, "source_path", lambda *_: str(file))
    monkeypatch.setattr(kb.pipelines, "get_or_create", lambda *a, **k: pipeline)
    monkeypatch.setattr(kb.quota, "consume", lambda *_: None)
    monkeypatch.setattr(kb.pipelines, "fork_public", lambda *_: {"copied": True})
    monkeypatch.setattr(kb.quota, "guard", lambda *_: None)

    for owner in ("buyer", "other"):
        growth_points.welcome(owner)
        for i in range(4):
            monkeypatch.setattr(growth_points, "day_key", lambda i=i: f"2027-01-0{i + 1}")
            growth_points.checkin(owner)
        with session._get_conn() as db:
            # Reuse the production award path to fund purchases without a fixture-specific balance.
            growth_points.points.record(db, "admin", "", owner, "welcome", f"test:{owner}", f"test:{owner}")
            growth_points.points.record(db, "admin", "", owner, "welcome", f"extra:{owner}", f"extra:{owner}")

    app = FastAPI()
    app.include_router(kb.router, prefix=ROOT)
    app.include_router(recruit.router, prefix="/api")

    def identity(request: Request):
        return request.headers.get("test-user") or get_current_user(request)

    app.dependency_overrides[get_current_user] = identity
    with TestClient(app) as client:

        def send(user, path, method="GET", body=None):
            return client.request(method, path, json=body, headers={"test-user": user})

        yield send, flags


def test_lock_prices_and_concurrent_payment(library):
    send, _ = library
    assert send("", POINTS).status_code == 401
    access = send("buyer", POINTS).json()
    assert access["download_price"] == 50 and access["unlock_price"] == 10
    entries = simultaneous(lambda _: send("buyer", POINTS + "/unlock", "POST"))
    assert all(r.is_success and r.json() == entries[0].json() for r in entries)
    assert send("buyer", LEDGER).json()["available"] == 54
    assert send("buyer", POINTS).json()["download_price"] == 40
    downloads = simultaneous(lambda _: send("buyer", POINTS + "/download", "POST"))
    assert all(r.is_success and r.json() == downloads[0].json() for r in downloads)
    assert downloads[0].json()["cost"] == 40
    ledger = send("buyer", LEDGER).json()
    assert ledger["available"] == 14 and ledger["contribution"] == 64
    assert [x["delta"] for x in ledger["items"][:2]] == [-40, -10]
    assert send("other", POINTS + "/download", "POST").json()["cost"] == 50
    assert (
        send("other", POINTS + "/unlock", "POST").json()["event_id"]
        == (send("other", POINTS + "/download", "POST").json()["event_id"])
    )
    assert send("other", LEDGER).json()["available"] == 14


def test_three_shared_trials_then_unlock(library):
    send, _ = library
    url = ROOT + "/" + KID + "/query?question=hello"
    responses = simultaneous(lambda _: send("buyer", url, "POST"))
    assert sorted(r.status_code for r in responses) == [200] * 3 + [402] * 5
    assert send("buyer", POINTS).json()["trial_remaining"] == 0
    assert send("buyer", LEDGER).json()["available"] == 64
    assert send("buyer", POINTS + "/unlock", "POST").is_success
    assert send("buyer", url, "POST").is_success
    assert send("other", POINTS).json()["trial_remaining"] == 3


def test_raw_preview_and_fork_cannot_bypass_and_revocation_wins(library):
    send, flags = library
    file = PUBLIC + "/file?name=note.txt"
    text = PUBLIC + "/text?name=note.txt"
    assert send("buyer", file + "&inline=1").status_code == 402
    assert send("buyer", text).status_code == 402
    assert send("buyer", PUBLIC + "/fork", "POST", {}).status_code == 402
    assert send("buyer", ARCHIVE).status_code == 402
    assert send("buyer", POINTS + "/unlock", "POST").is_success
    assert send("buyer", text).json()["content"] == "spring note"
    assert send("buyer", file).status_code == 402
    flags["access"] = "preview"
    assert send("buyer", POINTS + "/download", "POST").status_code == 403
    flags["access"] = "download"
    assert send("buyer", POINTS + "/download", "POST").is_success
    response = send("buyer", file)
    assert response.content == b"spring note" and "no-store" in response.headers["cache-control"]
    bundle = send("buyer", ARCHIVE)
    assert ZipFile(io.BytesIO(bundle.content)).read("note.txt") == b"spring note"
    flags["access"] = "preview"
    assert send("buyer", file + "&inline=1").status_code == 403
    assert send("buyer", ARCHIVE).status_code == 403
    flags["public"] = False
    assert send("buyer", POINTS).status_code == 404
    assert send("buyer", text).status_code == 404
    assert send("buyer", PUBLIC + "/fork", "POST", {}).status_code == 404
    assert send("buyer", ARCHIVE).status_code == 404
    assert send("author", ARCHIVE).is_success
    assert send("author", ROOT + "/" + KID + "/file?name=note.txt").content == b"spring note"
    assert send("author", POINTS + "/download", "POST").json()["cost"] == 0
    assert send("author", LEDGER).json()["items"] == []


def test_failed_purchase_is_atomic(library):
    send, _ = library
    assert send("broke", POINTS + "/download", "POST").json()["detail"] == "insufficient_points"
    with session._get_conn() as db:
        db.execute("""CREATE TRIGGER fail_purchase BEFORE INSERT ON point_entries WHEN NEW.delta<0
                      BEGIN SELECT RAISE(ABORT,'failed'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        send("buyer", POINTS + "/download", "POST")
    assert send("buyer", POINTS).json()["download_price"] == 50
    assert send("buyer", LEDGER).json()["available"] == 64
    with session._get_conn() as db:
        db.execute("DROP TRIGGER fail_purchase")
    assert send("buyer", POINTS + "/download", "POST").is_success


def test_unlock_racing_download_costs_fifty_in_total(library):
    send, _ = library
    responses = simultaneous(
        lambda i: send("buyer", POINTS + ("/unlock" if i % 2 else "/download"), "POST")
    )
    assert all(r.is_success for r in responses)
    assert send("buyer", POINTS).json()["can_download"]
    entries = [entry for entry in send("buyer", LEDGER).json()["items"] if entry["kind"].startswith("kb_")]
    assert sum(entry["delta"] for entry in entries) == -50


def test_missing_originals_do_not_charge(library, monkeypatch):
    send, _ = library
    monkeypatch.setattr(kb.pipelines, "get_files", lambda *_: [])
    response = send("buyer", POINTS + "/download", "POST")
    assert response.status_code == 404
    assert send("buyer", LEDGER).json()["available"] == 64
