"""P1 提速 + P2 异步上传的行为守卫（2026-11-18）。

钉住三件最容易在"优化"里被改坏的事：
  1. 多文件合批：N 个文件只做一次 store_chunks（embedding 合批），且逐文件 chunks 记录正确；
  2. 同名覆盖去重：append 模式重传同名文件时先 delete_by_source，不让片段叠加；
  3. 异步任务：submit_upload 登记任务 → run_one 执行 → get_job 反映终态与错误。

不联网、不调真 LLM：embedding 换确定性假实现；用临时目录隔离数据。
"""
import os
import sys
import tempfile
from io import BytesIO

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.config as config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="baomi_kb_async_")
config.PROJECT_ROOT = os.path.join(_TMP, "proj")
config.PERSIST_DIR = os.path.join(_TMP, "proj", "chroma_db")
config.DATA_DIR = os.path.join(_TMP, "proj", "data")
os.makedirs(config.DATA_DIR, exist_ok=True)

import pytest  # noqa: E402
from langchain_core.embeddings import DeterministicFakeEmbedding  # noqa: E402

import kb.pipelines as pipelines  # noqa: E402
import kb.rag_core as rc  # noqa: E402
from core import scheduler as sched  # noqa: E402
from service import kb_upload  # noqa: E402

rc.get_embeddings = lambda: DeterministicFakeEmbedding(size=64)
OWNER = "u_async"


@pytest.fixture(autouse=True)
def _isolate():
    """每个用例独立临时库路径，重建表缓存。

    ★ teardown 必须把 DATA_DIR 恢复成模块级默认（<tmp>/proj/data）：
    test_scheduler.py 的 test_cron_table_matches_spec 会断言默认库路径
    以 /data/scheduler.db 结尾，裸 case_xxx 目录泄漏过去就是假红。
    """
    d = tempfile.mkdtemp(prefix="case_")
    config.DATA_DIR = d
    sched._READY.clear()
    if hasattr(sched._LOCAL, "conn"):
        try:
            sched._LOCAL.conn.close()
        except Exception:
            pass
        sched._LOCAL.conn = None
    yield
    config.DATA_DIR = os.path.join(_TMP, "proj", "data")
    if hasattr(sched._LOCAL, "conn") and sched._LOCAL.conn:
        try:
            sched._LOCAL.conn.close()
        except Exception:
            pass
        sched._LOCAL.conn = None
    sched._READY.clear()


def _save(kb_id, name, text):
    import asyncio as _a

    from fastapi import UploadFile

    f = UploadFile(filename=name, file=BytesIO(text.encode("utf-8")))
    ext = os.path.splitext(name)[1].lower()
    safe = pipelines.safe_source_name(name, fallback_ext=ext)
    pipelines.ensure_source_dir(kb_id)
    path = pipelines.source_path(kb_id, safe)
    _a.run(_save_stream(f, path))
    return path, safe


async def _save_stream(f, path):
    from core import upload

    await upload.save_stream(f, path, 100 * 1024 * 1024)


def test_index_sources_batches_multiple_files():
    """多文件合批：一次 store_chunks 处理全部文件，per-file chunks 记录正确。"""
    kb_id, _ = pipelines.create_kb(OWNER, "合批库")
    saved = [
        _save(kb_id, "a.txt", "甲" * 200),
        _save(kb_id, "b.txt", "乙" * 200),
        _save(kb_id, "c.txt", "丙" * 200),
    ]
    calls = {"n": 0}
    orig = rc.RagPipeline.store_chunks

    def spy(self, chunks, *a, **k):
        calls["n"] += 1
        assert k.get("defer_topics") is True, "上传入库必须 defer_topics=True（主题异步化）"
        return orig(self, chunks, *a, **k)

    rc.RagPipeline.store_chunks = spy
    try:
        total, names = kb_upload.index_sources(OWNER, kb_id, saved, "append", 100, 20)
    finally:
        rc.RagPipeline.store_chunks = orig

    assert calls["n"] == 1, f"3 个文件应合批成 1 次 store_chunks，实际 {calls['n']}"
    assert total > 0
    assert set(names) == {"a.txt", "b.txt", "c.txt"}
    recs = {r["name"]: r["chunks"] for r in pipelines.get_files(OWNER, kb_id)}
    assert all(recs[n] > 0 for n in ("a.txt", "b.txt", "c.txt"))


