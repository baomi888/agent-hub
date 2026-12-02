"""The bounded, versioned document format accepted by forum topics.

Only this module translates rich documents into the compatibility text and image
index. Renderers never need to trust arbitrary HTML or editor attributes.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

MAX_TEXT = 20_000
MAX_IMAGES = 9
MAX_NODES = 5_000
MAX_DEPTH = 12
MAX_BYTES = 512 * 1024
_BLOCKS = {
    "paragraph",
    "heading",
    "bulletList",
    "orderedList",
    "blockquote",
    "codeBlock",
    "horizontalRule",
    "image",
    "table",
}
_INLINE = {"text", "hardBreak"}
_MARKS = {"bold", "italic", "strike", "underline", "code", "link"}
_ATTRS = {
    "heading": {"level"},
    "orderedList": {"start"},
    "codeBlock": {"language"},
    "image": {"hash", "width", "height", "caption"},
    "tableHeader": {"colspan", "rowspan", "colwidth"},
    "tableCell": {"colspan", "rowspan", "colwidth"},
}


def _invalid() -> None:
    raise ValueError("文章格式不合法，请重新编辑后发布")


def _integer(value, maximum=10_000) -> bool:
    return type(value) is int and 0 < value <= maximum


def _link(attrs: dict) -> dict:
    if set(attrs) - {"href", "target", "rel", "class"}:
        _invalid()
    href = attrs.get("href")
    if not isinstance(href, str) or re.search(r"[\s\x00-\x1f\x7f\\]", href):
        _invalid()
    try:
        url = urlsplit(href)
        if url.scheme.lower() not in {"http", "https", "mailto"}:
            _invalid()
        if url.scheme.lower() in {"http", "https"}:
            if not url.hostname or url.username or url.password:
                _invalid()
            _ = url.port  # Invalid port syntax must not reach the renderer.
        elif not url.path or "@" not in url.path or url.netloc:
            _invalid()
    except ValueError:
        _invalid()
    for key in ("target", "rel", "class"):
        if key in attrs and attrs[key] is not None and not isinstance(attrs[key], str):
            _invalid()
    return {"href": href, "target": "_blank", "rel": "noopener noreferrer nofollow"}


def validate_article(value) -> tuple[dict, str, list[str]]:
    """Validate and copy a v1 Tiptap document, extracting its searchable text."""
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        raise ValueError("文章格式不合法") from exc
    if len(encoded) > MAX_BYTES:
        raise ValueError("文章内容过大，最多 512 KiB")
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "doc"}
        or type(value["version"]) is not int
        or value["version"] != 1
    ):
        _invalid()
    nodes = 0
    image_n = 0
    text_n = 0
    hashes: list[str] = []

    def visit(node, parent: str | None, depth: int) -> tuple[dict, str]:
        nonlocal nodes, image_n, text_n
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("文章结构过于复杂")
        if not isinstance(node, dict) or set(node) - {"type", "attrs", "content", "text", "marks"}:
            _invalid()
        kind = node.get("type")
        if not isinstance(kind, str):
            _invalid()
        allowed = (
            {"doc"}
            if parent is None
            else _INLINE
            if parent in {"paragraph", "heading"}
            else {"text"}
            if parent == "codeBlock"
            else {"listItem"}
            if parent in {"bulletList", "orderedList"}
            else {"tableRow"}
            if parent == "table"
            else {"tableCell", "tableHeader"}
            if parent == "tableRow"
            else _BLOCKS
            if parent in {"doc", "blockquote", "listItem", "tableCell", "tableHeader"}
            else set()
        )
        if kind not in allowed:
            _invalid()
        out = {"type": kind}
        attrs = node.get("attrs", {})
        if not isinstance(attrs, dict) or set(attrs) - _ATTRS.get(kind, set()):
            _invalid()
        clean = dict(attrs)
        if kind == "heading" and not _integer(attrs.get("level"), 3):
            _invalid()
        if kind == "orderedList" and "start" in attrs and not _integer(attrs["start"], 1_000_000):
            _invalid()
        if (
            kind == "codeBlock"
            and attrs.get("language") is not None
            and (not isinstance(attrs["language"], str) or len(attrs["language"]) > 100)
        ):
            _invalid()
        if kind in {"tableCell", "tableHeader"}:
            for key in ("colspan", "rowspan"):
                if key in attrs and not _integer(attrs[key], 100):
                    _invalid()
            widths = attrs.get("colwidth")
            if widths is not None and (
                not isinstance(widths, list)
                or len(widths) != attrs.get("colspan", 1)
                or any(not _integer(w) for w in widths)
            ):
                _invalid()
        if kind == "image":
            image_n += 1
            if image_n > MAX_IMAGES:
                raise ValueError("一帖最多 9 张图")
            hash_ = attrs.get("hash")
            if not isinstance(hash_, str) or not re.fullmatch(r"[0-9a-f]{16}", hash_):
                _invalid()
            for key in ("width", "height"):
                if key in attrs and not _integer(attrs[key]):
                    _invalid()
            if "caption" in attrs and not isinstance(attrs["caption"], str):
                _invalid()
            if hash_ not in hashes:
                hashes.append(hash_)
        if clean:
            out["attrs"] = clean
        marks = node.get("marks", [])
        if (
            not isinstance(marks, list)
            or len(marks) > len(_MARKS)
            or (marks and (kind not in _INLINE or parent == "codeBlock"))
        ):
            _invalid()
        clean_marks = []
        seen_marks = set()
        for mark in marks:
            if not isinstance(mark, dict) or set(mark) - {"type", "attrs"}:
                _invalid()
            name = mark.get("type")
            if not isinstance(name, str) or name not in _MARKS or name in seen_marks:
                _invalid()
            seen_marks.add(name)
            ma = mark.get("attrs", {})
            if not isinstance(ma, dict) or (name != "link" and ma):
                _invalid()
            clean_marks.append({"type": name, **({"attrs": _link(ma)} if name == "link" else {})})
        if clean_marks:
            out["marks"] = clean_marks
        children = node.get("content", [])
        if not isinstance(children, list):
            _invalid()
        if kind in {"text", "hardBreak", "image", "horizontalRule"} and (children or "content" in node):
            _invalid()
        if kind == "text":
            text = node.get("text")
            if not isinstance(text, str) or not text:
                _invalid()
            out["text"] = text
        else:
            if "text" in node:
                _invalid()
            text = attrs.get("caption", "") if kind == "image" else "\n" if kind == "hardBreak" else ""
        if kind in {"text", "image"}:
            text_n += len(text)
            if text_n > MAX_TEXT:
                raise ValueError("正文最多 20000 字")
        pairs = [visit(child, kind, depth + 1) for child in children]
        if (
            kind
            in {"bulletList", "orderedList", "listItem", "blockquote", "table", "tableRow", "tableCell", "tableHeader"}
            and not children
        ):
            _invalid()
        if kind == "listItem" and children[0].get("type") != "paragraph":
            _invalid()
        if pairs:
            out["content"] = [p[0] for p in pairs]
            separator = "" if kind in {"paragraph", "heading", "codeBlock"} else "\n"
            text = separator.join(p[1] for p in pairs)
        elif "content" in node:
            out["content"] = []
        return out, text

    doc, body = visit(value["doc"], None, 1)
    body = body.strip()
    if len(body) > MAX_TEXT:
        raise ValueError("正文最多 20000 字")
    canonical = {"version": 1, "doc": doc}
    if len(json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_BYTES:
        raise ValueError("文章内容过大，最多 512 KiB")
    return canonical, body, hashes


def load_article(raw: str | None) -> dict | None:
    """Read a stored document; legacy, damaged and unsupported rows stay plain."""
    if not isinstance(raw, str) or not raw or len(raw.encode("utf-8", errors="replace")) > MAX_BYTES:
        return None
    try:
        return validate_article(json.loads(raw))[0]
    except (TypeError, ValueError, RecursionError):
        return None
