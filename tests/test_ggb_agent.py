from __future__ import annotations

"""后端 LangChain GGB Agent 与浏览器画布工具桥的离线测试（不访问真实模型/外部网络）。"""

import asyncio
import json
import threading
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk

from agent.ggb_builder import GGBToolBridge, build_ggb_tools
from api import ggb as ggb_api
from api.ggb import GGBToolResultRequest
from core import config
from core.auth import get_current_user


def test_tool_bridge_roundtrip_and_schema():
    bridge = GGBToolBridge(tool_timeout=2.0)
    tools = build_ggb_tools(bridge)
    assert len(tools) == 26
    circle = next(t for t in tools if t.name == "create_circle")
    assert "radius" in circle.tool_call_schema["properties"]

    async def main():
        task = asyncio.create_task(circle.ainvoke({"radius": 3}))
        # 消费侧收到 tool_call 事件并回传
        ev = await asyncio.wait_for(bridge.events.get(), timeout=1)
        assert ev["type"] == "tool_call" and ev["name"] == "create_circle"
        assert ev["args"] == {"radius": 3}
        assert bridge.complete_tool(ev["id"], '{"success":true,"result":"circle1"}') is True
        # 重复回传不生效
        assert bridge.complete_tool(ev["id"], '{"success":false}') is False
        out = await asyncio.wait_for(task, timeout=1)
        assert json.loads(out)["success"] is True
        res_ev = await asyncio.wait_for(bridge.events.get(), timeout=1)
        assert res_ev["type"] == "tool_result" and res_ev["ok"] is True
        bridge.cancel_all()

    asyncio.run(main())


def test_tool_bridge_timeout_returns_observation():
    async def main():
        bridge = GGBToolBridge(tool_timeout=0.05)
        out = await bridge.run_tool("list_objects", {}, "safe")
        data = json.loads(out)
        assert data["success"] is False
        assert "超时" in data["error"]
        bridge.cancel_all()

    asyncio.run(main())


def test_tool_budget_cap_short_circuits():
    async def main():
        bridge = GGBToolBridge(tool_timeout=0.05, max_tool_calls=1)
        # 第一次真实发出（超时结束）
        await bridge.run_tool("list_objects", {}, "safe")
        # 第二次超过预算直接返回提示，不推送 tool_call 事件
        bridge.events.get_nowait()  # 第一次 tool_call
        bridge.events.get_nowait()  # 第一次 tool_result
        out = await bridge.run_tool("list_objects", {}, "safe")
        assert "预算上限" in out
        assert bridge.events.empty()
        bridge.cancel_all()

    asyncio.run(main())


class _FakeAgent:
    """模拟 LangGraph Agent：调一次画布工具，再流出文本 token 与最终 AI 消息。"""

    def __init__(self, bridge: GGBToolBridge):
        self.bridge = bridge

    async def astream(self, _input, config=None, stream_mode=None):
        raw = await self.bridge.run_tool("create_circle", {"radius": 3}, "safe")
        assert json.loads(raw)["success"] is True
        yield ("messages", (AIMessageChunk(content="圆已画好"), {}))
        yield ("updates", {"model": {"messages": [AIMessage(content="圆已画好，半径 3。")]}})


@pytest.fixture
def ggb_client(monkeypatch):
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "sk-test-dummy", raising=False)
    monkeypatch.setattr(config, "GGB_RPM_LIMIT", 0, raising=False)
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 0, raising=False)
    monkeypatch.setattr(ggb_api, "evaluate_ggb_access", _allow_all)

    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(ggb_api.router, prefix="/api/ggb")

    current_uid = {"uid": "u-test"}
    app.dependency_overrides[get_current_user] = lambda: current_uid["uid"]
    monkeypatch.setattr(ggb_api, "build_ggb_agent", lambda bridge, sp, model=None: _FakeAgent(bridge))
    ggb_api._GGB_SESSIONS.clear()
    ggb_api._USER_ACTIVE_RUNS.clear()
    client = TestClient(app)
    client.current_uid = current_uid  # type: ignore[attr-defined]
    yield client
    ggb_api._GGB_SESSIONS.clear()
    ggb_api._USER_ACTIVE_RUNS.clear()


