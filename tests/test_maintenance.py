"""系统维护开关的后端行为测试。

守的不是"返回结构长什么样"，而是三条真机上会翻车的性质：
  ① 标记文件存在与否驱动状态 —— 不发版就能开关；
  ② 读文件失败必须退回"不在维护"，不能把全站锁死；
  ③ 路径在调用时才算（AGENTS.md §4 的 VOCAB_DIR 坑）。
"""
from __future__ import annotations

import os
import time

import pytest

from core import config, maintenance


@pytest.fixture
def flag(tmp_path, monkeypatch):
    p = tmp_path / "maintenance.flag"
    monkeypatch.setattr(maintenance, "flag_path", lambda: str(p))
    return p


def test_no_flag_means_online(flag):
    s = maintenance.status()
    assert s["maintenance"] is False
    assert s["message"] == ""
    assert s["since"] is None


def test_flag_with_custom_message(flag):
    flag.write_text("今晚 22:00 前系统升级，请稍后回来\n补充说明会被忽略", encoding="utf-8")
    s = maintenance.status()
    assert s["maintenance"] is True
    assert s["message"] == "今晚 22:00 前系统升级，请稍后回来"
    assert s["since"], "维护起点不能为空（前端可能拿它显示 time）"


def test_empty_flag_uses_default_message(flag):
    flag.write_text("   \n", encoding="utf-8")
    s = maintenance.status()
    assert s["maintenance"] is True
    assert s["message"] == maintenance.DEFAULT_MESSAGE


def test_unreadable_flag_fails_open(flag):
    """标记文件坏掉时宁可不弹，也不能让所有用户卡在维护页。"""
    flag.mkdir()  # 目录不是文件，os.path.isfile 为 False
    assert maintenance.status()["maintenance"] is False

    # 真是个文件但打开就报错：模拟权限/编码异常
    flag.rmdir()
    flag.write_bytes(b"\xff\xfe\x00bad")
    s = maintenance.status()
    assert s["maintenance"] is False, "读文件异常时必须退回在线态"


def test_message_is_capped(flag):
    flag.write_text("维" * 500, encoding="utf-8")
    assert len(maintenance.status()["message"]) <= 200


def test_flag_path_reads_config_each_call(tmp_path, monkeypatch):
    """路径不许在 import 时算死：改了 DATA_DIR 就得跟着变。"""
    monkeypatch.delenv("MAINTENANCE_FLAG", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    assert maintenance.flag_path() == os.path.join(str(tmp_path), "maintenance.flag")


def test_flag_path_env_override(tmp_path, monkeypatch):
    custom = tmp_path / "custom.flag"
    monkeypatch.setenv("MAINTENANCE_FLAG", str(custom))
    assert maintenance.flag_path() == str(custom)


def test_since_tracks_mtime(flag):
    flag.write_text("x", encoding="utf-8")
    first = maintenance.status()["since"]
    old = time.time() - 3600
    os.utime(flag, (old, old))
    second = maintenance.status()["since"]
    assert first != second, "since 没跟着 mtime 走"


def test_http_endpoint(flag, monkeypatch):
    """直接测路由，避免只测了 status() 而路由忘了挂/带了尾斜杠。"""
    from fastapi.testclient import TestClient

    import main

    monkeypatch.delenv("MAINTENANCE_FLAG", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", str(flag.parent))
    with TestClient(main.app) as cli:
        r = cli.get("/api/maintenance")
        assert r.status_code == 200
        assert r.json()["maintenance"] is False

        flag.write_text("服务升级中", encoding="utf-8")
        r = cli.get("/api/maintenance")
        assert r.status_code == 200
        assert r.json()["maintenance"] is True
        assert r.json()["message"] == "服务升级中"
