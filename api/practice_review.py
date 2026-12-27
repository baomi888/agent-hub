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


def _enforce_local_verdict(assessment, local_correct):
    """批阅分流的数据闸（2026-12-27）：客观题 verdict 强制跟随本地判分。

    提示词已经硬约束模型照 local_correct 判（service 层），但模型输出不可信 ——
    用户实测标准答案非 B、模型仍判"选 B 正确"。这里在落库/下发前按
    practice_attempts.correct（代码按标准答案判的）再覆盖一次：
    True→correct、False→incorrect；None（简答题）不动，模型按 rubric 评。
    讲解文字仍出自模型，verdict 与文字冲突时以 verdict 为准 —— 前端判定
    徽标读的就是这个字段。
    """
    expected = "correct" if local_correct else "incorrect"
    # 注意是 == 不是 in：("correct" if x else "incorrect") 是单个字符串，
    # "correct" in "incorrect" 是子串判断恒真 —— 第一版正好踩了这个坑
    # （测试抓到）。简答题（local_correct None）跳过闸门。
    if local_correct is None or assessment.verdict == expected:
        return assessment
    _log.warning(
        "practice review verdict overridden by local grading: model=%s local=%s",
        assessment.verdict,
        local_correct,
    )
    return assessment.model_copy(update={"verdict": expected})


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


def _sanitize_diagrams(part: dict) -> dict:
    """出题带图第三档：diagram 字段的 SVG 消毒。

    模型输出不可信：script/事件属性/外链/写死颜色全部剥除或整体拒绝
    （core/svg_safe.py）。消毒失败（None）剥掉 diagram 字段 —— 图没了题
    还在。images 引用已经 _strip_fake_images 过闸，两道闸互不替代。
    """
    from core.svg_safe import sanitize_svg

    questions = part.get("questions")
    if not isinstance(questions, list):
        return part
    for q in questions:
        if not isinstance(q, dict) or "diagram" not in q:
            # ★ 不给题目新增键：part 在 service.generate 里已经 freeze 进库，
            #   这里 mutate 只影响 SSE 发出的版本 —— 新增 diagram="" 会让
            #   「库里存的」和「前端拿到的」逐键不一致（全量测试抓到）。
            continue
        raw = q.get("diagram")
        if not raw:
            continue
        cleaned = sanitize_svg(str(raw))
        if cleaned:
            q["diagram"] = cleaned
        else:
            # 消毒拒绝（恶意/畸形）：剥字段。库里那份永远不再下发，
            # 前端另有 lib/svgSafe.ts 兜底消毒挡执行面。
            q["diagram"] = ""
            _log.warning("practice diagram rejected by sanitizer")
    return part


def _strip_fake_images(part: dict, material: str) -> dict:
    """出题带图第二档的防编造闸门。

    模型的 images[].src 只许照抄出题材料里真实存在的 〔kbimg:...〕 标记：
    - 标记集合来自 material 文本（入库转写时生成，随片段进 Chroma）；
    - 不在集合里的 src 一律剥掉 —— 图没了题还在，绝不让前端挂 404 坏图；
    - 没检索材料（material 为空）时剥光所有 images（没有依据就无图）。
    """
    questions = part.get("questions")
    if not isinstance(questions, list):
        return part
    from kb.kb_media import MATERIAL_REF_RE

    # 摘材料标记必须用带「〕」边界的正则：裸 REF_RE 会把标记后面的
    # 中文说明一起吞进 filename，导致真实标记全部对不上而被误剥。
    allowed = set(MATERIAL_REF_RE.findall(material or ""))
    changed = False
    for q in questions:
        if not isinstance(q, dict):
            continue
        imgs = q.get("images")
        if not imgs:
            continue
        kept = [
            img
            for img in imgs
            if isinstance(img, dict) and _ref_key(img.get("src")) in allowed
        ]
        if len(kept) != len(imgs):
            changed = True
        q["images"] = kept
    if changed:
        _log.info("practice images filtered: kept only refs present in material")
    return part


def _ref_key(src: str):
    from kb.kb_media import REF_RE

    m = REF_RE.match(str(src or ""))
    return m.groups() if m else None


async def stream_practice(req, request, uid: str, *, review: bool = False, intent=None):
    """出题/评阅 SSE 主流程。

    intent（2026-12-27）：service.practice_intent.PracticeIntent，语义路由命中时
    由 api/chat.py 传入；按钮/正则路径为 None。它只影响"出题前检索什么材料"
    （service/practice_material.build_practice_material），不改变冻结/评阅契约。
    """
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
        conv = await asyncio.to_thread(sessions.get_conversation, uid, req.sid)
        if not conv:
            raise HTTPException(404, "会话不存在")
        # 出题材料的检索范围（2026-12-27）：与会话绑定库同一条安全边界 ——
        # 前端塞的 kb_id_override 必须认主（本人或公开库），否则弃用。
        # 评阅路径不检索，kb_id 留空即可。
        kb_id = None
        if not review:
            from kb import pipelines

            kb_id = getattr(req, "kb_id_override", None) or conv.get("kb_id")
            if kb_id and pipelines.owner_of(kb_id) != uid and not pipelines.is_public(kb_id):
                kb_id = None
            # ★ 2026-12-27 修：原写法 `kb_id = kb_id and await ...exists()` 在
            #   exists() 返回 True 时会把 kb_id 覆盖成布尔 True（x and y 的
            #   返回值语义，chat.py 的同款是赋给独立变量 kb_exists 所以没事），
            #   后续 get_or_create(uid, True) 必然 NotOwned → 绑库出题的检索
            #   静默全灭退回历史快照（线上日志实锤：kb_material 异常 kb=True）。
            #   exists 返回 False 才置空，True 时保留原字符串。
            if kb_id and not await asyncio.to_thread(pipelines.exists, uid, kb_id, allow_public=True):
                kb_id = None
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
                # 数据闸：客观题 verdict 强制跟随本地判分（提示词约束的兜底）
                assessment = _enforce_local_verdict(assessment, context.get("local_correct"))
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
                # 出题前检索材料（2026-12-27）：资料库/网页正文以"出题依据"段
                # 进快照，纠正"上一章历史占满快照 → 只出旧章变式"的权重问题。
                # 检索失败/弱相关返回空串，出题退回历史快照（旧口径）。
                material, material_label = "", ""
                if kb_id or (intent is not None and intent.source == "web"):
                    yield sse("status", {"text": "正在检索出题资料…"})
                    from service.practice_material import build_practice_material

                    material, material_label = await asyncio.to_thread(
                        build_practice_material, uid, kb_id, req.question, history, intent
                    )
                # 只在真带附件/真有材料时传新参数：注入的 service 替身可能仍是
                # 旧签名，没附件没材料时不应被迫跟着改（也确实没有要喂）。
                gen_kwargs = {"extra_attachments": store_attachments} if store_attachments else {}
                if material:
                    gen_kwargs["material"] = material
                    gen_kwargs["material_label"] = material_label
                part = await service.generate(
                    uid,
                    req.sid,
                    state["message_id"],
                    req.question,
                    history,
                    **gen_kwargs,
                )
                part = _strip_fake_images(part, material)
                part = _sanitize_diagrams(part)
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
