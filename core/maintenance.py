"""全站「系统维护中」开关。

设计取舍（2026-12-01）：
  · 状态放在**运行时标记文件**里，不放数据库、不放环境变量、不放前端常量。
    - 不放数据库：维护窗口里后端可能正在重启，读库要连 chroma/SQLite，慢且脆；
      一个几百字节的文件才是最不可能失败的信号源。
    - 不放环境变量：改环境变量必须重启 uvicorn 才生效，等于为了开维护先重启一次
      后端；而重启本身就是要维护的内容，顺序就死了。
    - 不放前端常量：每次维护都要发版，跟"部署时自动维护"直接矛盾。
  · 路径写成函数、每次调用再读配置 —— 项目里已有 `VOCAB_DIR` 在 import 时算死、
    测试改 DATA_DIR 后仍读旧路径的坑（见 AGENTS.md §4）。
  · 任何读文件异常都当作「不在维护」，绝不因为一个标记文件损坏把全站锁死。
"""

from __future__ import annotations

import datetime
import os

from core import config

DEFAULT_MESSAGE = "系统正在维护中，我们正在更新服务，请稍后再试。"


def flag_path() -> str:
    """维护标记文件路径。可用 MAINTENANCE_FLAG 环境变量覆盖（部署/测试用）。"""
    return os.getenv(
        "MAINTENANCE_FLAG",
        os.path.join(config.DATA_DIR, "maintenance.flag"),
    )


def status() -> dict:
    """读取当前维护状态。返回结构固定，前端不需要猜字段是否存在。

    文件内容的**第一行**作为展示文案（最多 200 字），空文件用默认文案。
    `since` 取文件 mtime，前端可用来显示"从几点开始"，但不允许它驱动任何逻辑。
    """
    path = flag_path()
    try:
        if not os.path.isfile(path):
            return {"maintenance": False, "message": "", "since": None}

        with open(path, encoding="utf-8") as fh:
            raw = fh.read(500).strip()
        message = raw.splitlines()[0].strip()[:200] if raw else DEFAULT_MESSAGE

        ts = os.path.getmtime(path)
        since = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
        return {"maintenance": True, "message": message, "since": since}
    except (OSError, UnicodeError, ValueError):
        # 标记文件坏掉/读不到：宁可不弹，也不能把用户锁在维护页外面
        return {"maintenance": False, "message": "", "since": None}
