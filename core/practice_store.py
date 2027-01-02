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

from core.practice_evidence import ChoiceEvidence
from core.practice_migration import migrate_practice
from core.practice_mistakes import collect_mistakes, preserve_batch
from core.practice_schema import PracticeAssessment, PracticeQuestion, grade_rule, public_part, validate_draft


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
        if type(source_snapshot) is not str or len(source_snapshot) > 32000:
            raise ValueError("source_snapshot must be a string of at most 32000 characters")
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
                # ★ public_part 投影要按快照里的 〔kbimg:...〕 标记过滤 images；
                #   这里不带上，SSE 当场返回的 part 就会把真实引用一起剥光
                #   （2026-12-27 测试抓到）。
                "source_snapshot": source_snapshot,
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
            batch = self._batch(conn, artifact_id)
            if batch and (
                batch["state"] == "running"
                or (batch["state"] == "reserved" and time.time() - batch["reserved_at"] <= 600)
            ):
                raise PracticeConflict("batch review is already in progress")
            if batch:
                # The group overview expires, but unchanged answers retain their own verdict.
                preserve_batch(conn, artifact_id, revision, batch)
                conn.execute("DELETE FROM practice_batch_reviews WHERE artifact_id=?", (artifact_id,))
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

    def mistakes(self, owner, *, row_id=None, before=None, limit=20):
        with self._connection() as conn:
            conn.execute("BEGIN")
            rows = collect_mistakes(conn, owner, row_id, before, limit)
            if row_id is not None:
                if not rows:
                    raise PracticeNotFound("practice resource not found")
                return rows[0]
            return {"items": rows[:limit], "next": rows[limit - 1]["id"] if len(rows) > limit else None}

    def get_attempt(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            return self._public_attempt(self._attempt(conn, owner, sid, artifact_id, attempt_id)[1])

    def review_context(self, owner, sid, artifact_id, attempt_id):
        with self._connection(write=True) as conn:
            artifact, attempt = self._attempt(conn, owner, sid, artifact_id, attempt_id)
            question = next(q for q in artifact["draft"]["questions"] if q["question_id"] == attempt["question_id"])
            evidence = ChoiceEvidence(artifact["source_snapshot"])
            explanation = evidence.explanation(PracticeQuestion.model_validate(question))
            if explanation:
                question = {**question, "source_explanation": explanation}
            review = self._review(conn, artifact_id, attempt_id)
            result = {
                "title": artifact["draft"]["title"],
                "question": question,
                "answer": attempt["answer"],
                "rubric": question.get("rubric", ""),
                "example_answer": attempt["example_answer"],
                # 本地按标准答案判的分（2026-12-27 批阅分流）：客观题模型
                # 只许照着判，不许重新推理改判（用户实测：标准答案非 B，
                # 模型硬判"选 B 正确"）。
                "local_correct": None if attempt["correct"] is None else bool(attempt["correct"]),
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

    # ==================== 整组批阅（2026-12-04，方案 A1） ====================
    # 用户要求：「全部练习做完 → 统一批改 → 出解析」。
    # 与 claim_review（每题一次）不同，这里一组只 lock 一次，
    # 产出存 practice_batch_reviews（一组一行），不碰已有的按题表。

    def _batch(self, conn, artifact_id):
        return conn.execute(
            "SELECT * FROM practice_batch_reviews WHERE artifact_id=?", (artifact_id,)
        ).fetchone()

    def claim_batch_review(self, owner, sid, artifact_id):
        """锁定整组批阅。返回 token 和待评的题目清单。

        ★ 与单题 claim_review 的关键区别：**不再要求 exported_kb_id**。
          单题评阅把答案导进资料库是为了给模型喂上下文；
          整组批阅直接把「题目 + 标准答案 + 学生作答」一起塞进请求，
          根本不读资料库 —— 所以不需要那个前置步骤。
          （用户原话：不要再让用户特意选知识库。）
        """
        with self._connection(write=True) as conn:
            artifact = self._artifact(conn, owner, sid, artifact_id)
            draft = validate_draft(artifact["draft"])
            # 收集每道题最新一次作答
            answered = {}
            for q in draft.questions:
                row = conn.execute(
                    "SELECT * FROM practice_attempts WHERE artifact_id=? AND question_id=? "
                    "ORDER BY id DESC LIMIT 1",
                    (artifact_id, q.question_id),
                ).fetchone()
                if row is not None:
                    answered[q.question_id] = row
            if not answered:
                raise PracticeConflict("answer at least one question before submitting")
            old = self._batch(conn, artifact_id)
            now = time.time()
            if old and (
                old["state"] == "running"
                or (old["state"] == "reserved" and now - old["reserved_at"] <= (600 if len(answered) > 10 else 90))
            ):
                raise PracticeConflict("batch review is already in progress")
            # 已完成的直接回放，不重复烧模型
            if old and old["state"] == "done" and old["overview"] and old["items"]:
                return {
                    "status": "done",
                    "token": None,
                    "overview": old["overview"],
                    "items": json.loads(old["items"]),
                    "answered": list(answered),
                }
            token = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO practice_batch_reviews "
                "(artifact_id,token,state,overview,items,message_id,reserved_at,updated_at) "
                "VALUES (?,?,'reserved',NULL,NULL,NULL,?,?) "
                "ON CONFLICT(artifact_id) DO UPDATE SET "
                "token=excluded.token,state='reserved',overview=NULL,items=NULL,"
                "reserved_at=excluded.reserved_at,updated_at=excluded.updated_at",
                (artifact_id, token, now, now),
            )
            return {
                "status": "claimed",
                "token": token,
                "overview": None,
                "items": None,
                "answered": list(answered),
            }

    def complete_batch_review(self, owner, sid, artifact_id, token, overview, items):
        """整组批阅成功落库。items 是 [{question_id, verdict, feedback, reference_answer}]"""
        with self._connection(write=True) as conn:
            self._artifact(conn, owner, sid, artifact_id)
            row = self._batch(conn, artifact_id)
            if row is None or row["token"] != token:
                raise PracticeConflict("stale batch review token")
            conn.execute(
                "UPDATE practice_batch_reviews SET state='done',overview=?,items=?,updated_at=? "
                "WHERE artifact_id=?",
                (overview, json.dumps(items, ensure_ascii=False), time.time(), artifact_id),
            )
            return {"overview": overview, "items": items}

    def fail_batch_review(self, owner, sid, artifact_id, token):
        """整组批阅失败：标记失败，不清空已有答案（用户可以再交一次）。"""
        with self._connection(write=True) as conn:
            self._artifact(conn, owner, sid, artifact_id)
            row = self._batch(conn, artifact_id)
            if row is None or row["token"] != token or row["state"] == "done":
                return
            conn.execute(
                "UPDATE practice_batch_reviews SET state='failed',updated_at=? WHERE artifact_id=?",
                (time.time(), artifact_id),
            )

    def batch_review_context(self, owner, sid, artifact_id):
        """组装给模型的整组上下文：题目 + 标准答案/评分标准 + 学生作答。

        只带评阅必需的信息：
          · 题面、题型、选项
          · 标准答案（选择题/填空题）或评分标准（简答题）
          · 学生每题的最新一次作答
        不带 rubric 以外的内部字段，也不带别的会话内容。
        """
        with self._connection(write=True) as conn:
            artifact = self._artifact(conn, owner, sid, artifact_id)
            draft = validate_draft(artifact["draft"])
            evidence = ChoiceEvidence(artifact["source_snapshot"])
            questions = []
            for q in draft.questions:
                row = conn.execute(
                    "SELECT answer, correct FROM practice_attempts WHERE artifact_id=? AND question_id=? "
                    "ORDER BY id DESC LIMIT 1",
                    (artifact_id, q.question_id),
                ).fetchone()
                if row is None:
                    continue  # 没答的题不交给模型评，免得它凭空判错
                questions.append(
                    {
                        "question_id": q.question_id,
                        "kind": q.kind,
                        "prompt": q.prompt,
                        "options": [{"id": o.id, "text": o.text} for o in q.options],
                        "answers": list(q.answers),
                        "rubric": q.rubric,
                        "example_answer": q.example_answer,
                        "source_explanation": evidence.explanation(q),
                        "student_answer": row["answer"],
                        # 本地按标准答案判的分（2026-12-27 批阅分流）：客观题
                        # True/False 由代码判出，简答题 None 才轮到模型评。
                        "local_correct": None if row["correct"] is None else bool(row["correct"]),
                    }
                )
            return {
                "title": draft.title,
                "introduction": draft.introduction,
                "questions": questions,
            }
