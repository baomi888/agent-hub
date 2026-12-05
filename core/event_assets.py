"""S1 激励计划 · 权益资产（VIP 卡 / 重置卡 / 身份牌）

★ 核心设计意图 —— 「先发后用」

主人明确要求：权益卡发到手不能自动开始计时，要让用户自己决定什么时候启用。
材料原文里 `vip_grant.starts_at` / `ends_at` 是 NOT NULL —— 那样一发就落定时间，
做不到「留着以后用」。这里是**对材料的有意偏离**，并且用测试锁死：

    tests/test_event_assets.py::TestMigration::test_vip_grant_allows_null_times

三张资产的生命周期：

    VIP 卡     idle ──启用──> active ──到期──> expired
               └ 永久可启用，不设失效

    重置卡     未 used_at ──使用──> used_at 有值
               └ 永久保留，一张一行，可对账

    身份牌     granted_at 永久，无 revoked_at（这期规则就是永不回收）
               佩戴唯一：user_wear 表只允许一条

设计约束（来自项目约定）：
  - 主库是 data/sessions.db，路径不写死，用 _db_path() 每次读
  - 表迁移懒执行、幂等
  - 归属校验失败抛 NotOwner（API 层转 404，不是 403）
"""
from __future__ import annotations

import sqlite3
import time
from typing import Any

# ------------------------------------------------------------------
# 路径：不写死，测试可 monkeypatch
# ------------------------------------------------------------------

_db_path_override: str | None = None


def _db_path() -> str:
    if _db_path_override:
        return _db_path_override
    # 直接复用主库的路径函数 —— 不自己拼路径。
    # 好处：AGENT_HUB_DB 之类的测试缝、PROJECT_ROOT 变更都自动跟着走，
    # 不会出现「权益写到另一个库」这种最坏情况。
    from core import session as _session
    return _session._db_path()


def _now() -> int:
    """当前时间戳。测试可 monkeypatch 来模拟过期。"""
    return int(time.time())


# ------------------------------------------------------------------
# 异常
# ------------------------------------------------------------------

class EventAssetError(Exception):
    """激励资产操作失败的基类。"""


class NotOwner(EventAssetError):
    """不是这张卡/牌的主人 —— API 层应转 404。"""


class AlreadyActive(EventAssetError):
    """已有一张在生效中，或这张已经启用过了。"""


class NoCardLeft(EventAssetError):
    """没有可用的重置卡了。"""


# ------------------------------------------------------------------
# 连接与建表
# ------------------------------------------------------------------

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_db_path(), timeout=5)
    c.row_factory = sqlite3.Row
    return c


def _q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    """查询小工具（测试也用它读原始行）。"""
    with _conn() as c:
        return list(c.execute(sql, params))


def _x(sql: str, params: tuple = ()) -> None:
    with _conn() as c:
        c.execute(sql, params)


_SCHEMA = """
-- VIP 权益：status 区分「未启用 / 生效中 / 已过期」
-- starts_at、ends_at 可为空 —— 未启用时就是空，这是「先发后用」的关键
CREATE TABLE IF NOT EXISTS vip_grant (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL,
    days       INTEGER NOT NULL,
    source     TEXT NOT NULL,             -- 'event_s1' | 'manual'
    status     TEXT NOT NULL DEFAULT 'idle',   -- idle | active | expired
    starts_at  INTEGER,                   -- 启用时填
    ends_at    INTEGER,                   -- 启用时算好
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vip_user ON vip_grant(user_id, status);

-- 重置卡：一张一行，便于追溯发放来源与使用日期
CREATE TABLE IF NOT EXISTS reset_card (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    TEXT NOT NULL,
    source     TEXT NOT NULL,
    granted_at INTEGER NOT NULL,
    used_at    INTEGER,                   -- NULL = 还没用，可一直留着
    used_day   TEXT                       -- 使用当天的 day_key，对账用
);
CREATE INDEX IF NOT EXISTS idx_card_user ON reset_card(user_id, used_at);

-- 身份牌：永久，没有 revoked_at
CREATE TABLE IF NOT EXISTS user_badge (
    user_id    TEXT NOT NULL,
    code       TEXT NOT NULL,             -- gold|silver|green|zhi|admin|orange
    event_code TEXT NOT NULL,
    granted_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, code)
);

-- 佩戴：唯一约束保证「不允许同时佩戴」
CREATE TABLE IF NOT EXISTS user_wear (
    user_id TEXT PRIMARY KEY,
    code    TEXT NOT NULL,
    at      INTEGER NOT NULL
);
"""


def ensure_tables() -> None:
    """建表，幂等。按项目惯例走懒执行。"""
    with _conn() as c:
        c.executescript(_SCHEMA)


# ==================================================================
# VIP
# ==================================================================

