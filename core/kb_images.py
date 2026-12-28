"""知识库图片 → 视觉模型可消费的 data URL（2026-12-02「解析不出来」修复的取图层）。

## 为什么需要这个模块

问题的本质不是"图片没入库"，而是**入库了、检索命中了，模型手上却没有那张图**：

  kb/rag_core.py::_image_text()  图片入库时只写了一行元数据卡片
                                 （文件名/尺寸/色彩模式 + "正文需直接发给 AI"）
  api/chat.py vision 分支        只把**本轮附件**拼成 image_url；
                                 知识库里检索到的片段一律当纯文本塞进【参考资料】

于是用户问"我传的那张图讲的是什么"，模型看到的只有
「【图片】第三章.png（3600×2400）」——检索命中了，但它根本没见过那张图。

这个模块负责把"命中的那条片段"还原成"那张原图"。

## 边界（每一条都对应一个真实风险）

1. **归属**：调用方必须已经认过主（api/chat.py 的 kb_id 认主），这里再验一次
   `owner_of(kb_id) in (uid, None) or is_public(kb_id)`。多验一次的成本是一次
   字典查询，少验一次的后果是把别人私有库里的图片喂给第三方视觉模型。
2. **路径**：只接受 metadata["source"] 这个**库内文件名**，用 pipelines.source_path()
   反算磁盘位置；**绝不接受客户端传来的绝对路径**。source_path 内部会做
   `re.sub(r"[^\\w.\\-]", "_", name)`，等于强制一维文件名，穿越无从谈起。
   反算之后再 `realpath` 校验一次前缀，double-check 不依赖上游正则的副作用。
3. **上限**：一次最多 3 张（MAX_IMAGES）。多图调用按 token 计费，
   20 张课件图一次塞进去等于给账单开口子；3 张足够回答"这张图讲的什么"。
4. **降级**：任何一张读不出来（文件被清理、格式坏、Pillow 解不开）就跳过，
   **绝不抛异常**。取图失败不该让整轮对话失败——这与 doc_extract 的既有口径一致。
5. **不重复**：知识库里的图和本轮附件可能是同一张（用户先把图传进资料库，
   又问了一次），用 data URL 内容指纹去重，避免同一个模型调用里出现两份。

## 与既有模块的分工

- `core/doc_extract.py`  管**本轮附件**的抽取（图片/文档/PDF）
- `kb/rag_core.py`       管**入库**时的文本化
- 本模块                 管**检索命中之后**、把知识库原图取回来给模型

三者互不调用，避免把"上传链路"和"问答链路"耦成一个环。
"""

from __future__ import annotations

import logging
import os

from kb import pipelines

log = logging.getLogger(__name__)

# 一次最多回送几张知识库原图。3 张是"够回答问题"与"不炸 token 账单"的折中；
# 调大之前先想清楚：每张 1024 长边的 JPEG 约 1~2k token。
MAX_IMAGES = 3

# 知识库图片允许的扩展名（与 rag_core.IMAGE_EXT 保持一致，另加 bmp/tiff）
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"})


def _may_read(uid: str, kb_id: str) -> bool:
    """调用方是否可读这个库的图片。

    与 api/kb.py 的 `_must_own_or_public` 同口径，但这里返回 bool 而不是抛
    HTTPException —— 因为这是**加菜**不是主菜：读不到就静默跳过这几张图，
    让纯文本检索结果照常作答，而不是把整轮打成 404。

    公开库的图片默认允许读：公开库本来就能被挂进对话做只读检索，
    文本能读、图不能读会让"公开库里的图永远答不出"，这不合直觉。
    """
    if not uid or not kb_id:
        return False
    try:
        owner = pipelines.owner_of(kb_id)
        if owner == uid:
            return True
        # 公开库先过总闸；部分公开时具体到每份 source 的白名单在 _usable_urls 里过滤。
        return bool(owner) and pipelines.is_public(kb_id) and bool(pipelines.public_meta(kb_id))
    except Exception:  # noqa: BLE001 —— 归属表读坏了就一律当"不可读"
        log.warning("知识库归属校验异常 kb_id=%s", kb_id, exc_info=True)
        return False


def _is_kb_image(doc) -> bool:
    """这条检索片段是不是"一张图片"的卡片。

    判定看两处：metadata 的 image 标记（新库），以及 source 的扩展名（老库）。
    老库的卡片没有 image 字段，但 source 一定带 .png/.jpg —— 兼容着读，
    免得已经入库的图片因为加了个新字段就永远取不出来。
    """
    meta = getattr(doc, "metadata", None) or {}
    if meta.get("image"):
        return True
    src = str(meta.get("source") or "")
    return os.path.splitext(src)[1].lower() in _IMAGE_EXTS