async def _allow_all(_uid):
    return {"allowed": True, "reason": "test", "trial_remaining_sec": 0, "vip_until": 0}


def test_agent_stream_end_to_end_with_browser_tool_result(ggb_client):
    """起真实本机 uvicorn 测双向流：TestClient 1.8 会把响应缓冲到完成才返回，测不了中途回传。"""
    import socket

    import httpx
    import uvicorn

    app = FastAPI()
    app.include_router(ggb_api.router, prefix="/api/ggb")
    app.dependency_overrides[get_current_user] = lambda: "u-test"

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    cfg = uvicorn.Config(app, log_level="error")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    deadline = time.time() + 5
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    assert server.started

    base = f"http://127.0.0.1:{port}/api/ggb"
    try:
        sid = None
        tool_seen = None
        done = None
        with httpx.Client(timeout=10.0) as stream_client, httpx.Client(timeout=5.0) as cb_client:
            with stream_client.stream(
                "POST", f"{base}/agent/stream", json={"question": "画半径3的圆", "system_prompt": "画圆"}
            ) as r:
                assert r.status_code == 200
                for line in r.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    ev = json.loads(line[6:])
                    if ev["type"] == "session":
                        sid = ev["session_id"]
                    elif ev["type"] == "tool_call":
                        tool_seen = ev
                        ok = cb_client.post(
                            f"{base}/agent/tool-result",
                            json={
                                "session_id": sid,
                                "tool_call_id": ev["id"],
                                "result": '{"success":true,"result":"circle1"}',
                            },
                        )
                        assert ok.status_code == 200 and ok.json()["ok"] is True
                    elif ev["type"] == "done":
                        done = ev
                        break
        assert tool_seen is not None and tool_seen["name"] == "create_circle"
        assert done is not None and done["text"] == "圆已画好，半径 3。" and done["tool_calls"] == 1
        assert sid is not None and len(ggb_api._GGB_SESSIONS[sid]["history"]) == 2
    finally:
        server.should_exit = True
        t.join(timeout=5)


def test_tool_result_rejects_cross_user():
    # 同步入口包 asyncio.run：CI 只装 pytest（无 pytest-asyncio 插件），避免 async 用例不被执行
    asyncio.run(_test_tool_result_rejects_cross_user_impl())


async def _test_tool_result_rejects_cross_user_impl():
    ggb_api._GGB_SESSIONS["s-other"] = {
        "uid": "user-a",
        "bridge": GGBToolBridge(),
    }
    try:
        with pytest.raises(HTTPException) as ei:
            await ggb_api.ggb_agent_tool_result(
                GGBToolResultRequest(session_id="s-other", tool_call_id="tc_1", result="{}"),
                uid="user-b",
            )
        assert ei.value.status_code == 403
    finally:
        ggb_api._GGB_SESSIONS.pop("s-other", None)


def test_agent_stream_denied_for_non_vip(ggb_client, monkeypatch):
    async def _deny(_uid):
        return {"allowed": False, "reason": "vip_required", "trial_remaining_sec": 0, "vip_until": 0}

    monkeypatch.setattr(ggb_api, "evaluate_ggb_access", _deny)
    r = ggb_client.post("/api/ggb/agent/stream", json={"question": "画圆"})
    assert r.status_code == 403


class _FakeReq:
    def __init__(self):
        self.disconnected = False

    async def is_disconnected(self):
        return self.disconnected


class _HangingAgent:
    """模拟卡在画布工具等待里的 Agent：只有 bridge.cancel_all() 才能让它退出。"""

    def __init__(self, bridge: GGBToolBridge):
        self.bridge = bridge

    async def astream(self, _input, config=None, stream_mode=None):
        try:
            await self.bridge.run_tool("create_circle", {"radius": 1}, "safe")
        except (asyncio.CancelledError, Exception):
            pass
        if False:
            yield None


