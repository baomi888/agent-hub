"""业务证据与奖励同事务落库。只追加积分流水，余额从流水汇总。"""

import os
import time
from uuid import uuid4

from service import recruit
from service.recruit_spaces import member, require, transaction

RULE_VERSION = 1
AWARDS = {"activity": 10, "material": 20, "correction": 5}


def enabled(space):
    return space in {s.strip() for s in os.getenv("POINTS_SPACES", "").split(",") if s.strip()}


def _settle(db, event, actor):
    if not event["amount"]:
        return "disabled"
    entries = db.execute("SELECT delta FROM point_entries WHERE event_id=?", (event["id"],)).fetchall()
    if entries:
        return "reversed" if len(entries) == 2 else "credited"
    if not enabled(event["space_id"]) or os.getenv("POINTS_PAUSED") == "1":
        return "pending"
    db.execute(
        "INSERT INTO point_entries(event_id,delta,actor,created_at) VALUES(?,?,?,?)",
        (event["id"], event["amount"], actor, int(time.time())),
    )
    return "credited"


def record(db, actor, space, user, kind, key, evidence):
    """调用方持有写事务。重试必须匹配原始证据，不能借换证据重复领奖。"""
    require(actor != user, "self_reward", 403)
    event = db.execute("SELECT * FROM reward_events WHERE kind=? AND business_key=?", (kind, key)).fetchone()
    if event:
        if kind == "material" and event["evidence"] != evidence:
            return  # 同内容重新授权，保留第一次采纳
        require(event["user_id"] == user and event["evidence"] == evidence, "reward_conflict", 409)
    else:
        used = db.execute(
            "SELECT 1 FROM reward_events WHERE space_id=? AND kind=? AND evidence=?", (space, kind, evidence)
        ).fetchone()
        require(not used, "evidence_used", 409)
        eid = uuid4().hex
        amount = AWARDS[kind] if enabled(space) else 0
        db.execute(
            """INSERT INTO reward_events
            (id,space_id,user_id,kind,business_key,evidence,actor,amount,rule_version,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (eid, space, user, kind, key, evidence, actor, amount, RULE_VERSION, int(time.time())),
        )
        event = db.execute("SELECT * FROM reward_events WHERE id=?", (eid,)).fetchone()
    return {"event_id": event["id"], "status": _settle(db, event, actor)}


def verify(owner, aid, body):
    with transaction(True) as db:
        row, activity = recruit.activity(db, aid)
        member(db, owner, row["space_id"], {"admin"})
        require(row["state"] == "published")
        app = db.execute(
            "SELECT user_id,status FROM recruit_applications WHERE id=? AND activity_id=? AND purge_at>?",
            (body.application_id, aid, time.time()),
        ).fetchone()
        require(app)
        if activity.audience == "members":
            member(db, app["user_id"], row["space_id"])
        require(app["status"] == "accepted", "not_accepted", 409)
        user = app["user_id"]
        return record(db, owner, row["space_id"], user, "activity", f"{aid}:{user}", body.evidence_id)


def confirm_correction(owner, space, body):
    with transaction(True) as db:
        member(db, owner, space, {"admin"})
        member(db, body.user_id, space)
        return record(db, owner, space, body.user_id, "correction", f"{space}:{body.issue_id}", body.evidence_id)


def process(owner, eid, reason=None):
    with transaction(True) as db:
        event = db.execute("SELECT * FROM reward_events WHERE id=?", (eid,)).fetchone()
        require(event)
        member(db, owner, event["space_id"], {"admin"})
        require(event["user_id"] != owner, "self_reward", 403)
        if reason is None:
            return {"event_id": eid, "status": _settle(db, event, owner)}
        credit = db.execute("SELECT delta FROM point_entries WHERE event_id=? AND delta>0", (eid,)).fetchone()
        require(credit, "not_credited", 409)
        db.execute(
            """INSERT INTO point_entries(event_id,delta,actor,reason,created_at)
                      VALUES(?,?,?,?,?) ON CONFLICT(event_id) WHERE delta<0 DO NOTHING""",
            (eid, -credit["delta"], owner, reason, int(time.time())),
        )
        return {"event_id": eid, "status": "reversed"}


def mine(owner, before, limit):
    with transaction() as db:
        totals = db.execute(
            """SELECT COALESCE(SUM(p.delta),0) AS balance,
                COALESCE(SUM(CASE WHEN p.seq IS NULL THEN e.amount ELSE 0 END),0) AS pending
            FROM reward_events e LEFT JOIN point_entries p ON p.event_id=e.id WHERE e.user_id=?""",
            (owner,),
        ).fetchone()
        rows = db.execute(
            """SELECT p.seq,p.event_id,p.delta,p.created_at,e.kind,e.rule_version
            FROM reward_events e JOIN point_entries p ON p.event_id=e.id
            WHERE e.user_id=? AND (? IS NULL OR p.seq<?) ORDER BY p.seq DESC LIMIT ?""",
            (owner, before, before, limit + 1),
        ).fetchall()
        return {
            "available": totals["balance"],
            "contribution": totals["balance"],
            "pending": totals["pending"],
            "items": [dict(row) for row in rows[:limit]],
            "next_before": rows[limit - 1]["seq"] if len(rows) > limit else None,
        }


def pending(owner, space):
    """每批处理最早的 100 笔，已入账和已冲正的记录自动出队。"""
    with transaction() as db:
        member(db, owner, space, {"admin"})
        rows = db.execute(
            """SELECT id AS event_id,kind,evidence,amount,created_at FROM reward_events e
               WHERE space_id=? AND amount>0 AND NOT EXISTS
               (SELECT 1 FROM point_entries WHERE event_id=e.id)
               ORDER BY created_at,id LIMIT 100""",
            (space,),
        )
        return [dict(row) for row in rows]
