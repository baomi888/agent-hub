from __future__ import annotations

"""AiGGB（GeoGebra 动态图工作台）的 OpenAI 兼容 LLM 代理。

为什么需要这个端点
------------------
AiGGB 原版是纯前端应用：浏览器直接 fetch OpenAI 兼容的 `/chat/completions`
并自带用户的 API Key。接入 agent-hub 后安全模型改为：
  - 前端零密钥：只持有登录 Cookie（HttpOnly `baomi_session`），不接触真实模型 Key；
  - 本端点用服务端 `config.DEEPSEEK_*` / `config.VISION_*` 向上游发起请求，
    流式 SSE 字节级透传，非 2xx 响应原样透传（AiGGB 自己按上游状态码做降级/重试）。

为什么转发原始 JSON 而不走 `ChatOpenAI`
---------------------------------------
AiGGB 依赖 DeepSeek 的非标准扩展字段 `reasoning_content`（多轮带 tools 必须回传，
见上游 `aiClient.ts` 的 `mustRoundtripReasoning`），以及 `reasoning_effort`、
`tools` 流式 `tool_calls` 增量。经过 LangChain 消息对象转换容易丢字段，
这里只在 payload 上改写 `model` 字段，其余键原样发给上游。

挂载路径（main.py）：prefix="/api/ggb" → POST /api/ggb/v1/chat/completions
前端 AiGGB 侧实际请求 URL：{GGB_PROXY_BASE_URL}/chat/completions，其中
baseURL 配成 `/api/ggb/v1` 时与上面完全对齐。
"""

import asyncio
import json
import time
import uuid
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from pydantic import BaseModel, Field

from agent.ggb_builder import GGBToolBridge, build_ggb_agent
from core import config, ggb_access, llm_gate, metrics, quota
from core.auth import get_current_user

# 默认要求登录：未登录访问 401，与 api/agent.py 同一约定
router = APIRouter(dependencies=[Depends(get_current_user)])

_MAX_BODY_BYTES = 32 * 1024 * 1024  # 32MB：容纳多模态 data URL 图片与长工具上下文


GGB_ACCESS_DENIED_MSG = (
    "GeoGebra 动态画板当前仅对 VIP 开放（新用户注册前 "
    "3 天内可免费体验；期末周开放期全员可用）。开通 VIP 后即可使用。"
)


def _openai_error(message: str, err_type: str = "invalid_request_error") -> bytes:
    return json.dumps({"error": {"message": message, "type": err_type}}, ensure_ascii=False).encode(
        "utf-8"
    )


async def evaluate_ggb_access(uid: str) -> dict:
    """判定用户能否使用画板（同步判定放 executor 线程，接口层保持 async）。

    规则统一收敛在 core/ggb_access.py：ggb_draw 工具（agent/tools.py）
    与本接口层共用同一套判定，避免"工具说可以、接口又拦下"的矛盾。
    """
    return await asyncio.to_thread(ggb_access.evaluate, uid)


@router.get("/access")
async def get_ggb_access(uid: str = Depends(get_current_user)) -> dict:
    """给宿主前端查询画板入口是否可用（零模型成本、不消耗配额）。"""
    return await evaluate_ggb_access(uid)


def _has_image_messages(messages: list) -> bool:
    """判断本轮上下文里是否含图片输入（决定走视觉模型还是主力文本模型）。"""
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and (
                    part.get("type") == "image_url" or "image_url" in part
                ):
                    return True
        elif isinstance(msg.get("image_url"), dict) or isinstance(msg.get("image_url"), str):
            return True
    return False


