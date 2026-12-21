"""出题跨轮识别附件正文的守卫（2026-12-21 用户反馈）。

用户在同一对话里连发几份题库，再说「出题」，AI 却回「没收到任何题目文件」。
三处叠加造成：
  1. `api/chat.py` 禁止「带附件 + 出题」，自动路由又要求 `not req.attachments`；
  2. 附件正文只拼进当轮视觉模型的提问，messages 里只存文件名/路径；
  3. `freeze_source_snapshot()` 只读历史 content，看不到文件正文。

修法是不存正文（会把消息表撑爆），出题时凭历史里的 path 从 uploads 目录
重新抽取，并与聊天共用同一条安全边界。这里钉住"能抽到 / 优先题目开头 /
目录穿越挡住 / 本轮附件不漏 / 没附件行为不变"。
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    """把聊天上传目录指到临时目录，避免测试碰真实 data/。"""
    from core import config, doc_extract

    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    root = Path(doc_extract.chat_upload_root())
    root.mkdir(parents=True, exist_ok=True)
    return root


def _file(root: Path, name: str, text: str) -> dict:
    p = root / name
    p.write_text(text, encoding="utf-8")
    return {"name": name, "path": str(p), "type": "text/plain"}


def test_history_attachment_body_enters_snapshot(upload_dir):
    practice = importlib.import_module("service.practice")
    att = _file(upload_dir, "bank.txt", "第1题：视觉暂留是什么？\n答案：画面印象未消失。")
    history = [
        {"role": "user", "content": "我发了一份题库", "attachments": [att]},
        {"role": "assistant", "content": "收到了"},
    ]
    snapshot = practice.freeze_source_snapshot(history)
    assert "【文件：bank.txt】" in snapshot
    assert "第1题：视觉暂留是什么？" in snapshot
    assert snapshot.index("【文件：bank.txt】") < snapshot.index("assistant:")


def test_current_turn_attachment_is_not_lost(upload_dir):
    """带文件直接说出题时，user 消息还没进 history，附件要单独传进来。"""
    practice = importlib.import_module("service.practice")
    att = _file(upload_dir, "now.txt", "本轮题目：请就这段材料出题。")
    snapshot = practice.freeze_source_snapshot([], extra_attachments=[att])
    assert "【本轮上传的文件】" in snapshot
    assert "本轮题目：请就这段材料出题。" in snapshot


def test_file_head_survives_long_history(upload_dir):
    """题目写在文件开头：预算紧张时不能被长闲聊挤掉。

    普通长消息沿用"保留尾部"口径（那是最近结论）；带文件的那条改为
    "文件正文拼在 content 前并从头截取"，否则题干整段会被切掉。
    """
    practice = importlib.import_module("service.practice")
    att = _file(upload_dir, "head.txt", "题干在开头：请出五道判断题。")
    history = [
        {
            "role": "user",
            "content": "闲聊" * 20000,
            "attachments": [att],
        }
    ]
    snapshot = practice.freeze_source_snapshot(history, limit=600)
    assert "题干在开头：请出五道判断题。" in snapshot, snapshot[:200]


def test_path_outside_upload_dir_is_never_read(upload_dir, tmp_path):
    """出题与聊天共用 realpath 前缀校验，目录外的文件不能进快照。"""
    from core import doc_extract

    outside = tmp_path / "secret.txt"
    outside.write_text("不该被读到的内容", encoding="utf-8")
    assert doc_extract.safe_chat_upload_path(str(outside)) is None
    practice = importlib.import_module("service.practice")
    snapshot = practice.freeze_source_snapshot(
        [{"role": "user", "content": "出题", "attachments": [{"name": "secret.txt", "path": str(outside)}]}]
    )
    assert "不该被读到的内容" not in snapshot


def test_no_attachment_keeps_the_original_snapshot_shape():
    """没附件时仍是原来的「role: content」、按时间正序、16k 上限。"""
    practice = importlib.import_module("service.practice")
    history = [
        {"role": "system", "content": "secret instructions"},
        {"role": "user", "content": "older" * 10000},
        {"role": "assistant", "content": "recent material"},
    ]
    snapshot = practice.freeze_source_snapshot(history)
    assert len(snapshot) <= 16000
    assert "secret instructions" not in snapshot
    assert "【文件：" not in snapshot
    assert snapshot.index("user:") < snapshot.index("assistant:")


def test_broken_attachment_does_not_break_generation(upload_dir):
    """坏路径降级为空串，不让一份附件把整次出题打挂。"""
    practice = importlib.import_module("service.practice")
    snapshot = practice.freeze_source_snapshot(
        [{"role": "user", "content": "考我两道题", "attachments": [{"name": "gone.txt", "path": "/no/such/file"}]}]
    )
    assert "考我两道题" in snapshot