def test_index_sources_dedup_overwrites_same_name():
    """同名覆盖：append 重传同名文件先 delete_by_source，片段不叠加。"""
    kb_id, _ = pipelines.create_kb(OWNER, "去重库")
    p1 = _save(kb_id, "same.txt", "第一版内容" * 100)
    kb_upload.index_sources(OWNER, kb_id, [p1], "append", 100, 20)
    n1 = pipelines.get_or_create(OWNER, kb_id).count()

    deleted = {"n": 0}
    orig = rc.RagPipeline.delete_by_source

    def spy(self, src):
        deleted["n"] += 1
        return orig(self, src)

    rc.RagPipeline.delete_by_source = spy
    try:
        p2 = _save(kb_id, "same.txt", "第二版全新的内容" * 100)
        kb_upload.index_sources(OWNER, kb_id, [p2], "append", 100, 20)
    finally:
        rc.RagPipeline.delete_by_source = orig

    assert deleted["n"] == 1, "append 重传同名必须先删旧片段"
    n2 = pipelines.get_or_create(OWNER, kb_id).count()
    assert n2 < n1 * 2, f"片段叠加了：首次 {n1}，重传后 {n2}"


def test_submit_run_get_job_roundtrip(monkeypatch):
    """异步任务闭环：submit → run_one → get_job 反映 done 与 chunks。"""
    monkeypatch.setattr(kb_upload.quota, "bump_usage", lambda *a, **k: None)
    kb_id, _ = pipelines.create_kb(OWNER, "异步库")
    saved = [_save(kb_id, "doc.txt", "异步上传的内容" * 100)]

    job_id, run_id = kb_upload.submit_upload(OWNER, kb_id, saved, "append", 100, 20)
    assert job_id.startswith("kbup_")
    assert run_id

    before = kb_upload.get_job(job_id, OWNER)
    assert before["status"] == "processing"

    # 模拟 worker 领取 + 执行
    run = sched.get_run(run_id)
    assert run and run["status"] == "pending"
    assert sched.claim_pending(job_keys=[kb_upload.JOB_KEY])
    kb_upload.run_one(kb_upload.JOB_KEY, job_id, run["planned_at"])

    after = kb_upload.get_job(job_id, OWNER)
    assert after["status"] == "done", after
    assert after["chunks"] > 0
    assert pipelines.get_or_create(OWNER, kb_id).count() > 0


def test_get_job_owner_isolation():
    """归属隔离：别人查我的任务返回 None。"""
    kb_id, _ = pipelines.create_kb(OWNER, "隔离库")
    saved = [_save(kb_id, "x.txt", "内容" * 50)]
    job_id, _ = kb_upload.submit_upload(OWNER, kb_id, saved, "append", 100, 20)
    assert kb_upload.get_job(job_id, "u_other") is None
    assert kb_upload.get_job(job_id, OWNER) is not None


def test_worker_registers_kb_upload_handler():
    """★ worker 必须挂上 kb.upload handler，否则 pending 任务永远不被执行（静默故障）。"""
    import worker.scheduler as ws

    ok, why = ws._load_handlers(force=True)
    assert ok, why
    assert kb_upload.JOB_KEY in ws._handlers, (
        f"kb.upload handler 没挂上：{sorted(ws._handlers)}（upload-jobs 会永远 processing）"
    )
    assert callable(getattr(ws._handlers[kb_upload.JOB_KEY], "run_one", None))


