"""Practice HTTP/SSE contract with real SQLite and injected external adapters."""

import asyncio
import importlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import session
from core.auth import get_current_user


def test_practice_http_module_exists():
    assert importlib.import_module("api.practice").router is not None


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from api import chat, practice, practice_review
    from core.practice_schema import PracticeAssessment, validate_draft
    from core.practice_store import PracticeStore
    from service.practice import PracticeService
    from service.practice_review import ReviewService

    monkeypatch.setattr(session, "_db_path", lambda: str(tmp_path / "practice.db"))
    session._init_db()
    repository = PracticeStore()
    calls = {"generate": 0, "review": 0, "ask": 0, "released": 0}

    class Generator:
        model = "fake-model"

        async def generate(self, question, source_snapshot):
            calls["generate"] += 1
            return validate_draft(
                {
                    "title": "JSON",
                    "introduction": "完成以下练习。",
                    "questions": [
                        {
                            "question_id": "q1",
                            "kind": "fill_blank",
                            "prompt": "json.___ 解析字符串。",
                            "answers": ["loads"],
                            "example_answer": "json.loads(text)",
                        },
                        {
                            "question_id": "q2",
                            "kind": "short_answer",
                            "prompt": "解释 load 与 loads。",
                            "rubric": "文件对象和字符串",
                            "example_answer": "load 读文件，loads 读字符串。",
                        },
                    ],
                }
            )

    class Reviewer:
        async def assess(self, context):
            calls["review"] += 1
            assert context["answer"] == "load 读文件"
            assert context["rubric"] == "文件对象和字符串"
            return PracticeAssessment(verdict="partial", feedback="还需补充字符串。", reference_answer="二者输入不同。")

    class Ticket:
        def release(self):
            calls["released"] += 1

    async def acquire():
        return Ticket()

    def consume(*args):
        calls["ask"] += 1

    monkeypatch.setattr(practice_review, "get_practice_service", lambda: PracticeService(Generator(), repository))
    monkeypatch.setattr(practice_review, "get_review_service", lambda: ReviewService(Reviewer(), repository))
    monkeypatch.setattr(practice_review, "get_practice_store", lambda: repository)
    monkeypatch.setattr(practice_review.llm_gate, "acquire", acquire)
    monkeypatch.setattr(practice_review.quota, "consume", consume)
    app = FastAPI()
    app.include_router(chat.router, prefix="/api/chat")
    app.include_router(practice.router, prefix="/api/practice")
    app.dependency_overrides[get_current_user] = lambda: "student"
    sid = session.create_conversation("student")["id"]
    with TestClient(app) as client:
        yield client, repository, sid, calls, practice_review


def frames(response):
    assert response.status_code == 200, response.text
    result = []
    for block in response.text.split("\n\n"):
        lines = block.splitlines()
        name = next((x[7:] for x in lines if x.startswith("event: ")), None)
        data = next((x[6:] for x in lines if x.startswith("data: ")), None)
        if name and data:
            result.append((name, json.loads(data)))
    return result


def generated(setup):
    client, repository, sid, calls, review = setup
    events = frames(client.post("/api/chat/stream", json={"sid": sid, "question": "考我两个函数", "practice": True}))
    part = next(data["part"] for event, data in events if event == "practice_ready")
    return part, events


def confirmed(setup):
    client, repository, sid, calls, review = setup
    part, events = generated(setup)
    aid = part["artifact_id"]
    body = {"attempt_id": "attempt-1", "question_id": "q2", "revision": 1, "answer": "load 读文件"}
    response = client.post(f"/api/practice/{sid}/{aid}/attempts", json=body)
    assert response.status_code == 200, response.text
    return part, body, response.json()


def test_generate_freeze_history_and_identity(setup):
    client, repository, sid, calls, review = setup
    part, events = generated(setup)
    assert [event for event, _ in events] == ["message_start", "status", "practice_ready", "done"]
    start, done = events[0][1], events[-1][1]
    assert start["message_id"] == done["message_id"]
    assert done["parts"] == [part]
    assert "rubric" not in json.dumps(part)
    assert "example_answer" not in json.dumps(part)
    assert repository.parts_for_message("student", sid, done["message_id"]) == [part]
    assert calls == {"generate": 1, "review": 0, "ask": 1, "released": 1}


