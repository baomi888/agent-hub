"""招新空间成员、邀请和授权。所有写操作在同一事务内校验当前权限。"""

import hashlib
import secrets
import time
from contextlib import contextmanager
from uuid import uuid4

from fastapi import HTTPException

from core import session


@contextmanager
def transaction(write=False):
    with session._get_conn() as db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def require(condition, code="unavailable", status=404):
    if not condition:
        raise HTTPException(status, detail=code)


def audit(db, owner, target, action, version=1):
    db.execute(
        "INSERT INTO recruit_audit(actor,object_id,action,version,at) VALUES(?,?,?,?,?)",
        (owner, target, action, version, int(time.time())),
    )


def member(db, owner, space, roles=None):
    row = db.execute(
        """SELECT role,expires_at FROM recruit_members WHERE space_id=? AND user_id=?
        AND status='active' AND (expires_at IS NULL OR expires_at>?)""",
        (space, owner, time.time()),
    ).fetchone()
    require(row and (roles is None or row["role"] in roles))
    return row


def spaces(owner):
    with transaction() as db:
        return [
            dict(row)
            for row in db.execute(
                """SELECT s.id,s.name,s.joinable,m.status,m.role
            FROM recruit_spaces s LEFT JOIN recruit_members m ON m.space_id=s.id AND m.user_id=?
            AND m.status!='revoked' AND (m.expires_at IS NULL OR m.expires_at>?)
            WHERE s.joinable=1 OR m.status='active' ORDER BY s.id""",
                (owner, time.time()),
            )
        ]


def invite(owner, space, ttl_hours):
    with transaction(True) as db:
        admin = member(db, owner, space, {"admin"})
        expires = int(time.time()) + ttl_hours * 3600
        if admin["expires_at"] is not None:
            expires = min(expires, admin["expires_at"])
        invite_id = uuid4().hex
        code = secrets.token_urlsafe(24)
        digest = hashlib.sha256(code.encode()).hexdigest()
        db.execute("INSERT INTO recruit_invites VALUES(?,?,?,?,?)", (invite_id, space, owner, digest, expires))
        audit(db, owner, space, "invite_created:" + invite_id)
        return {"id": invite_id, "code": code, "expires_at": expires}


def invites(owner, space):
    with transaction() as db:
        member(db, owner, space, {"admin"})
        rows = db.execute(
            """SELECT id,issuer,expires_at FROM recruit_invites
            WHERE space_id=? AND expires_at>? ORDER BY expires_at""",
            (space, time.time()),
        )
        return [dict(row) for row in rows]


def cancel_invite(owner, space, invite_id):
    with transaction(True) as db:
        member(db, owner, space, {"admin"})
        require(db.execute("DELETE FROM recruit_invites WHERE space_id=? AND id=?", (space, invite_id)).rowcount)
        audit(db, owner, space, "invite_cancelled:" + invite_id)
        return {"id": invite_id}


def _invitation(db, space, code):
    digest = hashlib.sha256(code.encode()).hexdigest()
    invitation = db.execute(
        """SELECT i.id,i.issuer,i.expires_at,s.name FROM recruit_invites i JOIN recruit_spaces s ON s.id=i.space_id
        WHERE i.space_id=? AND i.digest=? AND i.expires_at>?""",
        (space, digest, time.time()),
    ).fetchone()
    require(invitation)
    member(db, invitation["issuer"], space, {"admin"})
    return invitation


def preview_invite(space, code):
    with transaction() as db:
        invitation = _invitation(db, space, code)
        return {"name": invitation["name"], "expires_at": invitation["expires_at"]}


def redeem(db, owner, space, code):
    from service import invite_points

    invitation = _invitation(db, space, code)
    invite_points.before_join(db, space, owner)
    db.execute("DELETE FROM recruit_invites WHERE id=?", (invitation["id"],))
    db.execute(
        """INSERT INTO recruit_members VALUES(?,?,'member','active',NULL)
        ON CONFLICT(space_id,user_id) DO UPDATE SET status='active',role='member'""",
        (space, owner),
    )
    audit(db, owner, space, "invite_used:" + invitation["id"])


def join(owner, space, code=None):
    with transaction(True) as db:
        row = db.execute(
            "SELECT status,expires_at FROM recruit_members WHERE space_id=? AND user_id=?", (space, owner)
        ).fetchone()
        if row:
            require(row["status"] != "revoked" and (row["expires_at"] is None or row["expires_at"] > time.time()))
            if row["status"] == "active" and code:
                raise HTTPException(409, detail="already_member")
            if not code:
                return {"status": row["status"]}
        if code:
            redeem(db, owner, space, code)
            return {"status": "active"}
        require(db.execute("SELECT 1 FROM recruit_spaces WHERE id=? AND joinable=1", (space,)).fetchone())
        db.execute("INSERT INTO recruit_members VALUES(?,?,'member','pending',NULL)", (space, owner))
        audit(db, owner, space, "join_requested")
        return {"status": "pending"}


