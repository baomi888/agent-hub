"""新账号首次学习和加入已点亮空间的积分奖励。"""

import json
import logging
import os
import secrets
import sqlite3

from service import points
from service.recruit_spaces import require, transaction

LIT_SPACE_LIMIT = 3
log = logging.getLogger(__name__)


def _accepting_awards():
    return points.growth_enabled() and os.getenv("POINTS_PAUSED") != "1"


def _eligible_account(db, owner):
    return db.execute("SELECT 1 FROM users WHERE id=? AND status=1 AND is_internal=0", (owner,)).fetchone()


def referral_status(owner):
    require(points.growth_enabled(), "referral_unavailable", 409)
    with transaction(True) as db:
        require(_eligible_account(db, owner))
        code = db.execute("SELECT code FROM growth_referral_codes WHERE inviter=?", (owner,)).fetchone()
        if not code:
            value = secrets.token_urlsafe(24)
            db.execute("INSERT INTO growth_referral_codes VALUES(?,?)", (owner, value))
        else:
            value = code["code"]
        total, rewarded = db.execute(
            """SELECT COUNT(*),COUNT(p.seq) FROM growth_referrals r
               LEFT JOIN reward_events e ON e.kind='referral' AND e.business_key=r.invitee
               LEFT JOIN point_entries p ON p.event_id=e.id AND p.delta>0 WHERE r.inviter=?""",
            (owner,),
        ).fetchone()
        return {"path": "/login?ref=" + value, "pending": total - rewarded, "rewarded": rewarded}


def mailbox_key(address, fingerprint):
    """合并常见邮箱别名，只持久化带密钥的指纹。"""
    name, domain = address.lower().rsplit("@", 1)
    if domain in {"gmail.com", "googlemail.com"}:
        name = name.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    elif domain in {"outlook.com", "hotmail.com", "live.com", "icloud.com"}:
        name = name.split("+", 1)[0]
    return fingerprint("growth-referral-email", f"{name}@{domain}")


def bind_registration(db, code, invitee, address, fingerprint, now):
    """邮箱注册的事务内调用，旧账号没有归因入口。"""
    require(points.growth_enabled(), "referral_unavailable", 409)
    row = db.execute(
        """SELECT c.inviter,s.address FROM growth_referral_codes c JOIN users u ON u.id=c.inviter
           LEFT JOIN security_emails s ON s.user_id=c.inviter
           WHERE c.code=? AND u.status=1 AND u.is_internal=0""",
        (code,),
    ).fetchone()
    require(row and row["inviter"] != invitee, "referral_unavailable", 404)
    email_key = mailbox_key(address, fingerprint)
    if row["address"]:
        require(email_key != mailbox_key(row["address"], fingerprint), "referral_self_invite", 409)
    changed = db.execute(
        "INSERT INTO growth_referrals VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
        (invitee, row["inviter"], email_key, now),
    ).rowcount
    require(changed, "referral_already_registered", 409)


def learned(db, invitee):
    """知识库有效学习与新用户归因均来自服务端。"""
    if not _accepting_awards():
        return
    row = db.execute("SELECT inviter FROM growth_referrals WHERE invitee=?", (invitee,)).fetchone()
    if row and _eligible_account(db, invitee) and _eligible_account(db, row["inviter"]):
        points.record(db, "growth-system", "", row["inviter"], "referral", invitee, invitee)


def record_learning(invitee):
    if _accepting_awards():
        try:
            with transaction(True) as db:
                learned(db, invitee)
        except sqlite3.Error:
            log.exception("referral points failed")


def before_join(db, space, owner):
    """写入成员状态之前判断空间是否已经点亮，同一事务完成发奖。"""
    if not _accepting_awards() or not _eligible_account(db, owner):
        return
    key = json.dumps([owner, space], separators=(",", ":"))
    rows = db.execute(
        "SELECT business_key FROM reward_events WHERE user_id=? AND kind='lit_join' LIMIT ?",
        (owner, LIT_SPACE_LIMIT),
    ).fetchall()
    if len(rows) >= LIT_SPACE_LIMIT or any(row[0] == key for row in rows):
        return

    from service import coverage

    if coverage.is_lit(db, space):
        points.record(db, "growth-system", space, owner, "lit_join", key, key)
