"""kb/page_index：docx/pptx 引用页码反查（ima 式引用 P4）。

不碰数据库，全走临时目录与 monkeypatch：
  - config.DATA_DIR 指到临时目录（kb_preview._cache_root 调用时读取，可打点）
  - pipelines.source_path 打点到临时 docx
  - page_index._page_texts 打点成合成页文本（pypdf 造不出带文字层的 PDF）
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from core import config
from kb import page_index
from kb import pipelines as pipelines_mod
from service import kb_preview


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    return tmp_path


# ---------- locate_page ----------

def test_locate_page_exact_containment():
    texts = ["第一页讲 Kettle 的整体架构。", "第二页讲 Spoon 图形化设计器。", "第三页是参考文献。"]
    assert page_index.locate_page(texts, "第二页讲 Spoon 图形化设计器。") == 2


def test_locate_page_fuzzy_anchor_survives_respace():
    # LibreOffice 重新断行/插空格：片段与页面文本有空白差异，走锚点模糊定位
    texts = ["Kettle 的转换由 Spoon 设 计、Pan 执行，两者各司其职。", "附录。"]
    chunk = "Kettle 的转换由 Spoon 设计、Pan 执行"
    assert page_index.locate_page(texts, chunk) == 1


def test_locate_page_unrelated_returns_none():
    texts = ["今天天气很好。", "明天可能下雨。"]
    assert page_index.locate_page(texts, "Kettle 是一款开源 ETL 数据集成工具") is None


def test_locate_page_too_short_returns_none():
    assert page_index.locate_page(["一页"], "短") is None


# ---------- kb_preview.cached_pdf ----------

def _place_cached_pdf(data_dir: Path, owner: str, kb_id: str, source: Path) -> Path:
    """按 kb_preview 的缓存键规则放一份假 PDF（%PDF- 头即可，页文本由测试打点）。"""
    digest = kb_preview._digest(owner, kb_id, source)
    root = data_dir / "kb_preview_cache"
    root.mkdir(parents=True, exist_ok=True)
    target = root / (digest.hexdigest() + ".pdf")
    target.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return target


def test_cached_pdf_miss_then_hit(data_dir, tmp_path):
    source = tmp_path / "资料.docx"
    source.write_bytes(b"PK\x03\x04 fake docx")
    owner, kb_id = "u1", "kb_t1"
    assert kb_preview.cached_pdf(owner, kb_id, source) is None
    target = _place_cached_pdf(data_dir, owner, kb_id, source)
    assert kb_preview.cached_pdf(owner, kb_id, source) == target


def test_office_pdf_original_digest_semantics(tmp_path):
    """钉死 office_pdf 的 409 防篡改检查语义（2026-12-26 重构曾弄反）：

    digest = 头部 + 原件内容；original_digest 必须从**仅头部**出发，
    补上拷贝的内容后与 digest 相等——相等才放行转换。若从完整 digest
    .copy() 出发，内容加两次恒不等 → docx 打印版全 409。
    """
    src = tmp_path / "a.docx"
    src.write_bytes(b"PK\x03\x04 content")
    owner, kb_id = "o1", "kb_x"
    digest = kb_preview._digest(owner, kb_id, src)
    original = hashlib.sha256(repr((owner, kb_id, src.name)).encode())
    original.update(src.read_bytes())
    assert original.digest() == digest.digest()


# ---------- fill_doc_pages ----------

def _setup_docx_source(tmp_path, monkeypatch, name="报告.docx", owner="u1", kb_id="kb_t2") -> Path:
    source = tmp_path / f"src-{name}"
    source.write_bytes(b"PK\x03\x04 fake docx")
    monkeypatch.setattr(pipelines_mod, "source_path", lambda kb, n: str(source))
    return source


def test_fill_doc_pages_sets_page_from_cached_pdf(data_dir, tmp_path, monkeypatch):
    owner, kb_id = "u1", "kb_t2"
    source = _setup_docx_source(tmp_path, monkeypatch, owner=owner, kb_id=kb_id)
    _place_cached_pdf(data_dir, owner, kb_id, source)
    monkeypatch.setattr(
        page_index, "_page_texts",
        lambda pdf: ["封面目录。", "Kettle 转换核心是 Spoon 设计器，负责图形化编排。", "致谢。"],
    )
    sources = [{"id": 1, "source": "报告.docx", "page": None,
                "text": "Kettle 转换核心是 Spoon 设计器，负责图形化编排。"}]
    page_index.fill_doc_pages(sources, owner, kb_id)
    assert sources[0]["page"] == 2


def test_fill_doc_pages_spawns_background_convert_when_no_cache(data_dir, tmp_path, monkeypatch):
    owner, kb_id = "u1", "kb_t3"
    _setup_docx_source(tmp_path, monkeypatch, name="没转过.docx", owner=owner, kb_id=kb_id)
    sources = [{"id": 1, "source": "没转过.docx", "page": None, "text": "一些正文内容足够长"}]
    # 环境里没有 soffice：后台线程会调 office_pdf 并立刻 503，被 _work 吞掉，
    # 不影响断言；这里只验证 cache-only 路径不改写 page。
    monkeypatch.delenv("KB_PREVIEW_SOFFICE", raising=False)
    page_index.fill_doc_pages(sources, owner, kb_id)
    assert sources[0]["page"] is None


def test_fill_doc_pages_ignores_pdf_and_bad_entries():
    sources = [
        {"id": 1, "source": "论文.pdf", "page": None, "text": "x" * 40},  # 非 Office：不碰
        {"id": 2, "source": "报告.docx", "page": 3, "text": "x" * 40},    # 已有页码：不碰
        "not-a-dict",
    ]
    # 没有打点 source_path：非 Office/已带页码的条目根本不该走到文件系统层
    page_index.fill_doc_pages(sources, "u1", "kb_t4")
    assert sources[0]["page"] is None
    assert sources[1]["page"] == 3