def test_run_one_reports_error():
    """worker 执行失败时：job status=error 且带具体原因（失败可见）。"""
    kb_id, _ = pipelines.create_kb(OWNER, "失败库")
    saved = [_save(kb_id, "gone.txt", "内容" * 50)]
    # 删掉落盘文件，run_one 会因文件不存在抛 FileNotFoundError
    for path, _name in saved:
        os.remove(path)
    job_id, run_id = kb_upload.submit_upload(OWNER, kb_id, saved, "append", 100, 20)
    with pytest.raises(FileNotFoundError):
        kb_upload.run_one(kb_upload.JOB_KEY, job_id, 0)
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "error"
    assert "FileNotFoundError" in (job["error"] or "")


def test_legacy_upload_table_migrates_without_losing_jobs():
    sched.ensure_tables()
    with sched._get_conn() as conn:
        conn.executescript(kb_upload._UPLOAD_SCHEMA)
        conn.execute(
            "INSERT INTO kb_upload_jobs "
            "(job_id,uid,kb_id,payload,status,created_at,updated_at) "
            "VALUES ('legacy', ?, 'old-kb', '{}', 'succeeded', 1, 2)", (OWNER,),
        )
    job = kb_upload.get_job("legacy", OWNER)
    assert job["status"] == "done"
    assert job["stage"] == "done"
    assert job["stage_timings_ms"] == {}
    assert job["next_attempt_at"] is None
    kb_upload._ensure_upload_table()  # migration is repeatable


def test_real_phases_persist_and_upload_does_not_wait_for_topics(monkeypatch):
    monkeypatch.setattr(kb_upload.quota, "bump_usage", lambda *a, **k: None)
    monkeypatch.setattr(kb_upload, "backfill_after_upload", lambda *a: pytest.fail("inline topics"))
    kb_id, _ = pipelines.create_kb(OWNER, "阶段库")
    saved = [_save(kb_id, "phase.txt", "阶段内容" * 50)]
    job_id, run_id = kb_upload.submit_upload(OWNER, kb_id, saved, "append", 100, 20)
    assert kb_upload.get_job(job_id, OWNER)["stage"] == "queued"
    seen = []
    for method, expected in (("prepare_chunks", "parsing"), ("store_chunks", "indexing")):
        original = getattr(rc.RagPipeline, method)

        def spy(self, *args, _original=original, _expected=expected, **kwargs):
            seen.append(kb_upload.get_job(job_id, OWNER)["stage"])
            assert seen[-1] == _expected
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(rc.RagPipeline, method, spy)
    original_records = pipelines.add_file_records

    def records(*args, **kwargs):
        assert kb_upload.get_job(job_id, OWNER)["stage"] == "registering"
        return original_records(*args, **kwargs)

    monkeypatch.setattr(pipelines, "add_file_records", records)
    sched.claim_pending(job_keys=[kb_upload.JOB_KEY])
    kb_upload.run_one(kb_upload.JOB_KEY, job_id, sched.get_run(run_id)["planned_at"])
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "done" and job["stage"] == "done"
    assert set(job["stage_timings_ms"]) >= {"queued", "waiting_lock", "parsing", "indexing", "registering"}
    assert all(v >= 0 for v in job["stage_timings_ms"].values())
    assert job["topics_status"] == "pending"
    with sched._get_conn() as conn:
        topic_run = conn.execute(
            "SELECT * FROM job_runs WHERE job_key='kb.topics' AND subject_id=?", (job_id,)
        ).fetchone()
    assert topic_run and topic_run["status"] == "pending"


def test_upload_failed_attempt_remains_processing_until_scheduler_terminal():
    job_id, run_id = kb_upload.submit_upload(OWNER, "kb", [], "append", 100, 20)
    sched.claim_pending(job_keys=[kb_upload.JOB_KEY])
    kb_upload._set_job(job_id, status="failed", error="temporary")
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "processing" and job["stage"] == "retrying"
    sched.finish_job(run_id, ok=False, error="temporary", error_class=sched.CLASS_RETRY)
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "processing" and job["stage"] == "retrying"
    assert job["next_attempt_at"] and job["attempts"] == 1
    sched.finish_job(run_id, ok=False, error="terminal", error_class=sched.CLASS_FATAL)
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "error" and job["stage"] == "error"


