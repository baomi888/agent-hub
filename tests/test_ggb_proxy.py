"""AiGGB LLM 代理（api/ggb.py）离线测试：不触网、不写真实配额库。"""

from __future__ import annotations

import json
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import ggb
from core import config, ggb_access, llm_gate
from core.auth import get_current_user


class FakeStreamResp:
    def __init__(self, status_code: int, chunks: list[bytes], content_type: str = "text/event-stream"):
        self.status_code = status_code
        self._chunks = chunks
        self.headers = {"content-type": content_type}
        self.closed = False

    async def aiter_raw(self):
        for c in self._chunks:
            yield c

    async def aread(self) -> bytes:
        return b"".join(self._chunks)

    async def aclose(self):
        self.closed = True


class FakeAsyncClient:
    """拦截 api.ggb 里创建的 httpx.AsyncClient，把上游响应录制在类属性上。"""

    last_url: str | None = None
    last_headers: dict | None = None
    last_body: dict | None = None
    next_status: int = 200
    next_chunks: list[bytes] = []
    next_ctype: str = "text/event-stream"
    last_instance: FakeAsyncClient | None = None

    def __init__(self, *args, **kwargs):
        self.closed = False
        FakeAsyncClient.last_instance = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    def build_request(self, method, url, content=None, headers=None):
        FakeAsyncClient.last_url = url
        FakeAsyncClient.last_headers = headers
        FakeAsyncClient.last_body = json.loads(content.decode("utf-8"))
        return {"url": url, "content": content, "headers": headers}

    async def send(self, req, stream=True):
        return FakeStreamResp(FakeAsyncClient.next_status, FakeAsyncClient.next_chunks, FakeAsyncClient.next_ctype)

    async def aclose(self):
        self.closed = True


@pytest.fixture()
def client(monkeypatch):
    FakeAsyncClient.last_url = None
    FakeAsyncClient.last_headers = None
    FakeAsyncClient.last_body = None
    FakeAsyncClient.next_status = 200
    FakeAsyncClient.next_ctype = "text/event-stream"
    FakeAsyncClient.next_chunks = [
        b'data: {"choices":[{"delta":{"reasoning_content":"think-1"}}]}\n\n',
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1",'
        b'"function":{"name":"create_circle","arguments":"{}"}}]}}]}\n\n',
        b"data: [DONE]\n\n",
    ]

    # 隔离配额：不碰本地 SQLite，只模拟计数行为
    state = {"used": 0}
    monkeypatch.setattr(ggb.quota, "hit", lambda *a, **k: 1)

    def fake_consume_key(key, kind, limit, n=1):
        if state["used"] + n > limit:
            raise ggb.quota.QuotaExceeded(kind, limit)
        state["used"] += n
        return state["used"]

    monkeypatch.setattr(ggb.quota, "consume_key", fake_consume_key)
    monkeypatch.setattr(ggb.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "srv-ds-key", raising=False)
    monkeypatch.setattr(config, "DEEPSEEK_BASE_URL", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "DEEPSEEK_MODEL", "srv-ds-model", raising=False)
    monkeypatch.setattr(config, "VISION_API_KEY", "srv-vl-key", raising=False)
    monkeypatch.setattr(config, "VISION_BASE_URL", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "VISION_MODEL", "srv-vl-model", raising=False)
    monkeypatch.setattr(config, "GGB_RPM_LIMIT", 40, raising=False)
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 300, raising=False)
    monkeypatch.setattr(config, "GGB_TRIAL_DAYS", 3, raising=False)
    monkeypatch.setattr(config, "GGB_OPEN_START", "", raising=False)
    monkeypatch.setattr(config, "GGB_OPEN_END", "", raising=False)
    monkeypatch.setattr(config, "ADMIN_UIDS", [], raising=False)
    # 默认测试账号按生效中 VIP 处理，不读真实本地库
    monkeypatch.setattr(ggb_access.event_assets, "vip_until", lambda uid: int(time.time()) + 86400)
    monkeypatch.setattr(ggb_access.account, "get_user", lambda uid: {"created_at": int(time.time())})

    app = FastAPI()
    app.include_router(ggb.router, prefix="/api/ggb")
    app.dependency_overrides[get_current_user] = lambda: "uid-test-1"
    with TestClient(app) as c:
        c._quota_state = state  # type: ignore[attr-defined]
        yield c


def test_unauthenticated_returns_401(client):
    # 去掉 override，直接替换依赖为抛 401（模拟无有效 Cookie/token）
    async def reject():
        raise HTTPException(status_code=401, detail="未登录")

    client.app.dependency_overrides[get_current_user] = reject
    r = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 401