def approve(owner, space, user):
    from service import invite_points

    with transaction(True) as db:
        member(db, owner, space, {"admin"})
        invite_points.before_join(db, space, user)
        require(
            db.execute(
                """UPDATE recruit_members SET status='active'
            WHERE space_id=? AND user_id=? AND status='pending' AND role='member'
            AND (expires_at IS NULL OR expires_at>?)""",
                (space, user, time.time()),
            ).rowcount
        )
        audit(db, owner, space, "approve_member:" + user)
        return {"status": "active"}


def pending_joins(owner, space):
    with transaction() as db:
        member(db, owner, space, {"admin"})
        return [
            row[0]
            for row in db.execute(
                "SELECT user_id FROM recruit_members WHERE space_id=? AND status='pending' ORDER BY user_id", (space,)
            )
        ]


def members(owner, space):
    with transaction() as db:
        member(db, owner, space, {"admin"})
        rows = db.execute(
            """SELECT user_id,role,status,expires_at FROM recruit_members
            WHERE space_id=? ORDER BY user_id""",
            (space,),
        )
        return [dict(row) for row in rows]


def withdraw_ineligible(db, *, space=None, user=None, activity=None):
    """成员限定活动的未定案申请失去资格时，释放名额并解除评审。"""
    rows = db.execute(
        """
        SELECT a.id,a.version FROM recruit_applications a
        JOIN recruit_activities e ON e.id=a.activity_id
        LEFT JOIN recruit_members m ON m.space_id=e.space_id AND m.user_id=a.user_id
            AND m.status='active' AND (m.expires_at IS NULL OR m.expires_at>:now)
        WHERE m.user_id IS NULL AND json_extract(e.body,'$.audience')='members'
          AND a.status IN ('submitted','interview','waitlisted')
          AND (:space IS NULL OR e.space_id=:space) AND (:user IS NULL OR a.user_id=:user)
          AND (:activity IS NULL OR e.id=:activity)
    """,
        dict(space=space, user=user, activity=activity, now=time.time()),
    ).fetchall()
    for row in rows:
        db.execute(
            "UPDATE recruit_applications SET status='withdrawn',reviewer=NULL,version=version+1 WHERE id=?",
            (row["id"],),
        )
        audit(db, "system", row["id"], "membership_lost", row["version"] + 1)


def leave(owner, space):
    return manage(owner, space, owner, "leave")


def manage(owner, space, user, action):
    """本人可退出，其他操作限管理员。恢复只授予普通成员身份。"""
    with transaction(True) as db:
        leaving = action == "leave"
        if leaving:
            require(owner == user)
        else:
            require(owner != user, "self_change", 409)
        actor = member(db, owner, space, None if leaving else {"admin"})
        row = db.execute(
            "SELECT role,status,expires_at FROM recruit_members WHERE space_id=? AND user_id=?", (space, user)
        ).fetchone()
        require(row)
        old = row["role"]
        if leaving and old == "admin":
            other = db.execute(
                """SELECT 1 FROM recruit_members WHERE space_id=? AND user_id!=?
                AND role='admin' AND status='active' AND expires_at IS NULL""",
                (space, user),
            ).fetchone()
            require(other, "transfer_admin_first", 409)
        elif old == "admin":
            require(actor["expires_at"] is None, "permanent_admin_required", 403)

        expires = row["expires_at"]
        if action == "restore":
            require(row["status"] == "revoked", "not_revoked", 409)
            require(expires is None or expires > time.time(), "membership_expired", 409)
            role, status = "member", "active"
        elif action in ("revoke", "leave"):
            require(row["status"] != "revoked", "already_revoked", 409)
            role, status = "member", "revoked"
        else:
            require(row["status"] == "active" and (expires is None or expires > time.time()))
            require(old != action, "unchanged_role", 409)
            role, status = action, "active"

        if status == "revoked":
            db.execute(
                """UPDATE space_kb_grants SET status='revoked'
                WHERE space_id=? AND contributor=? AND status!='revoked'""",
                (space, user),
            )
        if old == "admin":
            db.execute("DELETE FROM recruit_invites WHERE space_id=? AND issuer=?", (space, user))
        if old == "reviewer":
            db.execute(
                """UPDATE recruit_applications SET reviewer=NULL,version=version+1
                WHERE reviewer=? AND activity_id IN (SELECT id FROM recruit_activities WHERE space_id=?)""",
                (user, space),
            )
        if leaving:
            db.execute("DELETE FROM recruit_members WHERE space_id=? AND user_id=?", (space, user))
        else:
            db.execute(
                """UPDATE recruit_members SET role=?,status=?,expires_at=?
                WHERE space_id=? AND user_id=?""",
                (role, status, expires, space, user),
            )
        if status == "revoked":
            withdraw_ineligible(db, space=space, user=user)
        audit(db, owner, space, f"membership:{user}:{old}:{action}")
        return {"user_id": user, "role": role, "status": status, "expires_at": expires}
