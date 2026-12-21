"""Practice SSE orchestration; provider contracts stay in the service adapter."""

from __future__ import annotations

import asyncio
import logging

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from api.practice import http_error
from api.sse_protocol import heartbeat_frames, sse
from core import doc_extract, llm_gate, quota
from core import session as sessions
from core.practice_store import PracticeConflict, PracticeNotFound
from service.practice_dependencies import get_practice_service, get_practice_store, get_review_service

_log = logging.getLogger(__name__)
HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


class _PracticeResponse(StreamingResponse):
    """Run cleanup even when ASGI headers fail before body iteration starts."""

    def __init__(self, source, cleanup):
        super().__init__(source, media_type="text/event-stream", headers=HEADERS, background=BackgroundTask(cleanup))
        self._cleanup = cleanup

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._cleanup()


async def durable_call(function, *args, on_result=None, **kwargs):
    """Await committed writes even when cancellation races the request.

    `**kwargs` 供 `sessions.add_message(attachments=...)` 这类具名可选参数使用；
    原有只传位置参数的调用方行为完全不变。
    """
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        result = await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled() and task.exception() is None and on_result is not None:
            on_result(task.result())
        raise
    if on_result is not None:
        on_result(result)
    return result


def _answer(assessment) -> str:
    labels = {"correct": "回答正确", "partial": "部分正确", "incorrect": "需要修正", "uncertain": "暂无法确定"}
    return f"{labels[assessment.verdict]}\n\n{assessment.feedback}\n\n参考表达：{assessment.reference_answer}"


async def _replay(uid, sid, reference, completed):
    repository = get_practice_store()
    context = await asyncio.to_thread(repository.review_context, uid, sid, reference.artifact_id, reference.attempt_id)
    message = await asyncio.to_thread(sessions.get_message, uid, sid, completed["message_id"])
    if message is None:
        raise HTTPException(409, "评阅消息已删除，请刷新作答")
    identity = {"message_id": completed["message_id"], "user_message_id": completed.get("user_message_id") or 0}

    async def body():
        yield sse("message_start", {**identity, "reused": True})
        yield sse(
            "practice_reviewed",
            {
                "message_id": context["message_id"],
                "artifact_id": reference.artifact_id,
                "attempt": completed["attempt"],
            },
        )
        yield sse("token", {"text": message["content"], "replace": True})
        yield sse(
            "done", {**identity, "answer": message["content"], "parts": [], "reused": True, "mode": "practice_review"}
        )

    return StreamingResponse(body(), media_type="text/event-stream", headers=HEADERS)