def test_topic_failure_retries_independently_and_never_flips_upload(monkeypatch):
    from service import kb_topics

    monkeypatch.setattr(kb_upload.quota, "bump_usage", lambda *a: None)
    kb_id, _ = pipelines.create_kb(OWNER, "主题库")
    saved = [_save(kb_id, "topic.txt", "主题内容" * 50)]
    job_id, run_id = kb_upload.submit_upload(OWNER, kb_id, saved, "append", 100, 20)
    sched.claim_pending(job_keys=[kb_upload.JOB_KEY])
    kb_upload.run_one(kb_upload.JOB_KEY, job_id, 0)
    sched.finish_job(run_id, ok=True)
    topic_run = sched.claim_pending(job_keys=[kb_topics.JOB_KEY])[0]

    def unavailable(*args, **kwargs):
        assert kwargs.get("strict") is True
        raise TimeoutError("model unavailable")

    monkeypatch.setattr(pipelines, "backfill_topics", unavailable)
    with pytest.raises(TimeoutError):
        kb_topics.run_one(kb_topics.JOB_KEY, job_id, 0)
    sched.finish_job(topic_run["run_id"], ok=False, error="timeout", error_class=sched.CLASS_RETRY)
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "done" and job["topics_status"] == "retrying"
    sched.finish_job(topic_run["run_id"], ok=False, error="terminal", error_class=sched.CLASS_FATAL)
    assert kb_upload.get_job(job_id, OWNER)["topics_status"] == "error"
    monkeypatch.setattr(pipelines, "backfill_topics", lambda *a, **kw: 1)
    kb_topics.run_one(kb_topics.JOB_KEY, job_id, 0)
    job = kb_upload.get_job(job_id, OWNER)
    assert job["status"] == "done" and job["topics_status"] == "done"


def test_topic_model_runs_without_kb_lock_and_stale_snapshot_is_not_written(monkeypatch):
    import threading

    kb_id, _ = pipelines.create_kb(OWNER, "主题并发")
    saved = [_save(kb_id, "same.txt", "旧正文" * 50)]
    kb_upload.index_sources(OWNER, kb_id, saved, "append", 100, 20)
    pipe = pipelines.get_or_create(OWNER, kb_id)
    writes = []
    monkeypatch.setattr(pipe, "update_source_topics", lambda *a: writes.append(a) or 1)

    def extract(_head, **kwargs):
        acquired = []

        def concurrent_upload():
            with pipelines.kb_lock(kb_id):
                acquired.append(True)
                pipe.delete_by_source("same.txt")

        t = threading.Thread(target=concurrent_upload)
        t.start()
        t.join(timeout=2)
        assert acquired, "remote topic call must not hold kb_lock"
        return ["旧标签"]

    monkeypatch.setattr(pipelines, "_extract_topics_one", extract)
    assert pipelines.backfill_topics(OWNER, kb_id, ["same.txt"], strict=True) == 0
    assert writes == []


def test_topic_does_not_recreate_deleted_kb(monkeypatch):
    kb_id, _ = pipelines.create_kb(OWNER, "待删除主题")
    pipelines.delete_kb(OWNER, kb_id)
    monkeypatch.setattr(pipelines, "get_or_create", lambda *a, **kw: pytest.fail("recreated deleted KB"))
    assert pipelines.backfill_topics(OWNER, kb_id, ["gone.txt"], strict=True) == 0


def test_topic_snapshot_does_not_deadlock_registry_first_deletion(monkeypatch):
    import threading

    kb_id, _ = pipelines.create_kb(OWNER, "主题锁顺序")
    snapshot_started, deletion_has_registry = threading.Event(), threading.Event()
    acquired, errors = [], []
    original_owner = pipelines.owner_of
    kb_mutex = pipelines.kb_lock(kb_id)

    def coordinated_owner(value):
        if threading.current_thread().name == "topic-snapshot":
            snapshot_started.set()
            # Force the old KB->registry order to collide with deletion, while
            # allowing a guard that already owns both locks to proceed normally.
            if not pipelines._REGISTRY_LOCK._is_owned():
                assert deletion_has_registry.wait(3)
        return original_owner(value)

    monkeypatch.setattr(pipelines, "owner_of", coordinated_owner)

    def topic():
        try:
            pipelines.backfill_topics(OWNER, kb_id, ["absent.txt"], strict=True)
        except Exception as exc:
            errors.append(exc)

    def deletion_lock_order():
        try:
            assert snapshot_started.wait(3)
            with pipelines._REGISTRY_LOCK:
                deletion_has_registry.set()
                got_lock = kb_mutex.acquire(timeout=0.5)
                acquired.append(got_lock)
                if got_lock:
                    kb_mutex.release()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=topic, name="topic-snapshot"), threading.Thread(target=deletion_lock_order)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert all(not thread.is_alive() for thread in threads)
    assert errors == []
    assert acquired == [True], "topic and deletion must not wait on each other's locks"


