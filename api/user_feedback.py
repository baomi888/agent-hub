"""用户反馈接口（DeepSeek 式：几个分类按钮 + 一段话）。

路由清单：
  POST /api/user-feedback/              提交一条反馈
  POST /api/user-feedback/with-photos   提交带照片的反馈
  GET  /api/user-feedback/{fid}/photos/{position}  查看反馈照片
  GET  /api/user-feedback/mine          我提交过的（含处理状态、回复链）
  POST /api/user-feedback/{fid}/reply   在**我这一条**下面补一句话
  GET  /api/user-feedback/dict          分类/状态字典（前端按钮从这里取，不硬编码）
  GET  /api/user-feedback/thread        我的反馈会话流（微信式左右对话用）
  GET  /api/user-feedback/unread        有没有新回音（首页提示条 + 入口红点）
  POST /api/user-feedback/read          标记已读（fid=0 表示全部）

**为什么和 `/api/feedback` 分开**：那个是"某条回答的赞/踩"，是提示词自进化
（`service/prompt_evo.py`）的差样本来源。把产品建议写进同一张表，会被当成
低分回答样本去优化提示词 —— 直接污染训练集。两张表、两个路由，语义各自清楚。

**为什么用户也要能回帖**（2026-11-19）：一个人提三条互不相干的意见，
管理员逐条回了，用户却只能整体看到一段流水 —— 想补一句"我指的是设置页那个
按钮"时没有地方可以说。补的话必须落在**那一条**下面，否则读者还是不知道
他在说哪一条。

限流刻意比全局严（每分钟 5 条）：正常用户提一条意见就完事，脚本才会一分钟打几十次，
而每次都是一条写库。超限由 main.py 的全局处理器转成 429 并带 `retry_after`。
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from PIL import Image
from pydantic import BaseModel, Field

from core import quota, upload, user_feedback
from core.auth import get_current_user

# 默认要登录：反馈要记"谁提的"，匿名反馈无法回访、也无法防刷
router = APIRouter(dependencies=[Depends(get_current_user)])

_RATE_PER_MIN = 5


class SubmitRequest(BaseModel):
    category: str = Field(..., description="分类：bug / answer / feature / ui / other")
    content: str = Field(..., description=f"{user_feedback.MIN_CONTENT}~{user_feedback.MAX_CONTENT} 字")
    contact: str = Field(default="", description="可选联系方式")
    page: str = Field(default="", description="从哪个页面提交的")


@router.post("/")
async def submit(
    req: SubmitRequest, request: Request, uid: str = Depends(get_current_user)
) -> dict:
    """提交反馈。返回新 id，前端据此提示"已收到"。"""
    # 限流放最前面：否则脚本可以靠刷校验错误（400）来无限试探
    await asyncio.to_thread(quota.hit, uid, _RATE_PER_MIN)
    return await _submit(req, request, uid)


async def _submit(
    req: SubmitRequest,
    request: Request,
    uid: str,
    files: list[UploadFile] | None = None,
) -> dict:
    cat = (req.category or "").strip()
    if cat not in dict(user_feedback.CATEGORIES):
        raise HTTPException(status_code=400, detail=f"分类不合法：{cat}")
    content = (req.content or "").strip()
    if len(content) < user_feedback.MIN_CONTENT:
        raise HTTPException(
            status_code=400, detail=f"内容太短，至少 {user_feedback.MIN_CONTENT} 个字"
        )
    if len(content) > user_feedback.MAX_CONTENT:
        raise HTTPException(
            status_code=400, detail=f"内容太长，最多 {user_feedback.MAX_CONTENT} 个字"
        )
    if len(req.contact or "") > user_feedback.MAX_CONTACT:
        raise HTTPException(status_code=400, detail="联系方式太长")
    if len(req.page or "") > user_feedback.MAX_PAGE:
        raise HTTPException(status_code=400, detail="来源页面字段太长")

    # username 从 token 的 claim 取（auth 依赖已写进 request.state），不额外查库：
    # 本系统没有改名功能，token 里的名字与库里的名字不会分叉
    username = str(getattr(request.state, "username", "") or "")
    photos = []
    for file in files or []:
        upload.check_declared_size(file, user_feedback.MAX_PHOTO_BYTES)
        data = await file.read(user_feedback.MAX_PHOTO_BYTES + 1)
        if len(data) > user_feedback.MAX_PHOTO_BYTES:
            raise HTTPException(status_code=400, detail="处理后的照片每张最多 2 MB")
        photos.append((await asyncio.to_thread(_photo_media_type, data), data))

    fid = await asyncio.to_thread(
        user_feedback.add, uid, username, cat, content, req.contact or "", req.page or "", photos
    )
    return {"ok": True, "id": fid}


def _photo_media_type(data: bytes) -> str:
    formats = {"JPEG": "image/jpeg", "WEBP": "image/webp"}
    try:
        with Image.open(BytesIO(data), formats=list(formats)) as image:
            if max(image.size) > 2048 or getattr(image, "is_animated", False):
                raise ValueError("Unsupported photo dimensions or animation")
            image.verify()
            return formats[image.format]
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="照片无法读取，请重新选择") from exc


@router.post("/with-photos")
async def submit_with_photos(
    request: Request,
    category: Annotated[str, Form()],
    content: Annotated[str, Form()],
    photos: Annotated[list[UploadFile], File()],
    contact: Annotated[str, Form()] = "",
    page: Annotated[str, Form()] = "",
    uid: str = Depends(get_current_user),
) -> dict:
    await asyncio.to_thread(quota.hit, uid, _RATE_PER_MIN)
    if len(photos) > user_feedback.MAX_PHOTOS:
        raise HTTPException(status_code=400, detail=f"最多上传 {user_feedback.MAX_PHOTOS} 张照片")
    req = SubmitRequest(category=category, content=content, contact=contact, page=page)
    return await _submit(req, request, uid, photos)


@router.get("/{fid}/photos/{position}")
async def photo(fid: int, position: int, uid: str = Depends(get_current_user)) -> Response:
    item = await asyncio.to_thread(
        lambda: user_feedback.get_photo(fid, position, uid, quota._is_admin(uid))
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Not Found")
    media_type, data = item
    return Response(
        data, media_type=media_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/mine")
async def mine(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    uid: str = Depends(get_current_user),
) -> dict:
    """我提交过的反馈。用户需要看到"我提的有没有人处理"，否则他不会提第二次。"""
    items, total = await asyncio.to_thread(user_feedback.list_mine, uid, limit, offset)
    return {"items": items, "total": total}


class ReplyRequest(BaseModel):
    text: str = Field(..., description=f"{user_feedback.MIN_REPLY}~{user_feedback.MAX_REPLY} 字")


@router.post("/{fid}/reply")
async def reply(
    fid: int,
    req: ReplyRequest,
    uid: str = Depends(get_current_user),
) -> dict:
    """在自己某条反馈下面补一句。

    ★ 归属校验在 `reply_own` 里做（fid 的 uid 必须等于当前用户）：
      不做的话，改一个 id 就能往别人的反馈里写字，而回复是**不可撤回**的。
      返回 404 而不是 403：不告诉调用方"这条存在只是不归你"，那是信息泄露。
    """
    await asyncio.to_thread(quota.hit, uid, _RATE_PER_MIN)
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="回复不能为空")
    if len(text) > user_feedback.MAX_REPLY:
        raise HTTPException(
            status_code=400, detail=f"回复最多 {user_feedback.MAX_REPLY} 个字"
        )
    ok, err = await asyncio.to_thread(user_feedback.reply_own, uid, fid, text)
    if not ok:
        raise HTTPException(status_code=404, detail=err)
    # 回读这一条：前端拿到的是"补完之后"的样子（含状态），不用自己拼
    row = await asyncio.to_thread(user_feedback.get, fid)
    return {"ok": True, "item": row or {}}


@router.get("/thread")
async def thread(limit: int = Query(200, ge=1, le=500), uid: str = Depends(get_current_user)) -> dict:
    """我的全部反馈，两套读法一起返回（2026-11-20 会话形态用）。

    ★ 直接复用 `core.user_feedback.thread(uid)` —— 那个函数本来就是为了
      "一个用户的全部反馈"写的，管理员后台也用它。用户端要的正是同一份东西：
        · `items[]`    —— 按条分组（每条带自己的状态和回复链）
        · `messages[]` —— 全局时间序（kind: user / user_reply / admin）

      不另写一个"用户版"查询：同一套数据两份实现必然漂移，
      改了后台忘了前台，就会出现"管理员看得到、用户看不到"。

    ★ 归属天然由 uid 参数限定：这个接口只会查**当前登录用户自己**的数据，
      没有 fid 之类的入参可以越权。

    ★ messages 的排序在后端做（全局时间序），前端照抄即可。
      千万不要在前端按 fid 分组后再排 —— 那会得到
      「A 的提问 → 对 A 的回复 → B 的提问」，而 B 明明早于那条回复
      （core.thread 的注释里记了这次实测事故）。
    """
    return await asyncio.to_thread(user_feedback.thread, uid, limit)


@router.get("/unread")
async def unread(uid: str = Depends(get_current_user)) -> dict:
    """我有没有"新回音"。

    ★ 2026-11-20：用户侧真正的痛点不是"看不到回复"，是**不知道有回复**。
      这个端点就是给首页提示条和入口红点用的 —— 它必须**极轻**：
      只回条数和一条摘要，不带回复正文。首页每次加载都会调它，
      要是在这里把回复线程全拉出来，等于给首页加了个不必要的负担。

    判定不看别的表：每条反馈比较"最后一次管理员回复 / 状态变更时间"
    与 user_read_at，谁更新就算有未读（细节见 core.unread_summary）。
    """
    return await asyncio.to_thread(user_feedback.unread_summary, uid)


class ReadRequest(BaseModel):
    # 0 = 全部标记已读（打开"我的反馈"列表时用）；
    # 传具体 fid = 只读这一条（在卡片上点开某一条时用）
    fid: int = Field(default=0, description="0 表示全部")


@router.post("/read")
async def mark_read(req: ReadRequest, uid: str = Depends(get_current_user)) -> dict:
    """标记已读。

    刻意不做限流：这是纯读侧动作（只写自己的 user_read_at），
    限流反而会让"连续点开两条"被误伤；归属由 uid 参数天然限定，
    改 fid 也只能标记自己名下的行（SQL 里带 uid 条件）。
    """
    n = await asyncio.to_thread(user_feedback.mark_read, uid, req.fid or 0)
    return {"ok": True, "updated": n}


@router.get("/dict")
async def dict_api() -> dict:
    """分类/状态字典。挂在用户侧（登录即可），因为提交表单要用它渲染按钮。"""
    payload = user_feedback.dict_payload()
    # 用户侧状态词单独一份（已收到/正在处理/已解决/已关闭）：
    # 管理员那套「待处理」在用户眼里等于"没人理"，不能直接复用。
    payload["user_statuses"] = [
        {"value": v, "label": n} for v, n in user_feedback.USER_STATUSES
    ]
    return payload
