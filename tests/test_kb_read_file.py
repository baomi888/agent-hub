"""kb_search 不截断 + kb_read_file 整文件读取的回归测试（2026-12-16）。

事故：kb_search 把每条片段截到 120 字，模型只能看到开头，"提取资料里全部判断题"
只能答出几条；且没有读整份资料的工具。这里用桩 pipe 验证：
  1. kb_search 返回完整片段正文（长片段尾部必须出现）；
  2. kb_read_file 按来源拼接全部片段、支持 offset 续读、不存在的来源列出可用文件。
"""

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="kb_read_file_")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

import core.config  # noqa: E402

core.config.PROJECT_ROOT = os.path.join(_TMP, "proj")
core.config.PERSIST_DIR = os.path.join(_TMP, "proj", "chroma_db")
core.config.DATA_DIR = os.path.join(_TMP, "proj", "data")
core.config.DOWNLOAD_DIR = os.path.join(_TMP, "proj", "downloads")
os.makedirs(os.path.join(core.config.PROJECT_ROOT, "data"), exist_ok=True)

from langchain_core.documents import Document  # noqa: E402

from agent.tools import kb_read_file, kb_search  # noqa: E402
from kb import pipelines  # noqa: E402


class _StubPipe:
    def __init__(self, chunks, docs_scores=None):
        self._chunks = chunks
        self._docs_scores = docs_scores or []

    def peek(self):
        return len(self._chunks)

    def list_sources(self):
        names = []
        for c in self._chunks:
            if c["source"] not in names:
                names.append(c["source"])
        return [{"name": n, "chunks": sum(1 for c in self._chunks if c["source"] == n)} for n in names]

    def get_source_chunks(self, source):
        return [
            {"page": c.get("page"), "chunk_index": i, "text": c["text"]}
            for i, c in enumerate(self._chunks)
            if c["source"] == source
        ]

    def retrieve_with_score(self, query, top_k, owner):
        return self._docs_scores


def _with_stub(pipe, fn):
    saved = pipelines.get_or_create
    pipelines.get_or_create = lambda owner, kb_id, **kwargs: pipe
    try:
        return fn()
    finally:
        pipelines.get_or_create = saved


def _cfg():
    return {"configurable": {"owner_id": "u1", "kb_id": "kb1"}}


def test_kb_search_keeps_full_chunk_text():
    long_text = "开头标记" + "判断题内容" * 60 + "尾部标记XYZ"
    doc = Document(page_content=long_text, metadata={"source": "复习题.docx", "page": 0})
    pipe = _StubPipe([{"source": "复习题.docx", "text": long_text}], [(doc, 0.0)])
    out = _with_stub(pipe, lambda: kb_search.invoke({"query": "判断题", "top_k": 5}, config=_cfg()))
    assert "尾部标记XYZ" in out, "kb_search 仍把片段截断了，长片段尾部读不到"


def test_kb_read_file_joins_chunks_and_pages():
    chunks = [
        {"source": "复习题.docx", "page": 0, "text": "第1题 题干" + "甲" * 300},
        {"source": "复习题.docx", "page": 1, "text": "第2题 题干" + "乙" * 300},
    ]
    pipe = _StubPipe(chunks)
    out = _with_stub(
        pipe, lambda: kb_read_file.invoke({"source": "复习题.docx", "max_chars": 10000}, config=_cfg())
    )
    assert "第1题 题干" in out and "第2题 题干" in out, "整文件读取必须拼出全部片段"
    assert "第1页" in out and "第2页" in out
    assert "共 " in out and "字" in out


def test_kb_read_file_offset_paging():
    chunks = [{"source": "a.txt", "page": 0, "text": "A" * 600 + "B" * 600}]
    pipe = _StubPipe(chunks)
    first = _with_stub(pipe, lambda: kb_read_file.invoke({"source": "a.txt", "max_chars": 500}, config=_cfg()))
    assert "未完" in first and "offset=500" in first
    second = _with_stub(
        pipe, lambda: kb_read_file.invoke({"source": "a.txt", "offset": 500, "max_chars": 500}, config=_cfg())
    )
    assert "B" * 100 in second
    # 越过末尾不应报错，要明确告知没有更多内容
    end = _with_stub(
        pipe, lambda: kb_read_file.invoke({"source": "a.txt", "offset": 5000, "max_chars": 500}, config=_cfg())
    )
    assert "没有更多内容" in end


def test_kb_read_file_unknown_source_lists_names():
    pipe = _StubPipe([{"source": "复习题.docx", "page": 0, "text": "x"}])
    out = _with_stub(pipe, lambda: kb_read_file.invoke({"source": "不存在.pdf"}, config=_cfg()))
    assert "未找到来源" in out
    assert "复习题.docx" in out, "找不到来源时必须列出库里可用文件名"
