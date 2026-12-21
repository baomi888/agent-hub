"""手机底部导航的账号级偏好（中间两格自定义，2026-12-21）。

为什么单独一张表，而不塞进 `user_prefs`（sediment_store）：
那张表的列是写死的两个布尔开关，加列要迁移；而导航偏好是"两个可空的 href"，
生命周期和自动沉淀完全不同。独立表不碰任何既有模块，回滚也只是停用这张表。

没行 = 用 lib/nav.ts 的默认值（第 2 格论坛、第 3 格打卡），**不给每个用户插行** ——
默认值只有一处定义（前端 NAV 的 mobileTab），后端只存"用户改成了什么"。

★ 白名单为什么在后端也有：前端校验只是体验，接口是公网可达的。不校验的话，
  一个越权的 href（比如 desktopOnly 的 /flow、adminOnly 的 /dashboard）
  会被写进偏好，在别人的手机上出现一个窄屏根本用不了的入口。
  两边一致性由 tests/test_nav_prefs.py 解析 nav.ts 守卫。
"""

from __future__ import annotations

import sqlite3
import time

# 已确保建表的库路径集合（测试会在同一进程反复切库，布尔量会在第二次失效）。
_READY: set[str] = set()

# 可放进中间两格的 href。排除：
#   · "/"           —— 第 1 格固定「对话」，用户不能换掉
#   · desktopOnly   —— /cet /flow 窄屏做不了
#   · adminOnly     —— /dashboard /feedback /admin-cards 不该出现在普通用户手机上
ALLOWED_SLOT_HREFS = frozenset(
    {
        "/knowledge",
        "/library",
        "/forum",
        "/reminders",
        "/delegate",
        "/report",
        "/checkin",
        "/tools",
        "/settings",
        "/me/assets",
    }
)


class NavPrefsInvalid(ValueError):
    """偏好内容不合法（未知 href / 两格重复）。端点统一转 400。"""


def _db_path() -> str:
    from core import session as store

    return store._db_path()  # noqa: SLF001


def _conn() -> sqlite3.Connection:
    from core import session as store

    return store._get_conn()  # noqa: SLF001


def ensure() -> None:
    path = _db_path()
    if path in _READY:
        return
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS console_nav_prefs (
                owner_id  TEXT PRIMARY KEY,
                slot2     TEXT,
                slot3     TEXT,
                updated_at INTEGER NOT NULL
            );
            """
        )
    _READY.add(path)


def _norm(value, field: str) -> str | None:
    """None = 恢复该格默认；其余必须是白名单内的路径。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text not in ALLOWED_SLOT_HREFS:
        raise NavPrefsInvalid(f"{field} 不是可自定义的入口")
    return text


def get_prefs(owner: str) -> dict:
    """读偏好。没有行时两格都是 None（= 前端默认：论坛 / 打卡）。"""
    if not owner:
        return {"slot2": None, "slot3": None}
    ensure()
    with _conn() as conn:
        row = conn.execute(
            "SELECT slot2, slot3 FROM console_nav_prefs WHERE owner_id = ?", (owner,)
        ).fetchone()
    if row is None:
        return {"slot2": None, "slot3": None}
    return {"slot2": row[0] or None, "slot3": row[1] or None}


def set_prefs(owner: str, slot2, slot3) -> dict:
    """整组写入（两格一起传，避免"改一格把另一格清空"）。

    None 表示那一格恢复默认；两格都 None 时直接删行，账号回到未设置状态。
    """
    if not owner:
        raise NavPrefsInvalid("未登录，无法保存导航偏好")
    s2, s3 = _norm(slot2, "第二格"), _norm(slot3, "第三格")
    if s2 and s2 == s3:
        raise NavPrefsInvalid("两格不能是同一个入口")
    ensure()
    with _conn() as conn:
        if s2 is None and s3 is None:
            conn.execute("DELETE FROM console_nav_prefs WHERE owner_id = ?", (owner,))
        else:
            conn.execute(
                "INSERT INTO console_nav_prefs (owner_id, slot2, slot3, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(owner_id) DO UPDATE SET "
                "slot2 = excluded.slot2, slot3 = excluded.slot3, "
                "updated_at = excluded.updated_at",
                (owner, s2, s3, int(time.time())),
            )
    return get_prefs(owner)