def test_confirm_is_idempotent_preserves_answer_and_never_reviews(setup):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    url = f"/api/practice/{sid}/{part['artifact_id']}/attempts"
    assert attempt["correct"] is None and attempt["example_answer"]
    assert client.post(url, json=body).json() == attempt
    assert client.post(url, json={**body, "answer": "修改答案"}).status_code == 409
    assert client.post(url, json={**body, "attempt_id": "attempt-2", "answer": "新答案"}).status_code == 200
    assert calls["review"] == 0 and calls["ask"] == 1


def test_unexported_review_is_conflict_without_charge(setup):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    response = client.post(
        "/api/chat/stream",
        json={
            "sid": sid,
            "question": "检查",
            "practice_review": {"artifact_id": part["artifact_id"], "attempt_id": body["attempt_id"]},
        },
    )
    assert response.status_code == 409
    assert calls["ask"] == 1 and calls["review"] == 0


def test_review_completion_replay_before_gate_or_quota(setup, monkeypatch):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    aid = part["artifact_id"]
    repository.mark_exported("student", sid, aid, body["attempt_id"], "kb")
    payload = {
        "sid": sid,
        "question": "帮我检查答案",
        "practice_review": {"artifact_id": aid, "attempt_id": "attempt-1"},
    }
    events = frames(client.post("/api/chat/stream", json=payload))
    receipt = next(data for event, data in events if event == "practice_reviewed")
    assert receipt["message_id"] == events[0][1].get("original_message_id", receipt["message_id"])
    assert receipt["attempt"]["review_status"] == "done"
    before = session.count_messages("student", sid)

    async def forbidden():
        raise AssertionError("completed replay must not acquire")

    monkeypatch.setattr(review.llm_gate, "acquire", forbidden)
    replay = frames(client.post("/api/chat/stream", json=payload))
    assert replay[-1][1]["reused"] is True
    assert replay[-1][1]["message_id"] == events[-1][1]["message_id"]
    assert replay[-1][1]["user_message_id"] == events[-1][1]["user_message_id"]
    assert session.count_messages("student", sid) == before
    assert calls["review"] == 1 and calls["ask"] == 2 and calls["released"] == 2


def test_reference_and_attachment_validation(setup):
    client, repository, sid, calls, review = setup
    for extra in (
        {"practice": True, "practice_review": {"artifact_id": "a", "attempt_id": "b"}},
        {"practice_review": {"artifact_id": "a", "attempt_id": "b", "rubric": "fake"}},
        # 评阅已有答案时仍不接受附件：它读的是冻结的答案卡，塞文件只会污染上下文
        {
            "practice_review": {"artifact_id": "a", "attempt_id": "b"},
            "attachments": [{"path": "x"}],
        },
    ):
        assert client.post("/api/chat/stream", json={"sid": sid, "question": "练习", **extra}).status_code == 422
    assert calls["ask"] == 0

    # ★ 2026-12-21：带文件出题已放行（此前是 422）。附件 path 故意不存在，
    #   顺带验证"坏附件降级为空、不把整次出题打挂"。
    ok = client.post(
        "/api/chat/stream",
        json={
            "sid": sid,
            "question": "用这份题库出题",
            "practice": True,
            "attachments": [{"name": "q.txt", "path": "x", "type": "text/plain"}],
        },
    )
    assert ok.status_code == 200, ok.text
    assert calls["generate"] == 1


def test_receipt_is_owned_and_read_only(setup):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    url = f"/api/practice/{sid}/{part['artifact_id']}/attempts/attempt-1"
    assert client.get(url).json() == attempt
    client.app.dependency_overrides[get_current_user] = lambda: "other"
    assert client.get(url).status_code == 404
    assert calls["review"] == 0


def test_foreign_delete_cannot_clear_owned_practice(setup):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    assert session.delete_conversation("other", sid) is False
    assert repository.get_attempt("student", sid, part["artifact_id"], body["attempt_id"]) == attempt


def test_account_tombstone_cleans_only_its_practice(setup):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    with session._get_conn() as conn:
        conn.execute("INSERT INTO deleted_users(uid,username,deleted_at) VALUES (?,?,?)", ("other", "other", 1))
    assert repository.get_attempt("student", sid, part["artifact_id"], body["attempt_id"]) == attempt
    with session._get_conn() as conn:
        conn.execute("INSERT INTO deleted_users(uid,username,deleted_at) VALUES (?,?,?)", ("student", "student", 1))
        assert conn.execute("SELECT count(*) FROM practice_artifacts").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM practice_attempts").fetchone()[0] == 0


