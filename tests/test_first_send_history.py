"""First-send requests are retryable without filling history with empty chats."""

import pytest

from core import session


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_db_path", lambda: str(tmp_path / "sessions.db"))
    session._init_db()
    return session


def test_first_send_visible_only_after_message(store):
    chat = store.create_conversation("a", kb_id="math", request_id="first")
    assert store.list_conversations("a") == []
    assert store.create_conversation("a", request_id="first") == chat
    store.add_message("a", chat["id"], "user", "question")
    assert [item["id"] for item in store.list_conversations("a")] == [chat["id"]]
    assert store.get_conversation("a", chat["id"])["kb_id"] == "math"


def test_request_scope_and_legacy_history(store):
    a = store.create_conversation("a", request_id="same")
    b = store.create_conversation("b", request_id="same")
    assert a["id"] != b["id"]
    assert store.get_conversation("a", b["id"]) is None
    store.create_conversation("a")
    store.create_conversation("a")
    assert len(store.list_conversations("a")) == 2
    assert not store.list_conversations("b")
