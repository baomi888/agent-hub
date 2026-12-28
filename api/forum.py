from __future__ import annotations

"""论坛中心路由（/api/forum）。

路由清单：
  GET    /api/forum/cats              板块清单 + 各板块话题数 + 广场统计
  GET    /api/forum/topics            话题列表（板块 / 排序 / 游标）
  POST   /api/forum/topics            发一个话题
  GET    /api/forum/topics/{id}       话题详情（含全部楼层）
  PATCH  /api/forum/topics/{id}       标「已解决」（楼主 / 管理员）
  DELETE /api/forum/topics/{id}       删话题（作者 / 管理员）
  POST   /api/forum/topics/{id}/replies  回复某个话题或某一层
  POST   /api/forum/topics/{id}/report   举报（每人每条一次，不同设备各算一次）
  POST   /api/forum/upload            上传一张配图（前端已压好，服务端不解码）
  GET    /api/forum/img/{hash}        取配图（公开、内容哈希命名、永久可缓存）
  GET    /api/forum/mod/queue         管理台：待审 / 申诉 / 被举报 + 计数
  POST   /api/forum/mod/{id}          管理员判定：通过 / 下架 / 撤销下架

它和 `/api/kb/public/{kb_id}/board` 的关系：**同一张表、两套门禁**。
  - 留言板只认"这个库公开着"，看的是 `kb_id`；
  - 论坛只认"这条有板块"，看的是 `cat != ''`，并且跨库。
一层 `_post_view` 两边共用（从 api.kb 借过来），所以楼层的形状、权限字段、
「回复 @某某」的推导规则不会漂成两份。
"""

import asyncio
import os
import re
import tempfile

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from api.kb import _board_authors, _post_view
from core import account, anon, forum, forum_social, kb_board, quota, upload
from core.auth import _is_secure_request, current_user_id, get_current_user
from core.forum_article import load_article, validate_article
from kb import pipelines
from service import forum_image

# 论坛**不挂全局登录依赖**：它现在是免登录的（发帖只要一枚设备 cookie）。
# 管理员接口（/mod/*）单独要求真登录 + 管理员身份 —— 权限逐条声明，
# 不靠"整个 router 都要登录"这一条兜底。
#
# 这条改动是产品变更带来的：原来论坛是登录用户的讨论区，发言天然有对象；
# 现在定位成站内随手发一句的地方（占座、问一句、出个闲置），注册会把
# 发帖率打到地板。身份退化成"一枚设备 cookie"，但删除 / 举报 / 追溯
# 仍然有对象，见 core/anon.py 里写清的代价。
router = APIRouter()

# 标题长度上限，与前端输入框的 maxLength 一致。后端再截一次是因为 curl 也能发。
TITLE_MAX = kb_board.MAX_TITLE


class TopicIn(BaseModel):
    moment: bool = False
    title: str = Field("", description="话题标题，最多 60 字")
    body: str = Field("", description="话题正文，最多 20000 字")
    article: dict | None = Field(None, description="可选的 v1 文章文档；提供后由服务端生成正文和图片索引")
    cat: str = Field("", description="板块 key，见 GET /api/forum/cats")
    kb_id: str = Field("", description="关联的公开知识库 id，可空")
    images: list[str] = Field(
        default_factory=list,
        description="配图哈希列表，最多 9 张。先调 POST /api/forum/upload 拿哈希",
    )
    tags: list[str] = Field(default_factory=list, description="话题标签，最多 5 个")


class SolveIn(BaseModel):
    solved: bool = Field(..., description="是否标记为已解决")


class ReplyIn(BaseModel):
    images: list[str] = Field(default_factory=list, max_length=3)
    body: str = Field("", description="回复正文，最多 300 字")
    reply_to: int | None = Field(None, description="回复哪一层；不带就是回楼主")


class ModIn(BaseModel):
    action: str = Field(..., description="approve / remove / restore")
    reason: str = Field("", description="下架原因 key，见 queue 响应里的 reasons")


class ReportIn(BaseModel):
    reason: str = Field(..., description="举报原因 key，见 GET /cats 的 report_reasons")


def anon_uid(request: Request, response: Response) -> str:
    """登录了就返回真 uid，没登录就发一枚设备 cookie 并返回匿名 uid。

    两种身份走同一个返回值，所以下游（发帖、删除、我的帖）不需要
    "如果是匿名就换一套逻辑" —— 它们只看见一个 uid。

    优先级：登录用户 > cookie。一个人登录着的时候发帖应该署真名，
    而不是被浏览器里残留的匿名 cookie 顶掉。
    """
    try:
        return current_user_id(request)
    except HTTPException:
        pass
    raw = (request.cookies.get(anon.COOKIE) or "").strip()
    if not anon.is_valid(raw):
        raw = anon.new_token()
        # httponly 必须：昵称是从这个值派生的，JS 读不到就没有
        # "偷一个 uid 来冒名发帖"的口子。
        response.set_cookie(
            anon.COOKIE,
            raw,
            max_age=anon.MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=_is_secure_request(request),  # noqa: SLF001 —— 与登录 cookie 同一判定
            path="/",
        )
    return anon.uid_of(raw)


def _norm_cat(cat: str) -> str:
    """校验板块 key。空串合法（= 没板块，但论坛发帖必须给板块，见 POST 里）。"""
    c = (cat or "").strip()
    if c and c not in forum.CAT_KEYS:
        raise HTTPException(status_code=400, detail="这个板块不存在")
    return c