def test_generation_followup_contains_frozen_questions(setup, monkeypatch):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    seen = []

    class Followup:
        async def generate(self, owner, conversation, message_id, question, history):
            seen.extend(history)
            raise ValueError("stop after snapshot assertion")

    monkeypatch.setattr(review, "get_practice_service", Followup)
    events = frames(
        client.post("/api/chat/stream", json={"sid": sid, "question": "根据第二题再出一道题", "practice": True})
    )
    assert events[-1][0] == "error"
    contents = "\n".join(m["content"] for m in seen)
    assert "解释 load 与 loads" in contents and "load 读文件" in contents


@pytest.mark.parametrize("already_written", [False, True])
def test_export_duplicate_requires_written_content_before_unlock(setup, monkeypatch, already_written):
    from core.practice_store import PracticeConflict
    from kb import pipelines
    from service import sediment

    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    captured = []

    class Pipe:
        def get_dialogue_texts(self, conversation):
            return {captured[0]} if already_written and captured else set()

    def write(owner, conversation, kb_id, picked, **kwargs):
        captured.append(picked[0]["text"])
        return {"duplicate": True, "imported": 0, "chunks": 0}

    monkeypatch.setattr(pipelines, "owner_of", lambda kb: "student")
    monkeypatch.setattr(pipelines, "exists", lambda *a: True)
    monkeypatch.setattr(pipelines, "get_or_create", lambda *a: Pipe())
    monkeypatch.setattr(sediment, "write_picked", write)
    monkeypatch.setattr(review.quota, "guard", lambda *a: None)
    response = client.post(
        f"/api/practice/{sid}/{part['artifact_id']}/export", json={"attempt_id": "attempt-1", "kb_id": "kb"}
    )
    assert response.status_code == (200 if already_written else 409), response.text
    assert "尚未经 AI 评阅" in captured[0]
    assert "文件对象和字符串" not in captured[0]
    if not already_written:
        with pytest.raises(PracticeConflict):
            repository.claim_review("student", sid, part["artifact_id"], "attempt-1")
    assert calls["review"] == 0


def test_quota_failure_releases_reservation_without_chat_rows(setup, monkeypatch):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    aid = part["artifact_id"]
    repository.mark_exported("student", sid, aid, "attempt-1", "kb")
    before = session.count_messages("student", sid)

    def exceed(*args):
        raise review.quota.QuotaExceeded("ask", 0)

    monkeypatch.setattr(review.quota, "consume", exceed)
    response = client.post(
        "/api/chat/stream",
        json={"sid": sid, "question": "检查", "practice_review": {"artifact_id": aid, "attempt_id": "attempt-1"}},
    )
    assert response.status_code == 429
    assert repository.get_attempt("student", sid, aid, "attempt-1")["review_status"] == "failed"
    assert session.count_messages("student", sid) == before
    assert calls["review"] == 0 and calls["released"] == 2


def test_failed_model_preserves_answer_and_explicit_retry_succeeds(setup, monkeypatch):
    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    aid = part["artifact_id"]
    repository.mark_exported("student", sid, aid, "attempt-1", "kb")
    original = review.get_review_service

    class Failure:
        async def assess(self, context):
            raise ValueError("invalid model result")

    monkeypatch.setattr(review, "get_review_service", Failure)
    payload = {"sid": sid, "question": "检查", "practice_review": {"artifact_id": aid, "attempt_id": "attempt-1"}}
    events = frames(client.post("/api/chat/stream", json=payload))
    assert events[-1][0] == "error"
    saved = repository.get_attempt("student", sid, aid, "attempt-1")
    assert saved["review_status"] == "failed" and saved["answer"] == body["answer"]
    monkeypatch.setattr(review, "get_review_service", original)
    assert frames(client.post("/api/chat/stream", json=payload))[-1][0] == "done"
    assert repository.get_attempt("student", sid, aid, "attempt-1")["review_status"] == "done"


def test_cancelled_review_closes_model_and_returns_slot(setup, monkeypatch):
    from types import SimpleNamespace

    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    aid = part["artifact_id"]
    repository.mark_exported("student", sid, aid, "attempt-1", "kb")
    closed = []

    async def scenario():
        started = asyncio.Event()

        class Blocking:
            async def assess(self, context):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.append(True)

        monkeypatch.setattr(review, "get_review_service", Blocking)
        req = SimpleNamespace(
            sid=sid, question="检查", practice_review=SimpleNamespace(artifact_id=aid, attempt_id="attempt-1")
        )
        response = await review.stream_practice(req, None, "student", review=True)
        source = response.body_iterator
        await source.__anext__()  # stable identity
        await source.__anext__()  # progress
        pending = asyncio.create_task(source.__anext__())
        await asyncio.wait_for(started.wait(), 2)
        from core.practice_store import PracticeConflict

        with pytest.raises(PracticeConflict):
            repository.claim_review("student", sid, aid, "attempt-1")
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await response.background()

    asyncio.run(scenario())
    saved = repository.get_attempt("student", sid, aid, "attempt-1")
    assert saved["review_status"] == "failed" and saved["answer"] == body["answer"]
    assert closed == [True] and calls["released"] == 2


