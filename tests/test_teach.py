"""新课程的追问接口，模拟上游，完全不访问外网或账号数据库。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import teach

EXPLANATION = "要用每个班的人数做权重。"
BODY = {"topic": "mean", "explanation": EXPLANATION}
ROUTE = "/api/teach/question"


def app_with_teach() -> FastAPI:
    app = FastAPI()
    app.include_router(teach.router, prefix="/api/teach")
    return app


@pytest.fixture
def room(monkeypatch):
    app = app_with_teach()
    app.dependency_overrides[teach.get_current_user] = lambda: "test-learner"
    monkeypatch.setattr(teach.config, "DEEPSEEK_API_KEY", "offline-placeholder")
    monkeypatch.setattr(teach.quota, "hit", Mock())
    monkeypatch.setattr(teach.quota, "consume", Mock())
    invoke = AsyncMock()
    monkeypatch.setattr(teach, "get_llm", lambda **_: SimpleNamespace(ainvoke=invoke))
    with TestClient(app) as client:
        yield client, invoke


def test_private():
    with TestClient(app_with_teach()) as client:
        assert client.get("/api/teach/capabilities").status_code == 401
        assert client.post(ROUTE, json=BODY).status_code == 401


def test_no_model(room, monkeypatch):
    client, invoke = room
    monkeypatch.setattr(teach.config, "DEEPSEEK_API_KEY", "")
    assert client.get("/api/teach/capabilities").json() == {"available": False}
    assert client.post(ROUTE, json=BODY).status_code == 503
    teach.quota.consume.assert_not_called()
    invoke.assert_not_awaited()


def test_question_has_no_verdict(room):
    client, invoke = room
    result = {"focus": "boundary", "quote": "每个班的人数"}
    invoke.return_value = SimpleNamespace(content=json.dumps(result))
    response = client.post(ROUTE, json=BODY)
    assert response.status_code == 200
    assert response.json() == result
    teach.quota.hit.assert_called_once_with("test-learner")
    teach.quota.consume.assert_called_once_with("test-learner", "ask")
    messages = invoke.await_args.args[0]
    assert json.loads(messages[1][1])["explanation"] == EXPLANATION
    assert "test-learner" not in str(messages)


@pytest.mark.parametrize(
    "updates",
    [{"topic": "other"}, {"explanation": "  "}, {"explanation": "数" * 361}, {"user": "other"}, {"score": 100}],
)
def test_bad_input(room, updates):
    client, invoke = room
    assert client.post(ROUTE, json={**BODY, **updates}).status_code == 422
    teach.quota.consume.assert_not_called()
    invoke.assert_not_awaited()


@pytest.mark.parametrize(
    "value",
    [
        "broken",
        '{"focus":"pass","quote":"权重"}',
        '{"focus":"why","quote":"不在原文"}',
        '{"focus":"why","quote":"权重","score":100}',
        [],
        None,
    ],
)
def test_untrusted_model_output(room, value):
    client, invoke = room
    invoke.return_value = SimpleNamespace(content=value)
    response = client.post(ROUTE, json=BODY)
    assert response.status_code == 502
    assert set(response.json()) == {"detail"}
    assert "权重" not in response.text


def test_upstream_error_is_private(room):
    client, invoke = room
    invoke.side_effect = RuntimeError("provider detail")
    response = client.post(ROUTE, json=BODY)
    assert response.status_code == 502
    assert "provider detail" not in response.text
    teach.quota.consume.assert_called_once()


def test_busy_gate_not_charged(room, monkeypatch):
    client, invoke = room
    monkeypatch.setattr(teach.llm_gate, "acquire", AsyncMock(side_effect=teach.llm_gate.Busy(1, 1, 3)))
    response = client.post(ROUTE, json=BODY)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "3"
    teach.quota.consume.assert_not_called()
    invoke.assert_not_awaited()
