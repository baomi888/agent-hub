"""Nginx 请求体上限必须与后端上传闸对齐（2026-12-16）。

事故背景：聊天附件单文件从 20MB 放宽到 100MB 后，Nginx server 级
`client_max_body_size` 仍是 100m —— 100MB 文件加上 multipart 边界就会先被
Nginx 用 413 拒掉，请求根本到不了 FastAPI，用户只看到"上传失败"。

口径对齐：
  · 聊天单文件 100MB（api/chat.py MAX_CHAT_UPLOAD_MB）
  · 资料库单文件 100MB（api/kb.py MAX_UPLOAD_MB）
  · 资料库一次总量 200MB
  ⇒ Nginx server 级给 210m（200MB + 边界余量）；
    头像 6m / 论坛配图 10m 在各自 location 里单独压住，不受影响。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NGINX = ROOT / "ops" / "nginx-baomi.conf"
CHAT = ROOT / "api" / "chat.py"
KB = ROOT / "api" / "kb.py"


def _strip_comments(s: str) -> str:
    return re.sub(r"#.*", "", s)


def _server_body_limit(conf: str) -> str:
    """取 server 级（不在任何 location 里）的 client_max_body_size。"""
    body = _strip_comments(conf)
    # server 级那条出现在第一个 location 之前
    before_locations = body.split("location ", 1)[0]
    m = re.search(r"client_max_body_size\s+(\d+[mk])", before_locations)
    assert m, "server 级没有 client_max_body_size"
    return m.group(1)


def test_server_body_limit_covers_200mb_batch_plus_multipart():
    limit = _server_body_limit(NGINX.read_text(encoding="utf-8"))
    assert limit.endswith("m")
    assert int(limit[:-1]) >= 210, (
        f"Nginx server 级请求体上限 {limit} 不足以容纳 200MB 资料批量 + multipart 边界"
    )


def test_backend_upload_caps_match_the_nginx_story():
    chat = CHAT.read_text(encoding="utf-8")
    kb = KB.read_text(encoding="utf-8")
    assert "MAX_CHAT_UPLOAD_MB = 100" in chat, "聊天单文件上限应已放宽到 100MB"
    assert "MAX_UPLOAD_MB = 100" in kb, "资料库单文件上限应为 100MB"


def test_small_upload_locations_stay_capped():
    """头像/论坛配图必须在各自 location 里压住，不能被 server 级 210m 放开。"""
    conf = _strip_comments(NGINX.read_text(encoding="utf-8"))
    avatar = re.search(r"location = /api/auth/avatar\s*\{([^}]*)\}", conf)
    forum = re.search(r"location = /api/forum/upload\s*\{([^}]*)\}", conf)
    assert avatar and "client_max_body_size 6m" in avatar.group(1), "头像入口要单独压到 6m"
    assert forum and "client_max_body_size 10m" in forum.group(1), "论坛配图入口要单独压到 10m"
