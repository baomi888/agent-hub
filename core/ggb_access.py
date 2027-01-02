"""GeoGebra 画板使用权限的统一判定（同步版）。

为什么抽成 core 模块
--------------------
`api/ggb.py::evaluate_ggb_access` 是 async 接口层（配合 asyncio.to_thread），
但 `agent/tools.py::ggb_draw` 是**同步**工具（LangChain 在 executor 线程里跑），
两边必须用同一套规则，否则会出现"工具说可以、接口又拦下"的矛盾体验。
把判定逻辑收敛到这里，接口层和工具层各取所需：

  - api/ggb.py        ：`await asyncio.to_thread(ggb_access.evaluate, uid)`
  - agent/tools.py    ：直接同步调用（工具本来就在 executor 线程里）

规则与 api/ggb.py 原实现逐条一致（管理员 > 开放窗口 > 有效 VIP > 注册试用），
判定顺序就是成本顺序：便宜的检查放前面，DB 查询放最后。
"""

from __future__ import annotations

import datetime as dt
import logging
import time

from core import account, config, event_assets

logger = logging.getLogger(__name__)


def in_open_window(today: dt.date | None = None) -> bool:
    """期末周等全员开放窗口（按本地自然日判断，含首尾当天）。任一端未填则不生效。"""
    start_raw = (config.GGB_OPEN_START or "").strip()
    end_raw = (config.GGB_OPEN_END or "").strip()
    if not start_raw or not end_raw:
        return False
    try:
        start = dt.date.fromisoformat(start_raw)
        end = dt.date.fromisoformat(end_raw)
    except ValueError:
        return False
    if start > end:
        return False
    d = today or dt.date.today()
    return start <= d <= end


def evaluate(uid: str) -> dict:
    """判定用户能否使用画板。返回 allowed / reason / trial_remaining_sec / vip_until。

    任何附加表（VIP / users）查询失败都按"无该权益"处理——
    权限判定宁可保守，也不能因为一张附属表异常拖垮主流程。
    """
    now = int(time.time())
    if uid in (config.ADMIN_UIDS or []):
        return {"allowed": True, "reason": "admin", "trial_remaining_sec": 0, "vip_until": 0}

    if in_open_window():
        return {"allowed": True, "reason": "open_window", "trial_remaining_sec": 0, "vip_until": 0}

    vip_ts = 0
    try:
        vip_ts = int(event_assets.vip_until(uid))
    except Exception:  # noqa: BLE001 —— VIP 附加表异常按非 VIP 处理
        logger.debug("ggb_access: vip_until 查询失败 uid=%s", uid, exc_info=True)
        vip_ts = 0
    if vip_ts > now:
        return {"allowed": True, "reason": "vip", "trial_remaining_sec": 0, "vip_until": vip_ts}

    trial_remaining = 0
    if config.GGB_TRIAL_DAYS > 0:
        try:
            user = account.get_user(uid)
        except Exception:  # noqa: BLE001 —— users 表异常同样按无权益处理
            logger.debug("ggb_access: get_user 失败 uid=%s", uid, exc_info=True)
            user = None
        created = int((user or {}).get("created_at") or 0)
        if created > 0:
            remaining = int(created + config.GGB_TRIAL_DAYS * 86400 - now)
            if remaining > 0:
                trial_remaining = remaining
    if trial_remaining > 0:
        return {
            "allowed": True,
            "reason": "trial",
            "trial_remaining_sec": trial_remaining,
            "vip_until": 0,
        }

    return {"allowed": False, "reason": "vip_required", "trial_remaining_sec": 0, "vip_until": 0}