def _resolve_upstream(payload: dict) -> tuple[str, str, str, bool]:
    """返回 (base_url, api_key, model, is_vision_default_ds)。

    视觉路由按消息内容判定而非前端传的 model 字符串：前端 4-role 配置里的
    visionModel / agentModel 名字五花八门，按实际载荷里有没有 image_url 最可靠。
    """
    messages = payload.get("messages") or []
    if _has_image_messages(messages):
        base = (config.VISION_BASE_URL or config.DEEPSEEK_BASE_URL).rstrip("/")
        key = config.VISION_API_KEY or config.DEEPSEEK_API_KEY
        model = config.VISION_MODEL or config.DEEPSEEK_MODEL
        is_ds = base == (config.DEEPSEEK_BASE_URL or "").rstrip("/") and key == config.DEEPSEEK_API_KEY
        return base, key, model, is_ds
    base = (config.DEEPSEEK_BASE_URL or "https://api.deepseek.com").rstrip("/")
    return base, config.DEEPSEEK_API_KEY, config.DEEPSEEK_MODEL, True


def _adapt_vision_payload(payload: dict, is_ds: bool) -> None:
    """非 DeepSeek 视觉上游（如百炼 qwen-vl）不认识 DeepSeek 的 `reasoning_effort`。

    仅当视觉上游切到了非 DeepSeek 端点时，按 `VISION_THINKING` 对齐
    `core/llm.py::get_vision_llm` 的 thinking 开关约定；默认 DeepSeek 视觉路径
    保留前端原始 `reasoning_effort`（画图 Agent 的推理参数由 AiGGB 自己调度）。
    """
    if is_ds:
        return
    payload.pop("reasoning_effort", None)
    mode = (config.VISION_THINKING or "").strip().lower()
    if mode in ("disabled", "off", "false"):
        payload["thinking"] = {"type": "disabled"}
    elif mode in ("enabled", "on", "true"):
        payload["thinking"] = {"type": "enabled"}


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    uid: str = Depends(get_current_user),
) -> Response:
    raw = await request.body()
    if not raw:
        return Response(_openai_error("请求体不能为空"), status_code=400, media_type="application/json")
    if len(raw) > _MAX_BODY_BYTES:
        return Response(
            _openai_error("请求体过大", "request_too_large"), status_code=413, media_type="application/json"
        )
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return Response(_openai_error("请求体不是合法 JSON"), status_code=400, media_type="application/json")
    if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list) or not payload["messages"]:
        return Response(
            _openai_error("messages 必须是非空数组"), status_code=400, media_type="application/json"
        )

    # 0) 画板开放权限（VIP / 新用户前 N 天试用 / 期末周全员窗口 / 管理员）
    access = await evaluate_ggb_access(uid)
    if not access["allowed"]:
        metrics.inc("ggb_access_denied", {"reason": access["reason"]})
        return Response(
            _openai_error(GGB_ACCESS_DENIED_MSG, "permission_denied"),
            status_code=403,
            media_type="application/json",
        )

    # 1) 每分钟限流（与主聊天共用限流模块，但按独立 key 前缀计数，不互挤主聊天窗口）
    if config.GGB_RPM_LIMIT > 0:
        try:
            await asyncio.to_thread(quota.hit, f"ggb_rpm:{uid}", config.GGB_RPM_LIMIT)
        except quota.RateLimited as e:
            return Response(
                _openai_error(str(e), "rate_limit_exceeded"),
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": str(max(1, int(e.retry_after)))},
            )

    # 2) 并发闸（必须在发 200 流式响应头之前抢，否则拿到名额前无法回 429）
    try:
        ticket = await llm_gate.acquire()
    except llm_gate.Busy as e:
        return Response(
            _openai_error(str(e), "rate_limit_exceeded"),
            status_code=429,
            media_type="application/json",
            headers={"Retry-After": str(e.retry_after)},
        )

    client: httpx.AsyncClient | None = None
    try:
        # 3) 每日调用配额（放在拿到并发名额之后：排队失败的人不白扣配额）
        # 用 consume_key 是因为它是公开接口且允许调用方直接传 limit，
        # 不必往 core/quota.py 的全局 kind 表里加新键。
        if config.GGB_DAILY_CALL_LIMIT > 0:
            try:
                await asyncio.to_thread(
                    quota.consume_key,
                    f"ggb_call:{uid}",
                    "ggb_call",
                    config.GGB_DAILY_CALL_LIMIT,
                    1,
                )
            except quota.QuotaExceeded as e:
                metrics.inc("ggb_quota_rejected", {})
                ticket.release()
                return Response(
                    _openai_error(str(e), "insufficient_quota"),
                    status_code=429,
                    media_type="application/json",
                )

        base, api_key, model, is_ds = _resolve_upstream(payload)
        if not api_key:
            ticket.release()
            return Response(
                _openai_error("服务端未配置模型 API Key（DEEPSEEK_API_KEY / VISION_API_KEY）", "server_error"),
                status_code=503,
                media_type="application/json",
            )

        payload["model"] = model
        _adapt_vision_payload(payload, is_ds)
        upstream_url = f"{base}/chat/completions"
        timeout = httpx.Timeout(connect=15.0, read=config.GGB_UPSTREAM_TIMEOUT, write=30.0, pool=30.0)
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if payload.get("stream") is True else "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        client = httpx.AsyncClient(timeout=timeout)
        req = client.build_request(
            "POST", upstream_url, content=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers
        )
        try:
            resp = await client.send(req, stream=True)
        except httpx.HTTPError as e:
            await client.aclose()
            ticket.release()
            return Response(
                _openai_error(f"上游模型连接失败：{type(e).__name__}", "upstream_error"),
                status_code=502,
                media_type="application/json",
            )

        # 上游报错（400 参数错 / 401 / 429 限流等）：原状态码 + 原始响应体透传。
        # ★ 不包装成 FastAPI {"detail": ...}：AiGGB 前端依赖 OpenAI 格式的错误信息做退避与降级。
        if resp.status_code >= 400:
            body_bytes = await resp.aread()
            ctype = resp.headers.get("content-type", "application/json")
            await resp.aclose()
            await client.aclose()
            ticket.release()
            return Response(
                content=body_bytes, status_code=resp.status_code, media_type=ctype.split(";")[0].strip()
            )

        # 非流式响应：读完一次性返回，立刻释放并发名额。
        if payload.get("stream") is not True:
            body_bytes = await resp.aread()
            ctype = resp.headers.get("content-type", "application/json")
            await resp.aclose()
            await client.aclose()
            ticket.release()
            return Response(
                content=body_bytes, status_code=resp.status_code, media_type=ctype.split(";")[0].strip()
            )

        # 流式响应：字节级透传 SSE（原样保留 reasoning_content / tool_calls delta / [DONE]）。
        async def stream_gen():
            try:
                async for chunk in resp.aiter_raw():
                    yield chunk
            finally:
                await resp.aclose()
                await client.aclose()
                ticket.release()  # 幂等，客户端中断也会走到这里释放并发名额

        return StreamingResponse(
            stream_gen(),
            status_code=200,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                # 禁止 nginx 缓冲 SSE：GeoGebra 工具调用边生成边执行，缓冲会让画布干等
                "X-Accel-Buffering": "no",
            },
        )
    except BaseException:
        # 兜底释放：任何未预期异常都不能把并发名额漏在进程里（release 幂等）
        ticket.release()
        if client is not None:
            await client.aclose()
        raise


