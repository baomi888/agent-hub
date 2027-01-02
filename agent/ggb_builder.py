from __future__ import annotations

"""GeoGebra 画图 Agent（agent-hub 原生 LangChain v1 `create_agent`）。

与 AiGGB 原版架构的本质区别：
  - 原版：ReAct 循环跑在浏览器 TS 里（agentLoop.ts 最多 30 轮），自己拼 HTTP 请求、
    自己做历史压缩与 reasoning 回传；
  - 现在：ReAct 循环跑在 agent-hub 后端，由 `create_agent` + `core.llm.get_llm` 驱动。
    模型决定调用哪个 GeoGebra 工具后，LangChain ToolNode 执行这里的 async 工具协程，
    协程**不在后端画图**，而是把调用通过 SSE 推给前端新壳子，前端用 AiGGB 原装
    `executeToolCall(api, ...)` 在核心渲染组件 `GGBCanvas` 的真实画布上执行，
    执行结果 POST 回来后 resolve 这里的 Future → 作为 ToolMessage 回到 Agent 下一轮思考。

为什么提示词与工具 schema 仍用 AiGGB 的：
  换的是「Agent 运行时 / 循环主体」，不是毁掉它已经调优的画图领域知识——26 个工具的
  JSON Schema、参数描述与 system prompt 里的 GGB 陷阱规则原样保留，效果才不漂移。
"""

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain_core.tools import StructuredTool

from core import config
from core.llm import get_llm

_SCHEMA_FILE = Path(__file__).with_name("ggb_tool_schemas.json")
_TOOL_SPECS: list[dict] | None = None


def load_tool_specs() -> list[dict]:
    """读取从 AiGGB `TOOL_DEFINITIONS` 导出的 26 个工具定义（进程内缓存）。"""
    global _TOOL_SPECS
    if _TOOL_SPECS is None:
        _TOOL_SPECS = json.loads(_SCHEMA_FILE.read_text(encoding="utf-8"))
    return _TOOL_SPECS


class GGBToolBridge:
    """单个画图任务的工具桥：连接后端 LangChain 工具协程与前端浏览器画布执行器。"""

    def __init__(
        self,
        tool_timeout: float | None = None,
        max_tool_calls: int | None = None,
    ) -> None:
        self.tool_timeout = tool_timeout or config.GGB_TOOL_TIMEOUT
        self.max_tool_calls = max_tool_calls or config.GGB_AGENT_MAX_TOOL_CALLS
        # 所有要发给前端的 SSE 事件都进这一个队列（token / tool_call / tool_result / done / error）
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pending: dict[str, asyncio.Future[str]] = {}
        self.tool_call_count = 0
        self.tool_records: list[dict[str, Any]] = []
        self.closed = False

    async def run_tool(self, name: str, args: dict[str, Any], safety: str) -> str:
        """LangChain 工具协程入口：把工具调用交给浏览器画布并等待观察结果。"""
        if self.closed:
            return json.dumps(
                {"success": False, "error": "画图任务已中止"}, ensure_ascii=False
            )

        self.tool_call_count += 1
        if self.tool_call_count > self.max_tool_calls:
            return json.dumps(
                {
                    "success": False,
                    "error": (
                        f"已达本任务工具调用预算上限（{self.max_tool_calls} 次）。"
                        "请立即停止调用工具，用 1-2 句话总结当前画布进度。"
                    ),
                },
                ensure_ascii=False,
            )

        call_id = f"tc_{uuid.uuid4().hex[:12]}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self._pending[call_id] = fut

        await self.events.put(
            {
                "type": "tool_call",
                "id": call_id,
                "name": name,
                "args": args,
                "safety": safety,
            }
        )

        t0 = time.monotonic()
        try:
            raw_result = await asyncio.wait_for(fut, timeout=self.tool_timeout)
        except asyncio.TimeoutError:
            raw_result = json.dumps(
                {
                    "success": False,
                    "error": f"画布工具执行超时（{self.tool_timeout:.0f}s 内前端未回传结果）",
                    "kind": "timeout",
                },
                ensure_ascii=False,
            )
            self.tool_records.append({"name": name, "ok": False, "elapsed": self.tool_timeout})
            await self.events.put(
                {"type": "tool_result", "id": call_id, "name": name, "ok": False, "error": "执行超时"}
            )
            return raw_result
        except asyncio.CancelledError:
            # 任务被取消：确保 future 不悬挂
            if not fut.done():
                fut.cancel()
            raise
        finally:
            self._pending.pop(call_id, None)

        # 解析 ok 标志供前端状态标签与统计使用；返回给模型的仍是原始 content 字符串
        ok = True
        preview = ""
        try:
            parsed = json.loads(raw_result)
            if isinstance(parsed, dict):
                ok = bool(parsed.get("success", False))
                preview = str(parsed.get("error") or parsed.get("result") or "")[:160]
        except (ValueError, TypeError):
            ok = False
            preview = raw_result[:160]

        self.tool_records.append(
            {
                "name": name,
                "ok": ok,
                "elapsed": round(time.monotonic() - t0, 3),
            }
        )
        await self.events.put(
            {
                "type": "tool_result",
                "id": call_id,
                "name": name,
                "ok": ok,
                "preview": preview,
            }
        )
        return raw_result

    def complete_tool(self, call_id: str, result: str) -> bool:
        """前端回传工具执行结果：resolve 对应 Future。找不到或已完成返回 False。"""
        fut = self._pending.get(call_id)
        if fut is None or fut.done():
            return False
        fut.set_result(result)
        return True

    def cancel_all(self) -> None:
        """取消所有挂起中的工具等待（客户端断连 / 主动停止 / 超时退出时调用）。"""
        self.closed = True
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.cancel()
        self._pending.clear()


def _make_tool_coro(bridge: GGBToolBridge, name: str, safety: str):
    async def _exec(**kwargs: Any) -> str:
        return await bridge.run_tool(name, dict(kwargs), safety)

    return _exec


def build_ggb_tools(bridge: GGBToolBridge) -> list[StructuredTool]:
    """把 AiGGB 的 JSON Schema 转成 LangChain StructuredTool，执行体桥接到浏览器画布。"""
    tools: list[StructuredTool] = []
    for spec in load_tool_specs():
        tools.append(
            StructuredTool.from_function(
                coroutine=_make_tool_coro(bridge, spec["name"], spec.get("safety", "safe")),
                name=spec["name"],
                description=spec["description"],
                args_schema=spec["parameters"],
            )
        )
    return tools


def build_ggb_agent(
    bridge: GGBToolBridge,
    system_prompt: str,
    model: str | None = None,
):
    """构建本次画图任务的 LangChain Agent。

    使用 agent-hub 统一的 `core.llm.get_llm`（ChatOpenAI 指向 DEEPSEEK_BASE_URL），
    显式传模型名（默认 config.GGB_AGENT_MODEL = deepseek-flash），temperature=0.05
    与 AiGGB 对 DeepSeek 的低温度防工具名幻觉设定对齐；不额外开启 thinking，
    避开带 tools 多轮回传 reasoning_content 的 400 风险（也是 AiGGB 默认 A/B 结论）。
    """
    llm = get_llm(
        temperature=0.05,
        max_tokens=config.GGB_AGENT_MAX_TOKENS,
        timeout=config.GGB_AGENT_TIMEOUT,
        model=model or config.GGB_AGENT_MODEL,
    )
    return create_agent(
        model=llm,
        tools=build_ggb_tools(bridge),
        system_prompt=system_prompt,
        checkpointer=None,
    )
