"""回归：发完问题立刻切走（HTTP 请求被取消），本轮提问必须仍然落库。

复现线上反馈（2026-12-05）：
    普通用户发完一句话、还没等到回答就切到另一个界面，回到对话时那条问题不见了。
    用户以为是压缩把问题压掉了，其实是**提问从来没进过库**：
    `_chat_stream_impl` 里 `store.add_message(uid, sid, "user", ...)` 排在
    `_plan_route`（一次模型调用）、定位解析等慢操作**之后**；前端切界面会 abort
    这次 fetch，ASGI 反手取消请求任务，取消点正好落在那几个 await 上 ——
    那句 add_message 永远执行不到，库里只有更早的历史，刷新/切回来自然"问题消失"。

这个文件守的就是顺序：**先落提问，再去做准备**。
用真实注册的普通用户（不是管理员，绕不过任何配额/限流分支），
在进程内直接调用 chat 路由（SSE 流读到一半就取消，等价于浏览器切页 abort）。

跑法：python tests/test_question_after_nav.py
"""

import asyncio
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

# 临时库必须留在工作区内：%TEMP% 在沙箱里不可写；AGENT_HUB_DB 是 core/session.py 的测试缝
_TMP = tempfile.mkdtemp(prefix="chat_nav_", dir=_ROOT)
os.environ["AGENT_HUB_DB"] = os.path.join(_TMP, "nav.db")
os.environ["DATA_DIR"] = os.path.join(_TMP, "data")
os.environ["ADMIN_USERNAMES"] = ""  # 普通用户：不能被管理员白名单放行
os.environ.setdefault("ALLOW_SIGNUP", "1")
os.environ["AUTH_RETURN_TOKEN"] = "1"  # 注册/登录响应体带 token，免 Cookie 罐子

from starlette.requests import Request  # noqa: E402

import api.chat as chat  # noqa: E402
from core import account  # noqa: E402
from core import session as store  # noqa: E402


def _fake_request() -> Request:
    """最小 ASGI scope：这条路径只看 URI，不读 body/headers。"""
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/chat/stream",
            "raw_path": b"/api/chat/stream",
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 80),
        }
    )


async def _slow_plan(*_a, **_k):
    """模拟准备阶段慢：真实实现里 `_plan_route` 要发一次路由模型请求。"""
    await asyncio.sleep(30)
    raise AssertionError("准备阶段不该跑完")


async def _fast_plan(*_a, **_k):
    """准备阶段立刻返回：用来验证"不取消"的正常路径没被改坏。"""
    return chat.PlannedRoute("llm", "agent", False, False, "test")


async def _drain(resp) -> None:
    async for _chunk in resp.body_iterator:
        pass


def _ask_then_leave(uid: str, sid: str, question: str, wait: float = 0.4) -> None:
    """发一条问题，0.4 秒就取消 —— 等价于用户切走界面 abort 掉 fetch。"""
    req = chat.ChatRequest(sid=sid, question=question)

    async def run() -> None:
        # 关键：准备阶段（_plan_route 等）就在 handler 里 await，返回 StreamingResponse
        # 之前就跑了。所以"取消"必须包住 chat_stream 这次调用本身 —— 这正是浏览器
        # abort fetch 时 ASGI 做的事。
        try:
            resp = await asyncio.wait_for(
                chat.chat_stream(req, _fake_request(), uid), wait
            )
        except (asyncio.TimeoutError, asyncio.CancelledError):
            return
        try:
            await asyncio.wait_for(_drain(resp), wait)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass

    asyncio.run(run())


def _ask_and_read_first_frame(uid: str, sid: str, question: str) -> str:
    """发一条问题，只读 SSE 第一帧就关掉流。"""
    req = chat.ChatRequest(sid=sid, question=question)

    async def run() -> str:
        resp = await chat.chat_stream(req, _fake_request(), uid)
        it = resp.body_iterator
        frame = await it.__anext__()
        await it.aclose()  # 触发 finally：名额归还、空壳收尾
        return frame

    return asyncio.run(run())


