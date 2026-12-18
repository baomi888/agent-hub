"""Agent Hub adapter for the payment store's durable conversation credits."""

import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)


class Unavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Entitlements:
    vip_active: bool = False
    credits: int = 0
    card_available: bool = False


def _query(statement: str, buyer: str, *, disabled: tuple) -> tuple:
    dsn = os.environ.get("PAY_QUOTA_DSN")
    if not dsn:
        return disabled

    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=3000") as db:
            return db.execute(statement, (buyer,)).fetchone()
    except Exception as exc:
        log.warning("Chat credit store unavailable (%s)", type(exc).__name__)
        raise Unavailable("暂时无法核对重置卡次数，请稍后再试。") from exc


def entitlements(buyer: str) -> Entitlements | None:
    try:
        row = _query("SELECT * FROM pay.chat_entitlements(%s)", buyer, disabled=(False, 0, False))
        return Entitlements(*row)
    except Unavailable:
        return None


def spend(buyer: str) -> int | None:
    return _query("SELECT pay.consume_chat_credit(%s)", buyer, disabled=(None,))[0]
