"""知识库图片的落盘与访问（2026-12-27，出题带图第二档）。

## 为什么

入库转写（kb/image_text.py、kb/doc_images.py）只把图片变成**文字**，
像素本身从不落盘 —— 检索命中的片段里写着"图 3（第 5 页）：受力示意图"，
但出题想把这张图真正带进题干时，没有任何可用通道。

## 设计

- 文档内嵌图：入库转写那一刻把字节落盘到 ``{DATA_DIR}/kb_media/{kb_id}/``，
  文件名 = ``img-{sha1前12位}{扩展名}``（同字节复用，不重复存）。
- 整文件就是图片的（用户上传 jpg/png）：**原件已在** ``kb_sources/{kb_id}/``，
  不重复落盘，引用直接指向原件的落盘文件名。
- 引用串：``kbimg:{kb_id}:{filename}``。转写文本里带 ``〔kbimg:...〕`` 标记
  → 随片段进 Chroma → 检索命中时出现在出题材料里 → 模型把它抄进题目
  的 images 字段 → 前端渲染 ``/api/kb/media/{kb_id}/{filename}``。

## 安全

filename 只允许 ``[A-Za-z0-9._-]``（无路径分隔符、无Unicode），
resolve 时再验证真实文件存在。防编造闸门（api/practice_review.py）
保证模型引用的标记必须来自检索材料，编造的 src 到不了前端。

## 失败绝不阻断入库

落盘抛异常返回 None，转写文本退化为无标记 —— 行为与第二档上线前一致。
"""

from __future__ import annotations

import hashlib
import os
import re

# 引用串与文件名的合法性。
# filename 允许 Unicode（source_path 的清洗规则 re \w 会保留中文，
# kb_sources 下真实存在中文名原件）；分隔符/冒号由字符类排除，
# ".." 由 resolve_media 显式检查，扩展名白名单兜底。
_MEDIA_NAME_RE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,120}$")
_KBID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# kbimg 引用串：kbimg:{kb_id}:{filename}
REF_RE = re.compile(r"kbimg:([A-Za-z0-9_-]{1,64}):([^\\/:*?\"<>|\x00-\x1f]{1,120})")
# 材料文本里的标记（带全角括号边界）。findall 摘标记必须用这个：裸 REF_RE
# 的 filename 段允许 CJK，会把「〕：受力示意图。」整段吞进 filename
# （2026-12-27 测试抓到的真问题）。验证题目 src 用 REF_RE，摘材料用这个。
MATERIAL_REF_RE = re.compile(
    r"〔kbimg:([A-Za-z0-9_-]{1,64}):([^\\/:*?\"<>|\x00-\x1f〕]{1,120})〕"
)
# 从入库文件路径解析 kb_id（kb_sources/{kb_id}/...）
_KB_FROM_PATH_RE = re.compile(r"[\\/](?:kb_sources|kb_media)[\\/]([A-Za-z0-9_-]+)[\\/]")

# 允许直接作为图片输出的扩展名（含原件直引用的校验）
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")

# 扩展名 → Content-Type
_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}


def media_dir(kb_id: str) -> str:
    from core import config

    return os.path.join(config.DATA_DIR, "kb_media", kb_id)


def kb_id_from_path(path: str) -> str | None:
    """从入库文件路径解析所属 kb_id；不在 kb_sources/kb_media 下则 None。"""
    m = _KB_FROM_PATH_RE.search(path or "")
    return m.group(1) if m else None


def save_media(kb_id: str, data: bytes, ext: str = ".png") -> str | None:
    """图片字节落盘，返回 filename；任何失败返回 None（绝不阻断入库）。"""
    try:
        if not data or not _KBID_RE.match(kb_id):
            return None
        ext = (ext or ".png").lower()
        if ext not in _IMG_EXTS:
            ext = ".png"
        digest = hashlib.sha1(data).hexdigest()[:12]
        name = f"img-{digest}{ext}"
        d = media_dir(kb_id)
        os.makedirs(d, exist_ok=True)
        target = os.path.join(d, name)
        if not os.path.exists(target):
            # 同字节已存在则复用（hash 命名天然幂等）
            tmp = target + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, target)
        return name
    except Exception:  # noqa: BLE001 —— 落盘失败不阻断入库
        return None


def resolve_media(uid: str, kb_id: str, filename: str) -> tuple[str, str] | None:
    """把 kbimg 引用解析成 (绝对路径, content_type)。

    认主/公开校验交给调用方（api/kb.py 已有 _must_own / is_public 边界），
    这里只负责文件层的安全与查找：
      1) kb_media/{kb_id}/{filename} —— 入库时落盘的内嵌图；
      2) kb_sources/{kb_id}/{filename} —— 整文件是图片的原件直引用。
    两处都命中不了（或 filename 不合法）返回 None。
    """
    if not _KBID_RE.match(kb_id or "") or not _MEDIA_NAME_RE.match(filename or ""):
        return None
    if ".." in filename:
        return None
    from kb import pipelines

    for base in (media_dir(kb_id), pipelines.source_dir(kb_id)):
        target = os.path.join(base, filename)
        # 双保险：join 后必须仍在 base 内（白名单正则已挡住分隔符，这里再验一次）
        if not os.path.abspath(target).startswith(os.path.abspath(base) + os.sep):
            return None
        if os.path.isfile(target):
            ext = os.path.splitext(filename)[1].lower()
            ctype = _CONTENT_TYPES.get(ext)
            if not ctype:
                return None
            return target, ctype
    return None
