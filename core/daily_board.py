"""日调用榜统计（S1 激励计划）。

口径（主人确认过的）：
  · 只算**学习行为**：调 AI 学习类接口。
  · **委托任务不算** —— /api/delegate 是机器在跑，不代表人在学。
  · 同一天同一个接口只算一次 —— 否则一个人狂点某个按钮就能刷榜。
  · 跨天累加：今天 3 个 + 昨天 2 个 = 5。

为什么不在 SQL 里一把算完：去重逻辑（按 day + path）跨 SQLite 版本行为
不完全一致，先用 SQL 粗筛出候选行，去重放到 Python 里做，结果可复现。
"""
from __future__ import annotations

import sqlite3
import time


# 参与统计的学习类接口前缀
_LEARN_PREFIXES = (
    "/api/chat",
    "/api/kb",
    "/api/library",
    "/api/practice",
    "/api/capture",
    "/api/daily",
    "/api/checkin",
)

# 明确排除：委托任务是定时跑的，不是人学的
_EXCLUDE_PREFIXES = ("/api/delegate",)


def _is_learning(path: str) -> bool:
    if not path:
        return False
    if any(path.startswith(x) for x in _EXCLUDE_PREFIXES):
        return False
    return any(path.startswith(x) for x in _LEARN_PREFIXES)


def daily_board(days: int = 7, limit: int = 10) -> list[dict]:
    """近 days 天的学习活跃榜，返回 [{uid, name, calls}]，按次数降序。

    limit 默认 10 —— 主人定的规矩：**只展示前 10 名**。
    """
    from core import session as _session

    db = _session._db_path()
    since = int(time.time()) - max(1, days) * 86400

    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    except Exception:
        return []

    try:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT uid, ts, path FROM api_call_logs"
            " WHERE ts >= ? AND uid IS NOT NULL AND uid <> ''",
            (since,),
        ).fetchall()

        # 去重键：(uid, 日期, 路径) —— 同一天同一接口只算一次
        seen: set[tuple[str, str, str]] = set()
        for r in rows:
            path = (r["path"] or "").split("?")[0]
            if not _is_learning(path):
                continue
            day = time.strftime("%Y-%m-%d", time.localtime(int(r["ts"])))
            seen.add((r["uid"], day, path))

        counts: dict[str, int] = {}
        for uid, _day, _path in seen:
            counts[uid] = counts.get(uid, 0) + 1

        if not counts:
            return []

        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max(1, limit)]

        # 批量取昵称 + 头像：拿不到就留空，调用方兜底成「匿名」，绝不暴露 uid
        uids = [u for u, _ in top]
        marks = ",".join("?" * len(uids))
        names: dict[str, str] = {}
        avatars: dict[str, str] = {}
        try:
            for u in con.execute(
                f"SELECT id, username, nickname, avatar"
                f" FROM users WHERE id IN ({marks})",
                tuple(uids),
            ):
                # 论坛名 = 用户名（和 _board_authors 同口径），没有才用昵称
                names[u["id"]] = ((u["username"] or "").strip()
                                  or (u["nickname"] or "").strip() or "")
                # 头像三态："" / "icon:xxx" / "img:hash"，原样带给前端，
                # 前端统一交给 UserAvatar 渲染（和侧栏、设页同一套）
                avatars[u["id"]] = (u["avatar"] or "").strip()
        except Exception:
            pass

        # ★ 身份牌只看用户**自己戴的那块**（2026-12-05 主人明确要求）：
        #   排行前三 **不是** 金穗/银穗/青穗。那三块是 S1 比赛名次奖，
        #   由评审打分决定，和日调用榜排名毫无关系。
        #   这里只读 user_wear 表里用户主动佩戴的那一块，没戴就是空。
        badges: dict[str, str] = {}
        try:
            for w in con.execute(
                f"SELECT user_id, code FROM user_wear WHERE user_id IN ({marks})",
                tuple(uids),
            ):
                badges[w["user_id"]] = (w["code"] or "").strip()
        except Exception:
            pass

        return [
            {"uid": u, "name": names.get(u, ""), "calls": c,
             "badge": badges.get(u, ""), "avatar": avatars.get(u, "")}
            for u, c in top
        ]
    except Exception:
        return []
    finally:
        con.close()