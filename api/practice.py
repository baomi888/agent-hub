"""Confirmed answers, read-only receipts and explicit export to an owned KB."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from core import quota
from core.auth import get_current_user
from core.practice_store import PracticeConflict, PracticeNotFound
from service.practice_dependencies import get_practice_store

Identifier = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200)]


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
