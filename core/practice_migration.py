"""Idempotent practice tables and deletion cleanup, with no import-time IO."""

import sqlite3


def migrate_practice(conn: sqlite3.Connection) -> None:
    # Execute separately: executescript would commit a caller's open transaction.
    statements = [
        """CREATE TABLE IF NOT EXISTS practice_artifacts (
            artifact_id TEXT PRIMARY KEY, part_id TEXT NOT NULL UNIQUE,
            owner_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
            message_id INTEGER NOT NULL UNIQUE, revision INTEGER NOT NULL DEFAULT 1,
            draft TEXT NOT NULL, source_snapshot TEXT NOT NULL, model TEXT NOT NULL,
            created_at REAL NOT NULL)""",
        """CREATE INDEX IF NOT EXISTS idx_practice_message
            ON practice_artifacts(conversation_id, message_id)""",
        """CREATE TABLE IF NOT EXISTS practice_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL, question_id TEXT NOT NULL, revision INTEGER NOT NULL,
            answer TEXT NOT NULL, correct INTEGER, example_answer TEXT NOT NULL,
            exported_kb_id TEXT, review_status TEXT NOT NULL DEFAULT 'idle',
            review_version INTEGER NOT NULL DEFAULT 0, review TEXT,
            review_message_id INTEGER, created_at REAL NOT NULL,
            UNIQUE(artifact_id, attempt_id))""",
        """CREATE TABLE IF NOT EXISTS practice_reviews (
            artifact_id TEXT NOT NULL, attempt_id TEXT NOT NULL,
            token TEXT NOT NULL, state TEXT NOT NULL, reserved_at REAL NOT NULL,
            message_id INTEGER, user_message_id INTEGER,
            PRIMARY KEY(artifact_id, attempt_id))""",
        """CREATE TRIGGER IF NOT EXISTS practice_delete_conversation
            AFTER DELETE ON conversations BEGIN
                DELETE FROM practice_artifacts WHERE conversation_id=OLD.id;
            END""",
        """CREATE TRIGGER IF NOT EXISTS practice_delete_message
            AFTER DELETE ON messages BEGIN
                DELETE FROM practice_artifacts WHERE message_id=OLD.id;
                UPDATE practice_attempts SET review_status='idle', review=NULL,
                    review_message_id=NULL, review_version=review_version+1
                WHERE (artifact_id, attempt_id) IN (
                    SELECT artifact_id, attempt_id FROM practice_reviews
                    WHERE message_id=OLD.id OR user_message_id=OLD.id);
                DELETE FROM practice_reviews
                    WHERE message_id=OLD.id OR user_message_id=OLD.id;
            END""",
        """CREATE TRIGGER IF NOT EXISTS practice_delete_artifact
            AFTER DELETE ON practice_artifacts BEGIN
                DELETE FROM practice_attempts WHERE artifact_id=OLD.artifact_id;
                DELETE FROM practice_reviews WHERE artifact_id=OLD.artifact_id;
            END""",
        """CREATE TRIGGER IF NOT EXISTS practice_delete_attempt
            AFTER DELETE ON practice_attempts BEGIN
                DELETE FROM practice_reviews
                    WHERE artifact_id=OLD.artifact_id AND attempt_id=OLD.attempt_id;
            END""",
    ]
    for statement in statements:
        conn.execute(statement)
    # Session databases have the existing account-deletion audit table. Small
    # independent repository fixtures need not define the whole identity schema.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deleted_users'").fetchone():
        conn.execute("""CREATE TRIGGER IF NOT EXISTS practice_delete_account
            AFTER INSERT ON deleted_users BEGIN
                DELETE FROM practice_artifacts WHERE owner_id=NEW.uid;
            END""")
