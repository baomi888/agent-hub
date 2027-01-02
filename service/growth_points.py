"""冷启动积分奖励。所有奖励沿用原积分流水和唯一约束。"""

import hashlib
import logging
import os
import sqlite3

from core import session
from core.quota import day_key
from service import invite_points, points
from service.recruit_spaces import require, transaction

ROUNDS_REQUIRED = 5
log = logging.getLogger(__name__)


def _open():
    return points.growth_enabled() and os.getenv("POINTS_PAUSED") != "1"


def _award(db, owner, kind, day=""):
    key = f"{owner}:{day}"
    return points.record(db, "growth-system", "", owner, kind, key, key)


def welcome(owner):
    if _open():
        try:
            with transaction(True) as db:
                _award(db, owner, "welcome")
        except sqlite3.Error:
            # 积分异常不影响登录，下次登录会重试。
            log.exception("welcome points failed")


def checkin(owner):
    require(_open(), "growth_points_unavailable", 409)
    with transaction(True) as db:
        day = day_key()
        return {"day": day, **_award(db, owner, "checkin", day)}


def _rounds(db, owner, day):
    return db.execute(
        """SELECT COALESCE(MAX(rounds), 0) FROM (
            SELECT COUNT(*) AS rounds FROM growth_kb_turns WHERE user_id=? AND day=? GROUP BY kb_id
        )""",
        (owner, day),
    ).fetchone()[0]


def track_turn(owner, kb_id, message_id, question):
    """只由成功定稿的知识库回答触发。重复问题和重放的消息不累计。"""
    if not _open():
        return
    normalized = "".join(question.casefold().split()).strip("。？！!?")
    if not normalized:
        return
    digest = hashlib.sha256(normalized.encode()).hexdigest()
    try:
        with transaction(True) as db:
            day = day_key()
            if _rounds(db, owner, day) >= ROUNDS_REQUIRED:
                return
            tracked = db.execute(
                """INSERT OR IGNORE INTO growth_kb_turns
                   SELECT m.id, c.owner_id, ?, ?, ? FROM messages m
                   JOIN conversations c ON c.id=m.conversation_id
                   WHERE m.id=? AND c.owner_id=? AND m.role='assistant' AND m.status=?
                     AND m.truncated=0 AND trim(m.content)<>'' AND trim(COALESCE(m.refs,''))<>''""",
                (day, kb_id, digest, message_id, owner, session.MSG_STATUS_DONE),
            ).rowcount
            if tracked:
                invite_points.learned(db, owner)
            if _rounds(db, owner, day) >= ROUNDS_REQUIRED:
                _award(db, owner, "kb_daily", day)
    except sqlite3.Error:
        log.exception("knowledge base task points failed")


def tasks(owner):
    with transaction() as db:
        day = day_key()
        credited = {
            r[0]
            for r in db.execute(
                """SELECT e.kind FROM reward_events e JOIN point_entries p ON p.event_id=e.id AND p.delta>0
               WHERE e.user_id=? AND ((e.kind='welcome' AND e.business_key=?)
                 OR (e.kind IN ('checkin','kb_daily') AND e.business_key=?))""",
                (owner, f"{owner}:", f"{owner}:{day}"),
            )
        }
        return {
            "day": day,
            "enabled": _open(),
            "welcome_claimed": "welcome" in credited,
            "checked_in": "checkin" in credited,
            "kb_daily_claimed": "kb_daily" in credited,
            "kb_rounds": _rounds(db, owner, day),
            "kb_required": ROUNDS_REQUIRED,
        }
