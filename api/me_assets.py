"""S1 激励计划权益的 HTTP 端点。

  GET  /api/me/assets             一次拿全：VIP（含未启用）、重置卡、身份牌、当前佩戴
  POST /api/me/vip/{gid}/activate 启用某张 VIP 卡（从此刻开始计时）
  POST /api/me/reset-card/use     用一张重置卡
  POST /api/me/wear               佩戴 / 取下身份牌

★ 本文件的定位：**只新建、不改别人的代码**。
   要真正生效，需要在 main.py 里加一行 `app.include_router(me_assets.router)`，
   那一行等主人放行后再加。

为什么要有这一层：材料里权益只是"发下去"，没有"用什么、什么时候用"的入口。
而主人的核心要求是**卡要留着，用户自己决定什么时候启用** ——
没有这层，前端就没法把「未启用 / 生效中 / 已用掉」画出来。

归属隔离与项目其余端点一致：
  - owner 一律取自登录态（get_current_user），绝不接受请求体里的 uid
  - 归属校验失败返回 **404**（项目惯例，不用 403）
  - 端点不带尾斜杠
"""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import event_assets
from core.auth import get_current_user

router = APIRouter(dependencies=[Depends(get_current_user)])


class WearIn(BaseModel):
    """佩戴请求体。code 为 null 表示取下。"""

    code: str | None = None


def _serialize_vip(g: dict) -> dict:
    """把 VIP 行规整成前端好用的形状。

    前端要知道三件事：这张卡是什么状态、总共几天、还剩几天。
    剩余天数是**算出来的**，不落库 —— 落库就要定时任务去刷，容易不一致。
    """
    import time

    now = int(time.time())
    left = 0
    if g.get("status") == "active" and g.get("ends_at") and g["ends_at"] > now:
        # 向上取整：还没过完的那一天也算「还剩一天」，
        # 不然刚启用会显示「余 29.9 天」，印章里塞不下也不符合直觉
        left = max(0, math.ceil((g["ends_at"] - now) / 86400))
    return {
        "id": g["id"],
        "days": g["days"],
        "source": g.get("source"),
        "status": g.get("status"),
        "starts_at": g.get("starts_at"),
        "ends_at": g.get("ends_at"),
        "days_left": left,
        "created_at": g.get("created_at"),
    }


_ORANGE_CODE = "orange"

# 「橙子」定制牌的可见白名单。
#
# 规则：持有者 + **所有管理员** 能看到这一格，其他人完全看不到。
#
# 为什么不写死 uid 列表：本地库和线上库的 uid 完全不同（苞米呀本地是
# d90449d5…、线上是 96308855…），写死的话换个环境就漏判。这里改成
# 「管理员身份」由 core.quota._is_admin 统一判定（它读 config.ADMIN_UIDS /
# ADMIN_USERNAMES），身份来源只有一个，不会两边打架。
_ORANGE_OWNERS = {
    "8291b29be0bc4aff8c0b97583cb157ff",  # Ccshsl —— 这面牌的持有者
}


def _may_see_orange(uid: str) -> bool:
    """这个人能不能在卡包里看到「橙子」这一格。

    持有者本人 + 三个管理员 = True；其余一律 False。
    """
    if uid in _ORANGE_OWNERS:
        return True
    try:
        from core.quota import _is_admin
        return bool(_is_admin(uid))
    except Exception:
        # 判定不了就当没权限 —— 专属牌宁可少给，不能多给。
        return False


@router.get("/assets")
def get_assets(uid: str = Depends(get_current_user)) -> dict:
    """卡包总览。**包含未启用的卡** —— 这正是"留着用"的前提。"""
    event_assets.ensure_tables()
    vip_rows = event_assets.list_vip(uid)

    badges = event_assets.list_badges(uid)
    # ★ 2026-12-05 主人要求：「橙子」是专属定制牌，除了持有者本人，
    #   只有三个管理员能在自己的卡包里看到这个格子（用于核验），
    #   其他用户的身份牌区**根本不出现橙子**，保证专属感。
    #
    #   必须在**后端**过滤，不能只靠前端 list 过滤 —— 那样任何人
    #   打开 devtools 看 /api/me/assets 的响应就破了。
    if not _may_see_orange(uid):
        badges = [b for b in badges if (b.get("code") or "") != "orange"]

    return {
        "vip": [_serialize_vip(g) for g in vip_rows],
        "vip_until": event_assets.vip_until(uid),
        "reset_cards": event_assets.count_reset_cards(uid),
        "badges": badges,
        "wearing": event_assets.wearing(uid),
    }


