"""Upload queue persistence checks without loading embedding/model dependencies."""
import importlib.util
import types
from pathlib import Path
from unittest.mock import patch

import pytest

import core
from core import scheduler as sched


@pytest.fixture
def upload_state(tmp_path, monkeypatch):
    monkeypatch.setattr(sched, "_db_path", lambda: str(tmp_path / "scheduler.db"))
    spec = importlib.util.spec_from_file_location(
        "_upload_state_under_test", Path(__file__).parents[1] / "service" / "kb_upload.py"
    )
    module = importlib.util.module_from_spec(spec)
    fake_kb = types.ModuleType("kb")
    fake_kb.pipelines = types.ModuleType("kb.pipelines")
    fake_quota = types.ModuleType("core.quota")
    # Persistence itself is real SQLite; only unused indexing/accounting imports are replaced.
    with patch.object(core, "quota", fake_quota), patch.dict(
        "sys.modules", {"kb": fake_kb, "kb.pipelines": fake_kb.pipelines, "core.quota": fake_quota}
    ):
        spec.loader.exec_module(module)
    return module


def test_old_schema_preserves_finished_job_and_adds_progress(upload_state):
    sched.ensure_tables()
    with sched._get_conn() as conn:
        conn.executescript(upload_state._UPLOAD_SCHEMA)
        conn.execute(
            "INSERT INTO kb_upload_jobs(job_id,uid,kb_id,payload,status,created_at,updated_at) "
            "VALUES('legacy','owner','kb','{}','succeeded',1,2)"
        )
    job = upload_state.get_job("legacy", "owner")
    assert job["stage"] == "done"
    assert job["stage_timings_ms"] == {}
    assert upload_state.get_job("legacy", "other") is None


def test_failed_business_attempt_waits_for_scheduler_verdict(upload_state):
    job_id, run_id = upload_state.submit_upload("owner", "kb", [], "append", 100, 20)
    sched.claim_pending(job_keys=[upload_state.JOB_KEY])
    upload_state._set_job(job_id, status="failed", error="timeout")
    assert upload_state.get_job(job_id, "owner")["status"] == "processing"
    sched.finish_job(run_id, ok=False, error="timeout", error_class=sched.CLASS_RETRY)
    job = upload_state.get_job(job_id, "owner")
    assert job["stage"] == "retrying" and job["next_attempt_at"]
    sched.finish_job(run_id, ok=False, error="fatal", error_class=sched.CLASS_FATAL)
    assert upload_state.get_job(job_id, "owner")["status"] == "error"


def test_worker_persists_phases_around_real_index_orchestration(upload_state, tmp_path, monkeypatch):
    from contextlib import contextmanager

    path = tmp_path / "doc.txt"
    path.write_text("document")
    job_id, _ = upload_state.submit_upload("owner", "kb", [(str(path), "doc.txt")], "append", 100, 20)
    phases = []

    def expect(stage):
        assert upload_state.get_job(job_id, "owner")["stage"] == stage
        phases.append(stage)

    @contextmanager
    def lock(_kb_id):
        expect("waiting_lock")
        yield

    pipe = types.SimpleNamespace(
        has_source=lambda _: False,
        prepare_chunks=lambda *a: (expect("parsing") or ["chunk"], {}),
        store_chunks=lambda *a, **kw: expect("indexing"),
    )
    fake_pipelines = upload_state.pipelines
    fake_pipelines.kb_lock = lock
    fake_pipelines.get_or_create = lambda *a: pipe
    fake_pipelines.add_file_records = lambda *a: expect("registering")
    fake_pipelines.get_file_names = lambda *a: ["doc.txt"]
    fake_pipelines.backfill_topics = lambda *a: pytest.fail("topics ran inline")
    upload_state.quota.bump_usage = lambda *a: None
    topic_module = types.ModuleType("service.kb_topics")
    topic_module.submit = lambda *a: None
    with patch.dict("sys.modules", {"service.kb_topics": topic_module}):
        upload_state.run_one(upload_state.JOB_KEY, job_id, 0)
    job = upload_state.get_job(job_id, "owner")
    assert job["stage"] == "done"
    assert set(job["stage_timings_ms"]) >= {"queued", *phases}
    assert job["topics_status"] == "pending"


def test_topic_failure_is_persisted_and_retried_separately(upload_state, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "_topics_under_test", Path(__file__).parents[1] / "service" / "kb_topics.py"
    )
    topics = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", {"service.kb_upload": upload_state}):
        spec.loader.exec_module(topics)
    monkeypatch.setattr(topics, "kb_upload", upload_state)
    job_id, upload_run = upload_state.submit_upload("owner", "kb", [], "append", 100, 20)
    upload_state._set_job(job_id, status="succeeded", topics_status="pending")
    topics.due_subjects(topics.JOB_KEY, 0)
    topic_run = sched.claim_pending(job_keys=[topics.JOB_KEY])[0]

    def failing(*args, **kwargs):
        assert kwargs["strict"] is True
        raise TimeoutError("provider unavailable")

    upload_state.pipelines.backfill_topics = failing
    with pytest.raises(TimeoutError):
        topics.run_one(topics.JOB_KEY, job_id, 0)
    sched.finish_job(topic_run["run_id"], ok=False, error="timeout", error_class=sched.CLASS_RETRY)
    job = upload_state.get_job(job_id, "owner")
    assert job["status"] == "done" and job["topics_status"] == "retrying"
    assert sched.get_run(upload_run)["status"] == "pending"


def test_phase_durations_use_monotonic_clock(upload_state, monkeypatch):
    job_id, _ = upload_state.submit_upload("owner", "kb", [], "append", 100, 20)
    with sched._get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM kb_upload_jobs WHERE job_id=?", (job_id,)).fetchone())
    ticks = iter([10.0, 10.0, 10.125, 10.375])
    fake_clock = types.SimpleNamespace(time=lambda: row["created_at"] + 2, perf_counter=lambda: next(ticks))
    monkeypatch.setattr(upload_state, "time", fake_clock)
    timer = upload_state._StageTimer(row)
    timer.enter("waiting_lock")
    fake_clock.time = lambda: row["created_at"] - 500  # wall clock jumps backwards
    timer.enter("parsing")
    timer.enter("done", status="succeeded")
    assert upload_state.get_job(job_id, "owner")["stage_timings_ms"] == {
        "queued": 2000, "waiting_lock": 125, "parsing": 250,
    }


def test_current_schema_poll_does_not_take_write_transaction(upload_state):
    job_id, _ = upload_state.submit_upload("owner", "kb", [], "append", 100, 20)
    statements = []
    with sched._get_conn() as conn:
        conn.set_trace_callback(statements.append)
        try:
            assert upload_state.get_job(job_id, "owner")["stage"] == "queued"
        finally:
            conn.set_trace_callback(None)
    assert not any(sql.lstrip().upper().startswith("BEGIN") for sql in statements)


def test_missing_file_error_exposes_only_original_name(upload_state, tmp_path):
    missing = str(tmp_path / "private-directory" / "server-random.docx")
    job_id, _ = upload_state.submit_upload("owner", "kb", [(missing, "my-document.docx")], "append", 100, 20)
    with pytest.raises(FileNotFoundError, match="my-document.docx") as error:
        upload_state.run_one(upload_state.JOB_KEY, job_id, 0)
    assert missing not in str(error.value)
    assert missing not in upload_state.get_job(job_id, "owner")["error"]