def _resolve_image_path(uid: str, kb_id: str, source: str) -> str | None:
    """库内文件名 → 磁盘上的真实路径；不可读返回 None。

    三重校验：
      1) 不是绝对路径、不含路径分隔符（挡掉 a/../../etc/passwd 这种）
      2) source_path() 反算出的位置真实存在
      3) realpath 前缀必须落在该库的 source 目录内（挡掉符号链接逃逸）
    """
    name = str(source or "").strip()
    if not name:
        return None
    # 路径分隔符一律拒绝：库内文件名只会是单段
    if "/" in name or "\\" in name or name in (".", ".."):
        log.warning("拒绝可疑的知识库文件名 uid=%s kb=%s name=%r", uid[:8], kb_id[:8], name[:60])
        return None
    if os.path.isabs(name):
        return None

    # ★ 2026-12-03 线上探针抓到的真 bug：**磁盘目录名和 collection 名不同**。
    #   Chroma 的 collection 叫 `kb_1b83f9ad4d55`（带 kb_ 前缀），
    #   而 data/kb_sources/ 下的目录是 `1b83f9ad4d55`（裸 id）。
    #   api/chat.py 传进来的是 collection 名，直接用 source_dir() 会拼出
    #   `kb_sources/kb_1b83f9ad4d55/`——这个目录永远不存在，取图于是**静默全失败**。
    #   单测里我用裸 id 造环境，所以完全没测出来；只有线上真实数据才暴露。
    #   这里两种形式都试，谁是真实目录就用谁。
    candidates = [kb_id]
    bare = kb_id[3:] if kb_id.startswith("kb_") else None
    if bare:
        candidates.append(bare)

    for cid in candidates:
        try:
            root = os.path.realpath(pipelines.source_dir(cid))
            if not os.path.isdir(root):
                continue
            path = pipelines.source_path(cid, name)
            real = os.path.realpath(path)
        except Exception:  # noqa: BLE001
            continue

        if not os.path.isfile(real):
            continue
        # 反算之后再挡一次前缀：不依赖 source_path 内部正则"顺手"挡住穿越
        if real != root and not real.startswith(root + os.sep):
            log.warning("知识库文件越界 kb=%s name=%r", cid[:8], name[:60])
            continue
        return real
    return None


def _usable_urls(uid: str, kb_id: str, docs_scores, limit: int) -> list[tuple[str, str]]:
    """挑出能真正解码的图片，返回 [(原始文件名, data_url), ...]。

    归属校验 / 路径反算 / 内容去重都在这里，`images_for_docs` 和
    `describe_kb_images` 共用同一份，避免两处口径漂移。
    永不抛异常。
    """
    if not docs_scores or limit <= 0:
        return []
    if not _may_read(uid, kb_id):
        # 关键的负向分支：没有归属就不取图。这里静默返回而不是 404，
        # 因为纯文本检索结果本身也是"不该给"的——那由上游 kb_id 认主负责。
        return []

    try:
        shared_reader = pipelines.owner_of(kb_id) != uid
    except Exception:  # noqa: BLE001
        return []

    # 延迟导入：doc_extract 会拉 Pillow，只在真要取图时付这个 import 成本
    from core import doc_extract

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    tried: set[str] = set()

    for item in docs_scores:
        if len(out) >= limit:
            break
        try:
            doc = item[0]
        except Exception:  # noqa: BLE001
            continue
        if not _is_kb_image(doc):
            continue

        source = str((getattr(doc, "metadata", None) or {}).get("source") or "")
        if not source or source in tried:
            continue
        tried.add(source)

        if shared_reader:
            # 每张图重新读一次公开状态：部分公开只给白名单内的文件，撤回公开立即停。
            try:
                if not pipelines.is_public(kb_id):
                    break
                allowed = pipelines.public_visible_names(kb_id)
            except Exception:  # noqa: BLE001 —— 读不到公开边界就不取图
                break
            if allowed is not None and source not in allowed:
                continue

        path = _resolve_image_path(uid, kb_id, source)
        if not path:
            continue
        url = doc_extract.image_to_data_url(path)
        if not url:
            # 解不开/太大：跳过这张，不影响其余图与整轮回答
            log.info("知识库图片无法转为 data URL，已跳过 kb=%s name=%r", kb_id[:8], source[:60])
            continue
        # 内容指纹去重：同一张图在库里有多个切片会被重复命中
        fingerprint = url[-64:]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        out.append((source, url))

    return out