async def stream_practice(req, request, uid: str, *, review: bool = False):
    repository = get_practice_store()
    ref = req.practice_review if review else None
    state = {"message_id": 0, "user_message_id": 0, "claim": None}
    ticket = None
    cleanup_task = None
    # 「带着文件直接说出题」这一轮：user 消息还没进 history，附件要同时
    # ①写进消息历史（供下一轮 cross-turn 识别）②当轮直接喂给出题快照。
    store_attachments = doc_extract.attachments_for_store(getattr(req, "attachments", None) or [])

    async def cleanup_body():
        try:
            claim, message_id = state["claim"], state["message_id"]
            if review and claim is not None and claim["status"] != "done":
                try:
                    await asyncio.to_thread(
                        repository.fail_review, uid, req.sid, ref.artifact_id, ref.attempt_id, claim["token"]
                    )
                except (PracticeConflict, PracticeNotFound):
                    pass  # committed, superseded, or deleted; do not undo another token
                if message_id:
                    message = await asyncio.to_thread(sessions.get_message, uid, req.sid, message_id)
                    if message and message.get("status") == "streaming":
                        await asyncio.to_thread(
                            sessions.update_message_content,
                            uid,
                            req.sid,
                            message_id,
                            message["content"],
                            sessions.MSG_STATUS_INTERRUPTED,
                        )
            elif not review and message_id:
                # Freeze may commit immediately before cancellation: never delete that card.
                try:
                    parts = await asyncio.to_thread(repository.parts_for_message, uid, req.sid, message_id)
                except PracticeNotFound:
                    parts = []
                if not parts:
                    await asyncio.to_thread(sessions.delete_messages, uid, req.sid, [message_id])
        finally:
            if ticket is not None:
                ticket.release()

    async def cleanup():
        nonlocal cleanup_task
        if cleanup_task is None:
            cleanup_task = asyncio.create_task(cleanup_body())
        while True:
            try:
                await asyncio.shield(cleanup_task)
                return
            except asyncio.CancelledError:
                if cleanup_task.done():
                    cleanup_task.result()
                    return

    try:
        if review:
            # Completion reuse precedes the gate and charging, even when saturated.
            completed = await asyncio.to_thread(
                repository.get_completed_review, uid, req.sid, ref.artifact_id, ref.attempt_id
            )
            if completed is not None:
                return await _replay(uid, req.sid, ref, completed)
            claim = await durable_call(
                repository.claim_review,
                uid,
                req.sid,
                ref.artifact_id,
                ref.attempt_id,
                on_result=lambda value: state.update(claim=value),
            )
            if claim["status"] == "done":
                return await _replay(uid, req.sid, ref, claim)
        if not await asyncio.to_thread(sessions.get_conversation, uid, req.sid):
            raise HTTPException(404, "会话不存在")
        ticket = await llm_gate.acquire()
        await asyncio.to_thread(quota.consume, uid, "ask")
        service = get_review_service() if review else get_practice_service()
        history = await asyncio.to_thread(sessions.get_messages, uid, req.sid, include_system=False)
        if not review:
            summaries = await asyncio.to_thread(repository.history_context, uid, req.sid, [m["id"] for m in history])
            history = [
                {
                    **message,
                    "content": message["content"]
                    + ("\n\n" + summaries[message["id"]] if message["id"] in summaries else ""),
                }
                for message in history
            ]
        context = (
            await asyncio.to_thread(repository.review_context, uid, req.sid, ref.artifact_id, ref.attempt_id)
            if review
            else None
        )
        await durable_call(
            sessions.add_message,
            uid,
            req.sid,
            "user",
            req.question,
            attachments=store_attachments,
            on_result=lambda value: state.update(user_message_id=value),
        )
        await durable_call(
            sessions.add_message,
            uid,
            req.sid,
            "assistant",
            "",
            "",
            False,
            None,
            sessions.MSG_STATUS_STREAMING,
            on_result=lambda value: state.update(message_id=value),
        )
        if review:
            await durable_call(
                repository.start_review,
                uid,
                req.sid,
                ref.artifact_id,
                ref.attempt_id,
                state["claim"]["token"],
                state["message_id"],
                state["user_message_id"],
            )
    except BaseException as error:
        await cleanup()
        if isinstance(error, llm_gate.Busy):
            raise HTTPException(429, str(error), headers={"Retry-After": str(error.retry_after)}) from error
        if isinstance(error, HTTPException) or not isinstance(error, Exception):
            raise
        raise http_error(error) from error

    async def body():
        try:
            yield sse("message_start", {"message_id": state["message_id"], "user_message_id": state["user_message_id"]})
            yield sse("status", {"text": "正在评阅答案…" if review else "正在根据对话生成练习…"})
            if review:
                assessment = await service.assess(context)
                content = _answer(assessment)
                attempt = await durable_call(
                    repository.complete_review,
                    uid,
                    req.sid,
                    ref.artifact_id,
                    ref.attempt_id,
                    state["claim"]["token"],
                    assessment,
                    content,
                )
                yield sse("token", {"text": content})
                yield sse(
                    "practice_reviewed",
                    {"message_id": context["message_id"], "artifact_id": ref.artifact_id, "attempt": attempt},
                )
                parts = []
            else:
                # 只在真带附件时传新参数：注入的 service 替身可能仍是旧签名，
                # 没附件时不应被迫跟着改（也确实没有附件要喂）。
                gen_kwargs = {"extra_attachments": store_attachments} if store_attachments else {}
                part = await service.generate(
                    uid,
                    req.sid,
                    state["message_id"],
                    req.question,
                    history,
                    **gen_kwargs,
                )
                content, parts = part["introduction"], [part]
                yield sse("practice_ready", {"message_id": state["message_id"], "part": part})
            yield sse(
                "done",
                {
                    "message_id": state["message_id"],
                    "user_message_id": state["user_message_id"],
                    "answer": content,
                    "parts": parts,
                    "mode": "practice_review" if review else "practice",
                },
            )
        except Exception:
            _log.exception("Practice stream failed")
            yield sse("error", {"detail": "评阅失败，请刷新结果后重试" if review else "出题失败，请稍后重试"})
        finally:
            await cleanup()

    return _PracticeResponse(heartbeat_frames(body()), cleanup)