def test_cancel_during_review_commit_keeps_completed_receipt(setup, monkeypatch):
    import threading
    from types import SimpleNamespace

    client, repository, sid, calls, review = setup
    part, body, attempt = confirmed(setup)
    aid = part["artifact_id"]
    repository.mark_exported("student", sid, aid, "attempt-1", "kb")
    entered, release = threading.Event(), threading.Event()
    complete = repository.complete_review

    def delayed(*args):
        entered.set()
        assert release.wait(4)
        return complete(*args)

    monkeypatch.setattr(repository, "complete_review", delayed)

    async def scenario():
        req = SimpleNamespace(
            sid=sid, question="检查", practice_review=SimpleNamespace(artifact_id=aid, attempt_id="attempt-1")
        )
        response = await review.stream_practice(req, None, "student", review=True)
        source = response.body_iterator
        await source.__anext__()
        await source.__anext__()
        pending = asyncio.create_task(source.__anext__())
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            pending.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await pending
            await response.background()
        finally:
            release.set()

    asyncio.run(scenario())
    saved = repository.get_attempt("student", sid, aid, "attempt-1")
    assert saved["review_status"] == "done" and saved["review"]
    assert calls["released"] == 2


@pytest.mark.parametrize("is_review", [False, True])
def test_headers_disconnect_cleans_slot_before_body_iteration(setup, is_review):
    from types import SimpleNamespace

    from starlette.requests import ClientDisconnect

    client, repository, sid, calls, review = setup
    ref = None
    if is_review:
        part, body, attempt = confirmed(setup)
        repository.mark_exported("student", sid, part["artifact_id"], "attempt-1", "kb")
        ref = SimpleNamespace(artifact_id=part["artifact_id"], attempt_id="attempt-1")
    before_release = calls["released"]

    async def scenario():
        req = SimpleNamespace(sid=sid, question="检查" if is_review else "考我", practice_review=ref)
        response = await review.stream_practice(req, None, "student", review=is_review)

        async def send(message):
            raise OSError("connection lost before response start")

        async def receive():
            return {"type": "http.disconnect"}

        scope = {"type": "http", "asgi": {"spec_version": "2.4"}, "method": "POST", "path": "/", "headers": []}
        with pytest.raises(ClientDisconnect):
            await response(scope, receive, send)

    asyncio.run(scenario())
    assert calls["released"] == before_release + 1
    if is_review:
        assert repository.get_attempt("student", sid, ref.artifact_id, ref.attempt_id)["review_status"] == "failed"
    else:
        assert all(message["role"] != "assistant" for message in session.get_messages("student", sid))


# ==================== 语义意图路由 + 出题材料（2026-12-27）====================


def test_semantic_intent_routes_to_practice_with_material(setup, monkeypatch):
    """正则漏掉的范围说法（"出几道 Kettle 的"）→ 分类器放行 → 出练习卡，
    且检索材料以"出题依据"段流进快照。"""
    from api import chat as chat_mod
    from core.practice_schema import validate_draft
    from service import practice_material
    from service.practice import PracticeService
    from service.practice_intent import PracticeIntent

    client, repository, sid, calls, review = setup

    async def fake_classify(question, history, llm=None):
        # 出题旁路此时 user 消息还没入库，历史必须不含本轮
        assert all(m["content"] != question for m in history)
        return PracticeIntent(practice=True, scope="Kettle", query="Kettle", source="web", mode="new")

    monkeypatch.setattr(chat_mod.practice_intent, "classify", fake_classify)

    def fake_build(uid, kb_id, question, history, intent=None):
        assert intent is not None and intent.source == "web"
        return "【网页1】Kettle 入门\nKettle 是 ETL 工具。", "联网搜索资料"

    monkeypatch.setattr(practice_material, "build_practice_material", fake_build)

    seen = {}

    class MaterialGenerator:
        model = "fake-model"

        async def generate(self, question, source_snapshot):
            calls["generate"] += 1
            seen["snapshot"] = source_snapshot
            return validate_draft(
                {
                    "title": "Kettle",
                    "introduction": "完成以下练习。",
                    "questions": [
                        {
                            "question_id": "q1",
                            "kind": "fill_blank",
                            "prompt": "Kettle 的图形设计工具叫 ___。",
                            "answers": ["Spoon"],
                            "example_answer": "Spoon",
                        }
                    ],
                }
            )

    monkeypatch.setattr(
        review, "get_practice_service", lambda: PracticeService(MaterialGenerator(), repository)
    )

    events = frames(client.post("/api/chat/stream", json={"sid": sid, "question": "出几道 Kettle 的"}))
    names = [event for event, _ in events]
    assert "practice_ready" in names, names
    assert names[-1] == "done"
    # 检索材料段进了快照，历史被降级为避重参考
    assert seen["snapshot"].startswith("【联网搜索资料（出题依据")
    assert "【网页1】Kettle 入门" in seen["snapshot"]
    assert "不是主要出题来源" in seen["snapshot"]
    assert calls["generate"] == 1 and calls["ask"] == 1