class _QuickAgent:
    def __init__(self, text="完成"):
        self.text = text

    async def astream(self, _input, config=None, stream_mode=None):
        yield ("updates", {"model": {"messages": [AIMessage(content=self.text)]}})


async def _drain_async_gen(it, timeout=6.0):
    async def _consume():
        return [x async for x in it]
    return await asyncio.wait_for(_consume(), timeout=timeout)


def test_same_user_new_run_preempts_stuck_run_without_409(monkeypatch):
    # 同步入口包 asyncio.run：CI 只装 pytest（无 pytest-asyncio 插件），避免 async 用例不被执行
    asyncio.run(_test_same_user_new_run_preempts_stuck_run_without_409_impl(monkeypatch))


async def _test_same_user_new_run_preempts_stuck_run_without_409_impl(monkeypatch):
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "sk-test-dummy", raising=False)
    monkeypatch.setattr(config, "GGB_RPM_LIMIT", 0, raising=False)
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 0, raising=False)
    monkeypatch.setattr(ggb_api, "evaluate_ggb_access", _allow_all)

    agents = [_HangingAgent, _HangingAgent]
    monkeypatch.setattr(ggb_api, "build_ggb_agent", lambda b, sp, model=None: agents.pop(0)(b))

    uid = "u-preempt"
    ggb_api._GGB_SESSIONS.clear()
    ggb_api._USER_ACTIVE_RUNS.clear()
    req1, req2 = _FakeReq(), _FakeReq()
    try:
        r1 = await ggb_api.ggb_agent_stream(ggb_api.GGBAgentRunRequest(question="画圆1"), req1, uid=uid)
        assert r1.status_code == 200
        it1 = r1.body_iterator
        sid1_frame = await asyncio.wait_for(it1.__anext__(), timeout=1)
        sid1 = json.loads(sid1_frame.decode().split("data: ", 1)[1])["session_id"]
        assert ggb_api._USER_ACTIVE_RUNS[uid] == sid1

        # 第二个任务到来：直接抢占旧任务而不是 409
        r2 = await ggb_api.ggb_agent_stream(ggb_api.GGBAgentRunRequest(question="画圆2"), req2, uid=uid)
        assert r2.status_code == 200
        it2 = r2.body_iterator
        sid2_frame = await asyncio.wait_for(it2.__anext__(), timeout=1)
        sid2 = json.loads(sid2_frame.decode().split("data: ", 1)[1])["session_id"]
        assert sid2 != sid1
        assert ggb_api._USER_ACTIVE_RUNS[uid] == sid2
        assert ggb_api._GGB_SESSIONS[sid2]["running"] is True

        # 让旧流自然收尾：绝不能把新会话的 running / task / 活跃锁清掉
        await _drain_async_gen(it1, timeout=5.0)
        assert ggb_api._USER_ACTIVE_RUNS[uid] == sid2
        assert ggb_api._GGB_SESSIONS[sid2]["running"] is True
        assert ggb_api._GGB_SESSIONS[sid2]["task"] is not None

        # 清理第 2 个任务
        await ggb_api.ggb_agent_cancel(ggb_api.GGBCancelRequest(session_id=sid2), uid=uid)
        await _drain_async_gen(it2, timeout=5.0)
        assert uid not in ggb_api._USER_ACTIVE_RUNS
        assert ggb_api._GGB_SESSIONS[sid2]["running"] is False
    finally:
        ggb_api._GGB_SESSIONS.clear()
        ggb_api._USER_ACTIVE_RUNS.clear()


def test_client_disconnect_releases_run_lock_while_tool_pending(monkeypatch):
    # 同步入口包 asyncio.run：CI 只装 pytest（无 pytest-asyncio 插件），避免 async 用例不被执行
    asyncio.run(_test_client_disconnect_releases_run_lock_while_tool_pending_impl(monkeypatch))


