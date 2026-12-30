from __future__ import annotations

"""会话管理路由。

路由清单：
  POST   /api/sessions/          新建会话
  GET    /api/sessions/          列出所有会话
  GET    /api/sessions/{sid}/    查看会话详情 + 消息历史（最近 30 轮）
  GET    /api/sessions/{sid}/messages/  分页往前翻更早的历史（加载更早）
  PATCH  /api/sessions/{sid}/    重命名 / 绑定知识库 / 置顶
  DELETE /api/sessions/{sid}/    删除会话
  DELETE /api/sessions/{sid}/messages/{msg_id}/  删除某条消息所在的整轮对话
  POST   /api/sessions/{sid}/messages/batch-delete  批量删除多轮对话
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import config
from core import session as store
from core.auth import get_current_user
from kb import pipelines

logger = logging.getLogger(__name__)

# 默认要登录：会话列表是最直接的隐私面，绝不能让访客互相看到
router = APIRouter(dependencies=[Depends(get_current_user)])


class SessionCreate(BaseModel):
    request_id: str | None = Field(default=None, min_length=1, max_length=80)
    title: str = Field(default="新对话", description="会话标题")
    kb_id: str | None = Field(default=None, description="绑定的知识库 id（可选）")


class SessionUpdate(BaseModel):
    title: str | None = None
    kb_id: str | None = None  # None = 解绑
    pinned: bool | None = None  # 置顶 / 取消置顶（False 也要显式生效）


class MessageDeleteResponse(BaseModel):
    ok: bool
    deleted: int


class MessageBatchDeleteIn(BaseModel):
    """批量删除的入参。

    上限 200：一次选 200 轮已经远超正常整理量，再大就是脚本在调；
    下限 1：空数组不是"删零条"，是调用方出了错，应当被 422 挡在门外。
    """

    msg_ids: list[int] = Field(..., min_length=1, max_length=200)


# ==================== 路由 ====================


@router.post("/")
def create(body: SessionCreate, uid: str = Depends(get_current_user)):
    kb_id = body.kb_id
    # P3：没指定资料库时，若该用户**有且仅有一个**知识库，自动绑上它。
    # 线上复现：用户传过资料、新开一个会话来问，模型却说"当前会话没绑定资料库"——
    # 资料明明在，只是没继承过来。多库时不自动绑（绑错库比不绑更糟，检索到不相干的段落），
    # 交给前端顶栏「未绑定资料库」提示引导手动选择。
    if kb_id is None and config.AUTO_BIND_SINGLE_KB:
        try:
            mine = pipelines.owned_kb_ids(uid)
        except Exception:
            mine = set()
        if len(mine) == 1:
            kb_id = next(iter(mine))
    conv = store.create_conversation(uid, title=body.title, kb_id=kb_id, request_id=body.request_id)
    return conv


@router.get("/")
def list_all(uid: str = Depends(get_current_user)) -> dict:
    return {"sessions": store.list_conversations(uid)}


@router.get("/{sid}/")
def get_detail(sid: str, uid: str = Depends(get_current_user)):
    conv = store.get_conversation(uid, sid)
    if not conv:
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")
    # 读历史前先收割卡死的 streaming 行：前端会整条跳过 streaming，
    # 不收割的话"收尾被取消"的那一轮解析在用户眼里就是永久消失。
    try:
        store.harvest_stale_streaming(uid, sid)
    except Exception:  # noqa: BLE001 —— 收割失败不该让用户看不到历史
        logger.warning("harvest_stale_streaming 失败 sid=%s", sid, exc_info=True)
    conv["messages"] = store.get_messages(uid, sid)
    from service.practice_dependencies import get_practice_store

    practice = get_practice_store()
    for message in conv["messages"]:
        message["parts"] = practice.parts_for_message(uid, sid, message["id"])
    conv["message_count"] = store.count_messages(uid, sid)
    # 还有没有更早的：前端据此显示「加载更早」。用第一条的 id 当边界，
    # 比「总数 − 本页条数」准（system 消息、流式中断行都会让减法算错）
    first = conv["messages"][0]["id"] if conv["messages"] else 0
    conv["has_more"] = bool(first) and store.count_messages_before(uid, sid, first) > 0
    return conv


@router.get("/{sid}/messages/")
def list_messages(
    sid: str,
    before_id: int | None = None,
    limit_turns: int = 0,
    uid: str = Depends(get_current_user),
) -> dict:
    """分页取更早的历史（「加载更早」用）。

    为什么需要它：`GET /{sid}/` 只回最近 MAX_HISTORY_TURNS 轮（默认 30），
    长会话里更早的问答连接口都拿不到，用户在界面上永远翻不回去。
    这里用 `before_id` 作游标（上一页第一条的 id），一次往前翻一页。

    - `before_id` 省略 = 取最近一页（等价于详情接口那段历史）
    - `limit_turns` 省略/0 = 用默认轮数；上限 100 轮，防止一次拉爆
    - `has_more`：还有没有更早的，前端据此决定按钮显不显示
    """
    conv = store.get_conversation(uid, sid)
    if not conv:
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")
    turns = limit_turns if 0 < limit_turns <= 100 else store.MAX_HISTORY_TURNS
    try:
        store.harvest_stale_streaming(uid, sid)
    except Exception:  # noqa: BLE001
        logger.warning("harvest_stale_streaming 失败 sid=%s", sid, exc_info=True)
    msgs = store.get_messages(uid, sid, limit_turns=turns, before_id=before_id)
    # 与详情接口同口径带上练习 parts：少了它，翻上来的历史里练习卡片会凭空消失
    from service.practice_dependencies import get_practice_store

    practice = get_practice_store()
    for message in msgs:
        message["parts"] = practice.parts_for_message(uid, sid, message["id"])
    has_more = bool(msgs) and store.count_messages_before(uid, sid, msgs[0]["id"]) > 0
    return {"messages": msgs, "has_more": has_more}


@router.patch("/{sid}/")
def update(sid: str, body: SessionUpdate, uid: str = Depends(get_current_user)):
    conv = store.get_conversation(uid, sid)
    if not conv:
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")

    if body.title is not None:
        store.rename_conversation(uid, sid, body.title)
    if body.kb_id is not None or "kb_id" in body.model_fields_set:
        # 允许显式传 None 来解绑
        store.bind_kb(uid, sid, body.kb_id)
    if body.pinned is not None:
        store.set_pinned(uid, sid, body.pinned)

    return store.get_conversation(uid, sid)


@router.delete("/{sid}/")
def delete(sid: str, uid: str = Depends(get_current_user)) -> dict:
    if not store.delete_conversation(uid, sid):
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")
    return {"ok": True}


@router.delete("/{sid}/messages/{msg_id}/", response_model=MessageDeleteResponse)
def delete_message_turn(sid: str, msg_id: int, uid: str = Depends(get_current_user)) -> dict:
    """删除某条消息及其所在的完整一轮对话（user + 后续连续 assistant）。"""
    conv = store.get_conversation(uid, sid)
    if not conv:
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")
    if not store.get_message(uid, sid, msg_id):
        raise HTTPException(status_code=404, detail=f"消息不存在：{msg_id}")

    ids = store.find_turn_ids(uid, sid, msg_id)
    store.delete_messages(uid, sid, ids)
    return {"ok": True, "deleted": len(ids)}


@router.post("/{sid}/messages/batch-delete", response_model=MessageDeleteResponse)
def delete_message_turns(sid: str, body: MessageBatchDeleteIn, uid: str = Depends(get_current_user)) -> dict:
    """批量删除：把选中的每一条都展开成整轮，一次删完。

    两个刻意的设计：
      · 用 POST 不用 DELETE —— 不少网关会把 DELETE 的请求体丢掉，到后端就成了空数组；
      · 全有或全无 —— 只要有一个 id 不属于本会话，整批 404、一条也不删。
        部分成功后若整体报错，用户重试时不知道自己删到了哪一步，列表还会莫名少几行。
    """
    conv = store.get_conversation(uid, sid)
    if not conv:
        raise HTTPException(status_code=404, detail=f"会话不存在：{sid}")

    wanted = list(dict.fromkeys(body.msg_ids))
    owned = store.owned_message_ids(uid, sid, wanted)
    missing = [mid for mid in wanted if mid not in owned]
    if missing:
        if len(missing) == 1:
            raise HTTPException(status_code=404, detail=f"消息不存在：{missing[0]}")
        raise HTTPException(
            status_code=404,
            detail=f"有 {len(missing)} 条消息不存在或不属于本会话，本次未删除任何内容",
        )

    ids = store.find_turn_ids_bulk(uid, sid, wanted)
    store.delete_messages(uid, sid, ids)
    return {"ok": True, "deleted": len(ids)}