# ════════════════════════════════════════════════════════════════════════════
# 模式二：agent-hub 原生 LangChain Agent 驱动画布（替代 AiGGB 前端 agentLoop）
# ════════════════════════════════════════════════════════════════════════════
#
# 与上面 `/v1/chat/completions` 的区别：
#   - `/v1/chat/completions`：后端只是模型代理，ReAct 循环仍在浏览器里跑（AiGGB 原生 agentLoop）。
#   - `/agent/stream`：ReAct 循环跑在**后端** `create_agent`（agent/ggb_builder.py），
#     前端新壳子只负责两件事——展示对话流、在 GGBCanvas 上执行收到的工具调用并回传结果。

_GGB_SESSIONS: dict[str, dict[str, Any]] = {}
_USER_ACTIVE_RUNS: dict[str, str] = {}
_SESSION_IDLE_TTL = 3600  # 会话历史空闲 1 小时过期

_DEFAULT_GGB_SYSTEM_PROMPT = (
    "你是 GeoGebra 图形构造代理，通过调用工具在画布上创建或修改交互式数学/物理图形。"
    "收到需求后立即调用工具，不要先输出大段分析；单次调用不超过 4 个工具；"
    "工具失败时根据 error 调整后重试（最多 3 次）；完成后用 1-2 句话简短总结。"
)

