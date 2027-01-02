import concurrent.futures
import json
import sqlite3

import pytest

from core.practice_migration import migrate_practice
from core.practice_schema import PracticeAssessment
from core.practice_store import PracticeConflict, PracticeNotFound, PracticeStore


def draft():
    return {
        "title": "JSON",
        "introduction": "请作答",
        "questions": [
            {
                "question_id": "q1",
                "kind": "fill_blank",
                "prompt": "json.___",
                "answers": ["loads"],
                "example_answer": "loads 示例",
            },
            {
                "question_id": "q2",
                "kind": "short_answer",
                "prompt": "说明区别",
                "rubric": "PRIVATE_RUBRIC",
                "example_answer": "PRIVATE_EXAMPLE",
            },
            {
                "question_id": "q3",
                "kind": "single_choice",
                "prompt": "选择",
                "options": [{"id": "A", "text": "甲"}, {"id": "a", "text": "乙"}],
                "answers": ["A"],
                "case_sensitive": False,
            },
        ],
    }


@pytest.fixture
def store(tmp_path):
    path = str(tmp_path / "practice.db")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE conversations(id TEXT PRIMARY KEY, owner_id TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT,
                content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'done');
            INSERT INTO conversations VALUES ('s', 'alice'), ('other', 'bob');
            INSERT INTO messages(id, conversation_id, role, status) VALUES
                (1, 's', 'assistant', 'streaming'), (2, 's', 'assistant', 'streaming'),
                (3, 's', 'user', 'done'), (4, 'other', 'assistant', 'streaming');
        """)
    return PracticeStore(path)


def frozen(store):
    return store.freeze("alice", "s", 1, draft(), "PRIVATE_SOURCE", "test-model")


def test_expired_unstarted_reservation_recovers_through_receipt_and_history(store):
    part = frozen(store)
    claim = ready(store, part)
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE practice_reviews SET reserved_at=reserved_at-61")
    restored = PracticeStore(store.path)
    saved = restored.get_attempt("alice", "s", part["artifact_id"], "a1")
    assert saved["review_status"] == "failed"
    assert saved["review_version"] > claim["attempt"]["review_version"]
    card = restored.parts_for_message("alice", "s", 1)[0]
    assert card["questions"][0]["attempts"][0]["review_status"] == "failed"
    with pytest.raises(PracticeConflict):
        restored.start_review("alice", "s", part["artifact_id"], "a1", claim["token"], 2)
    assert restored.claim_review("alice", "s", part["artifact_id"], "a1")["status"] == "claimed"


def submit(store, part, answer=" loads ", attempt_id="a1", question_id="q1", revision=1):
    return store.submit("alice", "s", part["artifact_id"], attempt_id, question_id, revision, answer)


def ready(store, part):
    submit(store, part)
    store.mark_exported("alice", "s", part["artifact_id"], "a1", "kb")
    return store.claim_review("alice", "s", part["artifact_id"], "a1")


def test_freeze_is_atomic_private_and_restores_after_restart(store):
    part = frozen(store)
    assert "PRIVATE" not in json.dumps(part)
    assert part["questions"][1]["rule"] is None
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT content,status FROM messages WHERE id=1").fetchone() == ("请作答", "done")
        migrate_practice(conn)
        migrate_practice(conn)
    assert PracticeStore(store.path).parts_for_message("alice", "s", 1) == [part]
    with pytest.raises(PracticeConflict):
        frozen(store)


def test_submission_dedup_raw_answer_and_new_attempt(store):
    part = frozen(store)
    one = submit(store, part)
    assert one["answer"] == " loads " and one["correct"] is True
    assert one["example_answer"] == "loads 示例" and one["review_version"] == 0
    assert submit(store, part) == one
    with pytest.raises(PracticeConflict):
        submit(store, part, answer="loads")
    with pytest.raises(PracticeConflict):
        submit(store, part, revision=2)
    submit(store, part, answer="wrong", attempt_id="a2")
    attempts = store.parts_for_message("alice", "s", 1)[0]["questions"][0]["attempts"]
    assert [a["attempt_id"] for a in attempts] == ["a1", "a2"]
    short = submit(store, part, answer="原文", attempt_id="a3", question_id="q2")
    assert short["correct"] is None and short["example_answer"] == "PRIVATE_EXAMPLE"


@pytest.mark.parametrize("answer", ["", "   ", 123, "a" * 4001])
def test_invalid_answer_rejected(store, answer):
    with pytest.raises(ValueError):
        submit(store, frozen(store), answer=answer)


def test_choice_ids_remain_case_sensitive(store):
    part = frozen(store)
    assert submit(store, part, question_id="q3", answer=" a ")["correct"] is False
    with pytest.raises(ValueError):
        submit(store, part, question_id="q3", answer="甲", attempt_id="bad")


def test_every_read_write_hides_foreign_resources(store):
    part = frozen(store)
    submit(store, part)
    artifact = part["artifact_id"]
    operations = [
        lambda: store.parts_for_message("bob", "s", 1),
        lambda: store.freeze("bob", "s", 2, draft(), "", "test"),
        lambda: store.freeze("alice", "s", 4, draft(), "", "test"),
        lambda: store.submit("bob", "s", artifact, "a2", "q1", 1, "loads"),
        lambda: store.get_attempt("bob", "s", artifact, "a1"),
        lambda: store.review_context("bob", "s", artifact, "a1"),
        lambda: store.mark_exported("bob", "s", artifact, "a1", "kb"),
        lambda: store.claim_review("bob", "s", artifact, "a1"),
        lambda: store.start_review("bob", "s", artifact, "a1", "token", 2),
        lambda: store.complete_review("bob", "s", artifact, "a1", "token", {}, "正文"),
        lambda: store.fail_review("bob", "s", artifact, "a1", "token"),
        lambda: store.history_context("bob", "s", [1]),
    ]
    for operation in operations:
        with pytest.raises(PracticeNotFound):
            operation()


# ==================== 投影带图字段（2026-12-27 修复回归） ====================
# 修复前 public_part 的题目投影漏了 diagram/images：SSE 当场出题有图，
# 页面刷新/历史加载走 parts_for_message → public_part，图就消失
# （用户实测截图：题干写「如图」却不渲染任何图）。


def diagram_draft():
    return {
        "title": "带图练习",
        "introduction": "请看图作答",
        "questions": [
            {
                "question_id": "q1",
                "kind": "single_choice",
                "prompt": "如图，选出正确项",
                "options": [{"id": "A", "text": "甲"}, {"id": "B", "text": "乙"}],
                "answers": ["A"],
                "images": [
                    {"src": "kbimg:kb1:img-abc.png"},  # 快照里有这个标记 → 保留
                    {"src": "kbimg:kb1:forged.png"},  # 编造 → 剥
                    {"src": "kbimg:kb9:img-abc.png"},  # 别的库 → 剥
                ],
                "diagram": '<svg viewBox="0 0 10 10"><line x1="0" y1="0" x2="1" y2="1" stroke="black"/></svg>',
            },
            {
                "question_id": "q2",
                "kind": "short_answer",
                "prompt": "说明理由",
                "rubric": "评分标准",
                "example_answer": "示例",
                "diagram": (
                    '<svg viewBox="0 0 10 10"><script>alert(1)</script>'
                    '<line x1="0" y1="0" x2="1" y2="1"/></svg>'
                ),
            },
        ],
    }


SNAPSHOT = "材料正文 〔kbimg:kb1:img-abc.png〕受力示意图，后续说明。"


def test_public_part_keeps_sanitized_diagram_and_gated_images(store):
    part = store.freeze("alice", "s", 1, diagram_draft(), SNAPSHOT, "test-model")
    q1, q2 = part["questions"]
    # 真实标记保留，编造的 src（哪怕只差 kb_id）剥光
    assert q1["images"] == [{"src": "kbimg:kb1:img-abc.png"}]
    # diagram 保留但颜色被剥（主题统一注入），结构还在
    assert "<svg" in q1["diagram"] and "black" not in q1["diagram"]
    # 含 script 的 diagram 快速通道拒绝 → 空串，题还在
    assert q2["diagram"] == ""


def test_public_part_images_require_snapshot_markers(store):
    # 没有材料快照（历史旧数据/无检索出题）→ images 全剥，绝不 404
    part = store.freeze("alice", "s", 1, diagram_draft(), "", "test-model")
    assert part["questions"][0]["images"] == []


def test_public_part_diagram_images_survive_reload(store):
    store.freeze("alice", "s", 1, diagram_draft(), SNAPSHOT, "test-model")
    reloaded = PracticeStore(store.path).parts_for_message("alice", "s", 1)[0]
    q1, q2 = reloaded["questions"]
    assert q1["images"] == [{"src": "kbimg:kb1:img-abc.png"}]
    assert "<svg" in q1["diagram"] and "black" not in q1["diagram"]
    assert q2["diagram"] == ""
    # 私有内容照旧不出投影（快照/评分标准/示例答案）
    assert "PRIVATE" not in json.dumps(reloaded)
    assert "评分标准" not in json.dumps(reloaded)


def test_concurrent_submission_and_review_claims(store):
    part = frozen(store)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: submit(PracticeStore(store.path), part), range(16)))
    assert results.count(results[0]) == 16
    store.mark_exported("alice", "s", part["artifact_id"], "a1", "kb")

    def claim(_):
        try:
            return PracticeStore(store.path).claim_review("alice", "s", part["artifact_id"], "a1")["status"]
        except PracticeConflict:
            return "conflict"

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(claim, range(8)))
    assert outcomes.count("claimed") == 1 and outcomes.count("conflict") == 7
    assert store.get_attempt("alice", "s", part["artifact_id"], "a1")["review_status"] == "running"


def test_bad_completion_cannot_partially_commit_message_or_receipt(store):
    part = frozen(store)
    claim = ready(store, part)
    store.start_review("alice", "s", part["artifact_id"], "a1", claim["token"], 2)
    before = store.get_attempt("alice", "s", part["artifact_id"], "a1")
    with pytest.raises(ValueError):
        store.complete_review(
            "alice",
            "s",
            part["artifact_id"],
            "a1",
            claim["token"],
            {"verdict": "correct", "feedback": "", "reference_answer": "x"},
            "不能提前写入",
        )
    assert store.get_attempt("alice", "s", part["artifact_id"], "a1") == before
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT content,status FROM messages WHERE id=2").fetchone() == ("", "streaming")


def test_same_attempt_key_is_scoped_to_artifact(store):
    one = frozen(store)
    two = store.freeze("alice", "s", 2, draft(), "", "test")
    assert submit(store, one)["correct"] is True
    assert submit(store, two, answer="wrong")["correct"] is False


def test_migration_does_not_commit_callers_transaction(store):
    frozen(store)
    with sqlite3.connect(store.path) as conn:
        conn.execute("BEGIN")
        conn.execute("UPDATE messages SET content='rollback me' WHERE id=3")
        migrate_practice(conn)
        conn.rollback()
        assert conn.execute("SELECT content FROM messages WHERE id=3").fetchone()[0] == ""


def test_public_history_with_no_attempts_never_discloses_private_answers(store):
    frozen(store)
    summary = store.history_context("alice", "s", [1])[1]
    assert "PRIVATE" not in summary and "loads" not in summary
    assert store.history_context("alice", "s", [4]) == {}


def test_review_requires_export_and_context_is_exact(store):
    part = frozen(store)
    submit(store, part, question_id="q2", answer="学生原文")
    with pytest.raises(PracticeConflict):
        store.claim_review("alice", "s", part["artifact_id"], "a1")
    context = store.review_context("alice", "s", part["artifact_id"], "a1")
    assert context["question"]["question_id"] == "q2"
    assert context["answer"] == "学生原文" and context["rubric"] == "PRIVATE_RUBRIC"
    assert context["source_snapshot"] == "PRIVATE_SOURCE" and context["message_id"] == 1
    summary = store.history_context("alice", "s", [1])[1]
    assert "学生原文" in summary and "说明区别" in summary
    assert "PRIVATE" not in summary


def test_review_atomic_completion_and_done_replay(store):
    part = frozen(store)
    claim = ready(store, part)
    token = claim["token"]
    store.start_review("alice", "s", part["artifact_id"], "a1", token, 2, user_message_id=3)
    assessment = PracticeAssessment(verdict="correct", feedback="回答正确", reference_answer="loads")
    done = store.complete_review("alice", "s", part["artifact_id"], "a1", token, assessment, "完整评阅")
    assert done["review_status"] == "done" and done["review"] == assessment.model_dump()
    assert done["review_message_id"] == 2 and done["review_version"] > claim["attempt"]["review_version"]
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT content,status FROM messages WHERE id=2").fetchone() == ("完整评阅", "done")
    replay = store.claim_review("alice", "s", part["artifact_id"], "a1")
    assert replay["status"] == "done" and replay["message_id"] == 2 and replay["user_message_id"] == 3
    assert store.get_completed_review("alice", "s", part["artifact_id"], "a1") == replay
    with pytest.raises(PracticeConflict):
        store.fail_review("alice", "s", part["artifact_id"], "a1", token)


def test_expired_reservation_and_stale_token_cannot_write(store, monkeypatch):
    import core.practice_store as module

    now = [1000.0]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    part = frozen(store)
    first = ready(store, part)
    now[0] += 61
    second = store.claim_review("alice", "s", part["artifact_id"], "a1")
    assert second["token"] != first["token"]
    with pytest.raises(PracticeConflict):
        store.start_review("alice", "s", part["artifact_id"], "a1", first["token"], 2)
    with pytest.raises(PracticeConflict):
        store.fail_review("alice", "s", part["artifact_id"], "a1", first["token"])
    store.start_review("alice", "s", part["artifact_id"], "a1", second["token"], 2)
    now[0] += 100000
    with pytest.raises(PracticeConflict):
        store.claim_review("alice", "s", part["artifact_id"], "a1")


def test_restart_interruption_receipt_failure_retry(store):
    part = frozen(store)
    first = ready(store, part)
    store.start_review("alice", "s", part["artifact_id"], "a1", first["token"], 2)
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE messages SET status='interrupted' WHERE id=2")
    restarted = PracticeStore(store.path)
    receipt = restarted.get_attempt("alice", "s", part["artifact_id"], "a1")
    assert receipt["review_status"] == "failed"
    second = restarted.claim_review("alice", "s", part["artifact_id"], "a1")
    assert second["token"] != first["token"]
    with pytest.raises(PracticeConflict):
        restarted.complete_review("alice", "s", part["artifact_id"], "a1", first["token"], {}, "late")


@pytest.mark.parametrize("target", ["message", "conversation", "review"])
def test_deletion_triggers_without_foreign_keys(store, target):
    part = frozen(store)
    claim = ready(store, part)
    store.start_review("alice", "s", part["artifact_id"], "a1", claim["token"], 2)
    done = store.complete_review(
        "alice",
        "s",
        part["artifact_id"],
        "a1",
        claim["token"],
        {"verdict": "partial", "feedback": "补充", "reference_answer": "示例"},
        "正文",
    )
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        if target == "conversation":
            conn.execute("DELETE FROM conversations WHERE id='s'")
        else:
            conn.execute("DELETE FROM messages WHERE id=?", (2 if target == "review" else 1,))
    if target == "review":
        receipt = store.get_attempt("alice", "s", part["artifact_id"], "a1")
        assert receipt["review_status"] == "idle" and receipt["review"] is None
        assert receipt["review_message_id"] is None and receipt["review_version"] > done["review_version"]
    else:
        with sqlite3.connect(store.path) as conn:
            for table in ("practice_artifacts", "practice_attempts", "practice_reviews"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_mistake_http_scope_cursor_and_retry(store, monkeypatch):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api import practice

    app = FastAPI()
    app.include_router(practice.router)
    monkeypatch.setattr(practice, "get_practice_store", lambda: store)
    who = "alice"

    def login():
        if not who:
            raise HTTPException(401)
        return who

    app.dependency_overrides[practice.get_current_user] = login
    client = TestClient(app)
    assert client.get("/mistakes").json()["items"] == []
    with sqlite3.connect(store.path) as db:
        db.execute("INSERT INTO conversations VALUES ('second','alice')")
        db.execute("INSERT INTO messages(id,conversation_id,role) VALUES (5,'second','assistant')")
    for sid, mid in [("s", 1), ("second", 5)]:
        key = store.freeze("alice", sid, mid, draft(), "PRIVATE_SOURCE", "fake")["artifact_id"]
        for _ in range(2):
            store.submit("alice", sid, key, "retry", "q3", 1, "a")
        store.submit("alice", sid, key, "right", "q1", 1, "loads")
    page = client.get("/mistakes")
    assert "no-store" in page.headers["cache-control"]
    first, second = page.json()["items"]
    assert client.get(f"/mistakes?before={first['id']}").json()["items"] == [second]
    url = f"/mistakes/{first['id']}"
    detail = client.get(url)
    assert "PRIVATE" not in detail.text
    assert detail.json()["references"] == ["A"] and detail.json()["answer"] == "a"
    who = "bob"
    assert client.get(url).status_code == 404 and client.get("/mistakes").json()["items"] == []
    who = ""
    assert client.get(url).status_code == client.get("/mistakes").status_code == 401
    who = "alice"
    store.submit(who, "second", key, "fixed", "q3", 1, "A")
    assert client.get(url).status_code == 404
    assert client.get("/mistakes").json()["items"] == [second]


def test_mistakes_survive_unrelated_edit_restart_and_cleanup(store):
    key = frozen(store)["artifact_id"]
    args = ("alice", "s", key)
    store.submit(*args, "a", "q2", 1, "wrong")
    assert not store.mistakes("alice")["items"]
    claim = store.claim_batch_review(*args)
    store.fail_batch_review(*args, claim["token"])
    assert not store.mistakes("alice")["items"]
    token = store.claim_batch_review(*args)["token"]
    item = {"question_id": "q2", "verdict": "incorrect", "feedback": "提示", "reference_answer": "参考"}
    store.complete_batch_review(*args, token, "总结", [item])
    assert store.claim_batch_review(*args)["status"] == "done"
    row = store.mistakes("alice")["items"][0]
    store.submit(*args, "b", "q1", 1, "bad")
    restored = PracticeStore(store.path)
    assert restored.mistakes("alice", limit=1)["next"] is not None
    assert restored.mistakes("alice", row_id=row["id"])["feedback"] == "提示"
    store.submit(*args, "c", "q2", 1, "new")
    with pytest.raises(PracticeNotFound):
        store.mistakes("alice", row_id=row["id"])
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM conversations WHERE id='s'")
        assert db.execute("SELECT count(*) FROM practice_saved_items").fetchone()[0] == 0
    assert not restored.mistakes("alice")["items"]


@pytest.mark.parametrize("verdict", ["partial", "uncertain", "correct"])
def test_mistake_excludes_non_errors_and_conflicting_reviews(store, verdict):
    args = ("alice", "s", frozen(store)["artifact_id"])
    store.submit(*args, "a", "q2", 1, "answer")
    store.submit(*args, "b", "q1", 1, "wrong")
    token = store.claim_batch_review(*args)["token"]
    items = [{"question_id": q, "verdict": verdict, "feedback": "feedback"} for q in ("q1", "q2")]
    store.complete_batch_review(*args, token, "overview", items)
    assert not store.mistakes("alice")["items"]


def test_mistake_single_review_and_revocation(store):
    args = ("alice", "s", frozen(store)["artifact_id"])
    store.submit(*args, "a", "q2", 1, "answer")
    store.mark_exported(*args, "a", "kb")
    token = store.claim_review(*args, "a")["token"]
    store.start_review(*args, "a", token, 2)
    assert not store.mistakes("alice")["items"]
    review = PracticeAssessment(verdict="incorrect", feedback="说明", reference_answer="参考")
    store.complete_review(*args, "a", token, review, "评阅")
    assert len(store.mistakes("alice")["items"]) == 1
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM messages WHERE id=2")
    assert not store.mistakes("alice")["items"]


def test_mistake_upgrade_legacy_database_and_restore(store, tmp_path):
    args = ("alice", "s", frozen(store)["artifact_id"])
    store.submit(*args, "legacy", "q1", 1, "bad")
    backup = tmp_path / "backup.db"
    with sqlite3.connect(store.path) as db, sqlite3.connect(backup) as snapshot:
        db.executescript("""
            DROP TRIGGER practice_delete_saved_item;
            DROP TABLE practice_saved_items;
            DROP INDEX idx_practice_latest;
        """)
        db.backup(snapshot)
        migrate_practice(db)
        migrate_practice(db)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT answer FROM practice_attempts").fetchone()[0] == "bad"
    original = store.mistakes("alice")
    assert len(original["items"]) == 1
    with sqlite3.connect(backup) as snapshot, sqlite3.connect(store.path) as db:
        snapshot.backup(db)
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='practice_saved_items'").fetchone()
        assert db.execute("SELECT answer FROM practice_attempts").fetchone()[0] == "bad"
        migrate_practice(db)
    assert store.mistakes("alice") == original
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE practice_artifacts SET draft='{}'")
    assert not store.mistakes("alice")["items"]


def test_new_batch_verdict_supersedes_saved_wrong_item(store):
    args = ("alice", "s", frozen(store)["artifact_id"])
    store.submit(*args, "original", "q2", 1, "answer")
    item = {"question_id": "q2", "verdict": "incorrect", "feedback": "feedback"}
    store.complete_batch_review(*args, store.claim_batch_review(*args)["token"], "first", [item])
    store.submit(*args, "another", "q1", 1, "loads")
    assert len(store.mistakes("alice")["items"]) == 1
    items = [dict(item, question_id=q, verdict="correct") for q in ("q1", "q2")]
    store.complete_batch_review(*args, store.claim_batch_review(*args)["token"], "next", items)
    assert not store.mistakes("alice")["items"]
    store.submit(*args, "again", "q1", 1, "loads")
    assert not store.mistakes("alice")["items"]
