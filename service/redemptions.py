"""身份牌兑换。库存、积分、订单和权益共用一个 SQLite 写事务。"""

import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from uuid import uuid4

from fastapi import HTTPException

from service import points
from service.recruit_spaces import require, transaction


@contextmanager
def _write():
    try:
        with transaction(True) as db:
            yield db
    except sqlite3.Error as exc:
        logging.getLogger(__name__).error("兑换事务异常 %s", type(exc).__name__)
        raise HTTPException(503, detail="redemption_unavailable") from exc


def catalog():
    if os.getenv("POINTS_PAUSED") == "1":
        return []
    with transaction() as db:
        return [
            dict(row)
            for row in db.execute("SELECT sku,title,price,stock FROM badge_products WHERE enabled=1 ORDER BY sku")
        ]


def _orders(db, owner, order_id=None):
    rows = db.execute(
        """SELECT r.id AS order_id,r.sku,r.cost,r.created_at,r.refunded_at,
                  g.title,g.issued_at,g.activated_at,
                  CASE WHEN r.refunded_at IS NOT NULL THEN 'refunded'
                       WHEN g.activated_at IS NOT NULL THEN 'active' ELSE 'issued' END AS status
           FROM redemptions r JOIN badge_grants g ON g.order_id=r.id
           WHERE r.user_id=? AND (? IS NULL OR r.id=?) ORDER BY r.created_at DESC,r.id""",
        (owner, order_id, order_id),
    )
    if order_id is None:
        return [dict(row) for row in rows]
    order = rows.fetchone()
    require(order)
    return dict(order)


def mine(owner):
    with transaction() as db:
        return _orders(db, owner)


def badges(owner):
    with transaction() as db:
        return [
            dict(row)
            for row in db.execute(
                """SELECT r.sku,g.title,g.order_id,g.issued_at,g.activated_at
               FROM badge_grants g JOIN redemptions r ON r.id=g.order_id
               WHERE r.user_id=? AND r.refunded_at IS NULL ORDER BY g.issued_at DESC,r.id""",
                (owner,),
            )
        ]


def redeem(owner, body):
    with _write() as db:
        previous = db.execute(
            "SELECT id,sku FROM redemptions WHERE user_id=? AND request_key=?", (owner, body.idempotency_key)
        ).fetchone()
        if previous:
            require(previous["sku"] == body.sku, "idempotency_conflict", 409)
            return _orders(db, owner, previous["id"])

        require(os.getenv("POINTS_PAUSED") != "1", "paused", 409)
        product = db.execute("SELECT * FROM badge_products WHERE sku=? AND enabled=1", (body.sku,)).fetchone()
        require(product)
        owned = db.execute(
            "SELECT 1 FROM redemptions WHERE user_id=? AND sku=? AND refunded_at IS NULL", (owner, body.sku)
        ).fetchone()
        require(not owned, "already_owned", 409)
        cost = product["price"]
        require(points.summary(db, owner)["available"] >= cost, "insufficient_points", 409)
        changed = db.execute("UPDATE badge_products SET stock=stock-1 WHERE sku=? AND stock>0", (body.sku,))
        require(changed.rowcount, "sold_out", 409)

        oid, now = uuid4().hex, int(time.time())
        db.execute(
            """INSERT INTO redemptions(id,user_id,request_key,sku,cost,created_at)
                      VALUES(?,?,?,?,?,?)""",
            (oid, owner, body.idempotency_key, body.sku, cost, now),
        )
        db.execute(
            "INSERT INTO point_entries(order_id,delta,actor,created_at) VALUES(?,?,?,?)", (oid, -cost, owner, now)
        )
        db.execute("INSERT INTO badge_grants(order_id,title,issued_at) VALUES(?,?,?)", (oid, product["title"], now))
        return _orders(db, owner, oid)


def activate(owner, oid):
    with _write() as db:
        order = _orders(db, owner, oid)
        require(order["status"] != "refunded", "refunded", 409)
        if order["status"] == "issued":
            db.execute("UPDATE badge_grants SET activated_at=? WHERE order_id=?", (int(time.time()), oid))
        return _orders(db, owner, oid)


def refund(owner, oid):
    with _write() as db:
        order = _orders(db, owner, oid)
        if order["status"] == "refunded":
            return order
        require(order["status"] == "issued", "already_active", 409)
        now = int(time.time())
        db.execute("UPDATE redemptions SET refunded_at=? WHERE id=?", (now, oid))
        db.execute("UPDATE badge_products SET stock=stock+1 WHERE sku=?", (order["sku"],))
        db.execute(
            "INSERT INTO point_entries(order_id,delta,actor,created_at) VALUES(?,?,?,?)",
            (oid, order["cost"], owner, now),
        )
        return _orders(db, owner, oid)
