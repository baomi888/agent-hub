"""Resolve an explicit PDF exercise before semantic retrieval."""

import base64
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException
from langchain_core.documents import Document

from core import data_boundary
from kb import pipelines
from service.kb_preview import MAX_SOURCE
from service.reader_pages import render_page

log = logging.getLogger(__name__)
_LOCATION = re.compile(r"第\s*([0-9]{1,5})\s*页\s*(?:的|上(?:的)?)?\s*第\s*([0-9]{1,4})\s*题")
_FOLLOWUP = re.compile(
    r"^(?:为什么(?:积分|上限|下限|是|要|不|用|这样|这里)|为何(?:积分|是|不|要)|那(?:你|积分|上限|下限)|怎么(?:算|判断)|(?:你)?(?:再|重新)(?:想|看|核对|讲|算)"
    r"|nizaixiangyixia|(?:你)?确定|(?:我说的)?(?:长|宽|近边|远边|距离|上限|下限|方向|积分)|[abAB][=是＝])"
)
_NEW_TARGET = re.compile(r"第\s*\d+\s*[题页]|\.pdf\b|换[一另个]|另一[题页]")
_QUESTION_NUM = re.compile(r"(?m)^\s*([0-9]{1,4})\s*[.．、:：)）]\s*(?=\S)")


@dataclass(frozen=True)
class Exercise:
    filename: str
    page: int
    number: int


def _explicit(message):
    match = _LOCATION.search(message)
    if not match:
        return None
    prefix = message[: match.start()].strip()
    name = re.search(r"《([^》]+)》\s*(?:的)?$", prefix)
    name = (
        name[1]
        if name
        else re.sub(
            r"^(?:(?:请|帮我|按照|根据|查看|打开|使用|讲解|解释|看看|按|用)\s*)+",
            "",
            prefix,
        ).strip(" ，,的")
    )
    return Exercise(name, int(match[1]), int(match[2]))


def _follows(message):
    text = message.strip().lower()
    return len(text) <= 120 and not _NEW_TARGET.search(text) and bool(_FOLLOWUP.match(text))


def target(question, history):
    explicit = _explicit(question)
    if explicit or not _follows(question):
        return explicit
    for msg in reversed(history):
        if msg["role"] != "user":
            continue
        previous = _explicit(msg["content"])
        if previous or not _follows(msg["content"]):
            return previous
    return None


def _name_key(name):
    stem = name.removesuffix(".pdf").removesuffix(".PDF")
    return "".join(c for c in unicodedata.normalize("NFKC", stem).lower().replace("与", "和") if c.isalnum())


def _filename(requested, names):
    if not requested:
        return names[0] if len(names) == 1 else None
    key = _name_key(requested)
    exact = [name for name in names if _name_key(name) == key]
    if exact:
        return exact[0] if len(exact) == 1 else None
    # A short title such as “磁场试卷” can identify a single exercise PDF.
    keyword = re.sub(r"(复习题|试卷|习题|答案|解析)$", "", key)
    wants_answers = "答案" in key or "解析" in key
    hits = [
        name
        for name in names
        if len(keyword) >= 2
        and keyword in _name_key(name)
        and wants_answers == any(word in _name_key(name) for word in ("答案", "解析"))
    ]
    return hits[0] if len(hits) == 1 else None


def question_text(page_text, number):
    matches = list(_QUESTION_NUM.finditer(page_text))
    indices = [i for i, match in enumerate(matches) if int(match[1]) == number]
    if len(indices) != 1:
        return ""
    i = indices[0]
    end = matches[i + 1].start() if i + 1 < len(matches) else len(page_text)
    return page_text[matches[i].start() : end].strip()


def load(owner, kb_id, exercise):
    """Return one citation plus the rendering of the same PDF page."""
    if not kb_id:
        return None
    source_owner = pipelines.owner_of(kb_id)
    if not source_owner or (source_owner != owner and not pipelines.is_public(kb_id)):
        return None
    names = [f["name"] for f in pipelines.get_files(source_owner, kb_id) if f["name"].lower().endswith(".pdf")]
    name = _filename(exercise.filename, names)
    if not name:
        return None
    path = Path(pipelines.source_path(kb_id, name))
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SOURCE:
            return None
        text, image, version = render_page(path, exercise.page, "exercise", 1440)
    except (OSError, HTTPException) as exc:
        log.info(
            "exercise page unavailable page=%s question=%s error=%s",
            exercise.page,
            exercise.number,
            getattr(exc, "status_code", type(exc).__name__),
        )
        return None
    body = question_text(text, exercise.number)
    if not body:
        return None
    doc = Document(
        page_content=body,
        metadata={
            "source": name,
            "page": exercise.page - 1,
            "original_digest": version,
        },
    )
    return doc, "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")


def prompt(question, exercise, doc):
    source = doc.metadata["source"]
    evidence = data_boundary.wrap(data_boundary.SOURCE_KB, doc.page_content)
    return (
        f"指定题目：[1] 《{source}》第{exercise.page}页第{exercise.number}题。"
        "附图是该原页，可能包含其他题。只解读指定题，先用题干和原图核对尺寸、标签和方向。"
        "图不清楚时说明无法确认，不能从旧回复推断。引用本题用 [1]。\n"
        f"{evidence}\n\n用户问题：{question}"
    )