def test_streams_and_preserves_tools_and_reasoning(client):
    before = llm_gate.snapshot().get("inflight", 0)
    payload = {
        "model": "deepseek-flash",
        "stream": True,
        "reasoning_effort": "high",
        "tools": [{"type": "function", "function": {"name": "create_circle", "parameters": {}}}],
        "messages": [
            {"role": "user", "content": "画圆"},
            {"role": "assistant", "content": "", "reasoning_content": "prev-think", "tool_calls": []},
            {"role": "tool", "tool_call_id": "c0", "content": "ok"},
        ],
    }
    r = client.post("/api/ggb/v1/chat/completions", json=payload)
    assert r.status_code == 200
    assert r.headers.get("x-accel-buffering") == "no"
    # SSE 字节原样透传（含 reasoning_content 与 tool_calls）
    assert "think-1" in r.text
    assert "create_circle" in r.text
    assert "data: [DONE]" in r.text

    # 转发到上游：字段不丢、model 改写、鉴权换成服务端 Key
    sent = FakeAsyncClient.last_body
    assert sent["model"] == "srv-ds-model"
    assert sent["reasoning_effort"] == "high"
    assert sent["tools"][0]["function"]["name"] == "create_circle"
    assert sent["messages"][1]["reasoning_content"] == "prev-think"
    assert sent["messages"][2]["role"] == "tool"
    assert FakeAsyncClient.last_url == "https://api.deepseek.com/chat/completions"
    assert FakeAsyncClient.last_headers["Authorization"] == "Bearer srv-ds-key"
    # 并发名额已释放
    assert llm_gate.snapshot().get("inflight", 0) == before


def test_vision_routing_uses_vision_config(client):
    payload = {
        "model": "deepseek-flash",
        "stream": False,
        "messages": [
            {"role": "user", "content": [
                {"type": "text", "text": "识别这道题"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ]}
        ],
    }
    FakeAsyncClient.next_ctype = "application/json"
    FakeAsyncClient.next_chunks = [b'{"choices":[{"message":{"content":"ok"}}]}']
    r = client.post("/api/ggb/v1/chat/completions", json=payload)
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == "ok"
    assert FakeAsyncClient.last_body["model"] == "srv-vl-model"
    assert FakeAsyncClient.last_headers["Authorization"] == "Bearer srv-vl-key"


def test_upstream_non_2xx_passthrough_and_ticket_release(client):
    before = llm_gate.snapshot().get("inflight", 0)
    FakeAsyncClient.next_status = 429
    FakeAsyncClient.next_ctype = "application/json"
    FakeAsyncClient.next_chunks = [b'{"error":{"message":"Upstream RPM exceeded","type":"rate_limit_exceeded"}}']
    r = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 429
    assert r.json()["error"]["message"] == "Upstream RPM exceeded"
    assert "detail" not in r.json()
    assert llm_gate.snapshot().get("inflight", 0) == before


def test_daily_quota_exceeded_returns_429_without_calling_upstream(client, monkeypatch):
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 1, raising=False)
    FakeAsyncClient.next_ctype = "application/json"
    FakeAsyncClient.next_chunks = [b'{"choices":[{"message":{"content":"ok"}}]}']
    r1 = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r1.status_code == 200
    FakeAsyncClient.last_body = None
    r2 = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r2.status_code == 429
    assert FakeAsyncClient.last_body is None  # 超限后没有再打上游


def test_non_vip_new_user_trial_allowed(client, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(ggb_access.event_assets, "vip_until", lambda uid: 0)
    monkeypatch.setattr(ggb_access.account, "get_user", lambda uid: {"created_at": now - 2 * 86400})
    r = client.get("/api/ggb/access")
    assert r.json()["allowed"] is True and r.json()["reason"] == "trial"
    FakeAsyncClient.next_ctype = "application/json"
    FakeAsyncClient.next_chunks = [b'{"choices":[{"message":{"content":"ok"}}]}']
    r2 = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r2.status_code == 200


def test_non_vip_expired_trial_forbidden(client, monkeypatch):
    before = llm_gate.snapshot().get("inflight", 0)
    now = int(time.time())
    monkeypatch.setattr(ggb_access.event_assets, "vip_until", lambda uid: 0)
    monkeypatch.setattr(ggb_access.account, "get_user", lambda uid: {"created_at": now - 10 * 86400})
    r = client.get("/api/ggb/access")
    assert r.json()["allowed"] is False and r.json()["reason"] == "vip_required"
    r2 = client.post(
        "/api/ggb/v1/chat/completions",
        json={"model": "x", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r2.status_code == 403
    assert r2.json()["error"]["type"] == "permission_denied"
    assert llm_gate.snapshot().get("inflight", 0) == before  # 403 未抢占并发名额


def test_finals_week_open_window_allows_non_vip(client, monkeypatch):
    import datetime as dt

    now = int(time.time())
    today = dt.date.today().isoformat()
    monkeypatch.setattr(ggb_access.event_assets, "vip_until", lambda uid: 0)
    monkeypatch.setattr(ggb_access.account, "get_user", lambda uid: {"created_at": now - 100 * 86400})
    monkeypatch.setattr(config, "GGB_OPEN_START", today, raising=False)
    monkeypatch.setattr(config, "GGB_OPEN_END", today, raising=False)
    r = client.get("/api/ggb/access")
    assert r.json()["allowed"] is True and r.json()["reason"] == "open_window"