def test_semantic_intent_rejection_keeps_normal_chat(setup, monkeypatch):
    """分类器说不是出题：绝不能错出练习卡（不进出题旁路）。"""
    from api import chat as chat_mod
    from service.practice_intent import PracticeIntent

    client, repository, sid, calls, review = setup

    async def fake_classify(question, history, llm=None):
        return PracticeIntent(practice=False)

    monkeypatch.setattr(chat_mod.practice_intent, "classify", fake_classify)

    entered = {}

    async def forbidden_stream(req, request, uid, *, review=False, intent=None):
        entered["yes"] = True
        raise AssertionError("分类器拒绝后不应进出题旁路")

    monkeypatch.setattr("api.practice_review.stream_practice", forbidden_stream)

    async def busy():
        raise review.llm_gate.Busy(0.0, 1, 1)

    monkeypatch.setattr(review.llm_gate, "acquire", busy)
    # 分类器拒绝 → 走普通聊天 → 网关满载 429；关键是全程没碰出题旁路
    assert client.post("/api/chat/stream", json={"sid": sid, "question": "出几道 Kettle 的"}).status_code == 429
    assert entered == {} and calls["generate"] == 0 and calls["ask"] == 0


# ==================== 绑库出题回归（2026-12-27 布尔 bug + 公开库认主） ====================


def test_practice_with_bound_public_kb_retrieves_material(setup, monkeypatch):
    """绑了别人公开库的会话出题：kb_id 必须以**字符串**流到检索层、公开库放行、
    材料进快照。回归 12-27 布尔覆盖 bug —— 原写法 kb_id = kb_id and await exists()
    在 exists() 为 True 时把 kb_id 覆盖成布尔 True，get_or_create(uid, True)
    必然 NotOwned，检索静默全灭退回历史快照（线上日志 kb_material 异常 kb=True）。"""
    import kb.pipelines as pipelines
    import kb.rag_core
    from core.practice_schema import validate_draft
    from service.practice import PracticeService

    client, repository, sid, calls, review = setup
    kb_val = "kbpub123"
    bound_sid = session.create_conversation("student", kb_id=kb_val)["id"]
    seen = {}

    class _Doc:
        metadata = {"source": "kettle.md"}
        page_content = "Kettle 是 ETL 工具，Spoon 是图形设计器。"

    class _Pipe:
        def peek(self):
            return 3

        def retrieve_with_score(self, query, top_k, owner):
            seen.setdefault("query", query)  # 只记主检索的 query（第二次是答案邻近补充检索）
            return [(_Doc(), 0.42)]

    monkeypatch.setattr(pipelines, "owner_of", lambda kb_id: "other")
    monkeypatch.setattr(pipelines, "is_public", lambda kb_id: True)
    monkeypatch.setattr(pipelines, "exists", lambda uid, kb_id, allow_public=False: True)
    monkeypatch.setattr(pipelines, "name_of", lambda kb_id: "Kettle 入门")

    def fake_get_or_create(uid, kb_id, allow_public=False):
        # 布尔 bug 回归断言：修复前这里收到的是 True（非 str）
        assert isinstance(kb_id, str), f"kb_id 被布尔污染: {kb_id!r}"
        assert kb_id == kb_val and allow_public is True
        return _Pipe()

    monkeypatch.setattr(pipelines, "get_or_create", fake_get_or_create)
    monkeypatch.setattr(kb.rag_core, "assess_grounding", lambda docs, q="": {"weak": False, "strength": "strong"})

    class SnapGen:
        model = "fake-model"

        async def generate(self, question, source_snapshot):
            seen["snapshot"] = source_snapshot
            return validate_draft(
                {
                    "title": "Kettle",
                    "introduction": "完成以下练习。",
                    "questions": [
                        {
                            "question_id": "q1",
                            "kind": "fill_blank",
                            "prompt": "Kettle 的图形设计工具叫 ___。",
                            "answers": ["Spoon"],
                            "example_answer": "Spoon",
                        }
                    ],
                }
            )

    monkeypatch.setattr(review, "get_practice_service", lambda: PracticeService(SnapGen(), repository))

    events = frames(
        client.post("/api/chat/stream", json={"sid": bound_sid, "question": "根据挂的资料库出几道题"})
    )
    names = [event for event, _ in events]
    assert "practice_ready" in names, names
    assert names[-1] == "done"
    assert seen["query"] == "Kettle 入门"  # 整句套话 → 库名兜底
    assert "出题依据" in seen["snapshot"] and "Kettle 是 ETL 工具" in seen["snapshot"]