def _clean_images(raw: list[str]) -> list[str]:
    """发帖时校验配图哈希：格式合法、数量不超、文件真的在。

    **必须一条条查文件存在**，不能只信客户端给的哈希。少了这一步，
    任何人发帖时随便填 9 个哈希，帖子上就挂着 9 个破图 —— 破图比没图更糟，
    它看起来像站坏了。多花的是 9 次 stat，几微秒。

    去重放在这里而不是靠前端：同一张图选两次是很容易发生的事（双击、拖拽重复），
    而内容哈希相同意味着本来就是同一个文件，存两次没有意义。
    """
    out: list[str] = []
    for h in raw:
        h = (h or "").strip()
        if not h:
            continue
        if not forum_image.is_hash(h):
            raise HTTPException(status_code=400, detail="图片参数不合法，重新传一次")
        if h not in out:
            out.append(h)
    if len(out) > forum_image.MAX_IMAGES:
        raise HTTPException(
            status_code=400, detail=f"一帖最多 {forum_image.MAX_IMAGES} 张图"
        )
    for h in out:
        if not forum_image.path_of(h):
            raise HTTPException(status_code=404, detail="有一张图没找到，重新传一次")
    return out


def _kb_brief(kb_id: str) -> dict | None:
    """话题上的来源库 chip。库没了/名字查不到 → 不给 chip，而不是显示一串 id。"""
    if not kb_id:
        return None
    name = pipelines.name_of(kb_id)
    if not name:
        return None
    return {"id": kb_id, "name": name, "official": pipelines.is_official(kb_id)}


def _kb_briefs(rows: list[dict]) -> dict[str, dict]:
    """一页话题的来源库，按 id 去重后各查一次。

    `name_of` 是内存里的映射（带变更热加载），单次很便宜；但 20 条话题里
    常常有 8 条来自同一个库，逐条查就是白查 7 次。
    """
    out: dict[str, dict] = {}
    for kb_id in {r["kb_id"] for r in rows if r.get("kb_id")}:
        brief = _kb_brief(kb_id)
        if brief:
            out[kb_id] = brief
    return out


def _topic_view(
    row: dict,
    authors: dict[str, dict],
    uid: str,
    libs: dict[str, dict],
    social: dict[str, dict] | None = None,
) -> dict:
    a = authors.get(row["user_id"]) or {}
    # 楼中楼预览：最后一条可见回复。`excerpt_of` 顺手做掉换行和连续空白，
    # 否则多行回复在列表卡里会撑出一个大洞。
    last_body = (row.get("last_body") or "").strip()
    last_uid = row.get("last_uid") or ""
    pid = int(row["id"])
    # 点赞/收藏计数（social 由调用方批量查好，避免 N+1；没传则给 0）
    soc = (social or {}).get(pid, {})
    return {
        "id": pid,
        "title": forum.title_of(row) or "图片动态",
        "moment": bool(row.get("cat") and not row.get("title")),
        "excerpt": forum.excerpt_of(row),
        "cat": row["cat"],
        "cat_label": forum.CAT_LABEL.get(row["cat"], ""),
        "solved": bool(row.get("solved") or 0),
        "tags": [x for x in (row.get("tags") or "").split(",") if x],
        "at": int(row["created_at"]),
        "last_at": int(row["last_at"]),
        "reply_n": int(row["reply_n"]),
        "likes": int(soc.get("likes", 0)),
        "favorites": int(soc.get("favorites", 0)),
        "mine": row["user_id"] == uid,
        # 对外只暴露 live / removed 两种。库里的正常态是空串 —— 那个值
        # 不该漏到前端，否则每处判断都要同时考虑 "" 和 "live" 是同一件事。
        "status": "removed" if (row.get("status") or "") == "removed" else "live",
        # 原因是 key 落库、label 出库：文案改一次全站生效，老数据不用动。
        "removed_reason": forum.REMOVE_LABEL.get(row.get("removed_reason") or "", ""),
        "removed_at": int(row.get("removed_at") or 0),
        "appeal_at": int(row.get("appeal_at") or 0),
        "report_n": int(row.get("report_n") or 0),
        # 只给出哈希，完整 URL 由前端拼（`/api/forum/img/<hash>`）。存哈希的好处
        # 是同一张图被多人发时只有一个文件，前端也不用记路径。
        "images": forum_image.parse(row.get("images") or ""),
        # 列表卡上那句「某某：……」的来源。没有回复时给 None 而不是空对象 ——
        # 前端判 `last` 真假就够了，不用再判断 body 是否为空。
        "last": (
            {
                "body": forum.excerpt_of({"body": last_body}),
                "by": (authors.get(last_uid) or {}).get("name") or "",
                "mine": last_uid == uid,
            }
            if last_body
            else None
        ),
        "author": {
            "name": a.get("name") or "已注销用户",
            "avatar": a.get("avatar") or "",
            "admin": bool(a.get("admin")),
            "uid": a.get("uid") or "",
            # S1 身份牌：_board_authors 已经查出来了，这里必须显式带出去。
            # 这个 dict 是白名单式的，漏一个字段前端就永远收不到 ——
            # 「戴了牌但论坛看不到」就是这么来的。
            "badge": a.get("badge") or "",
        },
        "kb": libs.get(row["kb_id"]),
    }


def _social_counts(rows: list[dict]) -> dict[int, dict]:
    """一批帖子的点赞/收藏计数（{post_id: {likes, favorites}}）。

    列表/详情页要显示这两个数字。单独抽出来批量查，而不是逐条 count ——
    一页 20 条逐条查就是 40 次往返，这里两条 GROUP BY 就齐了。
    """
    ids = [int(r["id"]) for r in rows if r.get("id")]
    likes = forum_social.count_likes_batch(ids)
    favs = forum_social.count_favorites_batch(ids)
    return {pid: {"likes": likes.get(pid, 0), "favorites": favs.get(pid, 0)} for pid in ids}


