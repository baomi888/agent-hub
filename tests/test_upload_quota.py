"""Per-file uploads share a byte-accurate daily ledger with legacy MB callers."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from core import config, quota, session

MB = 1024 * 1024


@pytest.fixture(autouse=True)
def upload_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_db_path", lambda: str(tmp_path / "quota.db"))
    monkeypatch.setattr(quota, "_is_admin", lambda _uid: False)
    monkeypatch.setattr(config, "DAILY_UPLOAD_MB", 1)
    quota._ensure_tables()


def test_many_small_files_charge_one_daily_mb():
    for _ in range(100):
        assert quota.consume_upload_bytes("owner", 100) == 1
    assert quota.usage_today("owner", "upload") == 1
    assert quota.usage_today("owner", "upload_bytes") == 10000


def test_byte_limit_rejection_does_not_change_ledger():
    quota.consume_upload_bytes("owner", MB - 1)
    quota.consume_upload_bytes("owner", 1)
    with pytest.raises(quota.QuotaExceeded):
        quota.consume_upload_bytes("owner", 1)
    assert quota.usage_today("owner", "upload") == 1
    assert quota.usage_today("owner", "upload_bytes") == MB


def test_existing_mb_usage_is_preserved(monkeypatch):
    monkeypatch.setattr(config, "DAILY_UPLOAD_MB", 2)
    quota.bump_usage("owner", "upload", 1)
    quota.consume_upload_bytes("owner", MB)
    assert quota.usage_today("owner", "upload") == 2
    assert quota.usage_today("owner", "upload_bytes") == 2 * MB
    with pytest.raises(quota.QuotaExceeded):
        quota.consume_upload_bytes("owner", 1)


def test_chat_mb_calls_and_document_bytes_share_one_limit(monkeypatch):
    monkeypatch.setattr(config, "DAILY_UPLOAD_MB", 2)
    quota.consume_upload_bytes("owner", 100)
    assert quota.consume("owner", "upload", 1) == 2
    quota.consume_upload_bytes("owner", MB - 100)
    with pytest.raises(quota.QuotaExceeded):
        quota.consume("owner", "upload", 1)
    assert quota.usage_today("owner", "upload_bytes") == 2 * MB


def test_legacy_mb_bumps_after_byte_accounting_are_not_lost(monkeypatch):
    monkeypatch.setattr(config, "DAILY_UPLOAD_MB", 3)
    quota.consume_upload_bytes("owner", 100)
    quota.bump_usage("owner", "upload", 1)
    quota.consume_upload_bytes("owner", 100)
    assert quota.usage_today("owner", "upload") == 2
    assert quota.usage_today("owner", "upload_bytes") == MB + 200


def test_concurrent_uploads_cannot_exceed_daily_bytes():
    def upload(_):
        try:
            quota.consume_upload_bytes("owner", MB // 32)
            return True
        except quota.QuotaExceeded:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = list(pool.map(upload, range(80)))
    assert sum(accepted) == 32
    assert quota.usage_today("owner", "upload_bytes") == MB
    assert quota.usage_today("owner", "upload") == 1


def test_zero_bytes_and_invalid_negative_input():
    assert quota.consume_upload_bytes("owner", 0) == 0
    with pytest.raises(ValueError):
        quota.consume_upload_bytes("owner", -1)
    assert quota.usage_today("owner", "upload_bytes") == 0


def test_admin_and_unlimited_uploads(monkeypatch):
    monkeypatch.setattr(quota, "_is_admin", lambda uid: uid == "admin")
    assert quota.consume_upload_bytes("admin", 2 * MB) == 0
    assert quota.usage_today("admin", "upload") == 0
    monkeypatch.setattr(config, "DAILY_UPLOAD_MB", 0)
    assert quota.consume_upload_bytes("owner", MB + 1) == 2


def test_kb_validation_accounts_actual_bytes_across_requests(tmp_path, monkeypatch):
    import ast
    import asyncio
    import os
    import time
    import types
    from io import BytesIO
    from pathlib import Path

    from fastapi import HTTPException, UploadFile

    from core import upload

    # Exercise the shared endpoint function without importing embedding/model services.
    path = Path(__file__).parents[1] / "api" / "kb.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    function = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_validate_and_save")
    monkeypatch.setattr(quota, "guard", lambda *a: None)
    namespace = dict(
        asyncio=asyncio, os=os, time=time, config=config, quota=quota, upload=upload,
        HTTPException=HTTPException, UploadFile=UploadFile, MAX_UPLOAD_MB=100,
        SUPPORTED_EXT={".txt"},
        pipelines=types.SimpleNamespace(
            ensure_source_dir=lambda _: None,
            safe_source_name=lambda name, **kw: name,
            source_path=lambda kid, name: str(tmp_path / name),
        ),
    )
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"), namespace)

    async def requests():
        for i in range(3):
            file = UploadFile(filename=f"doc{i}.txt", file=BytesIO(b"x" * 100))
            await namespace["_validate_and_save"]("owner", "kb", [file], "append")

    asyncio.run(requests())
    assert quota.usage_today("owner", "upload_bytes") == 300
    assert quota.usage_today("owner", "upload") == 1