def test_practice_with_own_bound_kb_uses_topic_query(setup, monkeypatch):
    """绑自己库的会话出题：主题词剥离后用 "Kettle" 检索，而不是整句原话。"""
    import kb.pipelines as pipelines
    import kb.rag_core
    from core.practice_schema import validate_draft
    from service.practice import PracticeService

    client, repository, sid, calls, review = setup
    kb_val = "kbmine456"
    bound_sid = session.create_conversation("student", kb_id=kb_val)["id"]
    seen = {}

    # 这句话正则会漏（实测 regex=False），必须走语义路径：替身分类器放行，
    # 同时验证"语义意图的 query 也会被主题词接管"。
    from api import chat as chat_mod
    from service.practice_intent import PracticeIntent

    async def fake_classify(question, history, llm=None):
        return PracticeIntent(practice=True, query="Kettle", source="kb")

    monkeypatch.setattr(chat_mod.practice_intent, "classify", fake_classify)

    class _Doc:
        metadata = {"source": "kettle.md"}
        page_content = "Kettle 是 ETL 工具。"

    class _Pipe:
        def peek(self):
            return 3

        def retrieve_with_score(self, query, top_k, owner):
            seen.setdefault("query", query)  # 只记主检索的 query（第二次是答案邻近补充检索）
            return [(_Doc(), 0.42)]

    monkeypatch.setattr(pipelines, "owner_of", lambda kb_id: "student")
    monkeypatch.setattr(pipelines, "exists", lambda uid, kb_id, allow_public=False: True)

    def fake_get_or_create(uid, kb_id, allow_public=False):
        assert isinstance(kb_id, str), f"kb_id 被布尔污染: {kb_id!r}"
        return _Pipe()

    monkeypatch.setattr(pipelines, "get_or_create", fake_get_or_create)
    monkeypatch.setattr(kb.rag_core, "assess_grounding", lambda docs, q="": {"weak": False, "strength": "strong"})

    class SnapGen:
        model = "fake-model"

        async def generate(self, question, source_snapshot):
            seen["snapshot"] = source_snapshot
            return validate_draft(
                {
                    "title": "Kettle",
                    "introduction": "完成以下练习。",
                    "questions": [
                        {
                            "question_id": "q1",
                            "kind": "fill_blank",
                            "prompt": "Kettle 的图形设计工具叫 ___。",
                            "answers": ["Spoon"],
                            "example_answer": "Spoon",
                        }
                    ],
                }
            )

    monkeypatch.setattr(review, "get_practice_service", lambda: PracticeService(SnapGen(), repository))

    events = frames(client.post("/api/chat/stream", json={"sid": bound_sid, "question": "出几道 Kettle 的"}))
    names = [event for event, _ in events]
    assert "practice_ready" in names, names
    assert seen["query"] == "Kettle"
    assert "出题依据" in seen["snapshot"]


def test_explicit_question_bank_failure_does_not_generate_from_history(setup, monkeypatch):
    from service import practice_material

    client, repository, sid, calls, review = setup
    monkeypatch.setattr(practice_material, "build_practice_material", lambda *a: ("", "资料库材料"))
    events = frames(client.post("/api/chat/stream", json={
        "sid": sid, "question": "根据题库出5道题", "practice": True,
    }))
    assert "practice_ready" not in [name for name, _ in events]
    assert any(name == "error" and "题库材料" in data["detail"] for name, data in events)
