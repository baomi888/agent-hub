"""入库时把图片转成可检索的文字（方案 A，2026-12-03）。

## 为什么要做

用户上传两张作业截图问"分析我知识库里的图片"，AI 回答：
「我能检索到的是知识库中的文本片段，图片本身的像素内容不在检索结果里」。

这是真的：`kb/rag_core.py::_image_text` 只落一张卡片 ——
`【图片】xx.png（500 KB）格式 PNG，尺寸 800×600`，
**图片内容一个字都没有**，检索自然命不中。

## 做法

入库那一刻调用一次视觉模型，把图片转成结构化文字描述，随文档一起入库。
之后检索走的就是普通文本，问答侧完全不用改。

选 A（入库时转）而不是 B（问答时临时发图）：
- 一次调用，之后无数次检索都免费；B 是每次问都烧一次视觉 token
- 知识库的语义本来就是"存进去的东西能被搜到"

## 失败绝不阻断入库

视觉调用可能因为没配 key / 网络抖动 / 图片损坏而失败。
**任何异常都退回原来的图片卡片**，不能因为"读不出图"就让整次上传失败 ——
用户至少还能在资料库里点开原图看。
"""

from __future__ import annotations

import base64
import io
import threading
from pathlib import Path

from core import llm as llm_mod

# 入库转写用的提示词。
#
# 三件事必须覆盖，因为用户传的主要就是这三类：
#   ① 作业/试卷截图 → 题目文字、选项、答案区，**一字不差**抽出来才有用
#   ② 板书/笔记照片 → 转成要点
#   ③ 图表/数据图 → 描述图表类型、坐标轴、关键数值、趋势
#
# 明确禁止编造：转写结果会进知识库被反复检索，编出来的内容比没有更糟。
_IMAGE_TO_TEXT_PROMPT = """请把这张图片转写成便于检索的文字资料。

按图片的实际类型处理：
- 如果是题目/试卷截图：完整抄出题干、所有选项、题号与题型（单选/填空/简答）。不要作答，不要解释。
- 如果是板书/笔记：整理成层级要点，保留原有术语与公式。
- 如果是图表/数据图：说明图表类型、横纵轴含义、单位、关键数值与明显趋势。
- 如果是其他图片：客观描述画面内容与其中的文字。

硬性要求：
1. 只写图片里真实存在的内容，**不确定的地方写"看不清"，绝不编造**；
2. 保留原文的专业术语、代码、公式、单位，不要改写成同义词；
3. 用简体中文，纯文本，不要 Markdown 标题符号；
4. 不要开场白（如"这张图片显示了"），直接给内容；
5. 控制在 800 字以内，宁可少写也不要凑字数。"""

# 单张图片最多送多大给视觉模型。
# 太大会顶爆请求体 / 变慢；作业截图压缩到 2MB 以内通常仍可辨认。
_MAX_BYTES = 4 * 1024 * 1024

# 视觉调用是同步阻塞的，而入库在 async 上下文里 —— 用锁串行化，
# 避免同一批上传时并发打爆上游（也省下配额）。
_LOCK = threading.Lock()


def _to_data_url(path: str) -> str | None:
    """图片 → data URL。走 core.doc_extract 里已经处理过截断的文件处理器。

    这里不直接读字节：手机相册导出的 jpg 常有尾部截断，
    doc_extract.image_to_data_url 里已用 LOAD_TRUNCATED_IMAGES 做过容错。
    """
    try:
        from core import doc_extract

        return doc_extract.image_to_data_url(path)
    except Exception:  # noqa: BLE001
        return None


def describe_image(path: str) -> str | None:
    """调用视觉模型把图片转成文字。

    返回 None 表示"这次没转成"（没配 key、网络失败、模型返回空等），
    调用方据此回落到普通的图片卡片。**本函数不抛异常。**
    """
    src = Path(path)
    try:
        if not src.is_file():
            return None
        if src.stat().st_size > _MAX_BYTES:
            # 太大：不送。用卡片记录尺寸，至少能检索到"有这张图"
            return None
        data_url = _to_data_url(path)
        if not data_url:
            return None

        with _LOCK:
            client = llm_mod.get_vision_llm(temperature=0.1, max_tokens=1200)
            msg = client.invoke(
                [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": _IMAGE_TO_TEXT_PROMPT},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ]
            )
        content = getattr(msg, "content", "") or ""
        if isinstance(content, list):
            # 少数兼容层会把 content 回成 [{"type":"text","text":...}]
            parts = []
            for c in content:
                if isinstance(c, dict):
                    parts.append(str(c.get("text") or ""))
                else:
                    parts.append(str(c))
            content = "".join(parts)
        text = str(content).strip()
        # 太短基本是模型没干活（返回空 / 一句"无法识别"），当作没转成
        return text if len(text) >= 20 else None
    except Exception:  # noqa: BLE001 —— 入库不能因为读图失败而失败
        return None


def image_card(path: str, body: str | None) -> str:
    """拼装最终入库文本：图片基本信息 + 视觉转写内容（如果有）。"""
    name = Path(path).name
    try:
        size_kb = max(1, (Path(path).stat().st_size + 1023) // 1024)
    except Exception:  # noqa: BLE001
        size_kb = 0
    head = f"【图片】{name}（{size_kb} KB）"
    if body:
        return f"{head}\n{body}"
    return head