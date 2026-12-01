"""Owned, immutable practice artifacts and atomic SQLite review receipts.

No model or session initialization occurs here. Connections and write transactions
are scoped to one operation; model calls happen outside this repository.
"""

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from core.practice_migration import migrate_practice
from core.practice_schema import PracticeAssessment, grade_rule, public_part, validate_draft


class PracticeNotFound(LookupError):
    pass


class PracticeConflict(ValueError):
    pass


def _identifier(value, name):
    if type(value) is not str or not value.strip() or len(value) > 200:
        raise ValueError(f"invalid {name}")
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class PracticeStore:
    def __init__(self, path=None):
        self._path = os.fspath(path) if path is not None else None
        self._initialized = set()
        self._migration_lock = threading.Lock()

    @property
    def path(self):
        if self._path is not None:
            return self._path
        from core import session

        return session._db_path()

    @contextmanager
    def _connection(self, write=False):
        path = self.path
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with self._migration_lock:
                if path not in self._initialized:
                    migrate_practice(conn)
                    conn.commit()
                    self._initialized.add(path)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _owned(conn, owner, sid):
        if not conn.execute("SELECT 1 FROM conversations WHERE id=? AND owner_id=?", (sid, owner)).fetchone():
            raise PracticeNotFound("practice resource not found")

    def _artifact(self, conn, owner, sid, artifact_id):
        self._owned(conn, owner, sid)
        row = conn.execute(
            "SELECT * FROM practice_artifacts WHERE artifact_id=? AND owner_id=? AND conversation_id=?",
            (artifact_id, owner, sid),
        ).fetchone()
        if row is None:
            raise PracticeNotFound("practice resource not found")
        result = dict(row)
        result["draft"] = json.loads(result["draft"])
        return result

    def _attempt(self, conn, owner, sid, artifact_id, attempt_id):
        artifact = self._artifact(conn, owner, sid, artifact_id)
        row = conn.execute(
            "SELECT * FROM practice_attempts WHERE artifact_id=? AND attempt_id=?",
            (artifact_id, attempt_id),
        ).fetchone()
        if row is None:
            raise PracticeNotFound("practice resource not found")
        row = dict(row)
        if row["review_status"] == "running":
            review = self._review(conn, artifact_id, attempt_id)
            interrupted = bool(review and review["state"] == "reserved" and time.time() - review["reserved_at"] > 60)
            if review and review["state"] == "running":
                message = conn.execute("SELECT status FROM messages WHERE id=?", (review["message_id"],)).fetchone()
                interrupted = message is None or message["status"] != "streaming"
            if interrupted:
                conn.execute(
                    "UPDATE practice_attempts SET review_status='failed', review_version=review_version+1 WHERE id=?",
                    (row["id"],),
                )
                conn.execute(
                    "UPDATE practice_reviews SET state='failed' WHERE artifact_id=? AND attempt_id=?",
                    (artifact_id, attempt_id),
                )
                row["review_status"] = "failed"
                row["review_version"] += 1
        return artifact, row

    @staticmethod
    def _public_attempt(row):
        return {
            "attempt_id": row["attempt_id"],
            "question_id": row["question_id"],
            "revision": row["revision"],
            "answer": row["answer"],
            "correct": None if row["correct"] is None else bool(row["correct"]),
            "example_answer": row["example_answer"],
            "review_status": row["review_status"],
            "review_version": row["review_version"],
            "review": json.loads(row["review"]) if row["review"] else None,
            "review_message_id": row["review_message_id"],
        }

    @staticmethod
    def _review(conn, artifact_id, attempt_id):
        return conn.execute(
            "SELECT * FROM practice_reviews WHERE artifact_id=? AND attempt_id=?",
            (artifact_id, attempt_id),
        ).fetchone()

    def freeze(self, owner, sid, message_id, draft, source_snapshot, model):
        validated = validate_draft(draft)
        if type(source_snapshot) is not str or len(source_snapshot) > 16000:
            raise ValueError("source_snapshot must be a string of at most 16000 characters")
        _identifier(model, "model")
        with self._connection(write=True) as conn:
            self._owned(conn, owner, sid)
            if not conn.execute(
                "SELECT 1 FROM messages WHERE id=? AND conversation_id=? AND role='assistant'",
                (message_id, sid),
            ).fetchone():
                raise PracticeNotFound("practice resource not found")
            artifact = {
                "artifact_id": "practice_" + uuid.uuid4().hex,
                "part_id": "part_" + uuid.uuid4().hex,
                "revision": 1,
                "draft": validated.model_dump(),
            }
            try:
                conn.execute(
                    "INSERT INTO practice_artifacts (artifact_id,part_id,owner_id,conversation_id,"
                    "message_id,draft,source_snapshot,model,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        artifact["artifact_id"],
                        artifact["part_id"],
                        owner,
                        sid,
                        message_id,
                        _json(artifact["draft"]),
                        source_snapshot,
                        model,
                        time.time(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise PracticeConflict("practice message already frozen") from exc
            conn.execute(
                "UPDATE messages SET content=?,status='done' WHERE id=?",
                (validated.introduction, message_id),
            )
            return public_part(artifact, [])

    def parts_for_message(self, owner, sid, message_id):
        with self._connection(write=True) as conn:
            self._owned(conn, owner, sid)
            if not conn.execute(
                "SELECT 1 FROM messages WHERE id=? AND conversation_id=?", (message_id, sid)
            ).fetchone():
                raise PracticeNotFound("practice resource not found")
            result = []
            for row in conn.execute(
                "SELECT artifact_id FROM practice_artifacts WHERE conversation_id=? AND message_id=? AND owner_id=?",
                (sid, message_id, owner),
            ).fetchall():
                artifact = self._artifact(conn, owner, sid, row["artifact_id"])
                attempts = []
                ids = conn.execute(
                    "SELECT attempt_id FROM practice_attempts WHERE artifact_id=? ORDER BY id",
                    (row["artifact_id"],),
                ).fetchall()
                for attempt in ids:
                    _, saved = self._attempt(conn, owner, sid, row["artifact_id"], attempt["attempt_id"])
                    attempts.append(self._public_attempt(saved))
                result.append(public_part(artifact, attempts))
            return result

    def submit(self, owner, sid, artifact_id, attempt_id, question_id, revision, answer):
        with self._connection(write=True) as conn:
            artifact = self._artifact(conn, owner, sid, artifact_id)
            _identifier(attempt_id, "attempt_id")
            _identifier(question_id, "question_id")
            if type(revision) is not int:
                raise ValueError("revision must be an integer")
            if revision != artifact["revision"]:
                raise PracticeConflict("practice revision changed")
            if type(answer) is not str or not answer.strip() or len(answer) > 4000:
                raise ValueError("answer must contain 1-4000 characters")
            question = next(
                (q for q in validate_draft(artifact["draft"]).questions if q.question_id == question_id), None
            )
            if question is None:
                raise PracticeNotFound("practice question not found")
            saved = conn.execute(
                "SELECT * FROM practice_attempts WHERE artifact_id=? AND attempt_id=?",
                (artifact_id, attempt_id),
            ).fetchone()
            if saved is not None:
                if any(
                    saved[key] != value
                    for key, value in (("question_id", question_id), ("revision", revision), ("answer", answer))
                ):
                    raise PracticeConflict("attempt_id already used for different content")
                return self._public_attempt(self._attempt(conn, owner, sid, artifact_id, attempt_id)[1])
            if question.kind == "single_choice" and answer.strip() not in {o.id for o in question.options}:
                raise ValueError("answer must be an option ID")
            conn.execute(
                "INSERT INTO practice_attempts (artifact_id,attempt_id,question_id,revision,"
                "answer,correct,example_answer,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    artifact_id,
                    attempt_id,
                    question_id,
                    revision,
                    answer,
                    grade_rule(question, answer),
                    question.example_answer,
                    time.time(),
                ),
            )
            return self._public_attempt(self._attempt(conn, owner, sid, artifact_id, attempt_id)[1])

    def get_attempt(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            return self._public_attempt(self._attempt(conn, owner, sid, artifact_id, attempt_id)[1])

    def review_context(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            artifact, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            question = next(q for q in artifact["draft"]["questions"] if q["question_id"] == attempt["question_id"])
            review = self._review(conn, artifact_id, attempt_id)
            result = {
                "title": artifact["draft"]["title"],
                "question": question,
                "answer": attempt["answer"],
                "rubric": question.get("rubric", ""),
                "example_answer": attempt["example_answer"],
                "source_snapshot": artifact["source_snapshot"],
                "artifact_id": artifact_id,
                "attempt_id": attempt_id,
                "question_id": attempt["question_id"],
                "revision": attempt["revision"],
                "message_id": artifact["message_id"],
            }
            if review and review["user_message_id"] is not None:
                result["user_message_id"] = review["user_message_id"]
            return result

    def mark_exported(self, owner, sid, artifact_id, attempt_id, kb_id):
        with self._connection(write=True) as conn:
            self._attempt(conn, owner, sid, artifact_id, attempt_id)
            _identifier(kb_id, "kb_id")
            conn.execute(
                "UPDATE practice_attempts SET exported_kb_id=? WHERE artifact_id=? AND attempt_id=?",
                (kb_id, artifact_id, attempt_id),
            )

    def _done_envelope(self, conn, artifact_id, attempt_id, attempt):
        review = self._review(conn, artifact_id, attempt_id)
        return {
            "status": "done",
            "token": None,
            "message_id": attempt["review_message_id"],
            "attempt": self._public_attempt(attempt),
            "user_message_id": review["user_message_id"] if review else None,
        }

    def get_completed_review(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            _, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            if attempt["review_status"] == "done":
                return self._done_envelope(conn, artifact_id, attempt_id, attempt)
            return None

    def claim_review(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            _, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            if not attempt["exported_kb_id"]:
                raise PracticeConflict("save this answer to a knowledge base before review")
            if attempt["review_status"] == "done":
                return self._done_envelope(conn, artifact_id, attempt_id, attempt)
            old = self._review(conn, artifact_id, attempt_id)
            if old and (
                old["state"] == "running" or old["state"] == "reserved" and time.time() - old["reserved_at"] <= 60
            ):
                raise PracticeConflict("review is already in progress")
            token = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO practice_reviews (artifact_id,attempt_id,token,state,reserved_at) "
                "VALUES (?,?,?,'reserved',?) ON CONFLICT(artifact_id,attempt_id) DO UPDATE SET "
                "token=excluded.token,state='reserved',reserved_at=excluded.reserved_at,"
                "message_id=NULL,user_message_id=NULL",
                (artifact_id, attempt_id, token, time.time()),
            )
            conn.execute(
                "UPDATE practice_attempts SET review_status='running',review=NULL,"
                "review_message_id=NULL,review_version=review_version+1 WHERE id=?",
                (attempt["id"],),
            )
            attempt.update(
                review_status="running",
                review=None,
                review_message_id=None,
                review_version=attempt["review_version"] + 1,
            )
            return {"status": "claimed", "token": token, "message_id": None, "attempt": self._public_attempt(attempt)}

    def _token(self, conn, artifact_id, attempt_id, token, states):
        review = self._review(conn, artifact_id, attempt_id)
        if review is None or review["token"] != token or review["state"] not in states:
            raise PracticeConflict("stale review token")
        return review

    def start_review(self, owner, sid, artifact_id, attempt_id, token, message_id, user_message_id=None):
        with self._connection(write=True) as conn:
            self._attempt(conn, owner, sid, artifact_id, attempt_id)
            review = self._token(conn, artifact_id, attempt_id, token, {"reserved"})
            if time.time() - review["reserved_at"] > 60:
                raise PracticeConflict("review reservation expired")
            if not conn.execute(
                "SELECT 1 FROM messages WHERE id=? AND conversation_id=? AND role='assistant' AND status='streaming'",
                (message_id, sid),
            ).fetchone():
                raise PracticeNotFound("review message not found")
            if (
                user_message_id is not None
                and not conn.execute(
                    "SELECT 1 FROM messages WHERE id=? AND conversation_id=? AND role='user'",
                    (user_message_id, sid),
                ).fetchone()
            ):
                raise PracticeNotFound("review user message not found")
            conn.execute(
                "UPDATE practice_reviews SET state='running',message_id=?,user_message_id=? "
                "WHERE artifact_id=? AND attempt_id=?",
                (message_id, user_message_id, artifact_id, attempt_id),
            )

    def complete_review(self, owner, sid, artifact_id, attempt_id, token, assessment, content):
        with self._connection(write=True) as conn:
            _, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            review = self._token(conn, artifact_id, attempt_id, token, {"running"})
            assessment = PracticeAssessment.model_validate(assessment)
            if type(content) is not str or not content.strip():
                raise ValueError("review content must be nonempty")
            updated = conn.execute(
                "UPDATE messages SET content=?,status='done' WHERE id=? AND conversation_id=? "
                "AND role='assistant' AND status='streaming'",
                (content, review["message_id"], sid),
            )
            if updated.rowcount != 1:
                raise PracticeConflict("review message is no longer running")
            conn.execute(
                "UPDATE practice_attempts SET review_status='done',review=?,review_message_id=?,"
                "review_version=review_version+1 WHERE id=?",
                (_json(assessment.model_dump()), review["message_id"], attempt["id"]),
            )
            conn.execute(
                "UPDATE practice_reviews SET state='done' WHERE artifact_id=? AND attempt_id=?",
                (artifact_id, attempt_id),
            )
            return self._public_attempt(self._attempt(conn, owner, sid, artifact_id, attempt_id)[1])

    def fail_review(self, owner, sid, artifact_id, attempt_id, token):
        with self._connection(write=True) as conn:
            _, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            review = self._token(conn, artifact_id, attempt_id, token, {"reserved", "running", "failed"})
            if review["state"] == "failed":
                return
            if review["message_id"] is not None:
                conn.execute(
                    "UPDATE messages SET status='interrupted' WHERE id=? AND status='streaming'",
                    (review["message_id"],),
                )
            conn.execute(
                "UPDATE practice_attempts SET review_status='failed',review_version=review_version+1 WHERE id=?",
                (attempt["id"],),
            )
            conn.execute(
                "UPDATE practice_reviews SET state='failed' WHERE artifact_id=? AND attempt_id=?",
                (artifact_id, attempt_id),
            )

    def history_context(self, owner, sid, message_ids):
        with self._connection() as conn:
            self._owned(conn, owner, sid)
            result = {}
            # Filter before reading: summaries stay inside the caller's history window.
            requested = set(message_ids)
            rows = conn.execute(
                "SELECT * FROM practice_artifacts WHERE owner_id=? AND conversation_id=? ORDER BY message_id",
                (owner, sid),
            ).fetchall()
            for row in rows:
                if row["message_id"] not in requested:
                    continue
                draft = json.loads(row["draft"])
                lines = ["已保存练习：" + draft["title"]]
                for question in draft["questions"]:
                    lines.append(question["question_id"] + "：" + question["prompt"])
                    for option in question.get("options", []):
                        lines.append(option["id"] + "：" + option["text"])
                    for answer in conn.execute(
                        "SELECT answer FROM practice_attempts WHERE artifact_id=? AND question_id=? ORDER BY id",
                        (row["artifact_id"], question["question_id"]),
                    ):
                        lines.append("学生已确认作答：" + answer["answer"])
                result[row["message_id"]] = "\n".join(lines)
            return result
