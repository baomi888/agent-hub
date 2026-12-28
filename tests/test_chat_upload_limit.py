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


# ==================== 链路各道闸门对齐 ====================
# 上传体依次经过：nginx → Next rewrite 代理 → FastAPI。任何一道低于总量闸，
# 请求体都会在那一层被截断，后端收到半截 multipart 报 ECONNRESET，用户只看到「上传失败」。
# 这三处必须一起随 100/200MB 的新口径上调，漏一处就等于没修。


def _read_root(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def test_next_proxy_body_limit_covers_total():
    """Next 代理缓冲上限必须 ≥ 总量闸 + multipart 边界开销，否则大附件在代理层被截断。"""
    cfg = _read_root(os.path.join("frontend", "next.config.ts"))
    m = re.search(r'proxyClientMaxBodySize\s*:\s*"(\d+)mb"', cfg)
    assert m, "next.config.ts 必须显式设置 proxyClientMaxBodySize，别用默认的 10mb"
    proxy_mb = int(m.group(1))
    # 总量 200MB，multipart 每部分带 boundary/头部，留 10MB 余量 → 至少 210MB
    assert proxy_mb >= config.UPLOAD_TOTAL_MB + 10, (
        f"Next 代理上限 {proxy_mb}mb 低于总量 {config.UPLOAD_TOTAL_MB}MB + 边界开销，"
        "满额上传会被静默截断（表现为上传失败/服务连不上）"
    )


def test_next_proxy_timeout_covers_batch_review():
    """整卷批改 100 题要分 10 批调模型（>30 秒）：Next rewrite 代理超时必须 ≥ 前端 570 秒。"""
    cfg = _read_root(os.path.join("frontend", "next.config.ts"))
    m = re.search(r"proxyTimeout\s*:\s*([\d_]+)", cfg)
    assert m, "next.config.ts 必须显式设置 experimental.proxyTimeout（Next 默认 30 秒会掐断整卷批改）"
    proxy_ms = int(m.group(1).replace("_", ""))
    api = _read_root(os.path.join("frontend", "src", "lib", "api.ts"))
    api_m = re.search(r"batch-review[\s\S]{0,200}?timeoutMs\s*:\s*([\d_]+)", api)
    assert api_m, "api.ts 里应有整卷批改的客户端超时"
    client_ms = int(api_m.group(1).replace("_", ""))
    assert proxy_ms >= client_ms, (
        f"Next 代理超时 {proxy_ms}ms 小于整卷批改客户端超时 {client_ms}ms："
        "100 题批改会在 30 秒被代理掐断（前端收到 500、后端留下占用位）"
    )


def test_nginx_body_limit_covers_total():
    """nginx server 级请求体上限同样必须覆盖总量闸 + 边界开销。"""
    conf = _read_root(os.path.join("ops", "nginx-baomi.conf"))
    server_vals = re.findall(r"client_max_body_size\s+(\d+)m\s*;", conf)
    assert server_vals, "nginx 模板必须有 client_max_body_size"
    # 第一处是 server 级（后面 forum 10m / avatar 6m 在各自 location）
    assert int(server_vals[0]) >= config.UPLOAD_TOTAL_MB + 10, (
        f"nginx server 级 {server_vals[0]}m 覆盖不住总量 {config.UPLOAD_TOTAL_MB}MB 上传"
    )
    # 头像/论坛配图仍各自压住（10m / 6m），不能被顺手放大 —— 这是攻击面收敛
    assert "10" in server_vals and "6" in server_vals, (
        "forum/avatar 的 location 级小上限必须保留，作为攻击面收敛"
    )
