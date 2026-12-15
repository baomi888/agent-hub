"""Persistent, independently retryable topic enrichment for completed uploads."""
from __future__ import annotations

import json
import logging

from core import scheduler as sched
from service import kb_upload

JOB_KEY = "kb.topics"
_log = logging.getLogger(__name__)


def submit(job_id: str, created_at: int) -> None:
    # Stable planned_at preserves idempotency during recovery sweeps.
    sched.enqueue_job(JOB_KEY, job_id, created_at, trigger="upload")


def due_subjects(job_key: str, planned_at: int) -> list[str]:
    """Repair a crash between upload success and topic enqueue, without rerunning failures."""
    kb_upload._ensure_upload_table()
    with sched._get_conn() as conn:
        rows = conn.execute(
            "SELECT j.job_id,j.created_at FROM kb_upload_jobs j "
            "WHERE j.status='succeeded' AND j.topics_status='pending' AND NOT EXISTS "
            "(SELECT 1 FROM job_runs r WHERE r.job_key=? AND r.subject_id=j.job_id) LIMIT 50",
            (JOB_KEY,),
        ).fetchall()
    for row in rows:
        submit(row["job_id"], row["created_at"])
    return []


def run_one(job_key: str, subject_id: str, planned_at: int) -> dict:
    kb_upload._ensure_upload_table()
    with sched._get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM kb_upload_jobs WHERE job_id=?", (str(subject_id),)
        ).fetchone()
    if not row or row["status"] not in ("succeeded", "done"):
        return {}
    job_id = row["job_id"]
    kb_upload._set_job(job_id, topics_status="running")
    try:
        payload = json.loads(row["payload"])
        kb_upload.pipelines.backfill_topics(
            row["uid"], row["kb_id"], list(payload.get("names") or []), strict=True,
        )
        kb_upload._set_job(job_id, topics_status="done")
    except Exception:
        kb_upload._set_job(job_id, topics_status="error")
        _log.exception("kb.topics failed job=%s kb=%s", job_id, row["kb_id"])
        raise
    return {}