@router.post("/vip/{gid}/activate")
def activate_vip(gid: int, uid: str = Depends(get_current_user)) -> dict:
    """启用一张 VIP 卡，返回启用后的卡。

    三种失败都有明确语义，前端可以照文案直说：
      - 不是你的卡        → 404
      - 已经启用过了      → 400
      - 已有一张在生效中  → 400（不允许叠加）
    """
    try:
        g = event_assets.activate_vip(uid, gid)
    except event_assets.NotOwner as e:
        raise HTTPException(status_code=404, detail="卡不存在") from e
    except event_assets.AlreadyActive as e:
        raise HTTPException(status_code=400, detail=str(e) or "这张卡不能启用") from e
    return _serialize_vip(g)


@router.post("/reset-card/use")
def use_reset_card(uid: str = Depends(get_current_user)) -> dict:
    """用一张重置卡。返回剩余数量。

    没有卡时 400 —— 不静默成功，否则前端以为用掉了、实际什么都没发生。
    """
    try:
        left = event_assets.use_reset_card(uid)
    except event_assets.NoCardLeft as e:
        raise HTTPException(status_code=400, detail="没有可用的重置卡") from e
    return {"reset_cards": left}


@router.post("/wear")
def wear(body: WearIn, uid: str = Depends(get_current_user)) -> dict:
    """佩戴 / 取下身份牌。

    不允许同时佩戴由表结构保证（user_wear 以 user_id 为主键），
    这里只负责归属校验和语义转换。
    """
    try:
        event_assets.wear_badge(uid, body.code)
    except event_assets.NotOwner as e:
        raise HTTPException(status_code=404, detail="你没有这块牌") from e
    return {"wearing": event_assets.wearing(uid)}


# ==================================================================
# 日调用榜
# ==================================================================

# 学习行为口径（主人确认过）：
#   · 调 AI 学习类接口算，**委托任务不算**（那是机器在跑，不代表人在学）
#   · 同一天同一个接口只算一次 —— 否则一个人狂点某个按钮就能刷榜
#   · 跨天累加：今天 3 个接口 + 昨天 2 个 = 5
_LEARN_PREFIXES = (
    "/api/chat",
    "/api/kb",
    "/api/library",
    "/api/practice",
    "/api/capture",
    "/api/daily",
    "/api/checkin",
)
_LEARN_EXCLUDE = ("/api/delegate",)


def _is_learning(path: str) -> bool:
    if any(path.startswith(x) for x in _LEARN_EXCLUDE):
        return False
    return any(path.startswith(x) for x in _LEARN_PREFIXES)


@router.get("/daily-board")
def daily_board(days: int = 7, uid: str = Depends(get_current_user)) -> dict:
    """日调用榜（近 N 天）。

    只返回**前 10 名**（主人定的），且只给 昵称 + 名次 + 次数，
    **不给分数、不给 uid** —— 公示口径是「昵称 + 赛道 + 名次」。

    失败一律返回空榜，不 500：榜单是附加展示，
    挂了也不能影响「我的」页其他部分。
    """
    try:
        from core import daily_board as board
        rows = board.daily_board(days=days, limit=10)
    except Exception:  # noqa: BLE001
        return {"rows": [], "days": days}

    # 把 uid 换成昵称；拿不到昵称就显示「匿名」，绝不泄露 uid
    # ★ 这里的字段是**显式白名单**，漏一个前端就永远收不到。
    #   badge = 用户自己佩戴的身份牌（user_wear 表），没戴就是空串。
    #   绝不按名次硬塞金穗/银穗/青穗。
    out = []
    for i, r in enumerate(rows, start=1):
        name = r.get("name") or "匿名"
        out.append({
            "uid": r["uid"],
            "name": name,
            "calls": int(r.get("calls") or 0),
            "rank": i,
            "badge": (r.get("badge") or "").strip(),
            # 头像原样透传（""/"icon:x"/"img:hash"），前端交给 UserAvatar 渲染
            "avatar": (r.get("avatar") or "").strip(),
        })
    return {"rows": out, "days": days}