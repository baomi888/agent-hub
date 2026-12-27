"""按解析后的 Unicode 文本定位。PDF 每页独立计数，其他格式按整篇计数。"""

import hashlib
import json
import os
import re


def original_digest(path: str) -> str:
    """流式读取原件，避免相同文件名、大小或修改时间造成误判。"""
    if os.path.islink(path):
        raise ValueError("原件路径已变化，请重新上传")
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def text_digest(docs):
    """对有序的规范化文本做摘要，页边界参与计算，与文件名及切片参数无关。"""
    digest = hashlib.sha256()
    for doc in docs:
        data = doc.page_content.encode("utf-8")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def index_key(chunk, chunk_size, chunk_overlap, embedding):
    """只用于同库同来源的重试判断。涵盖切片内容、位置、参数和向量空间。"""
    meta = chunk.metadata
    fields = (
        "original_digest", "text_digest", "page", "chunk_index",
        "section_path", "char_start", "char_end", "context_left", "context_right",
        "effective_from", "effective_through",
    )
    payload = [
        "kb-index-v1", chunk_size, chunk_overlap, embedding,
        [meta.get(key) for key in fields], chunk.page_content,
    ]
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def sections(text):
    """按 Markdown ATX 标题划分连续区间，跳过围栏代码中的伪标题。"""
    start = offset = 0
    stack = []
    fence = ""
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", body)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
        elif heading := re.match(r"^ {0,3}(#{1,6})[ \t]+(.+)$", body):
            if offset > start:
                yield start, offset, " / ".join(title for _, title in stack)
            start = offset
            level = len(heading[1])
            while stack and stack[-1][0] >= level:
                stack.pop()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2]).strip()
            stack.append((level, title[:120]))
        offset += len(line)
    if offset > start:
        yield start, offset, " / ".join(title for _, title in stack)


def split_with_anchors(docs, splitter):
    for doc in docs:
        text = doc.page_content
        if not text.strip():
            continue
        path = doc.metadata.get("source_path") or doc.metadata.get("source") or ""
        spans = sections(text) if str(path).lower().endswith(".md") else [(0, len(text), "")]
        for start, end, section in spans:
            part = text[start:end]
            previous = -1
            for chunk in splitter.create_documents([part], metadatas=[doc.metadata]):
                meta = chunk.metadata
                local = meta.pop("start_index", -1)
                # 切分器遇到重复文本或空白修剪时可能回退到上一处命中。
                if local <= previous:
                    local = part.find(chunk.page_content, previous + 1)
                if local >= 0 and part.startswith(chunk.page_content, local):
                    previous = local
                    meta["char_start"] = start + local
                    meta["char_end"] = start + local + len(chunk.page_content)
                    # 轻量父段：仅存相邻原文，每侧最多 160 字符，永不跨页或章节。
                    # 不增加 embedding 数量，也不需要第二次检索。
                    lo, hi = meta["char_start"], meta["char_end"]
                    if lo > start:
                        meta["context_left"] = text[max(start, lo - 160):lo]
                    if hi < end:
                        meta["context_right"] = text[hi:min(end, hi + 160)]
                if section:
                    meta["section_path"] = section
                yield chunk


def expand_hits(hits, *, extra_budget=960, max_chars=1500):
    """从已选中的子片段恢复有界父段。分数仍来自子片段，引用位置与实际文本一致。"""
    def identity(meta):
        return (meta.get("source"), meta.get("original_digest"), meta.get("text_digest"), meta.get("page"))

    intervals = {}
    for doc, _ in hits:
        meta = doc.metadata
        lo, hi = meta.get("char_start"), meta.get("char_end")
        if isinstance(lo, int) and isinstance(hi, int) and hi - lo == len(doc.page_content):
            intervals.setdefault(identity(meta), []).append((lo, hi))
    result = []
    for doc, score in hits:
        meta = doc.metadata
        lo, hi = meta.get("char_start"), meta.get("char_end")
        key = identity(meta)
        if (extra_budget <= 0 or not key[0] or not key[1] or not key[2]
                or not isinstance(lo, int) or not isinstance(hi, int)
                or hi - lo != len(doc.page_content)):
            result.append((doc, score))
            continue
        # 不把同一来源中已经选中的文字再次塞入另一条引用。
        left = meta.get("context_left") or ""
        right = meta.get("context_right") or ""
        for a, b in intervals[key]:
            if a < lo:
                left = left[-max(0, lo - b):] if b < lo else ""
            if b > hi:
                right = right[:max(0, a - hi)]
        budget = min(extra_budget, max(0, max_chars - (hi - lo)))
        take_left = min(len(left), budget // 2)
        take_right = min(len(right), budget - take_left)
        take_left = min(len(left), budget - take_right)
        if take_left or take_right:
            text = (left[-take_left:] if take_left else "") + doc.page_content + right[:take_right]
            new_meta = {**meta, "char_start": lo - take_left, "char_end": hi + take_right}
            intervals[key].append((lo - take_left, hi + take_right))
            result.append((doc.model_copy(update={"page_content": text, "metadata": new_meta}), score))
            extra_budget -= take_left + take_right
        else:
            result.append((doc, score))
    return result
