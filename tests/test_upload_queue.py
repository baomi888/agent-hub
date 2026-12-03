"""Upload queue latency and one-at-a-time claims, using isolated real SQLite."""
import threading
import types
from concurrent.futures import ThreadPoolExecutor

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from core import config
from core import scheduler as sched
from worker import scheduler as worker


@pytest.fixture(autouse=True)
def isolated_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(sched, "_db_path", lambda: str(tmp_path / "scheduler.db"))
    monkeypatch.setattr(worker, "_handlers", {})
    sched.ensure_tables()


def enqueue(key, subject, planned=1):
    return sched.enqueue_job(key, subject, planned)[0]


def handler(run):
    return types.SimpleNamespace(run_one=run)


def test_slow_topic_does_not_preclaim_following_upload():
    entered, release = threading.Event(), threading.Event()
    errors = []

    def topic(*args):
        entered.set()
        assert release.wait(5)

    worker.register_handler("kb.topics", handler(topic))
    worker.register_handler("kb.upload", handler(lambda *args: {}))
    enqueue("kb.topics", "topic", 1)
    upload_run = enqueue("kb.upload", "upload", 2)

    def drain():
        try:
            worker.run_pending()
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=drain)
    thread.start()
    try:
        assert entered.wait(5)
        assert sched.get_run(upload_run)["status"] == "pending"
        result = worker.run_pending(limit=1, job_keys=["kb.upload"])
        assert result["succeeded"] == 1
        assert sched.get_run(upload_run)["status"] == "succeeded"
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert errors == []


def test_filtered_drain_only_claims_supported_requested_jobs():
    worker.register_handler("kb.upload", handler(lambda *args: {}))
    worker.register_handler("kb.topics", handler(lambda *args: {}))
    other = enqueue("kb.topics", "topic")
    unknown = enqueue("not.loaded", "unknown")
    first = enqueue("kb.upload", "first", 2)
    second = enqueue("kb.upload", "second", 3)
    result = worker.run_pending(limit=1, job_keys=["kb.upload", "not.loaded"])
    assert result == {"pending": 1, "succeeded": 1, "failed": 0}
    assert sched.get_run(first)["status"] == "succeeded"
    assert all(sched.get_run(run)["status"] == "pending" for run in (other, unknown, second))
    assert worker.run_pending(job_keys=[])["pending"] == 0


def test_fast_poll_claims_at_most_one_upload():
    worker.register_handler("kb.upload", handler(lambda *args: {}))
    worker.register_handler("kb.topics", handler(lambda *args: {}))
    topic = enqueue("kb.topics", "topic")
    uploads = [enqueue("kb.upload", f"doc{i}", i + 2) for i in range(3)]
    worker._poll_uploads()
    assert sched.get_run(topic)["status"] == "pending"
    assert [sched.get_run(run)["status"] for run in uploads] == ["succeeded", "pending", "pending"]


def test_concurrent_drains_never_execute_same_upload_twice():
    executed = []
    mutex = threading.Lock()

    def upload(_key, subject, _planned):
        with mutex:
            executed.append(subject)

    worker.register_handler("kb.upload", handler(upload))
    for index in range(20):
        enqueue("kb.upload", f"doc{index}", index + 1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: worker.run_pending(job_keys=["kb.upload"]), range(4)))
    assert len(executed) == len(set(executed)) == 20
    assert sched.count_runs("pending") == 0


def test_fast_poll_preserves_failure_retry_and_releases_next_upload():
    def upload(_key, subject, _planned):
        if subject == "bad":
            raise TimeoutError("upstream timeout")

    worker.register_handler("kb.upload", handler(upload))
    bad = enqueue("kb.upload", "bad", 1)
    good = enqueue("kb.upload", "good", 2)
    worker._poll_uploads()
    failed = sched.get_run(bad)
    assert failed["status"] == "failed" and failed["next_attempt_at"]
    assert failed["attempts"] == 1
    assert sched.get_run(good)["status"] == "pending"
    worker._poll_uploads()
    assert sched.get_run(good)["status"] == "succeeded"
    assert sched.get_run(bad)["attempts"] == 1


def test_fast_poll_configuration_uses_volatile_job_store(monkeypatch):
    monkeypatch.setattr(config, "KB_UPLOAD_POLL_SECONDS", 2, raising=False)
    monkeypatch.setattr(worker, "BlockingScheduler", BackgroundScheduler)
    scheduler = worker.build_scheduler()
    scheduler.start(paused=True)
    try:
        job = scheduler.get_job(worker.UPLOAD_POLL_JOB_ID)
        assert job.trigger.interval.total_seconds() == 2
        assert job.max_instances == 1 and job.coalesce is True
        assert job.id in {item.id for item in scheduler.get_jobs(jobstore="upload-poll")}
        assert job.id not in {item.id for item in scheduler.get_jobs(jobstore="default")}
        assert scheduler.get_job("kb.upload") is not None
    finally:
        scheduler.shutdown(wait=False)


def test_disabled_fast_poll_keeps_minute_fallback(monkeypatch):
    monkeypatch.setattr(config, "KB_UPLOAD_POLL_SECONDS", 0, raising=False)
    scheduler = worker.build_scheduler()
    assert scheduler.get_job(worker.UPLOAD_POLL_JOB_ID) is None
    job = scheduler.get_job("kb.upload")
    assert job is not None
    assert "minute='*'" in str(job.trigger)


def test_fast_poll_executes_on_real_interval_and_does_not_survive_disable(monkeypatch):
    monkeypatch.setattr(worker, "BlockingScheduler", BackgroundScheduler)
    monkeypatch.setattr(config, "KB_UPLOAD_POLL_SECONDS", 1)
    handled = threading.Event()
    worker.register_handler("kb.upload", handler(lambda *args: handled.set()))
    run = enqueue("kb.upload", "real-interval")
    scheduler = worker.build_scheduler()
    # Isolate the real interval from cron fallback so it cannot pass via another path.
    for job in scheduler.get_jobs():
        if job.id != worker.UPLOAD_POLL_JOB_ID:
            scheduler.remove_job(job.id)
    scheduler.start()
    try:
        assert handled.wait(5), "the interval itself must execute the queued upload"
    finally:
        scheduler.shutdown(wait=True)
    assert sched.get_run(run)["status"] == "succeeded"

    monkeypatch.setattr(config, "KB_UPLOAD_POLL_SECONDS", 0)
    restarted = worker.build_scheduler()
    restarted.start(paused=True)
    try:
        assert restarted.get_job(worker.UPLOAD_POLL_JOB_ID) is None
        assert restarted.get_job("kb.upload") is not None
    finally:
        restarted.shutdown(wait=False)


def test_cron_tick_still_drains_pending_uploads(monkeypatch):
    worker.register_handler("kb.upload", handler(lambda *args: {}))
    run = enqueue("kb.upload", "fallback")
    monkeypatch.setattr(worker, "_run_job", lambda *args: {})
    monkeypatch.setattr(worker, "_sync_next_run", lambda: None)
    worker._tick("kb.upload")
    assert sched.get_run(run)["status"] == "succeeded"
