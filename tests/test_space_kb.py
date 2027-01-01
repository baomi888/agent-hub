"""隔离 SQLite 和 Chroma，使用确定性向量，不向外发送资料。"""

import sqlite3
import time
from collections import OrderedDict
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from api import kb, recruit, space_kb
from core import account, config, quota, session
from core.auth import get_current_user
from core.recruit_migration import migrate_recruit
from kb import pipelines, rag_core
from service import recruit_spaces

BASE = "/spaces/air/kb"
QUERY = {"question": "实验室有哪些项目？"}
SOURCE = "intro.txt"


def chunk(text, source=SOURCE):
    return Document(page_content=text, metadata={"source": source, "page": 0})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(config, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "PERSIST_DIR", str(tmp_path / "chroma"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    for name in ("_PIPELINES", "_KB_FILES", "_KB_NAMES", "_KB_OWNERS", "_KB_PUBLIC"):
        monkeypatch.setattr(pipelines, name, {})
    monkeypatch.setattr(rag_core, "_CHROMA_CLIENT", None)
    monkeypatch.setattr(rag_core, "_EMBED_CACHE", OrderedDict())
    monkeypatch.setattr(rag_core, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    monkeypatch.setattr(rag_core, "_inject_topics", lambda docs: None)
    monkeypatch.setattr(quota, "consume", lambda *args: None)
    account._ensure_tables()
    with session._get_conn() as db:
        db.execute("INSERT INTO users(id,username,password_hash,created_at) VALUES('author','author','demo',1)")
        migrate_recruit(db)
        db.execute("INSERT INTO recruit_spaces VALUES ('air','Air',1), ('other','Other',1)")
        db.executemany(
            "INSERT INTO recruit_members VALUES(?,?,?,'active',NULL)",
            [
                ("air", "author", "admin"),
                ("air", "admin", "admin"),
                ("air", "student", "member"),
                ("other", "student", "member"),
                ("other", "outsider", "admin"),
            ],
        )
    kid, _ = pipelines.create_kb("author", "Private")
    pipe = pipelines.get_or_create("author", kid)
    pipe.add_chunks([chunk("允许公开给本空间的项目介绍"), chunk("绝密未授权", "private.txt")])
    pipelines.add_file_records("author", kid, [{"name": SOURCE, "chunks": 1}, {"name": "private.txt", "chunks": 1}])
    app = FastAPI()
    app.include_router(recruit.router)
    app.include_router(space_kb.router, prefix="/spaces")
    app.include_router(kb.router, prefix="/kb")

    def identity(request: Request):
        return request.headers.get("test-user") or get_current_user(request)

    app.dependency_overrides[get_current_user] = identity
    with TestClient(app) as client:

        def call(user, path, body=None, method=None):
            return client.request(
                method or ("GET" if body is None else "POST"), path, json=body, headers={"test-user": user}
            )

        share = dict(kb_id=kid, source=SOURCE, preview=True, model=True, expires_at=int(time.time()) + 600)
        yield SimpleNamespace(call=call, share=share, kid=kid, pipe=pipe)


def activate(env, **options):
    res = env.call("author", BASE, env.share | options)
    assert res.status_code == 200, res.text
    path = BASE + "/" + res.json()["id"]
    assert env.call("admin", path + "/approve", {}).status_code == 200
    return path


def test_scope_and_approval(env):
    call = env.call
    assert call("", BASE).status_code == 401
    assert call("student", BASE, env.share).status_code == 404
    assert call("author", BASE, env.share | {"expires_at": 1}).status_code == 422
    assert call("author", BASE, env.share | {"preview": False, "model": False}).status_code == 422
    pending = call("author", BASE, env.share).json()
    path = BASE + "/" + pending["id"]
    assert call("author", BASE, env.share).status_code == 409
    assert call("student", BASE).json() == []
    assert call("student", BASE + "?pending=true").status_code == 404
    assert call("admin", BASE + "?pending=true").json()[0]["id"] == pending["id"]
    assert call("author", path + "/approve", {}).status_code == 403
    assert call("student", path + "/query", QUERY).status_code == 404
    assert call("admin", path + "/approve", {}).status_code == 200
    assert call("student", path.replace("air", "other") + "/query", QUERY).status_code == 404
    assert call("outsider", path + "/query", QUERY).status_code == 404
    assert call("student", path, method="DELETE").status_code == 404
    assert call("student", f"/kb/{env.kid}/files").status_code == 404
    assert call("student", f"/kb/{env.kid}/query?question=x", {}).status_code == 404
    assert call("author", f"/kb/{env.kid}/visibility", {"public": True}).status_code == 409
    assert not pipelines.is_public(env.kid)


@pytest.mark.parametrize("loss", ["leave", "remove", "expiry", "withdraw", "expire_file", "replace", "author_leave"])
def test_stale_link_and_repeat_query(env, loss, monkeypatch):
    call = env.call
    path = activate(env)
    monkeypatch.setattr(env.pipe, "retrieve_with_score", lambda *a: pytest.fail("整库检索绕过授权"))
    result = call("student", path + "/query", QUERY)
    assert result.status_code == 200, result.text
    assert "no-store" in result.headers["cache-control"]
    assert "绝密" not in result.text and "项目介绍" in result.text
    cid = result.json()["citations"][0]["chunk_id"]
    link = path + "/citations/" + cid
    assert call("student", link).json()["text"] == "允许公开给本空间的项目介绍"
    other = next(iter(env.pipe.source_ids("private.txt")))
    assert call("student", path + "/citations/" + other).status_code == 404
    if loss == "leave":
        assert call("student", "/spaces/air/leave", {}).status_code == 200
    elif loss == "remove":
        assert call("admin", "/ops/spaces/air/members/student/revoke", {}).status_code == 200
    elif loss == "expiry":
        with session._get_conn() as db:
            db.execute("UPDATE recruit_members SET expires_at=1 WHERE user_id='student'")
    elif loss == "withdraw":
        assert call("author", path, method="DELETE").status_code == 200
    elif loss == "expire_file":
        with session._get_conn() as db:
            db.execute("UPDATE space_kb_grants SET expires_at=1")
    elif loss == "replace":
        env.pipe.delete_by_source(SOURCE)
        env.pipe.add_chunks([chunk("同名新版本")])
    else:
        assert call("author", "/spaces/air/leave", {}).status_code == 200
    assert call("student", path + "/query", QUERY).status_code == 404
    assert call("student", link).status_code == 404
    assert SOURCE not in call("student", BASE).text


def test_explicit_purposes(env, monkeypatch):
    path = activate(env, model=False)
    assert env.call("student", path + "/query", QUERY | {"answer": True}).status_code == 404
    assert env.call("admin", path, method="DELETE").status_code == 200
    path = activate(env, preview=False)
    assert env.call("student", path + "/query", QUERY).status_code == 404
    monkeypatch.setattr(env.pipe, "answer_from_docs", lambda *args: ("答复", ""))
    result = env.call("student", path + "/query", QUERY | {"answer": True}).json()
    assert result["answer"] == "答复"
    assert env.call("student", path + "/query", QUERY | {"answer": True}).is_success
    with session._get_conn() as db:
        assert db.execute("SELECT count(*) FROM coverage_learning_days WHERE user_id='student'").fetchone()[0] == 1
    citation = result["citations"][0]
    assert citation["text"] is None
    assert env.call("student", path + "/citations/" + citation["chunk_id"]).status_code == 404


@pytest.mark.parametrize("stage", ["retrieval", "generation"])
def test_revocation_in_flight(env, monkeypatch, stage):
    path = activate(env)

    def revoke(*args):
        recruit_spaces.manage("admin", "air", "student", "revoke")
        return ("不应返回", "") if stage == "generation" else []

    if stage == "retrieval":
        monkeypatch.setattr(env.pipe, "retrieve_source", revoke)
        monkeypatch.setattr(env.pipe, "answer_from_docs", lambda *a: pytest.fail("不应调用模型"))
    else:
        monkeypatch.setattr(env.pipe, "answer_from_docs", revoke)
    result = env.call("student", path + "/query", QUERY | {"answer": True})
    assert result.status_code == 404 and "不应返回" not in result.text


def test_revoke_while_validating_citation(env, monkeypatch):
    path = activate(env)
    cid = next(iter(env.pipe.source_ids(SOURCE)))
    real_ids = env.pipe.source_ids
    calls = 0

    def source_ids(source):
        nonlocal calls
        calls += 1
        if calls == 2:
            recruit_spaces.leave("student", "air")
        return real_ids(source)

    monkeypatch.setattr(env.pipe, "source_ids", source_ids)
    assert env.call("student", path + "/citations/" + cid).status_code == 404
    assert calls == 2


def test_reapprove_never_restores_old_link(env):
    first = activate(env)
    assert env.call("admin", first, method="DELETE").status_code == 200
    second = activate(env)
    assert first != second
    assert env.call("student", first + "/query", QUERY).status_code == 404
    assert env.call("student", second + "/query", QUERY).status_code == 200
    assert env.call("admin", "/ops/spaces/air/members/author/revoke", {}).status_code == 200
    assert env.call("admin", "/ops/spaces/air/members/author/restore", {}).status_code == 200
    assert env.call("student", second + "/query", QUERY).status_code == 404
    assert env.call("admin", "/spaces/air/leave", {}).status_code == 409


def test_no_foreign_text_in_model_or_shared_cache(env, monkeypatch):
    path = activate(env)

    class Model:
        def invoke(self, messages):
            assert "绝密" not in messages[-1].content
            assert "项目介绍" in messages[-1].content
            return SimpleNamespace(content="已核对 [1]")

    monkeypatch.setattr(rag_core, "get_llm", lambda: Model())
    monkeypatch.setattr(rag_core, "_cache_get", lambda *args: pytest.fail("整库缓存"))
    monkeypatch.setattr(rag_core, "_cache_set", lambda *args: pytest.fail("不得缓存空间结果"))
    response = env.call("student", path + "/query", QUERY | {"answer": True})
    assert response.json()["answer"] == "已核对 [1]"
    assert "绝密" not in response.text
    assert env.call("student", "/spaces/air/leave", {}).status_code == 200
    assert env.call("student", path + "/query", QUERY | {"answer": True}).status_code == 404
    assert env.call("student", "/spaces/air/joins", {}).json()["status"] == "pending"
    assert env.call("student", path + "/query", QUERY).status_code == 404


@pytest.mark.parametrize("action", ["disable", "delete"])
def test_contributor_account_loss(env, action):
    path = activate(env)
    cid = next(iter(env.pipe.source_ids(SOURCE)))
    if action == "disable":
        assert account.set_status("author", 0)
    else:
        assert account.delete_user("author")
    assert env.call("student", BASE).json() == []
    assert env.call("student", path + "/query", QUERY).status_code == 404
    assert env.call("student", path + "/citations/" + cid).status_code == 404
    if action == "disable":
        assert account.set_status("author", 1)
        assert env.call("student", path + "/query", QUERY).status_code == 404


def test_replaced_grant_history_and_visibility(env):
    path = activate(env)
    env.pipe.delete_by_source(SOURCE)
    env.pipe.add_chunks([chunk("替换后的版本")])
    assert env.call("student", BASE).json() == []
    assert env.call("student", BASE + "/history").status_code == 404
    history = env.call("admin", BASE + "/history").json()
    assert history[0]["id"] == path.split("/")[-1] and history[0]["status"] == "stale"
    assert env.call("author", f"/kb/{env.kid}/visibility", {"public": True}).status_code == 200
    assert env.call("student", path + "/query", QUERY).status_code == 404


def test_replaced_grant_does_not_clear_current_grant(env):
    old = activate(env)
    env.pipe.delete_by_source(SOURCE)
    env.pipe.add_chunks([chunk("新版")])
    current = activate(env)
    assert env.call("author", f"/kb/{env.kid}/visibility", {"public": True}).status_code == 409
    assert env.call("student", old + "/query", QUERY).status_code == 404
    assert env.call("student", current + "/query", QUERY).status_code == 200
    assert not pipelines.is_public(env.kid)


def test_material_reward_uses_content_across_renames_and_resubmission(env, monkeypatch):
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    monkeypatch.setenv("POINTS_SPACES", "air")
    path = activate(env)
    assert env.call("admin", path + "/approve", {}).status_code == 404
    assert env.call("author", path, method="DELETE").is_success
    activate(env)
    renamed = "renamed.txt"
    env.pipe.add_chunks([chunk("允许公开给本空间的项目介绍", renamed)])
    pipelines.add_file_records("author", env.kid, [{"name": renamed, "chunks": 1}])
    activate(env, source=renamed)
    ledger = env.call("author", "/me/points").json()
    assert ledger["available"] == 20
    assert [item["kind"] for item in ledger["items"]] == ["material"]
    assert "source" not in ledger["items"][0]


def test_material_approval_and_credit_commit_together(env, monkeypatch):
    monkeypatch.setenv("POINTS_SPACES", "air")
    monkeypatch.delenv("POINTS_PAUSED", raising=False)
    path = BASE + "/" + env.call("author", BASE, env.share).json()["id"]
    with session._get_conn() as db:
        db.execute("""CREATE TRIGGER fail_credit BEFORE INSERT ON point_entries
                      BEGIN SELECT RAISE(ABORT,'failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="failed"):
        env.call("admin", path + "/approve", {})
    assert env.call("student", BASE).json() == []
    assert env.call("author", "/me/points").json()["available"] == 0
    with session._get_conn() as db:
        db.execute("DROP TRIGGER fail_credit")
    assert env.call("admin", path + "/approve", {}).is_success
    assert env.call("author", "/me/points").json()["available"] == 20


def test_disabled_points_do_not_require_material_text(env, monkeypatch):
    monkeypatch.delenv("POINTS_SPACES", raising=False)
    monkeypatch.setattr(env.pipe, "get_source_chunks", lambda _: pytest.fail("unexpected read"))
    activate(env)
    assert env.call("author", "/me/points").json()["items"] == []


def test_deleting_source_retires_coverage_material(env):
    path = activate(env)
    assert env.call("author", "/kb/" + env.kid + "/files", {"name": SOURCE}, method="DELETE").is_success
    assert env.call("student", path + "/query", QUERY).status_code == 404
    with session._get_conn() as db:
        assert db.execute("SELECT status FROM space_kb_grants").fetchone()[0] == "revoked"
