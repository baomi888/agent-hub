"""Confirmed answers, read-only receipts and explicit export to an owned KB."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from core import quota
from core.auth import get_current_user
from core.practice_schema import validate_batch_review
from core.practice_store import PracticeConflict, PracticeNotFound
from service.practice_dependencies import _adapter, get_practice_store
from service.practice_review import enforce_objective_review, question_anchors, refers_to_other_question

Identifier = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200)]

logger = logging.getLogger(__name__)


class PracticeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PracticeReviewRef(PracticeRequest):
    artifact_id: Identifier
    attempt_id: Identifier


class AttemptSubmission(PracticeRequest):
    attempt_id: Identifier
    question_id: Identifier
    revision: int = Field(ge=1)
    answer: str = Field(min_length=1, max_length=4000)


class ExportRequest(PracticeRequest):
    attempt_id: Identifier
    kb_id: Identifier


def http_error(error: Exception) -> HTTPException:
    if isinstance(error, PracticeNotFound):
        return HTTPException(404, "练习或作答不存在")
    if isinstance(error, PracticeConflict):
        return HTTPException(409, str(error))
    if isinstance(error, ValueError):
        return HTTPException(422, str(error))
    if isinstance(error, quota.QuotaExceeded):
        return HTTPException(429, str(error))
    return HTTPException(500, "练习记录处理失败，请稍后重试")


router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/mistakes")
def mistakes(
    response: Response,
    before: int | None = Query(None, gt=0, le=2**63 - 1),
    uid: str = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "private, no-store"
    return get_practice_store().mistakes(uid, before=before)


@router.get("/mistakes/{row_id}")
def mistake_detail(response: Response, row_id: int, uid: str = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        if not 0 < row_id < 2**63:
            raise PracticeNotFound()
        return get_practice_store().mistakes(uid, row_id=row_id)
    except PracticeNotFound as error:
        raise http_error(error) from error


@router.post("/{sid}/{artifact_id}/attempts")
def submit(sid: str, artifact_id: str, body: AttemptSubmission, uid: str = Depends(get_current_user)):
    try:
        return get_practice_store().submit(
            uid, sid, artifact_id, body.attempt_id, body.question_id, body.revision, body.answer
        )
    except (PracticeNotFound, ValueError) as error:
        raise http_error(error) from error


@router.get("/{sid}/{artifact_id}/attempts/{attempt_id}")
def receipt(sid: str, artifact_id: str, attempt_id: str, uid: str = Depends(get_current_user)):
    try:
        return get_practice_store().get_attempt(uid, sid, artifact_id, attempt_id)
    except (PracticeNotFound, ValueError) as error:
        raise http_error(error) from error


def _write_export(uid: str, sid: str, artifact_id: str, body: ExportRequest) -> dict:
    from kb import pipelines
    from service import sediment

    repository = get_practice_store()
    context = repository.review_context(uid, sid, artifact_id, body.attempt_id)
    if pipelines.owner_of(body.kb_id) != uid or not pipelines.exists(uid, body.kb_id):
        raise PracticeNotFound(body.kb_id)
    quota.guard(uid, "embed")
    question = context["question"]
    choices = "\n".join(f"{option['id']}. {option['text']}" for option in question.get("options", []))
    text = (
        f"尚未经 AI 评阅的练习记录\n题目：{question['prompt']}\n{choices}\n"
        f"学生答案：{context['answer']}\n练习记录：{artifact_id}/{body.attempt_id}\n资料库：{body.kb_id}"
    )
    result = sediment.write_picked(
        uid,
        sid,
        body.kb_id,
        [{"text": text, "kind": "练习记录", "refs": [context["message_id"]]}],
        source="manual",
        title=context["title"],
    )
    if not (result.get("imported") or result.get("duplicate")):
        raise RuntimeError("练习记录未写入知识库")
    if result.get("duplicate") and not result.get("imported"):
        # A sediment batch can still be an in-flight reservation. Only existing
        # content proves the other request successfully completed its vector write.
        existing = pipelines.get_or_create(uid, body.kb_id).get_dialogue_texts(sid)
        if text.strip() not in existing:
            raise PracticeConflict("记录仍在存库或上次存库未完成，请稍后重试")
    repository.mark_exported(uid, sid, artifact_id, body.attempt_id, body.kb_id)
    return {**result, "artifact_id": artifact_id, "attempt_id": body.attempt_id, "kb_id": body.kb_id}


@router.post("/{sid}/{artifact_id}/export")
async def export(sid: str, artifact_id: str, body: ExportRequest, uid: str = Depends(get_current_user)):
    try:
        return await asyncio.to_thread(_write_export, uid, sid, artifact_id, body)
    except Exception as error:
        raise http_error(error) from error


# ==================== 整组批阅（2026-12-04，方案 A1） ====================
# 用户要求：「全部练习做完 → 统一批改 → 出解析」，
# 且**不要再让用户特意选知识库再点 AI 评审**。
#
# 与单题的差异（关键）：
#   · 单题 /review 依赖 exportPractice 先写进 KB，claim_review 校验
#     exported_kb_id，否则抛 "save this answer to a knowledge base before review"
#   · 整组批阅把「题目 + 标准答案 + 学生作答」直接放进请求，
#     不读资料库，因此没有那道门槛
#   · 一组只烧一次模型、只落一行结果


class BatchReviewRequest(PracticeRequest):
    artifact_id: Identifier


def _enforce_batch_verdicts(context: dict, review) -> int:
    """统一客观题判定、参考答案与解析；总评按实际题目计数。

    返回被改判的题数；无法核对的解析不会随更正后的结论一起下发。
    """
    questions = {q["question_id"]: q for q in context["questions"]}
    anchors = {qid: question_anchors(q) for qid, q in questions.items()}
    all_anchors = set().union(*anchors.values())
    overridden = 0
    inconsistent = False
    for item in review.items:
        q = questions[item.question_id]
        local = q.get("local_correct")
        if local is not None and item.verdict != ("correct" if local else "incorrect"):
            overridden += 1
        foreign = refers_to_other_question(item.feedback, anchors[item.question_id], all_anchors)
        if local is None and foreign:
            item.verdict = "uncertain"
            item.feedback = "解析疑似对应其他题目，暂不展示，请重新核对。"
            item.reference_answer = q.get("example_answer", "")
            inconsistent = True
        else:
            inconsistent |= enforce_objective_review(item, q, local, foreign_feedback=foreign)
    order = {qid: i for i, qid in enumerate(questions)}
    review.items.sort(key=lambda item: order[item.question_id])
    # Total verdicts are data, not a second independent model prediction.
    counts = {v: sum(item.verdict == v for item in review.items)
              for v in ("correct", "partial", "incorrect", "uncertain")}
    review.overview = (
        f"共批阅 {len(review.items)} 题：正确 {counts['correct']}，部分正确 {counts['partial']}，"
        f"错误 {counts['incorrect']}，待确认 {counts['uncertain']}。"
    )
    if inconsistent:
        logger.warning("batch review: inconsistent model answer or verdict suppressed")
    return overridden


@router.post("/{sid}/{artifact_id}/batch-review")
async def batch_review(
    sid: str, artifact_id: str, uid: str = Depends(get_current_user)
):
    """交卷：一次评完整组，返回总评 + 逐题讲解。"""
    repository = get_practice_store()
    try:
        claim = await asyncio.to_thread(repository.claim_batch_review, uid, sid, artifact_id)
        # 已经批过：直接回放，不重复烧模型
        if claim["status"] == "done":
            context = await asyncio.to_thread(repository.batch_review_context, uid, sid, artifact_id)
            review = validate_batch_review(
                {"overview": claim["overview"], "items": claim["items"]}, claim["answered"]
            )
            _enforce_batch_verdicts(context, review)
            return {"status": "done", **review.model_dump(mode="json")}
        context = await asyncio.to_thread(repository.batch_review_context, uid, sid, artifact_id)
        adapter = _adapter()
        raw = await adapter.assess_batch(context)
        review = validate_batch_review(raw, claim["answered"])
        # 数据闸（2026-12-27 批阅分流）：客观题 verdict 强制跟随本地判分
        _enforce_batch_verdicts(context, review)
        items = [item.model_dump(mode="json") for item in review.items]
        await asyncio.to_thread(
            repository.complete_batch_review, uid, sid, artifact_id, claim["token"], review.overview, items
        )
        return {"status": "done", "overview": review.overview, "items": items}
    except Exception as error:
        # 失败要把预留位释放掉，否则用户 90 秒内交不了第二次
        try:
            token = claim.get("token") if "claim" in dir() else None
        except Exception:
            token = None
        if token:
            try:
                await asyncio.to_thread(repository.fail_batch_review, uid, sid, artifact_id, token)
            except Exception:
                pass
        raise http_error(error) from error