async def _test_client_disconnect_releases_run_lock_while_tool_pending_impl(monkeypatch):
    """工具仍在等浏览器回传（默认 90s 超时）时断连，流必须在 ~2s 看门狗周期内释放锁。"""
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "sk-test-dummy", raising=False)
    monkeypatch.setattr(config, "GGB_RPM_LIMIT", 0, raising=False)
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 0, raising=False)
    monkeypatch.setattr(ggb_api, "evaluate_ggb_access", _allow_all)
    monkeypatch.setattr(ggb_api, "build_ggb_agent", lambda b, sp, model=None: _HangingAgent(b))

    uid = "u-disconnect"
    ggb_api._GGB_SESSIONS.clear()
    ggb_api._USER_ACTIVE_RUNS.clear()
    req = _FakeReq()
    try:
        r = await ggb_api.ggb_agent_stream(ggb_api.GGBAgentRunRequest(question="画圆"), req, uid=uid)
        assert r.status_code == 200
        it = r.body_iterator
        first = await asyncio.wait_for(it.__anext__(), timeout=1)
        sid = json.loads(first.decode().split("data: ", 1)[1])["session_id"]
        assert ggb_api._USER_ACTIVE_RUNS.get(uid) == sid

        req.disconnected = True  # 模拟用户关页面/切卡片销毁 iframe
        await _drain_async_gen(it, timeout=6.0)  # 若仍卡在 90s 工具超时这里必超时失败
        assert uid not in ggb_api._USER_ACTIVE_RUNS
        assert ggb_api._GGB_SESSIONS[sid]["running"] is False
    finally:
        ggb_api._GGB_SESSIONS.clear()
        ggb_api._USER_ACTIVE_RUNS.clear()


def test_reused_session_gets_fresh_cancel_event(monkeypatch):
    # 同步入口包 asyncio.run：CI 只装 pytest（无 pytest-asyncio 插件），避免 async 用例不被执行
    asyncio.run(_test_reused_session_gets_fresh_cancel_event_impl(monkeypatch))


async def _test_reused_session_gets_fresh_cancel_event_impl(monkeypatch):
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "sk-test-dummy", raising=False)
    monkeypatch.setattr(config, "GGB_RPM_LIMIT", 0, raising=False)
    monkeypatch.setattr(config, "GGB_DAILY_CALL_LIMIT", 0, raising=False)
    monkeypatch.setattr(ggb_api, "evaluate_ggb_access", _allow_all)
    monkeypatch.setattr(ggb_api, "build_ggb_agent", lambda b, sp, model=None: _QuickAgent("ok"))

    uid = "u-reuse"
    ggb_api._GGB_SESSIONS.clear()
    ggb_api._USER_ACTIVE_RUNS.clear()
    try:
        r1 = await ggb_api.ggb_agent_stream(ggb_api.GGBAgentRunRequest(question="画圆"), _FakeReq(), uid=uid)
        await _drain_async_gen(r1.body_iterator, timeout=5.0)
        sid = ggb_api._USER_ACTIVE_RUNS.get(uid)
        # sid 已释放，找 session 字典里该用户的会话
        sids = [k for k, v in ggb_api._GGB_SESSIONS.items() if v["uid"] == uid]
        assert len(sids) == 1
        sid = sids[0]
        old_ev = ggb_api._GGB_SESSIONS[sid]["cancel_event"]
        old_ev.set()  # 模拟旧轮曾被取消

        r2 = await ggb_api.ggb_agent_stream(
            ggb_api.GGBAgentRunRequest(question="接着画", session_id=sid, reset=False), _FakeReq(), uid=uid
        )
        await _drain_async_gen(r2.body_iterator, timeout=5.0)
        new_ev = ggb_api._GGB_SESSIONS[sid]["cancel_event"]
        assert new_ev is not old_ev
        assert old_ev.is_set() is True
        assert new_ev.is_set() is False
    finally:
        ggb_api._GGB_SESSIONS.clear()
        ggb_api._USER_ACTIVE_RUNS.clear()