_DEEPSEEK_USER_PREFIX = (
    "[指令] 本任务使用工具调用模式。每收到一条消息必须立即调用工具。"
    "禁止先输出分析/规划再调用工具——工具调用优先于文字分析。用工具执行结果验证，而非文字推测。\n\n"
)


class GGBAgentRunRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    session_id: str | None = Field(default=None, max_length=64)
    system_prompt: str = Field(default="", max_length=32000)
    canvas_objects: list[str] = Field(default_factory=list, max_length=2000)
    app_mode: Literal["2d", "3d"] = "2d"
    domain: Literal["general", "physics"] = "general"
    images: list[str] = Field(default_factory=list, max_length=6)
    reset: bool = False


class GGBToolResultRequest(BaseModel):
    session_id: str = Field(..., max_length=64)
    tool_call_id: str = Field(..., max_length=64)
    result: str = Field(..., max_length=200000)


class GGBCancelRequest(BaseModel):
    session_id: str = Field(..., max_length=64)


def _gc_ggb_sessions() -> None:
    now = time.time()
    stale = [
        sid
        for sid, s in _GGB_SESSIONS.items()
        if not s.get("running") and now - s.get("last_active", 0) > _SESSION_IDLE_TTL
    ]
    for sid in stale:
        _GGB_SESSIONS.pop(sid, None)


def _stop_session_task(session: dict[str, Any]) -> None:
    """同步停止会话当前运行（事件取消 + 唤醒所有挂起工具桥 + 取消 agent 任务）。

    只操作当前存于 session 上的引用；每轮运行都会换新的 Event / bridge / task 和 run_token，
    所以旧任务的迟到收尾不会把新任务误取消。
    """
    ev: asyncio.Event | None = session.get("cancel_event")
    if ev is not None:
        ev.set()
    bridge: GGBToolBridge | None = session.get("bridge")
    if bridge is not None:
        bridge.cancel_all()
    task: asyncio.Task | None = session.get("task")
    if task is not None and not task.done():
        task.cancel()


def _sse_line(obj: dict) -> bytes:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode()


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
        )
    return ""


@router.post("/agent/tool-result")
async def ggb_agent_tool_result(
    req: GGBToolResultRequest,
    uid: str = Depends(get_current_user),
) -> dict:
    """浏览器执行完一个画布工具后回传结果，唤醒后端挂起的工具协程。"""
    session = _GGB_SESSIONS.get(req.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="画图会话不存在或已过期")
    if session["uid"] != uid:
        raise HTTPException(status_code=403, detail="无权向他人会话回传工具结果")
    bridge: GGBToolBridge | None = session.get("bridge")
    if bridge is None or session.get("running") is False:
        return {"ok": False, "ignored": True, "reason": "not_running"}
    accepted = bridge.complete_tool(req.tool_call_id, req.result)
    return {"ok": accepted, "ignored": not accepted}