def images_for_docs(uid: str, kb_id: str, docs_scores, limit: int = MAX_IMAGES) -> list[str]:
    """从检索结果里挑出知识库原图，返回 data URL 列表（最多 limit 张）。

    Returns:
        ["data:image/jpeg;base64,...", ...]，按检索顺序；一张都取不到返回 []
    """
    try:
        return [u for _, u in _usable_urls(uid, kb_id, docs_scores, limit)]
    except Exception:  # noqa: BLE001 调用方在 SSE 流里，抛异常会打断整轮回答
        log.warning("取知识库图片失败 uid=%s kb=%s", (uid or "")[:8], (kb_id or "")[:8], exc_info=True)
        return []


# ---- 图片描述（2026-12-03）----
#
# 背景：库里图片入库时只存了一张**元信息卡片**（文件名/尺寸/色彩模式），
# 正文写的是"图片内容需要把原图发给 AI 才能识别"。于是用户纯文字提问命中
# 图片资料时，模型只能看到尺寸，答"我无法分析画面内容"——这正是用户反馈的问题。
#
# 修法：检索到图片卡片时，**真的把原图发给视觉模型**拿一段描述，
# 再把描述补进参考资料。这样图片资料和文字资料一样能参与回答。
#
# 硬约束：
#  * 只在检索命中图片时调用，最多 MAX_IMAGES 张，不多花 token；
#  * 任何失败（网络/额度/解码）都返回空列表，**绝不打断回答**；
#  * 描述有长度上限，避免把上下文撑爆。

DESCRIBE_PROMPT = (
    "请用中文客观描述这张图片的内容，供后续问答引用。要求：\n"
    "1. 如果是题目/笔记/截图，把其中可见的文字、公式、编号尽量准确转写出来；\n"
    "2. 如果是图表，说明图表类型、坐标轴含义和关键趋势；\n"
    "3. 不要客套、不要猜测图片里没有的东西，直接给内容；\n"
    "4. 控制在 300 字以内。"
)
MAX_DESCRIBE_CHARS = 500


def describe_kb_images(
    uid: str,
    kb_id: str,
    docs_scores,
    limit: int = MAX_IMAGES,
) -> list[tuple[str, str]]:
    """把命中的知识库图片交给视觉模型，返回 [(文件名, 描述), ...]。

    同步函数（内部是阻塞的模型调用），调用方必须用 `asyncio.to_thread`。
    永不抛异常：失败就返回已成功的部分（可能是空列表）。
    """
    try:
        pairs = _usable_urls(uid, kb_id, docs_scores, limit)
    except Exception:  # noqa: BLE001
        log.warning("知识库图片描述：取图阶段失败", exc_info=True)
        return []
    if not pairs:
        return []

    try:
        from langchain_core.messages import HumanMessage

        from core.llm import get_vision_llm
    except Exception:  # noqa: BLE001
        log.warning("知识库图片描述：视觉模型不可用", exc_info=True)
        return []

    out: list[tuple[str, str]] = []
    for name, url in pairs:
        try:
            llm = get_vision_llm(max_tokens=600)
            resp = llm.invoke(
                [
                    HumanMessage(
                        content=[
                            {"type": "text", "text": DESCRIBE_PROMPT},
                            {"type": "image_url", "image_url": {"url": url}},
                        ]
                    )
                ]
            )
            text = resp.content if isinstance(resp.content, str) else str(resp.content)
            text = (text or "").strip()
            if not text:
                continue
            if len(text) > MAX_DESCRIBE_CHARS:
                text = text[: MAX_DESCRIBE_CHARS - 1] + "…"
            out.append((name, text))
        except Exception:  # noqa: BLE001 单张失败不影响其余图片与整轮回答
            log.info("知识库图片描述失败 name=%r", name[:60], exc_info=True)
            continue
    return out


def describe_text(descriptions: list[tuple[str, str]]) -> str:
    """把描述列表拼成一段可塞进参考资料的中文文本。

    刻意写成"下面这些图片内容已由视觉模型读取"，让模型知道
    这些文字**来自图片**，回答时可以自然引用，而不是继续答"我看不到图片"。
    """
    if not descriptions:
        return ""
    lines = ["【图片内容（已由视觉模型读取）】"]
    for i, (name, text) in enumerate(descriptions, 1):
        lines.append(f"[图{i}] {name}\n{text}")
    return "\n\n".join(lines)


def count_kb_image_hits(docs_scores) -> int:
    """命中片段里有多少条是图片卡片（只统计，不取图）。

    给指标/日志用：出问题时能判断"是检索没命中图片"还是"命中了但取不到"。
    """
    try:
        return sum(1 for item in docs_scores or [] if _is_kb_image(item[0]))
    except Exception:  # noqa: BLE001
        return 0