def grant_vip(user_id: str, days: int, source: str = "event_s1") -> int:
    """发一张 VIP 卡。**不开始计时**，状态是 idle。"""
    ensure_tables()
    now = _now()
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO vip_grant(user_id, days, source, status, starts_at, ends_at, created_at)"
            " VALUES(?,?,?,?,NULL,NULL,?)",
            (user_id, days, source, "idle", now))
        return int(cur.lastrowid)


def list_vip(user_id: str) -> list[dict[str, Any]]:
    """该用户所有 VIP 卡，包括未启用的。"""
    ensure_tables()
    rows = _q("SELECT * FROM vip_grant WHERE user_id=? ORDER BY id", (user_id,))
    return [dict(r) for r in rows]


def activate_vip(user_id: str, grant_id: int) -> dict[str, Any]:
    """启用一张 VIP 卡：从此刻起算 days 天。

    拒绝的两种情况：
      1. 这张卡不是自己的 / 不存在        -> NotOwner
      2. 这张已启用，或已有另一张生效中    -> AlreadyActive（不允许叠加）
    """
    ensure_tables()
    now = _now()

    row = _q("SELECT * FROM vip_grant WHERE id=?", (grant_id,))
    if not row:
        raise NotOwner("卡不存在")
    g = dict(row[0])
    if g["user_id"] != user_id:
        raise NotOwner("不是你的卡")

    if g["status"] == "active":
        # 顺带做到期判定，避免"其实早过期了但状态没更新"
        if g["ends_at"] and g["ends_at"] <= now:
            _x("UPDATE vip_grant SET status='expired' WHERE id=?", (grant_id,))
        else:
            raise AlreadyActive("这张卡已经启用过了")

    # 有没有另一张在生效中（不允许叠加）
    actives = _q(
        "SELECT * FROM vip_grant WHERE user_id=? AND status='active' AND id<>?",
        (user_id, grant_id))
    for a in actives:
        if a["ends_at"] and a["ends_at"] > now:
            raise AlreadyActive("已有一张 VIP 在生效中，等它到期再启用")
        _x("UPDATE vip_grant SET status='expired' WHERE id=?", (a["id"],))

    ends = now + int(g["days"]) * 86400
    _x("UPDATE vip_grant SET status='active', starts_at=?, ends_at=? WHERE id=?",
       (now, ends, grant_id))
    # ★ 必须清缓存：vip_until() 有 60s 缓存，
    # 启用前若查过（缓存了 0），启用后 60 秒内还会读到 0，配额不会放开。
    # 这个 bug 是真测试抓出来的（TestQuotaShortCircuit::test_vip_not_limited）。
    _VIP_CACHE.pop(user_id, None)
    return dict(_q("SELECT * FROM vip_grant WHERE id=?", (grant_id,))[0])


def vip_until(user_id: str) -> int:
    """VIP 到期时间戳；没有生效中的返回 0。

    带 60s 进程内缓存 —— quota 会在每次提问时调用它。

    ★ 缓存的两个坑（真测试抓出来的）：
      1. 启用后必须清缓存，否则 60 秒内仍读旧的 0
      2. 缓存的值本身要按当前时间重新判活：命中缓存值为 T 时，
         若 T 已过期就当 0，不能把过期结果继续吐回去
    """
    ensure_tables()
    now = _now()
    cached = _VIP_CACHE.get(user_id)
    if cached is not None and now - cached[1] < 60:
        # 缓存值也要判活：过期了就别信它
        return cached[0] if cached[0] > now else 0

    rows = _q(
        "SELECT ends_at FROM vip_grant WHERE user_id=? AND status='active'"
        " ORDER BY ends_at DESC LIMIT 1", (user_id,))
    val = 0
    if rows and rows[0]["ends_at"] and rows[0]["ends_at"] > now:
        val = int(rows[0]["ends_at"])
    _VIP_CACHE[user_id] = (val, now)
    return val


_VIP_CACHE: dict[str, tuple[int, int]] = {}


def _cache_clear(user_id: str | None = None) -> None:
    """清 VIP 缓存。user_id 为 None 时全清（测试用）。"""
    if user_id is None:
        _VIP_CACHE.clear()
    else:
        _VIP_CACHE.pop(user_id, None)


def should_bypass_quota(user_id: str) -> bool:
    """VIP 生效期内，配额判定应放行。

    ★ 注意：**有卡 ≠ 有权益**。发了但没启用，这里必须返回 False。
    """
    return vip_until(user_id) > _now()


# ==================================================================
# 重置卡
# ==================================================================

def grant_reset_card(user_id: str, source: str = "event_s1", count: int = 1) -> int:
    """发 N 张重置卡 = N 行。返回发放后的总持有数。"""
    ensure_tables()
    now = _now()
    with _conn() as c:
        for _ in range(max(0, int(count))):
            c.execute(
                "INSERT INTO reset_card(user_id, source, granted_at, used_at, used_day)"
                " VALUES(?,?,?,NULL,NULL)", (user_id, source, now))
    return count_reset_cards(user_id)