async def _authors_with_last(rows: list[dict]) -> dict[str, dict]:
    """作者映射，外加**楼中楼最后回复者**的名字。

    `_board_authors` 只按 `user_id` 查；最后回复者是另一批 uid（在 `last_uid`）。
    不补这一步，列表卡上的预览就只能写「有人回复了」—— 那还不如不显示，
    因为读者想知道的是「谁在说话」。两次查询都是同一条批量 `get_users`，
    额外的代价可以忽略。
    """
    if not rows:
        return {}
    out = await asyncio.to_thread(_board_authors, rows)
    extra = [{"user_id": u} for u in {r.get("last_uid") for r in rows} if u]
    if extra:
        out.update(await asyncio.to_thread(_board_authors, extra))
    return out


def _as_post(row: dict) -> dict:
    """sqlite 行 → `_post_view` 认识的形状（时间叫 `at`）。

    楼主要走和回复同一套楼层渲染，所以得先归一化：列表 SQL 里时间列名是
    `created_at`，而 `_post_view` 用的是 `at`。
    """
    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "body": row["body"],
        "at": int(row["created_at"]),
        "root_id": 0,
        "reply_to_id": 0,
    }


def _is_admin(uid: str) -> bool:
    return bool(quota._is_admin(uid))  # noqa: SLF001


@router.get("/cats")
async def get_cats(uid: str = Depends(anon_uid)) -> dict:
    """板块 + 计数 + 广场统计。首屏一次拿齐，省一次往返。"""
    counts, stat = await asyncio.to_thread(
        lambda: (forum.count_by_cat(), forum.stats())
    )
    admin = await asyncio.to_thread(_is_admin, uid)
    cats = [
        {
            "key": k,
            "label": label,
            "hint": hint,
            "n": int(counts.get(k, 0)),
            # 站务公告只让管理员发：这个板块在用户眼里是"官方说的话"，
            # 谁都能发就变成了第二个灌水区。
            "postable": admin or k != "meta",
        }
        for k, label, hint in forum.CATS
    ]
    return {
        "cats": cats,
        "total": int(sum(counts.values())),
        "replies": stat["replies"],
        "today": stat["today"],
        # 举报原因从服务端下发，不在前端抄一份：文案改一次全站生效，
        # 和「下架原因传 key、label 出库」是同一个原则。
        "report_reasons": [{"key": k, "label": v} for k, v in forum.REPORT_REASONS],
    }


@router.get("/topics")
async def list_topics(
    cat: str | None = Query(None, description="板块 key，不传 = 全部"),
    sort: str = Query("new", pattern="^(new|hot|unresolved)$"),
    before: int | None = Query(None, ge=1, description="上一页最后一条的 id（仅 sort=new）"),
    limit: int = Query(forum.PAGE, ge=1, le=50),
    q: str = Query("", max_length=60, description="标题或正文关键词"),
    solved: bool | None = Query(None, description="按是否解决筛选"),
    tag: str = Query("", max_length=24, description="按标签筛选"),
    uid: str = Depends(anon_uid),
) -> dict:
    """话题列表。

    `sort=hot` **不支持翻页**（`has_more` 恒为 false）：它按分数排序，分数一变
    游标就失效，硬做只会重复或漏条。热榜看 Top 20 够用。

    只有 `new` / `hot` 两种：这个论坛是拿来讨论和分享的，没有"提问—解决"的
    闭环，所以既没有「已解决」标记，也没有「未解决」筛选。
    
    `pinned` 只在「全部话题 + 第一页 + 没搜索」时给：公告在所有话题之上是站务
    惯例，但用户点进「求资料」或在搜关键词时，他明确要的不是公告。
    """
    clean = _norm_cat(cat or "")
    first_page = not clean and not before and not (q or "").strip() and sort == "new"

    pinned_rows = (
        await asyncio.to_thread(forum.list_pinned, 2) if first_page else []
    )
    rows, has_more = await asyncio.to_thread(
        forum.list_topics,
        clean or None,
        sort,
        before,
        limit,
        q,
        [r["id"] for r in pinned_rows],
        solved,
        tag,
    )
    all_rows = [*pinned_rows, *rows]
    authors = await _authors_with_last(all_rows) if all_rows else {}
    libs = await asyncio.to_thread(_kb_briefs, all_rows)
    social = _social_counts(all_rows)
    return {
        "posts": [_topic_view(r, authors, uid, libs, social) for r in rows],
        "pinned": [_topic_view(r, authors, uid, libs, social) for r in pinned_rows],
        "has_more": bool(has_more) and sort == "new",
    }