@router.post("/agent/cancel")
async def ggb_agent_cancel(
    req: GGBCancelRequest,
    uid: str = Depends(get_current_user),
) -> dict:
    """主动停止正在运行的画图 Agent 循环（立即停止并释放用户运行锁）。"""
    session = _GGB_SESSIONS.get(req.session_id)
    if session is None or session["uid"] != uid:
        return {"ok": False}
    _stop_session_task(session)
    session["running"] = False
    session["last_active"] = time.time()
    if _USER_ACTIVE_RUNS.get(uid) == req.session_id:
        _USER_ACTIVE_RUNS.pop(uid, None)
    return {"ok": True}


@router.post("/agent/stream")
async def ggb_agent_stream(
    req: GGBAgentRunRequest,
    request: Request,
    uid: str = Depends(get_current_user),
) -> Response:
    """agent-hub 原生 Agent 驱动 GeoGebra 画布的 SSE 端点。

    事件流（每行 `data: <json>`）：
      session      {session_id}
      token        {text}                模型文字增量
      tool_call    {id,name,args,safety} 前端需在画布执行该工具
      tool_result  {id,name,ok,preview}  工具已执行完毕（前端回传后由后端广播）
      done         {session_id,text,tool_calls,elapsed}
      error        {message}
    """
    access = await evaluate_ggb_access(uid)
    if not access["allowed"]:
        metrics.inc("ggb_access_denied", {"reason": access["reason"], "api": "agent"})
        return Response(
            _openai_error(GGB_ACCESS_DENIED_MSG, "permission_denied"),
            status_code=403,
            media_type="application/json",
        )

    if not config.DEEPSEEK_API_KEY:
        return Response(
            _openai_error("服务端未配置 DEEPSEEK_API_KEY", "server_error"),
            status_code=503,
            media_type="application/json",
        )

    if config.GGB_RPM_LIMIT > 0:
        try:
            await asyncio.to_thread(quota.hit, f"ggb_rpm:{uid}", config.GGB_RPM_LIMIT)
        except quota.RateLimited as e:
            return Response(
                _openai_error(str(e), "rate_limit_exceeded"),
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": str(max(1, int(e.retry_after)))},
            )

    # 同一用户同一时刻只跑一个画图任务。若旧任务仍在跑（常见于 iframe 被切卡销毁、取消请求
    # 未送达、或用户点了重试），直接**抢占取消旧任务**而不是返回 409——否则用户每次重试都被
    # 残留锁挡在门外，表现为画布反复生成失败。检查/取消/占位之间无 await，单循环内原子生效。
    _gc_ggb_sessions()
    active_sid = _USER_ACTIVE_RUNS.get(uid)
    if active_sid is not None:
        prev = _GGB_SESSIONS.get(active_sid)
        if prev is not None and prev.get("running"):
            metrics.inc("ggb_run_preempted", {"source": "new_run"})
            _stop_session_task(prev)
            prev["running"] = False
            prev["last_active"] = time.time()
        _USER_ACTIVE_RUNS.pop(uid, None)

    now = time.time()
    sid = (req.session_id or "").strip()
    session = _GGB_SESSIONS.get(sid) if sid else None
    if session is not None and session["uid"] != uid:
        raise HTTPException(status_code=403, detail="无权使用他人的画图会话")

    is_new = session is None or req.reset
    if is_new:
        sid = uuid.uuid4().hex[:20]
        session = {
            "uid": uid,
            "history": [],
            "created_at": now,
            "last_active": now,
            "running": False,
            "cancel_event": None,
            "bridge": None,
            "task": None,
            "run_token": None,
        }
        _GGB_SESSIONS[sid] = session

    # 模型选择：带图片且指定了纯文本模型时回落到多模态 flash；无图片用 GGB_AGENT_MODEL
    model_name = config.GGB_AGENT_MODEL
    if req.images and model_name != "deepseek-flash":
        model_name = config.VISION_MODEL or "deepseek-flash"

    # 拼本轮输入消息（带画布现状，多轮修改时模型不必盲猜当前对象）
    objs = [str(x) for x in req.canvas_objects if x][:300]
    canvas_line = (
        f"\n[当前画布已有对象：{', '.join(objs)}]" if objs else "\n[当前画布为空]"
    )
    history: list = session["history"]
    prefix = _DEEPSEEK_USER_PREFIX if "deepseek" in model_name.lower() else ""
    text_body = f"{prefix if not history else ''}{req.question}{canvas_line}"

    if req.images:
        user_content: Any = [{"type": "text", "text": text_body}] + [
            {"type": "image_url", "image_url": {"url": u}} for u in req.images
        ]
        user_msg = HumanMessage(content=user_content)
    else:
        user_msg = HumanMessage(content=text_body)

    system_prompt = req.system_prompt.strip() or _DEFAULT_GGB_SYSTEM_PROMPT
    bridge = GGBToolBridge()
    # 每轮独立 Event：绝不复用/ clear 旧轮事件，防止旧任务因事件被 clear 而「复活」
    cancel_event: asyncio.Event = asyncio.Event()
    run_token = uuid.uuid4().hex
    run_deadline = max(30.0, getattr(config, "GGB_AGENT_RUN_DEADLINE", 300.0))

    # 先占位标记 running（同步无 await），流式生成器 finally 里凭 run_token 释放
    session["running"] = True
    session["last_active"] = now
    session["bridge"] = bridge
    session["cancel_event"] = cancel_event
    session["run_token"] = run_token
    session["task"] = None
    _USER_ACTIVE_RUNS[uid] = sid

    # 提前构建 Agent（构造失败如 key 格式错误时，趁还没发 200 流式头直接返回 JSON 错误）
    try:
        agent = build_ggb_agent(bridge, system_prompt, model=model_name)
    except Exception as e:
        if session.get("run_token") == run_token:
            session["running"] = False
            session["run_token"] = None
        if _USER_ACTIVE_RUNS.get(uid) == sid:
            _USER_ACTIVE_RUNS.pop(uid, None)
        bridge.cancel_all()
        return Response(
            _openai_error(f"画图 Agent 初始化失败：{type(e).__name__}", "server_error"),
            status_code=500,
            media_type="application/json",
        )

    input_messages = list(history) + [user_msg]

    async def stream_gen():
        full_streamed: list[str] = []
        last_ai_text = ""
        t_start = time.monotonic()
        quota_exceeded_msg: str | None = None

        async def _run_agent():
            nonlocal last_ai_text, quota_exceeded_msg
            try:
                async for mode_name, payload in agent.astream(
                    {"messages": input_messages},
                    config={"recursion_limit": config.GGB_AGENT_RECURSION_LIMIT},
                    stream_mode=["messages", "updates"],
                ):
                    if cancel_event.is_set() or await request.is_disconnected():
                        break
                    if mode_name == "messages":
                        chunk, meta = payload
                        node = (meta or {}).get("langgraph_node", "")
                        if isinstance(chunk, AIMessageChunk) and node != "tools":
                            txt = _content_to_text(chunk.content)
                            if txt:
                                full_streamed.append(txt)
                                await bridge.events.put({"type": "token", "text": txt})
                    elif mode_name == "updates" and isinstance(payload, dict):
                        model_update = payload.get("model")
                        if isinstance(model_update, dict):
                            msgs = model_update.get("messages") or []
                            for m in reversed(msgs):
                                if isinstance(m, AIMessage):
                                    last_ai_text = _content_to_text(m.content)
                                    break
                            # 每次 model 节点更新 = 真实调用了一次上游模型 → 计一次每日配额
                            if config.GGB_DAILY_CALL_LIMIT > 0:
                                try:
                                    await asyncio.to_thread(
                                        quota.consume_key,
                                        f"ggb_call:{uid}",
                                        "ggb_call",
                                        config.GGB_DAILY_CALL_LIMIT,
                                        1,
                                    )
                                except quota.QuotaExceeded as qe:
                                    quota_exceeded_msg = str(qe)
                                    cancel_event.set()
                                    bridge.cancel_all()
                                    break
            except asyncio.CancelledError:
                raise
            except Exception as e:
                await bridge.events.put(
                    {
                        "type": "error",
                        "message": f"{type(e).__name__}: {str(e)[:400]}",
                    }
                )
            finally:
                await bridge.events.put({"type": "__end__"})

        task = asyncio.create_task(_run_agent())
        if session.get("run_token") == run_token:
            session["task"] = task
        t_deadline = t_start + run_deadline
        client_gone = False
        deadline_hit = False
        had_error = False
        try:
            yield _sse_line({"type": "session", "session_id": sid})
            while True:
                try:
                    item = await asyncio.wait_for(bridge.events.get(), timeout=2.0)
                except asyncio.TimeoutError:
                    # 周期性自检：即使 Agent 卡在工具等待/模型调用里，也能及时感知 iframe 被销毁、
                    # 主动取消或墙钟超时，立即走 finally 释放锁（旧实现会在 events.get() 无限卡住）。
                    if cancel_event.is_set() or await request.is_disconnected():
                        client_gone = True
                        break
                    if time.monotonic() >= t_deadline:
                        deadline_hit = True
                        cancel_event.set()
                        bridge.cancel_all()
                        break
                    if task.done():
                        break
                    continue
                if item.get("type") == "__end__":
                    break
                if item.get("type") == "error":
                    had_error = True
                yield _sse_line(item)

            if client_gone:
                return  # 客户端已断开或被抢占取消，不再往响应里写帧，直接进 finally 清理

            # 等后台任务收尾（注意 task.cancel() 会让 shield 抛 BaseException 分支的 CancelledError，
            # 必须显式捕获 asyncio.CancelledError，否则跳过错误帧/done 帧直接外抛）
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
            except (Exception, asyncio.CancelledError):
                pass

            if deadline_hit:
                yield _sse_line(
                    {
                        "type": "error",
                        "message": (
                            f"画图任务超过最长运行时间（{int(run_deadline)}s），已自动停止。"
                            "已画出的部分图形会保留在画布上。"
                        ),
                    }
                )
            elif quota_exceeded_msg:
                yield _sse_line({"type": "error", "message": quota_exceeded_msg})
            elif had_error:
                pass  # 错误帧已推送给前端，不再补发 done 让前端误判成功
            elif cancel_event.is_set() or task.cancelled():
                final_text = last_ai_text or "".join(full_streamed).strip() or "已停止本次画图任务。"
                yield _sse_line(
                    {
                        "type": "done",
                        "session_id": sid,
                        "text": final_text,
                        "cancelled": True,
                        "tool_calls": bridge.tool_call_count,
                    }
                )
            else:
                final_text = last_ai_text or "".join(full_streamed).strip()
                if final_text:
                    history.append(HumanMessage(content=req.question))
                    history.append(AIMessage(content=final_text))
                    # 只保留最近 6 轮对话文本（12 条），与 AiGGB HISTORY_WINDOW 对齐
                    del history[:-12]
                yield _sse_line(
                    {
                        "type": "done",
                        "session_id": sid,
                        "text": final_text,
                        "cancelled": False,
                        "tool_calls": bridge.tool_call_count,
                        "elapsed": round(time.monotonic() - t_start, 2),
                    }
                )
        finally:
            bridge.cancel_all()
            if not task.done():
                task.cancel()
            # 关键：只有本代 run_token 仍是 session 当前 token 时才能改 session 状态——
            # 否则旧流迟到收尾会把刚启动的新一轮 running/task 误清掉！
            if session.get("run_token") == run_token:
                session["running"] = False
                session["last_active"] = time.time()
                session["task"] = None
                if _USER_ACTIVE_RUNS.get(uid) == sid:
                    _USER_ACTIVE_RUNS.pop(uid, None)

    return StreamingResponse(
        stream_gen(),
        status_code=200,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