def count_reset_cards(user_id: str) -> int:
    """还没用掉的重置卡数量。"""
    ensure_tables()
    row = _q("SELECT COUNT(*) AS n FROM reset_card WHERE user_id=? AND used_at IS NULL",
             (user_id,))
    return int(row[0]["n"])


def use_reset_card(user_id: str, day_key: str | None = None) -> int:
    """用掉一张重置卡，把当天额度补满，返回剩余数量。

    ★★ 2026-12-05 修的真 bug：这个函数原来**只把卡标记成 used_at，
      根本没有去清配额**。实测「造 5 次用量 → 用卡 → 用量还是 5」，
      卡被扣了、权益没给。
      现在：先扣卡（条件更新防并发），再调 core.quota.reset_all_today()
      把当天所有类别清零；清零失败就把卡退回去，绝不让用户白丢卡。

    优先用最早发的那张（FIFO），便于对账。
    """
    ensure_tables()
    now = _now()
    day = day_key or time.strftime("%Y-%m-%d", time.localtime(now))

    rows = _q("SELECT id FROM reset_card WHERE user_id=? AND used_at IS NULL"
              " ORDER BY id LIMIT 1", (user_id,))
    if not rows:
        raise NoCardLeft("没有可用的重置卡")

    # 条件更新：只有仍是「未使用」才扣得动，防两个请求同时消耗同一张
    with _conn() as c:
        cur = c.execute(
            "UPDATE reset_card SET used_at=?, used_day=? WHERE id=? AND used_at IS NULL",
            (now, day, rows[0]["id"]))
        if not cur.rowcount:
            raise NoCardLeft("没有可用的重置卡")

    try:
        from core import quota as _quota
        _quota.reset_all_today(user_id)
    except Exception:
        # 清零失败 → 把卡退回去，不能让用户白丢一张
        try:
            with _conn() as c:
                c.execute(
                    "UPDATE reset_card SET used_at=NULL, used_day=NULL WHERE id=?",
                    (rows[0]["id"],))
        except Exception:
            pass
        raise

    return count_reset_cards(user_id)


# ==================================================================
# 身份牌
# ==================================================================

def grant_badge(user_id: str, code: str, event_code: str = "S1") -> None:
    """发牌。同一块牌重复发不会产生两块（主键冲突忽略）。"""
    ensure_tables()
    now = _now()
    with _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO user_badge(user_id, code, event_code, granted_at)"
            " VALUES(?,?,?,?)", (user_id, code, event_code, now))


def list_badges(user_id: str) -> list[dict[str, Any]]:
    ensure_tables()
    return [dict(r) for r in
            _q("SELECT * FROM user_badge WHERE user_id=? ORDER BY granted_at", (user_id,))]


def wear_badge(user_id: str, code: str | None) -> None:
    """佩戴一块牌；传 None 表示取下。

    ★ 不允许同时佩戴：user_wear 用 user_id 做主键，
      换戴时 REPLACE，天然只能有一条。
    """
    ensure_tables()
    now = _now()
    if code is None:
        _x("DELETE FROM user_wear WHERE user_id=?", (user_id,))
        return

    owned = [b["code"] for b in list_badges(user_id)]
    if code not in owned:
        raise NotOwner("你没有这块牌")

    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO user_wear(user_id, code, at) VALUES(?,?,?)",
                  (user_id, code, now))


def wearing(user_id: str) -> str | None:
    """当前佩戴的牌 code；没戴返回 None。"""
    ensure_tables()
    rows = _q("SELECT code FROM user_wear WHERE user_id=?", (user_id,))
    return rows[0]["code"] if rows else None

def uids_or_empty(user_ids: list[str] | None) -> list[str]:
    """清洗 uid 列表：去空、去重、保序。"""
    seen: set[str] = set()
    out: list[str] = []
    for u in user_ids or []:
        u = (u or "").strip()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def wearing_many(user_ids: list[str]) -> dict[str, str]:
    """批量查「这批人各戴着哪块牌」，给论坛/知识库列表用。

    列表页一屏二十来个作者，逐个查就是 N+1。这里一次 IN 查完。

    ★ 只返回戴了牌的人，没戴的**不出现在结果里** ——
      调用方用 .get(uid, "") 取值，少一层 None 判断。
    """
    ids = uids_or_empty(user_ids)
    if not ids:
        return {}
    ensure_tables()
    # SQLite 默认变量上限 999，分批稳妥一些
    out: dict[str, str] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ",".join("?" * len(part))
        for r in _q(f"SELECT user_id, code FROM user_wear WHERE user_id IN ({marks})",
                    tuple(part)):
            out[r["user_id"]] = r["code"]
    return out
