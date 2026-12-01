"""Independent SSE encoding and a heartbeat pump with deterministic cleanup."""

from __future__ import annotations

import asyncio
import contextlib
import json


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def heartbeat_frames(source, interval: float = 15):
    pending = None
    try:
        while True:
            pending = asyncio.create_task(source.__anext__())
            while True:
                done, _ = await asyncio.wait({pending}, timeout=interval)
                if done:
                    break
                yield ": heartbeat\n\n"
            try:
                frame = pending.result()
            except StopAsyncIteration:
                return
            yield frame
    finally:
        if pending is not None:
            if not pending.done():
                pending.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pending
        await source.aclose()
