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
    fields = ("original_digest", "text_digest", "page", "chunk_index", "section_path", "char_start", "char_end")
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
                if section:
                    meta["section_path"] = section
                yield chunk