def test_strict_topic_model_propagates_failure_without_changing_default(monkeypatch):
    monkeypatch.setattr(config, "TOPIC_EXTRACT_ENABLED", True)

    def broken(**kwargs):
        raise TimeoutError("provider timed out")

    monkeypatch.setattr(rc, "get_llm", broken)
    assert rc._extract_topics_one("正文") == []
    with pytest.raises(TimeoutError, match="provider timed out"):
        rc._extract_topics_one("正文", strict=True)


def test_topics_scheduler_definition_and_handler():
    import worker.scheduler as ws
    from service import kb_topics

    assert sched.JOB_DEFS[kb_topics.JOB_KEY]["cron"] == "* * * * *"
    assert ws._load_handlers(force=True)[0]
    assert ws._handlers[kb_topics.JOB_KEY] is kb_topics


def test_waiting_lock_stage_is_visible_before_lock_is_available(monkeypatch):
    import threading
    from contextlib import contextmanager

    monkeypatch.setattr(kb_upload.quota, "bump_usage", lambda *a: None)
    kb_id, _ = pipelines.create_kb(OWNER, "锁等待")
    job_id, _ = kb_upload.submit_upload(OWNER, kb_id, [], "append", 100, 20)
    entered, release = threading.Event(), threading.Event()
    failures = []

    @contextmanager
    def delayed_lock(_kb_id):
        entered.set()
        assert release.wait(5)
        yield

    monkeypatch.setattr(pipelines, "kb_lock", delayed_lock)

    def execute():
        try:
            kb_upload.run_one(kb_upload.JOB_KEY, job_id, 0)
        except Exception as exc:
            failures.append(exc)

    worker = threading.Thread(target=execute)
    worker.start()
    try:
        assert entered.wait(5)
        assert kb_upload.get_job(job_id, OWNER)["stage"] == "waiting_lock"
    finally:
        release.set()
        worker.join(10)
    assert not worker.is_alive() and failures == []


def test_topic_enqueue_failure_is_durable_and_recovered(monkeypatch):
    from service import kb_topics

    monkeypatch.setattr(kb_upload.quota, "bump_usage", lambda *a: None)
    kb_id, _ = pipelines.create_kb(OWNER, "主题排队恢复")
    job_id, _ = kb_upload.submit_upload(OWNER, kb_id, [], "append", 100, 20)
    original = sched.enqueue_job

    def unavailable(key, *args, **kwargs):
        if key == kb_topics.JOB_KEY:
            raise OSError("queue temporarily unavailable")
        return original(key, *args, **kwargs)

    monkeypatch.setattr(sched, "enqueue_job", unavailable)
    kb_upload.run_one(kb_upload.JOB_KEY, job_id, 0)
    assert kb_upload.get_job(job_id, OWNER)["status"] == "done"
    monkeypatch.setattr(sched, "enqueue_job", original)
    kb_topics.due_subjects(kb_topics.JOB_KEY, sched.now_ts())
    kb_topics.due_subjects(kb_topics.JOB_KEY, sched.now_ts())
    with sched._get_conn() as conn:
        count = conn.execute(
            "SELECT count(*) FROM job_runs WHERE job_key=? AND subject_id=?", (kb_topics.JOB_KEY, job_id)
        ).fetchone()[0]
        assert count == 1