@router.get("/topics/{post_id}")
async def get_topic(post_id: int, uid: str = Depends(anon_uid)) -> dict:
    """话题详情：标题区 + 全部楼层（楼主一层 + 回复若干）。"""
    row = await asyncio.to_thread(forum.get_topic, post_id)
    if not row or row.get("deleted_at") or not row["cat"]:
        raise HTTPException(status_code=404, detail="这个话题不存在")

    # 下架之后原链接还要能打开。直接 404 会让人以为网站坏了 —— 尤其这条
    # 链接可能已经被分享到班级群里，点进来是"页面不存在"比"已下架"伤害更大。
    if (row.get("status") or "") == "removed":
        authors = await _authors_with_last([row])
        libs = await asyncio.to_thread(_kb_briefs, [row])
        mine = row["user_id"] == uid
        return {
            "topic": _topic_view({**row, "body": "", "images": "", "last_body": ""}, authors, uid, libs),
            "body": "",
            "posts": [],
            "removed": True,
            # 原因只给作者。别人看到"已下架"就够了 —— 公布原因等于把违规
            # 细节二次传播，也让作者在同学面前被点名。
            "reason": (
                forum.REMOVE_LABEL.get(row.get("removed_reason") or "", "")
                if mine
                else ""
            ),
            "can_appeal": mine and int(row.get("appeal_at") or 0) == 0,
            "stickers": list(kb_board.STICKERS),
            # 0 就是"不能回复"。前端据此把输入框收掉，而不是让人写完再报错。
            "max_reply": 0,
        }

    kids = await asyncio.to_thread(kb_board.replies_of, post_id)
    flat = [_as_post(row), *kids]
    authors = await _authors_with_last(flat)
    admin = await asyncio.to_thread(_is_admin, uid)
    libs = await asyncio.to_thread(_kb_briefs, [row])
    # 库主也能删自己库下面被带到论坛来的话题 —— 与留言板同一条规则，
    # 不然会出现"库主能在留言板删、在论坛删不掉"这种自相矛盾。
    owner = (libs.get(row["kb_id"]) and pipelines.owner_of(row["kb_id"])) or ""

    names = {
        p["id"]: (authors.get(p["user_id"]) or {}).get("name") or "已注销用户" for p in flat
    }
    floor = _post_view(_as_post(row), authors, names, uid, owner, admin)
    social = _social_counts([row])
    return {
        "topic": _topic_view(row, authors, uid, libs, social),
        "body": row["body"],
        "article": load_article(row.get("article")),
        "posts": [
            floor,
            *[
                dict(
                    _post_view(p, authors, names, uid, owner, admin),
                    images=forum_image.parse(p.get("images") or ""),
                )
                for p in kids
            ],
        ],
        "stickers": list(kb_board.STICKERS),
        "max_reply": kb_board.MAX_LEN,
        # 正常态也把这三个字段给上（removed=False / 空原因 / 不能申诉）。
        # 让响应形状与下架分支一致：前端不用写 `"removed" in data`，
        # 少一处"有时候有、有时候没有"的字段就少一处判断错的机会。
        "removed": False,
        "reason": "",
        "can_appeal": False,
    }


@router.patch("/topics/{post_id}")
async def update_topic(post_id: int, req: SolveIn, uid: str = Depends(anon_uid)) -> dict:
    """求助帖的已解决状态，只允许楼主或管理员修改。"""
    row = await asyncio.to_thread(forum.get_topic, post_id)
    if not row or row.get("deleted_at") or not row.get("cat"):
        raise HTTPException(status_code=404, detail="这个话题不存在")
    if row["cat"] != "ask":
        raise HTTPException(status_code=400, detail="只有课程答疑可以标记解决")
    if row["user_id"] != uid and not await asyncio.to_thread(_is_admin, uid):
        raise HTTPException(status_code=403, detail="只有发帖人可以修改状态")
    ok = await asyncio.to_thread(kb_board.set_solved, post_id, req.solved)
    if not ok:
        raise HTTPException(status_code=404, detail="这个话题不存在")
    row = await asyncio.to_thread(forum.get_topic, post_id)
    authors = await _authors_with_last([row])
    libs = await asyncio.to_thread(_kb_briefs, [row])
    social = _social_counts([row])
    return {"topic": _topic_view(row, authors, uid, libs, social)}


@router.post("/topics")
async def create_topic(req: TopicIn, uid: str = Depends(anon_uid)) -> dict:
    """发一个话题。板块必填、标题必填，正文可以只有一句。"""
    cat = _norm_cat(req.cat)
    if not cat:
        raise HTTPException(status_code=400, detail="先选一个板块")
    title = (req.title or "").strip()
    if req.moment and req.article is None:
        title = ""
        if not req.body.strip() and not req.images:
            raise HTTPException(400, "写点内容或添加图片")
    elif not title:
        raise HTTPException(status_code=400, detail="给话题起个标题")
    if len(title) > TITLE_MAX:
        title = title[:TITLE_MAX]
    article = None
    image_hashes = req.images or []
    if req.article is not None:
        try:
            article, body, image_hashes = validate_article(req.article)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    else:
        body = (req.body or "").strip()
    # 正文允许为空：一句「周三晚缺两人」本身就是完整内容，或者用户只想发张
    # 板书照片、懒得再描述一遍。前端面板上写的是「正文 选填」，这里强制非空
    # 就变成了两套规矩 —— 而且用户看到的是一句莫名其妙的「正文不能为空」。
    if len(body) > kb_board.TOPIC_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"正文最多 {kb_board.TOPIC_LEN} 字，现在 {len(body)} 字",
        )
    if cat == "meta" and not await asyncio.to_thread(_is_admin, uid):
        raise HTTPException(status_code=403, detail="站务公告只有管理员能发")

    kb_id = (req.kb_id or "").strip()
    if kb_id:
        # 关联的库必须还公开着。收回公开之后不该还能往它的讨论区里发东西，
        # 也不该让"私有库 id"通过这个口子被验证存在（所以是 404 不是 403）。
        owner = await asyncio.to_thread(pipelines.owner_of, kb_id)
        if not owner or not await asyncio.to_thread(pipelines.is_public, kb_id):
            raise HTTPException(status_code=404, detail="这个知识库不存在或没有公开")

    imgs = await asyncio.to_thread(_clean_images, image_hashes)
    # 图片参数可能在清洗后变空（例如全是空串），必须用清洗后的结果再判一次，
    # 否则纯图片动态能够以"无正文无图片"的空白状态落库。
    if req.moment and req.article is None and not body and not imgs:
        raise HTTPException(status_code=400, detail="写点内容或添加图片")
    tags: list[str] = []
    for raw in req.tags or []:
        # 库里的标签是用逗号拼成一列存的，标签本身带逗号就会被读成两个。
        # 发帖框已经按逗号分好词了，这里再兜一次（直接调接口的人不受前端约束）。
        flat = str(raw or "").replace(",", " ").replace("，", " ")
        value = " ".join(flat.split()).strip().lstrip("#")[:24]
        if value and value not in tags:
            tags.append(value)
    tags = tags[:5]

    try:
        post = await asyncio.to_thread(
            kb_board.add_post,
            kb_id,
            uid,
            body,
            None,
            title,
            cat,
            kb_board.TOPIC_LEN,
            forum_image.dump(imgs),
            True,  # allow_empty：论坛帖可以只有标题
            ",".join(tags),
            article,
        )
    except kb_board.TooFast as e:
        detail = f"发得太快了，{e.wait} 秒后再试" if e.wait else "这一小时发得有点多，歇一会儿再来"
        raise HTTPException(status_code=429, detail=detail) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    row = await asyncio.to_thread(forum.get_topic, post["id"])
    authors = await _authors_with_last([post])
    libs = await asyncio.to_thread(_kb_briefs, [row]) if row else {}
    # @ 解析：正文里 @ 了登录用户 → 发 mention 通知（匿名发帖则跳过）
    await _resolve_mentions(post["body"], uid, post["id"])
    return {"topic": _topic_view(row, authors, uid, libs) if row else None}


