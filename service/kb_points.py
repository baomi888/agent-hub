"""知识库试用与积分购买，保留资料发布方的访问控制。"""

import json
import os
import time
from pathlib import PurePosixPath
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from kb import pipelines
from service import points
from service.recruit_spaces import require, transaction

TRIALS = 3
UNLOCK_PRICE = 10
DOWNLOAD_PRICE = 50
PurchaseKind = Literal["unlock", "download"]


class Access(BaseModel):
    kb_id: str
    mine: bool
    enabled: bool
    can_use: bool
    can_download: bool
    trial_remaining: int
    unlock_price: int | None
    download_price: int | None


class Purchase(BaseModel):
    access: Access
    event_id: str | None
    cost: int


def enabled():
    return os.getenv("POINTS_KB_ENABLED") == "1"


def _library(user, kb_id):
    owner = pipelines.owner_of(kb_id)
    require(owner and (owner == user or pipelines.is_public(kb_id)))
    meta = pipelines.public_meta(kb_id)
    downloads = meta.get("access") == "download" or (not enabled() and bool(meta.get("official")))
    return owner, downloads


def archive_files(owner, kb_id):
    for row in pipelines.get_files(owner, kb_id):
        name = row.get("name") or ""
        path = PurePosixPath(name.replace("\\", "/"))
        if not path.parts or path.is_absolute() or ".." in path.parts or ":" in str(path):
            continue
        original = pipelines.source_path(kb_id, name)
        if os.path.isfile(original):
            yield str(path), original


def _key(user, kb_id, owner):
    # 编码完整身份，防止分隔符碰撞或库归属变化后沿用旧权益。
    return json.dumps([user, kb_id, owner], separators=(",", ":"))


def _purchases(db, user, kb_id, owner):
    return {
        row["kind"]: row
        for row in db.execute(
            """SELECT e.kind,e.id,e.amount FROM reward_events e JOIN point_entries p ON p.event_id=e.id
               WHERE e.business_key=? AND e.kind IN ('kb_unlock','kb_download') AND p.delta<0""",
            (_key(user, kb_id, owner),),
        )
    }


def _trials(db, user, kb_id, owner):
    row = db.execute(
        "SELECT used FROM kb_point_trials WHERE buyer=? AND kb_id=? AND library_owner=?",
        (user, kb_id, owner),
    ).fetchone()
    return row["used"] if row else 0


def _access(db, user, kb_id, owner, downloads):
    mine = user == owner
    active = enabled()
    purchases = _purchases(db, user, kb_id, owner) if active and not mine else {}
    unlocked = bool(purchases)
    bought_download = "kb_download" in purchases
    paid = active and not mine
    return {
        "kb_id": kb_id,
        "mine": mine,
        "enabled": active,
        "can_use": not paid or unlocked,
        "can_download": mine or (downloads and (not paid or bought_download)),
        "trial_remaining": TRIALS - _trials(db, user, kb_id, owner) if paid and not unlocked else 0,
        "unlock_price": UNLOCK_PRICE if paid and not unlocked else None,
        "download_price": (DOWNLOAD_PRICE - (UNLOCK_PRICE if unlocked else 0))
        if paid and downloads and not bought_download
        else None,
    }


def access(user, kb_id):
    with transaction() as db:
        return _access(db, user, kb_id, *_library(user, kb_id))


def authorize(user, kb_id, purpose: Literal["query", "preview", "download"], *, admit=False):
    """admit 仅在问答开始时调用一次。预览、原件和复制不使用试用次数。"""
    if not enabled():
        return
    with transaction(admit) as db:
        owner, downloads = _library(user, kb_id)
        data = _access(db, user, kb_id, owner, downloads)
        if purpose == "download":
            require(owner == user or downloads, "kb_download_forbidden", 403)
            require(data["can_download"], "kb_download_required", 402)
            return
        if data["can_use"]:
            return
        require(purpose == "query" and data["trial_remaining"] > 0, "kb_unlock_required", 402)
        if admit:
            db.execute(
                """INSERT INTO kb_point_trials VALUES(?,?,?,1)
                   ON CONFLICT(buyer,kb_id,library_owner) DO UPDATE SET used=used+1""",
                (user, kb_id, owner),
            )


def buy(user, kb_id, kind: PurchaseKind):
    with transaction(True) as db:
        owner, downloads = _library(user, kb_id)
        if owner == user:
            return {"access": _access(db, user, kb_id, owner, downloads), "event_id": None, "cost": 0}
        require(enabled(), "kb_points_unavailable", 409)
        require(kind != "download" or downloads, "kb_download_forbidden", 403)
        purchases = _purchases(db, user, kb_id, owner)
        previous = purchases.get(f"kb_{kind}") or purchases.get("kb_download")
        if previous:
            return {
                "access": _access(db, user, kb_id, owner, downloads),
                "event_id": previous["id"],
                "cost": previous["amount"],
            }
        if kind == "download":
            require(next(archive_files(owner, kb_id), None), "kb_originals_missing", 404)
        require(os.getenv("POINTS_PAUSED") != "1", "paused", 409)
        price = UNLOCK_PRICE if kind == "unlock" else DOWNLOAD_PRICE - (UNLOCK_PRICE if purchases else 0)
        require(points.summary(db, user)["available"] >= price, "insufficient_points", 409)
        eid, now = uuid4().hex, int(time.time())
        key = _key(user, kb_id, owner)
        db.execute(
            """INSERT INTO reward_events
               (id,space_id,user_id,kind,business_key,evidence,actor,amount,rule_version,created_at)
               VALUES (?,'',?,?,?,?,?,?,?,?)""",
            (eid, user, f"kb_{kind}", key, key, "kb-points-system", price, points.RULE_VERSION, now),
        )
        db.execute(
            """INSERT INTO point_entries(event_id,delta,actor,reason,created_at)
               VALUES (?,?,?,?,?)""",
            (eid, -price, user, f"kb_{kind}", now),
        )
        return {"access": _access(db, user, kb_id, owner, downloads), "event_id": eid, "cost": price}
