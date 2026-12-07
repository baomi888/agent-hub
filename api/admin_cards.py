"""S1 发卡后台（仅管理员）。

主人要求：管理员登录后直接在网页上给人发身份牌 / VIP 卡 / 重置卡，
不用敲命令，也不用先知道对方 uid。

安全边界（和 api/admin.py 同一套规矩）：
  1. router 挂 `Depends(get_current_user)` → 未登录 401
  2. 函数内 `_require_admin` → 登录但非管理员一律 **404**
     （伪装成接口不存在，不暴露"这里有个管理后台"）

接口：
  GET  /api/admin/cards/users?q=xxx   按名字搜人，返回 uid + 登录名 + 昵称
  POST /api/admin/cards/grant         发卡
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core import event_assets
from core import quota as quota_mod

router = APIRouter(dependencies=[Depends(get_current_user)])

# 后台**可发**的身份牌。和前端 BADGE_CARDS 的展示列表不同：
#   · orange「橙子」是定制牌，**故意不在这里** —— 主人要求后台不能给别人发橙子。
#     要发只能走命令行 tools/event_award.py --badge orange（留痕、只有本机能跑）。
#   · 后端是真正的闸门，前端把选项去掉只是不给人按，接口这里也必须拒。
_VALID_BADGES = {"gold", "silver", "green", "zhi", "admin"}


def _db() -> str:
    from core import session as _session
    return _session._db_path()


def _q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    con = sqlite3.connect(f"file:{_db()}?mode=ro", uri=True, timeout=5)
    try:
        con.row_factory = sqlite3.Row
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def _require_admin(uid: str) -> None:
    """登录但不是管理员 → 404（不是 403，避免暴露这个后台的存在）。"""
    if not quota_mod._is_admin(uid):
        raise HTTPException(status_code=404, detail="Not Found")


class GrantIn(BaseModel):
    uid: str = Field(..., min_length=1)
    username: str = ""          # 可选；给了就和 uid 做一致性校验
    badge: str = ""             # gold/silver/green/zhi/admin/orange，空=不发
    vip_days: int = Field(0, ge=0, le=3650)
    reset_cards: int = Field(0, ge=0, le=99)


@router.get("/users")
def list_users(
    q: str = Query("", description="按登录名或昵称搜索，空=列前 50 个"),
    limit: int = Query(50, ge=1, le=1000),
    uid: str = Depends(get_current_user),
) -> dict:
    """搜人。返回 uid + 登录名 + 昵称 + 头像，供管理员核对后发卡。"""
    _require_admin(uid)
    kw = (q or "").strip()
    if kw:
        rows = _q(
            "SELECT id, username, nickname, avatar FROM users"
            " WHERE username LIKE ? OR nickname LIKE ?"
            " ORDER BY username LIMIT ?",
            (f"%{kw}%", f"%{kw}%", limit))
    else:
        rows = _q(
            "SELECT id, username, nickname, avatar FROM users"
            " ORDER BY username LIMIT ?", (limit,))
    return {
        "users": [
            {
                "uid": r["id"],
                "username": (r["username"] or "").strip(),
                "nickname": (r["nickname"] or "").strip(),
                "avatar": (r["avatar"] or "").strip(),
            }
            for r in rows
        ]
    }


@router.post("/grant")
def grant(body: GrantIn, uid: str = Depends(get_current_user)) -> dict:
    """发卡。先校验身份再动手，任何一步不对都不写库。"""
    _require_admin(uid)

    rows = _q("SELECT id, username FROM users WHERE id=?", (body.uid,))
    if not rows:
        raise HTTPException(status_code=404, detail="该用户不存在")

    real_name = (rows[0]["username"] or "").strip()
    # 传了用户名就必须和 uid 对得上，防止手滑发错人
    if body.username and body.username != real_name:
        raise HTTPException(
            status_code=400,
            detail=f"用户名和 uid 对不上：该 uid 属于「{real_name}」")

    badge = (body.badge or "").strip()
    if badge and badge not in _VALID_BADGES:
        raise HTTPException(status_code=400, detail=f"未知身份牌：{badge}")

    done: list[str] = []
    try:
        if body.vip_days > 0:
            event_assets.grant_vip(body.uid, days=body.vip_days, source="admin_ui")
            done.append(f"VIP {body.vip_days} 天")
        if body.reset_cards > 0:
            event_assets.grant_reset_card(
                body.uid, source="admin_ui", count=body.reset_cards)
            done.append(f"重置卡 {body.reset_cards} 张")
        if badge:
            event_assets.grant_badge(body.uid, code=badge, event_code="S1")
            done.append(f"身份牌 {badge}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"发放失败：{e}") from e

    return {
        "ok": True,
        "uid": body.uid,
        "username": real_name,
        "granted": done,
    }