@router.post("/upload")
async def upload_image(
    # 不写 `= File(...)`：与 api/kb.py / api/auth.py 的写法保持一致，也避开
    # ruff 的 B008（函数默认值里做调用）。FastAPI 对 UploadFile 注解本来就按
    # multipart 文件处理。
    file: UploadFile,
    uid: str = Depends(anon_uid),
) -> dict:
    """上传一张配图。

    **前端已经压好了**（长边 2048 / WebP / q0.82，约 350–500KB），所以这里的
    默认路径只读文件头：校验格式、尺寸、像素数、体积、有没有 EXIF，然后按内容
    哈希落盘 —— 一个像素都不解码。

    为什么这么计较：解码一张 1200 万像素的原图峰值 53MB，缩完转 WebP 要 79MB，
    而这台机器 `available` 只剩 400MB。9 张图同时解码就是 714MB，uvicorn 会被
    OOM 杀掉，用户只看到「连接被重置」。把压缩挪到用户手机上，服务端就只剩 IO。

    绕过前端的原图（体积超标 / PNG / 带 GPS 的 JPEG）会走重压路径，串行执行。
    """
    # 每小时 40 张。一帖最多 9 张，等于能发 4 帖；正常人够用，批量灌图会在这里
    # 被拦住。头像那边是 10 次/小时 —— 发帖时点选图比换头像频繁得多。
    try:
        await asyncio.to_thread(quota.hit, f"forum_img:{uid}", 40)
    except quota.RateLimited as e:
        raise HTTPException(status_code=429, detail=str(e)) from e

    upload.check_declared_size(file, forum_image.MAX_BYTES)

    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(prefix="forum_img_", suffix=".upload")
        os.close(fd)
        # 分块落盘而不是 `await file.read()`：后者会把整个 body 读成 bytes，
        # 9 张并发上传就是 18MB 驻留 —— 与知识库、头像是同一份实现。
        await upload.save_stream(file, tmp, forum_image.MAX_BYTES)
        if os.path.getsize(tmp) == 0:
            raise forum_image.ImageError("这个文件是空的，换一张试试")
        info = await asyncio.to_thread(forum_image.store, tmp, file.filename or "")
        from core.account_deletion import record_upload

        await asyncio.to_thread(record_upload, uid, "forum", info["hash"])
    except forum_image.ImageError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass  # 删不掉只是留个临时文件，不影响这次上传

    return {
        "hash": info["hash"],
        "url": f"/api/forum/img/{info['hash']}",
        "w": info["w"],
        "h": info["h"],
        "bytes": info["bytes"],
        # 走没走重压。前端不需要它，但排查"为什么这张传得慢"时要看这个字段
        "rescued": info["rescued"],
    }


