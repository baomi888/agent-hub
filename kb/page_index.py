"""docx/pptx 引用页码补齐（2026-12-26 ima 式引用）。

背景：docx/pptx 入库时整文抽取为**单个** Document（kb/rag_core.load_document），
切片 metadata 里没有页码——它们的"页"只存在于 LibreOffice 转换出的 PDF 版式里
（service.kb_preview.office_pdf，带磁盘缓存与文件锁）。

这里做两件事，支撑前端"点引用角标 → 跳到那一页 → 荧光标注"：
  ① fill_doc_pages：sources 条目 page 为 None 且来源是 Office 文件时，从
     **已缓存**的转换 PDF 逐页抽文本，反查片段落在第几页。cache-only——
     查不到缓存绝不现场转换，回答流式路径零新增延迟；
  ② ensure_pdf_async：缓存不存在时丢一个后台 daemon 线程去转换（office_pdf
     自带锁与缓存），下一次引用同文件就有页码了。eventual consistency。

所有异常一律吞掉：页码是增强信息，缺了只是前端不显示页码、不荧光标注，
绝不能因为反查失败让回答流挂掉。
"""

from __future__ import annotations

import difflib
import logging
import threading
from collections import OrderedDict
from pathlib import Path

logger = logging.getLogger(__name__)

# 页文本缓存：key=(pdf 路径, mtime_ns, size)。LRU 16 份，足够覆盖一次会话
# 里被引用的文件数；换文件就自然淘汰。
_TEXT_CACHE: OrderedDict[tuple, list[str]] = OrderedDict()
_TEXT_CACHE_MAX = 16
_TEXT_CACHE_LOCK = threading.Lock()

# 后台转换去重：同一条 (owner, kb_id, path) 只丢一个线程
_INFLIGHT: set[tuple] = set()
_INFLIGHT_LOCK = threading.Lock()


def _norm(s: str) -> str:
    """归一化：去空白与标点、转小写，只留字母数字和 CJK。
    与前端 lib/quoteMatch.ts 的 normZh 同一口径。"""
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _page_texts(pdf_path: Path) -> list[str]:
    """转换 PDF 逐页抽文本（1 页一项）。带 LRU 缓存。"""
    stat = pdf_path.stat()
    key = (str(pdf_path), stat.st_mtime_ns, stat.st_size)
    with _TEXT_CACHE_LOCK:
        hit = _TEXT_CACHE.get(key)
        if hit is not None:
            _TEXT_CACHE.move_to_end(key)
            return hit
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    texts = [
        (page.extract_text() or "").encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
        for page in reader.pages
    ]
    with _TEXT_CACHE_LOCK:
        _TEXT_CACHE[key] = texts
        _TEXT_CACHE.move_to_end(key)
        while len(_TEXT_CACHE) > _TEXT_CACHE_MAX:
            _TEXT_CACHE.popitem(last=False)
    return texts


def _window_dice(anchor: str, page_norm: str) -> float:
    """anchor（片段首部/尾部归一化文本）在整页文本里的最大重合度。
    用 difflib 最长匹配块之和/anchor 长度——片段可能被 LibreOffice 重新
    断行、插空格，逐字对齐比滑窗稳。"""
    if not anchor or not page_norm:
        return 0.0
    sm = difflib.SequenceMatcher(None, anchor, page_norm)
    matched = sum(b.size for b in sm.get_matching_blocks())
    return matched / len(anchor)


def locate_page(texts: list[str], chunk: str) -> int | None:
    """片段文本落在第几页（1 起）。精确包含优先，否则按片段首/尾锚点
    在各页里找重合度最高的一页；都定位不到返回 None。"""
    n_chunk = _norm(chunk)
    if len(n_chunk) < 8 or not texts:
        return None
    # ① 精确：片段归一化后整段出现在某一页里（docx 小片段的常态）
    exact = [i for i, t in enumerate(texts, 1) if n_chunk in _norm(t)]
    if exact:
        return exact[0] if len(exact) == 1 else None
    # ② 模糊：取片段首、尾各 60 个归一化字符当锚点（片段可能跨页，
    #    两端锚点只要有一端稳稳落在一页里就够定位）
    head = n_chunk[:60]
    tail = n_chunk[-60:] if len(n_chunk) > 80 else ""
    scores = []
    for i, t in enumerate(texts, 1):
        pn = _norm(t)
        score = _window_dice(head, pn)
        if tail:
            score = max(score, _window_dice(tail, pn))
        scores.append((score, i))
    scores.sort(reverse=True)
    best, page = scores[0]
    # Repeated headers or a spanning chunk may point equally strongly at two
    # pages. An unknown page is safer than a precise-looking wrong one.
    return page if best >= 0.6 and (len(scores) == 1 or best - scores[1][0] >= 0.1) else None


def _office_ext(name: str) -> bool:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext in {"doc", "docx", "ppt", "pptx"}


def ensure_pdf_async(owner: str, kb_id: str, source: Path) -> None:
    """后台触发一次转换（结果进 office_pdf 的磁盘缓存）。去重 + 全吞异常。"""
    from service import kb_preview

    key = (owner, kb_id, str(source))
    with _INFLIGHT_LOCK:
        if key in _INFLIGHT:
            return
        _INFLIGHT.add(key)

    def _work() -> None:
        try:
            kb_preview.office_pdf(owner, kb_id, source)
        except Exception:  # noqa: BLE001 —— 转换失败静默，下次引用再试
            pass
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.discard(key)

    threading.Thread(target=_work, daemon=True, name="kb-page-index-convert").start()


def fill_doc_pages(sources: list[dict], owner: str, kb_id: str) -> None:
    """给 page 为 None 的 Office 来源引用条目反查页码（就地修改）。

    在 api/chat.py 的三个 build_sources 调用点后调用。**cache-only**：
    没有缓存的转换 PDF 就先丢后台线程去转换，本次条目保持 page=None。
    """
    from service import kb_preview

    if not sources:
        return
    from kb import anchors
    from kb import pipelines as _pipelines

    pages_by_version = {}
    for item in sources:
        try:
            if (not isinstance(item, dict) or item.get("page") is not None
                    or item.get("image_only") or item.get("image_description")):
                continue
            name = item.get("source") or ""
            if not name or not _office_ext(name):
                continue
            version = item.get("original_digest")
            key = (name, version)
            if key not in pages_by_version:
                pages_by_version[key] = None
                path = Path(_pipelines.source_path(kb_id, name))
                if not path.is_file() or path.stat().st_size > kb_preview.MAX_SOURCE:
                    continue
                # A same-name replacement must not receive the old version's citation.
                if version and anchors.original_digest(str(path)) != version:
                    continue
                pdf = kb_preview.cached_pdf(owner, kb_id, path)
                if pdf is None:
                    ensure_pdf_async(owner, kb_id, path)
                    continue
                pages_by_version[key] = _page_texts(pdf)
            if pages_by_version[key] is None:
                continue
            page = locate_page(pages_by_version[key], item.get("text") or "")
            if page:
                item["page"] = page
        except Exception:  # noqa: BLE001 —— 单条失败不影响其余条目
            logger.debug("page_index 反查失败 source=%r", item.get("source"), exc_info=True)
