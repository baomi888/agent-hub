"""回归：SSE 长静默期必须有心跳帧，否则手机端连接被 NAT/iOS 掐断（2026-12-01）。

用户实测：Agent 模式跑长任务（build_agent / 联网预检索 / 模型首 token 之前）
几十秒没有任何帧，移动网络空闲超时后浏览器 fetch 只抛 `network error`。
心跳帧是 SSE 注释行 `: keepalive\\n\\n` —— 前端 parseFrame 只认 event:/data:，
会自动忽略，所以不影响任何业务帧的解析。

测试直接调用生产 helper `_pump_with_heartbeat`，不复制它的逻辑：
把心跳实现删掉，这些用例必须变红。
"""

from __future__ import annotations

import asyncio

import api.chat as chat_mod


async def _collect(agen, n: int | None = None, timeout: float = 3.0) -> list[str]:
    """读到 n 帧或流结束；n=None 时读到底。超时保护防止心跳无限产出挂住测试。"""
    frames: list[str] = []

    async def take():
        async for f in agen:
            frames.append(f)
            if n is not None and len(frames) >= n:
                return

    await asyncio.wait_for(take(), timeout=timeout)
    return frames


def test_heartbeat_fires_during_long_silence(monkeypatch):
    """静默超过间隔就吐注释帧，且只吐注释帧（业务生成器还没 yield）。"""
    monkeypatch.setattr(chat_mod, "SSE_HEARTBEAT_SEC", 0.02)
    released = asyncio.Event()

    async def body():
        await released.wait()  # 模拟 Agent 长任务，迟迟不出帧
        yield chat_mod._sse("token", {"text": "终于来了"})

    async def run():
        agen = chat_mod._pump_with_heartbeat(body())
        try:
            return await _collect(agen, n=3)
        finally:
            released.set()
            await agen.aclose()

    frames = asyncio.run(run())
    assert len(frames) == 3, frames
    assert all(f == chat_mod.SSE_HEARTBEAT_FRAME for f in frames), frames


def test_heartbeat_frame_is_sse_comment_not_event():
    """心跳必须是注释行，不能带 event:/data: —— 否则前端会当成未知事件。"""
    frame = chat_mod.SSE_HEARTBEAT_FRAME
    assert frame.startswith(":")
    assert frame.endswith("\n\n")
    assert "event:" not in frame
    assert "data:" not in frame


def test_business_frames_survive_heartbeats(monkeypatch):
    """心跳期间业务生成器继续推进，所有业务帧都到，且顺序不乱。"""
    monkeypatch.setattr(chat_mod, "SSE_HEARTBEAT_SEC", 0.01)

    async def body():
        for i in range(3):
            await asyncio.sleep(0.035)  # 每个业务帧之间都超过一个心跳间隔
            yield chat_mod._sse("token", {"text": f"T{i}"})

    frames = asyncio.run(_collect(chat_mod._pump_with_heartbeat(body())))

    business = [f for f in frames if f != chat_mod.SSE_HEARTBEAT_FRAME]
    beats = [f for f in frames if f == chat_mod.SSE_HEARTBEAT_FRAME]
    assert len(business) == 3, f"业务帧不能丢：{frames}"
    assert [f'{{"text": "T{i}"}}' in f for i, f in enumerate(business)] == [True] * 3
    assert len(beats) >= 3, f"长静默里应有多次心跳：{frames}"
    # 第一个业务帧之前必须已经有心跳（证明静默期确实被保活）
    assert frames.index(business[0]) > 0


def test_heartbeat_task_cancelled_on_early_close(monkeypatch):
    """中途 aclose（客户端断连）不能留下永不结束的心跳 task。"""
    monkeypatch.setattr(chat_mod, "SSE_HEARTBEAT_SEC", 0.01)

    async def run():
        async def body():
            await asyncio.sleep(10)
            yield "never"

        before = {t for t in asyncio.all_tasks()}
        agen = chat_mod._pump_with_heartbeat(body())
        await _collect(agen, n=2)
        await agen.aclose()
        await asyncio.sleep(0)  # 让 task 的取消生效
        leaked = [t for t in asyncio.all_tasks() - before if not t.done()]
        return leaked

    leaked = asyncio.run(run())
    assert not leaked, f"aclose 后不应留心跳/取帧 task：{leaked}"


def test_no_heartbeat_when_frames_are_fast(monkeypatch):
    """业务帧来得比间隔快时不该插入心跳（不制造无谓流量）。"""
    monkeypatch.setattr(chat_mod, "SSE_HEARTBEAT_SEC", 5)

    async def body():
        for i in range(3):
            yield chat_mod._sse("token", {"text": f"T{i}"})

    frames = asyncio.run(_collect(chat_mod._pump_with_heartbeat(body())))
    assert len(frames) == 3
    assert all(f != chat_mod.SSE_HEARTBEAT_FRAME for f in frames)