async def _http_scenario() -> None:
    """走真正的 HTTP 栈（ASGI + 登录态 + SSE），0.4 秒后 cancel 掉请求。

    这是最贴近浏览器行为的版本：`/api/chat/stream` 的响应头在准备阶段之后才发，
    所以"取消"落在 handler 内部那些 await 上，和切界面 abort fetch 一样。
    """
    import httpx

    import main as app_main

    transport = httpx.ASGITransport(app=app_main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://nav.test") as client:
        reg = await client.post(
            "/api/auth/register/",
            json={"username": "nav_http", "password": "pw-12345678"},
        )
        assert reg.status_code == 200, f"普通用户注册失败：{reg.status_code} {reg.text}"
        body = reg.json()
        token, uid = body.get("token"), body["id"]
        assert token, f"响应体没带 token：{body}"
        sid = store.create_conversation(uid, "HTTP 切界面")["id"]

        chat._plan_route = _slow_plan  # noqa: SLF001
        task = asyncio.create_task(
            client.post(
                "/api/chat/stream",
                headers={"X-Auth-Token": token},
                json={"sid": sid, "question": "HTTP 层这条问题也必须留下"},
            )
        )
        await asyncio.sleep(0.4)
        task.cancel()  # = 浏览器切走，abort 掉这次 fetch
        try:
            await task
        except BaseException:  # noqa: BLE001 —— 取消/断连都算预期
            pass

    msgs = store.get_messages(uid, sid, include_system=False)
    assert any("HTTP 层这条问题也必须留下" in (m["content"] or "") for m in msgs), (
        f"HTTP 层取消后提问丢失：{msgs}"
    )


def main() -> int:
    raw = account.create_user("nav_probe", "pw-12345678")
    uid = raw["id"]
    sid = store.create_conversation(uid, "切界面测试")["id"]

    # ---- 场景 1：发完立刻切走（请求被取消）----
    chat._plan_route = _slow_plan  # noqa: SLF001 —— 测试缝
    _ask_then_leave(uid, sid, "这条问题必须留下")

    msgs = store.get_messages(uid, sid, include_system=False)
    print("落库消息：", [(m["role"], (m["content"] or "")[:24]) for m in msgs])

    users = [m for m in msgs if m["role"] == "user"]
    assert any("这条问题必须留下" in (m["content"] or "") for m in users), (
        "提问没有落库：发完立刻切走，问题就从历史里消失了"
    )

    # 空壳要收拾干净：不能留一条永远 streaming 的助手行（前端会整条跳过）
    leftovers = [m for m in msgs if m["role"] == "assistant"]
    assert not leftovers, f"准备阶段被取消后不该留助手空壳：{leftovers}"

    # ---- 场景 2：准备阶段正常走完（不取消），顺序没被改坏 ----
    chat._plan_route = _fast_plan  # noqa: SLF001
    first = _ask_and_read_first_frame(uid, sid, "第二条问题")
    assert first and "message_start" in first, f"首帧不是 message_start：{first!r}"

    msgs2 = store.get_messages(uid, sid, include_system=False)
    users2 = [m for m in msgs2 if m["role"] == "user"]
    assert [m["content"] for m in users2] == ["这条问题必须留下", "第二条问题"], (
        f"提问落库顺序/条数不对：{[m['content'] for m in users2]}"
    )
    shells = [m for m in msgs2 if m["role"] == "assistant"]
    assert not shells, (
        f"读完首帧就关闭 → 空正文的空壳应该被收掉，实际还剩：{shells}"
    )

    # ---- 场景 3：真 HTTP 栈（注册普通用户 + 登录态 + SSE），中途 cancel ----
    asyncio.run(_http_scenario())

    print("PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print(f"FAIL: {e}")
        sys.exit(1)
