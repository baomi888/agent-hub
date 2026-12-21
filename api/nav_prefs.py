"""手机底部导航偏好端点（跨设备同步，2026-12-21）。

  GET /api/nav-prefs   读偏好（没设过返回两格 None，不 404）
  PUT /api/nav-prefs   整组写；传 null = 该格恢复默认

和 `/api/prefs` 一样挂在 `get_current_user` 下：未登录不落库，前端退回本机
localStorage，登录后以后端为准。
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import nav_prefs
from core.auth import get_current_user

router = APIRouter(dependencies=[Depends(get_current_user)])


class NavPrefsIn(BaseModel):
    slot2: str | None = Field(default=None, max_length=128)
    slot3: str | None = Field(default=None, max_length=128)


@router.get("")
async def read_nav_prefs(uid: str = Depends(get_current_user)) -> dict:
    return await asyncio.to_thread(nav_prefs.get_prefs, uid)


@router.put("")
async def update_nav_prefs(body: NavPrefsIn, uid: str = Depends(get_current_user)) -> dict:
    try:
        return await asyncio.to_thread(nav_prefs.set_prefs, uid, body.slot2, body.slot3)
    except nav_prefs.NavPrefsInvalid as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
