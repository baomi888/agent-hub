"""并发兑换通过真实 HTTP 路由和隔离 SQLite 连接进行。"""

import sqlite3

import pytest
from test_recruit import CONFIRM, simultaneous
from test_recruit import call as call

from core import session
from core.recruit_migration import migrate_recruit
from tools.init_badge import Badge, provision

ORDERS = "/me/redemptions"
CATALOG = "/me/points/catalog"
BUY = dict(sku="spring", count=1, idempotency_key="first")
BADGE = Badge(sku="spring", title="春穗", price=4, stock=1)


@pytest.fixture
def shop(call, monkeypatch):
    monkeypatch.setenv("POINTS_SPACES", "air")
    provision(BADGE)
    for user in ["r", "r2"]:
        proof = dict(user_id=user, issue_id=user, evidence_id=user)
        assert call("admin", CONFIRM, proof).json()["status"] == "credited"
    return call


def test_catalog_and_request_contract(call):
    assert call("", ORDERS, BUY).status_code == 401
    assert call("r", CATALOG).json() == []
    assert call("r", ORDERS, BUY).status_code == 404
    provision(BADGE)
    for count in [0, 2, -1, True, "1", 1.2]:
        assert call("r", ORDERS, BUY | {"count": count}).status_code == 422
    for key in ["price", "user_id", "stock"]:
        assert call("r", ORDERS, BUY | {key: 1}).status_code == 422
    assert call("r", ORDERS, BUY).json()["detail"] == "insufficient_points"
    assert call("r", CATALOG).json() == [BADGE.model_dump()]


def test_retry_after_commit_and_pause(shop, monkeypatch):
    replies = simultaneous(lambda _: shop("r", ORDERS, BUY))
    order = replies[0].json()
    assert all(r.is_success and r.json() == order for r in replies)
    assert order["title"] == "春穗" and order["status"] == "issued"
    assert shop("r", ORDERS, BUY | {"sku": "another"}).status_code == 409
    assert shop("r", ORDERS, BUY | {"idempotency_key": "second"}).json()["detail"] == "already_owned"
    with pytest.raises(ValueError):
        provision(BADGE)
    assert shop("r", CATALOG).json()[0]["stock"] == 0
    monkeypatch.setenv("POINTS_PAUSED", "1")
    assert shop("r", CATALOG).json() == []
    assert shop("r", ORDERS, BUY).json() == order
    assert shop("r2", ORDERS, BUY).json()["detail"] == "paused"
    assert shop("r2", ORDERS).json() == []
    for action in ["activate", "refund"]:
        assert shop("r2", ORDERS + "/" + order["order_id"] + "/" + action, {}).status_code == 404
    ledger = shop("r", "/me/points").json()
    assert ledger["available"] == 1 and ledger["contribution"] == 5
    assert [p["delta"] for p in ledger["items"]] == [-4, 5]
    assert ledger["items"][0]["order_id"] == order["order_id"]


def test_last_badge_has_one_winner(shop):
    replies = simultaneous(lambda i: shop(["r", "r2"][i], ORDERS, BUY), 2)
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert next(r for r in replies if r.status_code == 409).json()["detail"] == "sold_out"
    assert sorted(shop(u, "/me/points").json()["available"] for u in ["r", "r2"]) == [1, 5]
    assert shop("r", CATALOG).json()[0]["stock"] == 0


def test_different_orders_cannot_overdraw(shop):
    provision(Badge(sku="winter", title="冬穗", price=4, stock=1))
    replies = simultaneous(
        lambda i: shop("r", ORDERS, BUY | dict(sku=["spring", "winter"][i], idempotency_key=str(i))), 2
    )
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert sum(p["stock"] for p in shop("r", CATALOG).json()) == 1
    assert shop("r", "/me/points").json()["available"] == 1


@pytest.mark.parametrize("table", ["point_entries", "badge_grants"])
def test_failed_issue_rolls_back_and_retry_is_safe(shop, table):
    with session._get_conn() as db:
        db.execute(f"""CREATE TRIGGER fail AFTER INSERT ON {table}
                       BEGIN SELECT RAISE(ABORT,'injected'); END""")
    assert shop("r", ORDERS, BUY).status_code == 503
    with session._get_conn() as db:
        for name in ["redemptions", "badge_grants"]:
            assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail")
    assert shop("r", "/me/points").json()["available"] == 5
    assert shop("r", CATALOG).json()[0]["stock"] == 1
    assert shop("r", ORDERS, BUY).is_success
    assert shop("r", "/me/points").json()["available"] == 1