@router.get("/img/{hash}")
def get_image(hash: str):
    """返回配图。

    **公开可读**：`<img src>` 是最简单的消费方式；强制鉴权会让每张图多一次
    401 判定，还会让浏览器缓存失效。hash 是内容指纹，猜不出来也就谈不上枚举。

    可以永久缓存：URL 里带内容哈希，图变了 URL 必变（`immutable`）。

    路径穿越不用操心：`path_of` 里的 `is_hash` 只放行 16 位小写 hex，
    `../` 这类输入在拼路径之前就被挡掉了。

    下架帖的图不会跟着失效 —— 内容和直链是两回事，百度、微博都一样。真要让
    一张图彻底消失得走「删文件 + 清所有引用它的帖」，那是另一个量级的动作。
    """
    p = forum_image.path_of(hash)
    if not p:
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(
        p,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.post("/topics/{post_id}/replies")
async def add_reply(
    post_id: int, req: ReplyIn, uid: str = Depends(anon_uid)
) -> dict:
    """回复话题，或者回复楼里的某一层（仍只落两层）。"""
    topic = await asyncio.to_thread(forum.get_topic, post_id)
    if not topic or topic.get("deleted_at") or not topic["cat"]:
        raise HTTPException(status_code=404, detail="这个话题不存在")
    if int(topic["root_id"] or 0):
        raise HTTPException(status_code=400, detail="只能回复话题本身")

    body = (req.body or "").strip()
    imgs = await asyncio.to_thread(_clean_images, req.images)
    if not body and not imgs:
        raise HTTPException(status_code=400, detail="写点什么或添加图片")
    if len(body) > kb_board.MAX_LEN:
        raise HTTPException(
            status_code=400, detail=f"回复最多 {kb_board.MAX_LEN} 字，现在 {len(body)} 字"
        )

    # 不传 reply_to 就是回楼主。传了的话要确认那条**就在这栋楼里** ——
    # 只靠 add_post 里"同一个 kb_id"的校验不够：同一个库下可能有十几栋楼，
    # 拿隔壁楼的回复 id 来回复，新的这条会被挂到隔壁楼下面，用户在自己的帖子里
    # 永远看不到它（而且日志不会报错）。
    target = int(req.reply_to or post_id)
    if target != post_id:
        tgt = await asyncio.to_thread(kb_board.get_post, target)
        if (
            not tgt
            or tgt.get("deleted_at")
            or int(tgt.get("root_id") or tgt["id"]) != post_id
        ):
            raise HTTPException(status_code=400, detail="要回复的那条不在这栋楼里")
    try:
        post = await asyncio.to_thread(
            kb_board.add_post, topic["kb_id"], uid, body, target,
            images=forum_image.dump(imgs), allow_empty=bool(imgs)
        )
    except kb_board.TooFast as e:
        detail = f"发得太快了，{e.wait} 秒后再试" if e.wait else "这一小时发得有点多，歇一会儿再来"
        raise HTTPException(status_code=429, detail=detail) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    kids = await asyncio.to_thread(kb_board.replies_of, post_id)
    authors = await _authors_with_last([post])
    admin = await asyncio.to_thread(_is_admin, uid)
    libs = await asyncio.to_thread(_kb_briefs, [topic])
    owner = (libs.get(topic["kb_id"]) and pipelines.owner_of(topic["kb_id"])) or ""
    names = {
        p["id"]: (authors.get(p["user_id"]) or {}).get("name") or "已注销用户" for p in kids
    }
    mine = next((p for p in kids if p["id"] == post["id"]), post)
    # @ 解析（登录用户回复时） + 回复通知：回帖通知楼主，也通知关注了这条话题的人。
    # 关注列表里可能是楼主自己，也可能是正在回复的这个人 —— 用 set 去重，
    # notify 内部也会跳过「自己给自己发」。
    await _resolve_mentions(body, uid, post_id)
    if not anon.is_anon(uid):
        watchers = set(await asyncio.to_thread(forum_social.topic_followers, post_id))
        watchers.add(topic["user_id"])
        watchers.discard(uid)
        for target in watchers:
            await asyncio.to_thread(
                forum_social.notify, target, "reply", uid, post_id
            )
    return {
        "post": dict(_post_view(mine, authors, names, uid, owner, admin), images=imgs),
        "reply_n": len(kids),
    }


@router.delete("/topics/{post_id}")
async def delete_topic(post_id: int, uid: str = Depends(anon_uid)) -> dict:
    """软删话题，或者删楼里的**单条回复**。

    同一个接口两种粒度，因为删的都是 kb_posts 里的行 —— 分成
    `/topics/{id}` 和 `/replies/{id}` 两条，前端要判断"我点的是哪一层"两次，
    而它本来就知道。返回里的 `root_id` 让前端区分：非 0 表示删的是一条回复，
    整栋楼还在，不用整页刷新。
    """
    row = await asyncio.to_thread(forum.get_topic, post_id)
    if not row or row.get("deleted_at"):
        raise HTTPException(status_code=404, detail="这条不存在")
    root_id = int(row["root_id"] or 0)
    # 删的是回复时，权限要看**所属话题**的库主，而不是这条回复自己
    parent = row if not root_id else await asyncio.to_thread(forum.get_topic, root_id)
    if not parent or parent.get("deleted_at") or not parent["cat"]:
        raise HTTPException(status_code=404, detail="这条不存在")
    admin = await asyncio.to_thread(_is_admin, uid)
    owner = (
        await asyncio.to_thread(pipelines.owner_of, parent["kb_id"])
        if parent["kb_id"]
        else ""
    )
    if not (row["user_id"] == uid or owner == uid or admin):
        raise HTTPException(status_code=403, detail="只能删除自己发的")
    removed = await asyncio.to_thread(kb_board.delete_post, post_id, uid, row["kb_id"])
    if not removed:
        raise HTTPException(status_code=404, detail="这条不存在")
    return {"ok": True, "id": post_id, "removed": removed, "root_id": root_id}


# ============================================================
# 免登录的两条：我发的帖 / 申请复核
# ============================================================


@router.get("/mine")
async def my_topics(
    limit: int = Query(50, ge=1, le=100),
    uid: str = Depends(anon_uid),
) -> dict:
    """这台设备发过的帖，**含已下架的**。

    免登录没有消息中心，这个接口就是"通知"的落点：作者回访时在
    「我发的帖」里看到哪条被判违规、原因是什么、能不能申诉。
    界面上必须写清"靠这台设备认出来的" —— 写成"我的账号"就是在撒谎。
    """
    rows = await asyncio.to_thread(forum.list_mine, uid, limit)
    authors = await _authors_with_last(rows) if rows else {}
    libs = await asyncio.to_thread(_kb_briefs, rows)
    return {
        "posts": [_topic_view(r, authors, uid, libs) for r in rows],
        "removed_n": sum(1 for r in rows if (r.get("status") or "") == "removed"),
    }


@router.post("/topics/{post_id}/appeal")
async def appeal_topic(post_id: int, uid: str = Depends(anon_uid)) -> dict:
    """作者申请复核。只能点一次 —— 反复点会把管理台刷满，复核就变成噪音。"""
    ok = await asyncio.to_thread(forum.appeal, post_id, uid)
    if not ok:
        raise HTTPException(
            status_code=400, detail="这条现在不能申请复核（可能已经申请过了）"
        )
    return {"ok": True}


@router.post("/topics/{post_id}/report")
async def report_topic(
    post_id: int, req: ReportIn, uid: str = Depends(anon_uid)
) -> dict:
    """读者举报一条帖。

    重复举报返回 200 + `dup=true`，**不返回 400**：用户第二次点，最合理的
    反馈是「已经记下了」；回一句「你举报过了」读起来像被拒绝，用户会以为
    第一次没生效，于是换个理由再点一次 —— 那才是真的刷。

    每人每小时 20 次：正常人翻十页也报不到 20 条，批量点举报会在这里被拦。
    """
    try:
        await asyncio.to_thread(quota.hit, f"forum_report:{uid}", 20)
    except quota.RateLimited as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    try:
        r = await asyncio.to_thread(forum.report, post_id, uid, req.reason)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not r["ok"]:
        raise HTTPException(status_code=400, detail="这条帖现在不能举报")
    return r


# ============================================================
# 管理台（先发后审）
# ============================================================


async def _require_admin(uid: str) -> None:
    """管理员门禁。抽成函数是因为几个端点都要它 —— 逐个抄一遍，
    迟早有一个写成 `if not admin: pass`（这种错不会报错，只是不拦）。"""
    if not await asyncio.to_thread(_is_admin, uid):
        raise HTTPException(status_code=403, detail="只有管理员能进管理台")


@router.get("/mod/queue")
async def mod_queue(admin: str = Depends(get_current_user)) -> dict:
    """待审 + 被申诉 + 被举报 + 四个计数，一次拿齐。

    队列里没有"通过过的"（`reviewed_at > 0` 已被排除），也没有已下架的。
    管理员打开就是"现在该看的"，不用自己筛 —— 筛选条件放在服务端，
    前端多一个 tab 就多一处可能和规则不一致的实现。

    「被举报」和「待审」会重叠：一条刚发出来就被举报的帖，两个 tab 都有。
    这不是 bug —— 它们是两个不同的视角（发帖时间队列 / 读者送上门的信号），
    管理员在任一处判完，`reviewed_at` 与 `report_n` 同时被更新，两边一起消失。
    """
    await _require_admin(admin)
    pending, appeals, reported = await asyncio.gather(
        asyncio.to_thread(forum.review_queue, 40),
        asyncio.to_thread(forum.list_appeals, 20),
        asyncio.to_thread(forum.reported, 20),
    )
    stat = await asyncio.to_thread(forum.mod_stats)
    rows = [*pending, *appeals, *reported]
    authors = await _authors_with_last(rows) if rows else {}
    libs = await asyncio.to_thread(_kb_briefs, rows)
    return {
        "stats": stat,
        "pending": [_topic_view(r, authors, admin, libs) for r in pending],
        "appeals": [_topic_view(r, authors, admin, libs) for r in appeals],
        "reported": [_topic_view(r, authors, admin, libs) for r in reported],
        "reasons": [{"key": k, "label": v} for k, v in forum.REMOVE_REASONS],
    }


@router.post("/mod/{post_id}")
async def mod_review(
    post_id: int, req: ModIn, admin: str = Depends(get_current_user)
) -> dict:
    """通过 / 下架 / 撤销下架。三个动作一个接口 —— 它们改的是同一行、
    记的是同两个字段；拆成三个端点只会让前端的 URL 变长，规则还是同一套。"""
    await _require_admin(admin)
    try:
        row = await asyncio.to_thread(
            forum.review, post_id, req.action, admin, req.reason
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not row:
        raise HTTPException(status_code=404, detail="这条不存在")
    authors = await _authors_with_last([row])
    libs = await asyncio.to_thread(_kb_briefs, [row])
    return {"topic": _topic_view(row, authors, admin, libs)}


# ============================================================
# 互动体系（2026-11-23）：点赞 / 收藏 / 关注 / 通知 / @
#
# 身份口径：**读**免登录（anon_uid，可能是匿名），**写**必须登录
# （get_current_user）。看帖、看点赞数不需要账号；点赞、收藏、关注、@ 需要。
# 帖子可以是匿名帖（发帖仍免登录），但互动的人一定是登录用户 —— 两者不冲突。
#
# 所有"写"端点返回最新的 `{liked/favorited/following, count}`，
# 前端据此原地更新，不用再拉一遍列表。
# ============================================================


class MentionIn(BaseModel):
    mentions: list[str] = Field(
        default_factory=list,
        description="被 @ 的 username 列表（发帖/回复时一起解析）",
    )


@router.post("/topics/{post_id}/like")
async def like_topic(post_id: int, uid: str = Depends(get_current_user)) -> dict:
    """点赞 / 取消点赞（toggle）。"""
    try:
        state = await asyncio.to_thread(forum_social.like, post_id, uid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # 点赞要通知作者。作者是这条帖的 user_id；自己赞自己由 notify 内部跳过。
    target = await _post_owner(post_id)
    if target and state["liked"]:
        await asyncio.to_thread(
            forum_social.notify, target, "like", uid, post_id
        )
    return state


@router.post("/topics/{post_id}/favorite")
async def favorite_topic(post_id: int, uid: str = Depends(get_current_user)) -> dict:
    """收藏 / 取消收藏（toggle）。"""
    state = await asyncio.to_thread(forum_social.favorite, post_id, uid)
    target = await _post_owner(post_id)
    if target and state["favorited"]:
        await asyncio.to_thread(
            forum_social.notify, target, "favorite", uid, post_id
        )
    return state


@router.post("/topics/{post_id}/follow")
async def follow_topic(post_id: int, uid: str = Depends(get_current_user)) -> dict:
    """关注/取消关注一个话题。"""
    row = await asyncio.to_thread(forum.get_topic, post_id)
    if not row or row.get("deleted_at") or not row.get("cat"):
        raise HTTPException(status_code=404, detail="这个话题不存在")
    return await asyncio.to_thread(forum_social.follow_topic, post_id, uid)


@router.post("/users/{followee}/follow")
async def follow_user(
    followee: str, uid: str = Depends(get_current_user)
) -> dict:
    """关注 / 取关（toggle）。followee 是对方的 uid。"""
    # 只允许关注登录用户：匿名没有稳定身份，关注了换设备就断，没有意义。
    if anon.is_anon(followee):
        raise HTTPException(status_code=400, detail="对方不是登录用户，不能关注")
    if followee == uid:
        raise HTTPException(status_code=400, detail="不能关注自己")
    try:
        state = await asyncio.to_thread(forum_social.follow, uid, followee)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if state["following"]:
        await asyncio.to_thread(forum_social.notify, followee, "follow", uid)
    return state


@router.get("/users/{uid}/social")
async def user_social(uid: str, me: str = Depends(anon_uid)) -> dict:
    """某人的关注状态（当前登录者视角）。me 是当前浏览者（可能匿名）。"""
    state = await asyncio.to_thread(forum_social.follow_state, me, uid)
    return state


@router.get("/topics/{post_id}/social")
async def topic_social(post_id: int, me: str = Depends(anon_uid)) -> dict:
    """一条帖的点赞/收藏状态（当前浏览者视角，未登录也能看计数）。"""
    like_s, fav_s, topic_f = await asyncio.gather(
        asyncio.to_thread(forum_social.like_state, post_id, me),
        asyncio.to_thread(forum_social.favorite_state, post_id, me),
        asyncio.to_thread(forum_social.topic_follow_state, post_id, me),
    )
    return {
        "liked": like_s["liked"],
        "likes": like_s["count"],
        "favorited": fav_s["favorited"],
        "favorites": fav_s["count"],
        "following_topic": topic_f["following"],
        "followers": topic_f["count"],
    }


@router.get("/me/favorites")
async def my_favorites(uid: str = Depends(get_current_user)) -> dict:
    """我收藏的帖子 id 列表。"""
    ids = await asyncio.to_thread(forum_social.list_favorites, uid)
    return {"post_ids": ids}


@router.get("/notifications")
async def notifications(uid: str = Depends(get_current_user)) -> dict:
    """我的通知列表 + 未读数。"""
    data = await asyncio.to_thread(forum_social.list_notifications, uid)
    # actor 名批量补上：通知里要显示"谁"赞/收藏/关注/回复/@ 了你。
    actors = await asyncio.to_thread(
        account.get_users, [i["actor_uid"] for i in data["items"]]
    )
    for it in data["items"]:
        u = actors.get(it["actor_uid"]) or {}
        # 论坛名 = 用户名（见 _board_authors 的同一约定）
        it["actor_name"] = (u.get("username") or "").strip() or "已注销用户"
    return data


@router.post("/notifications/read")
async def mark_notifications_read(
    body: dict, uid: str = Depends(get_current_user)
) -> dict:
    """标已读。body 里 `before_id` 可空（空 = 全部标读）。"""
    n = await asyncio.to_thread(
        forum_social.mark_read, uid, body.get("before_id")
    )
    return {"read": n, "unread": forum_social.unread_count(uid)}


@router.get("/notifications/unread")
async def notifications_unread(uid: str = Depends(get_current_user)) -> dict:
    return {"unread": await asyncio.to_thread(forum_social.unread_count, uid)}


async def _post_owner(post_id: int) -> str | None:
    """一条帖的作者 uid（用于发通知）。不存在或已删返回 None。"""
    row = await asyncio.to_thread(forum.get_topic, post_id)
    return row["user_id"] if row else None


# 正文里 @用户名 的正则。用户名规则（core/account 的 check_username）：
# 中文/字母/数字/下划线，长度 2~20。这里放宽成"到空白或标点就停"的一段，
# 最终以"能查到真实用户"为准 —— 查不到就不是一次有效的 @，不报错也不通知。
_MENTION_RE = re.compile(r"@([^\s@，。！？、：；""''（）()【】]{1,20})")


async def _resolve_mentions(body: str, actor_uid: str, post_id: int) -> None:
    """解析正文里的 @用户名，给被 @ 的登录用户发 mention 通知。

    - 只对**登录用户**生效：匿名发帖/回复里的 @ 只在正文里显示，
      不生成通知（通知需要登录身份才有意义，且匿名没法被反 @）。
    - 查不到的用户名静默跳过：@ 一个不存在的名字不是错误。
    - 去重：同一帖里 @ 同一个人只通知一次。
    - 自己 @ 自己由 forum_social.notify 内部跳过。
    """
    if not body or anon.is_anon(actor_uid):
        return
    seen: set[str] = set()
    for m in _MENTION_RE.findall(body or ""):
        name = m.strip()
        if not name or name in seen:
            continue
        u = await asyncio.to_thread(account.get_user_by_username, name)
        if u and u["id"] != actor_uid:
            seen.add(name)
            await asyncio.to_thread(
                forum_social.notify, u["id"], "mention", actor_uid, post_id
            )


