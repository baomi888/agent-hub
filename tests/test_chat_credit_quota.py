from concurrent.futures import ThreadPoolExecutor

import pytest

from core import chat_credits, config, quota, session


@pytest.fixture
def free_trial(monkeypatch, tmp_path):
    monkeypatch.setattr(session, "_db_path", lambda: str(tmp_path / "quota.sqlite3"))
    monkeypatch.setattr(quota, "_is_admin", lambda _uid: False)
    monkeypatch.setattr(quota, "_vip_ok", lambda _uid: False)
    monkeypatch.setattr(config, "DAILY_ASK_LIMIT", 1)
    monkeypatch.setattr(quota, "day_key", lambda: "2026-12-09")
    quota._ensure_tables()


def test_free_first_and_unused_card_credits_survive_tomorrow(free_trial, monkeypatch):
    balance = 2

    def spend(_uid):
        nonlocal balance
        balance -= 1
        return balance

    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: chat_credits.Entitlements(credits=balance))
    monkeypatch.setattr(chat_credits, "spend", spend)

    assert quota.consume_chat("member")
    assert balance == 2
    assert quota.consume_chat("member")
    assert balance == 1
    monkeypatch.setattr(quota, "day_key", lambda: "2026-12-10")
    assert quota.consume_chat("member")
    assert balance == 1
    assert not quota.consume_chat("member")
    assert balance == 0
    assert quota.snapshot("member")["ask"]["chat_exhausted"]


def test_chat_and_kb_share_one_atomic_free_limit(free_trial, monkeypatch):
    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: chat_credits.Entitlements())
    monkeypatch.setattr(chat_credits, "spend", lambda _uid: None)

    def send(index):
        try:
            if index % 2:
                quota.consume_chat("member")
            else:
                quota.consume("member", "ask")
            return True
        except quota.QuotaExceeded:
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(send, range(12))) == 1
    assert quota.usage_today("member", "ask") == 1


def test_vip_total_is_120_including_used_free_turns(free_trial, monkeypatch):
    monkeypatch.setattr(config, "DAILY_ASK_LIMIT", 60)
    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: chat_credits.Entitlements(vip_active=True))
    monkeypatch.setattr(chat_credits, "spend", lambda _uid: None)
    quota.bump_usage("member", "ask", 59)
    assert quota.consume("member", "ask") == 60
    assert quota.consume_chat("member")
    assert quota.usage_today("member", "ask") == 61
    quota.bump_usage("member", "ask", 58)
    assert not quota.consume_chat("member")
    assert quota.snapshot("member")["ask"]["limit"] == 120
    with pytest.raises(quota.QuotaExceeded):
        quota.consume_chat("member")


@pytest.mark.parametrize("active, limit", [(False, 60), (True, 120)])
def test_ask_snapshot_reports_authoritative_vip_status(free_trial, monkeypatch, active, limit):
    monkeypatch.setattr(config, "DAILY_ASK_LIMIT", 60)
    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: chat_credits.Entitlements(vip_active=active))
    ask = quota.snapshot("member")["ask"]
    assert ask["limit"] == limit
    assert ask["vip_active"] is active


def test_membership_snapshot_reports_unavailable_as_unknown(free_trial, monkeypatch):
    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: None)
    assert quota.snapshot("member")["ask"]["vip_active"] is None


def test_event_vip_keeps_unlimited_chat_without_spending_a_reset_card(free_trial, monkeypatch):
    monkeypatch.setattr(quota, "_vip_ok", lambda _uid: True)
    monkeypatch.setattr(chat_credits, "entitlements", lambda _uid: chat_credits.Entitlements())
    monkeypatch.setattr(chat_credits, "spend", lambda _uid: pytest.fail("event VIP should not spend card credits"))

    quota.bump_usage("event-member", "ask", 120)
    assert quota.consume_chat("event-member")
    ask = quota.snapshot("event-member")["ask"]
    assert ask["used"] == 121
    assert ask["unlimited"] is True
    assert ask["vip_active"] is False