def test_refund_retries_restore_once_and_release_dispute(shop):
    event = shop("r", "/me/points").json()["items"][0]["event_id"]
    oid = shop("r", ORDERS, BUY).json()["order_id"]
    reverse = f"/ops/rewards/{event}/reverse"
    assert shop("admin", reverse, {"reason": "error"}).json()["status"] == "needs_review"
    ledger = shop("r", "/me/points").json()
    assert ledger["frozen"] == 1 and ledger["available"] == 0
    path = ORDERS + "/" + oid
    assert all(r.is_success for r in simultaneous(lambda _: shop("r", path + "/refund", {})))
    assert shop("r", ORDERS, BUY).json()["status"] == "refunded"
    assert shop("r", path + "/activate", {}).status_code == 409
    assert shop("r", CATALOG).json()[0]["stock"] == 1
    assert shop("admin", reverse, {"reason": "error"}).json()["status"] == "reversed"
    ledger = shop("r", "/me/points").json()
    assert ledger["frozen"] == ledger["available"] == 0
    assert [p["delta"] for p in ledger["items"]] == [-5, 4, -4, 5]


def test_activation_and_refund_are_mutually_exclusive(shop):
    path = ORDERS + "/" + shop("r", ORDERS, BUY).json()["order_id"]
    results = simultaneous(lambda i: shop("r", path + ["/activate", "/refund"][i % 2], {}))
    assert sorted(r.status_code for r in results) == [200] * 4 + [409] * 4
    active = results[0].is_success
    assert shop("r", ORDERS).json()[0]["status"] == ("active" if active else "refunded")
    assert shop("r", "/me/points").json()["available"] == (1 if active else 5)
    assert shop("r", CATALOG).json()[0]["stock"] == (0 if active else 1)


def test_upgrade_keeps_original_entry_and_cursor():
    with sqlite3.connect(":memory:") as db:
        db.execute(
            """CREATE TABLE point_entries(seq INTEGER PRIMARY KEY,event_id TEXT NOT NULL,
               delta INTEGER,actor TEXT,reason TEXT,created_at INTEGER)"""
        )
        db.execute("INSERT INTO point_entries VALUES(42,'e',5,'admin',NULL,10)")
        db.execute("CREATE UNIQUE INDEX point_credit ON point_entries(event_id) WHERE delta>0")
        migrate_recruit(db)
        migrate_recruit(db)
        assert db.execute("SELECT * FROM point_entries").fetchall() == [(42, "e", None, 5, "admin", None, 10)]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO point_entries(event_id,delta,actor,created_at) VALUES('e',5,'admin',11)")


def test_badges_are_private_and_activation_is_permanent(shop):
    order = shop("r", ORDERS, BUY).json()
    path = ORDERS + "/" + order["order_id"]
    assert shop("r2", "/me/badges").json() == []
    assert shop("r", "/me/badges").json()[0]["activated_at"] is None
    results = simultaneous(lambda _: shop("r", path + "/activate", {}))
    assert all(r.is_success and r.json() == results[0].json() for r in results)
    assert shop("r", path + "/refund", {}).status_code == 409
    badges = shop("r", "/me/badges").json()
    assert len(badges) == 1 and badges[0]["activated_at"] is not None


def test_failed_refund_keeps_grant_stock_and_debit(shop):
    order = shop("r", ORDERS, BUY).json()
    path = ORDERS + "/" + order["order_id"] + "/refund"
    with session._get_conn() as db:
        db.execute("""CREATE TRIGGER fail AFTER INSERT ON point_entries
                      BEGIN SELECT RAISE(ABORT,'injected'); END""")
    assert shop("r", path, {}).status_code == 503
    assert shop("r", ORDERS).json() == [order]
    assert shop("r", "/me/points").json()["available"] == 1
    assert shop("r", CATALOG).json()[0]["stock"] == 0
    with session._get_conn() as db:
        db.execute("DROP TRIGGER fail")
    assert shop("r", path, {}).is_success
    assert shop("r", "/me/badges").json() == []
    assert shop("r", "/me/points").json()["available"] == 5
    assert shop("r", CATALOG).json()[0]["stock"] == 1


def test_dispute_appeal_is_private_and_retries_are_safe(shop):
    event = shop("r", "/me/points").json()["items"][0]["event_id"]
    oid = shop("r", ORDERS, BUY).json()["order_id"]
    reverse = f"/ops/rewards/{event}/reverse"
    assert shop("admin", reverse, {"reason": "duplicate"}).json()["status"] == "needs_review"
    own = "/me/points/disputes"
    appeal = own + f"/{event}/appeal"
    ops = "/ops/spaces/air/rewards/disputes"
    assert shop("r2", own).json()["items"] == []
    assert shop("r2", appeal, {"message": "other"}).status_code == 404
    assert shop("outsider", ops).status_code == 404
    assert shop("r", appeal, {"message": " "}).status_code == 422
    responses = simultaneous(lambda _: shop("r", appeal, {"message": "please review"}))
    assert all(r.is_success and r.json() == responses[0].json() for r in responses)
    assert shop("r", appeal, {"message": "replacement"}).status_code == 409
    assert shop("admin", ops).json()["items"][0]["appeal"] == "please review"
    assert shop("r", ORDERS + "/" + oid + "/refund", {}).is_success
    assert shop("admin", reverse, {"reason": "duplicate"}).json()["status"] == "reversed"
    assert shop("r", own).json()["items"][0]["resolved_at"] is not None
    assert shop("r", "/me/points").json()["frozen"] == 0
