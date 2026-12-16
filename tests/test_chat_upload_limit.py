"""守卫测试：聊天附件单文件上限从 20MB 放宽到 100MB，与资料库同一口径。

背景：用户反馈 20MB 的资料传不进对话框，而同一份文件在资料库能传（100MB）。
现在两处统一为单文件 100MB，单次总量仍受 config.UPLOAD_TOTAL_MB（默认 200MB）约束；
前端选完文件当场校验，不等到传完才被后端拒绝。
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi import HTTPException, UploadFile  # noqa: E402

import api.chat as chat  # noqa: E402
import api.kb as kb_api  # noqa: E402
from core import config  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _uf(name: str, data: bytes = b"x") -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(data))


@pytest.fixture
def upload_dir(monkeypatch, tmp_path):
    d = tmp_path / "chat_uploads"
    d.mkdir()
    monkeypatch.setattr(chat, "CHAT_UPLOAD_DIR", str(d))
    monkeypatch.setattr(chat.quota, "consume", lambda *a, **k: 0)
    monkeypatch.setattr(chat.quota, "_is_admin", lambda uid: False)
    return str(d)


def test_chat_upload_limit_matches_kb():
    """聊天附件单文件上限必须和资料库一致，别再各走一套。"""
    assert chat.MAX_CHAT_UPLOAD_MB == 100
    assert chat.MAX_CHAT_UPLOAD_MB == kb_api.MAX_UPLOAD_MB


def test_over_single_limit_rejected_without_orphan(monkeypatch, upload_dir):
    """单文件超上限：400 拒绝，磁盘上不留半成品。"""
    monkeypatch.setattr(chat, "MAX_CHAT_UPLOAD_MB", 1)
    payload = b"a" * (1024 * 1024 + 1)

    with pytest.raises(HTTPException) as ei:
        asyncio.run(chat.upload_attachments([_uf("big.pdf", payload)], "u1"))

    assert ei.value.status_code == 400
    assert "文件过大" in ei.value.detail and "1MB" in ei.value.detail
    assert os.listdir(upload_dir) == [], "超限文件不能留在磁盘上"


def test_over_total_limit_rejected_before_disk(monkeypatch, upload_dir):
    """整批声明总大小超总量闸：在第一个字节落盘前挡住。"""
    monkeypatch.setattr(config, "UPLOAD_TOTAL_MB", 1)
    f1, f2 = _uf("a.pdf", b"x"), _uf("b.pdf", b"x")
    f1.size, f2.size = 700 * 1024, 700 * 1024

    with pytest.raises(HTTPException) as ei:
        asyncio.run(chat.upload_attachments([f1, f2], "u1"))

    assert ei.value.status_code == 400
    assert "超过 1MB" in ei.value.detail
    assert os.listdir(upload_dir) == []


def test_within_limit_file_accepted(monkeypatch, upload_dir):
    """刚低于上限的 100MB 口径可正常落盘（用缩小后的阈值验证逻辑通路）。"""
    monkeypatch.setattr(chat, "MAX_CHAT_UPLOAD_MB", 1)
    out = asyncio.run(chat.upload_attachments([_uf("ok.pdf", b"a" * 1024)], "u1"))
    assert len(out["files"]) == 1
    assert os.path.isfile(out["files"][0]["path"])


# ==================== 前端口径一致性 ====================


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, "frontend", "src", rel), encoding="utf-8") as fh:
        return fh.read()


def test_frontend_limits_match_backend():
    """uploadLimits.ts 的常量要和后端 api/kb.py、config.UPLOAD_TOTAL_MB 对得上。"""
    src = _read("lib/uploadLimits.ts")
    single = re.search(r"UPLOAD_SINGLE_MB\s*=\s*(\d+)", src)
    total = re.search(r"UPLOAD_TOTAL_MB\s*=\s*(\d+)", src)
    assert single and int(single.group(1)) == chat.MAX_CHAT_UPLOAD_MB
    assert total and int(total.group(1)) == config.UPLOAD_TOTAL_MB


def test_chat_area_validates_size_before_upload():
    """聊天输入区选完文件就校验单文件/总量，不再等后端 400。"""
    src = _read("components/ChatArea.tsx")
    assert "UPLOAD_SINGLE_MB" in src and "UPLOAD_TOTAL_MB" in src, (
        "ChatArea 必须复用 uploadLimits 的同一套上限，避免两处各写一个数"
    )
    assert "单个附件最大" in src and "本次附件总大小超过" in src, (
        "超限要在选文件时给出可读提示，而不是静默丢弃"
    )
