"""PyMuPDF PDF 解析器测试（2027-01-02，Issue #91）。

锁死：
  ① 页级输出（page 0 起）与标题行号映射；
  ② 双栏阅读顺序（先左栏再右栏）；
  ③ 表格转 Markdown 且正文不重复；
  ④ 扫描页（无文字层）保留空记录，供上层兜底；
  ⑤ load_document 接入后的 section_path 与失败回退。
"""

from __future__ import annotations

import io
import sys

sys.path.insert(0, ".")

import pymupdf
from PIL import Image, ImageDraw

from kb import doc_images, pdf_parser, rag_core


def _new_doc():
    return pymupdf.open()


def _image_bytes(seed: int = 5) -> bytes:
    """造一张会被 _is_usable 接受的图（>120px、>2KB、有噪点）。"""
    import random as _r

    w, h = 400, 300
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    _r.seed(seed)
    for i in range(0, w, 7):
        d.line([(i, 0), (i, h)], fill="black")
    for _ in range(w * h // 40):
        d.point((_r.randrange(w), _r.randrange(h)), fill=(_r.randrange(256), _r.randrange(256), _r.randrange(256)))
    d.text((20, 20), f"fig{seed}", fill="black")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_heading_detection_and_page_metadata(tmp_path):
    path = tmp_path / "notes.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 80), "Chapter One Limits", fontsize=24)
    page.insert_text((50, 130), "Limits describe the behavior of a function near a point.", fontsize=11)
    page.insert_text((50, 160), "Continuity depends on limits existing at the point.", fontsize=11)
    doc.save(str(path))
    doc.close()

    pages = pdf_parser.parse_pdf(str(path))
    assert len(pages) == 1
    assert pages[0]["page"] == 0
    assert pages[0]["heading_lines"] == {0: 1}
    assert "Chapter One Limits" in pages[0]["text"]
    # 正文行不算标题
    assert 1 not in pages[0]["heading_lines"]


def test_two_column_reading_order(tmp_path):
    path = tmp_path / "two_col.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    for i in range(3):
        page.insert_text((40, 100 + i * 30), f"L{i + 1}", fontsize=11)
        page.insert_text((340, 100 + i * 30), f"R{i + 1}", fontsize=11)
    doc.save(str(path))
    doc.close()

    text = pdf_parser.parse_pdf(str(path))[0]["text"]
    # 左栏读完再读右栏，不能行交错
    assert text.splitlines() == ["L1", "L2", "L3", "R1", "R2", "R3"]


def test_table_becomes_markdown_without_duplicate_blocks(tmp_path):
    path = tmp_path / "table.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 60), "Intro text before the table at eleven point size.", fontsize=11)
    x0, y0, cw, ch = 50, 100, 140, 30
    for r in range(3):
        for c in range(3):
            rect = pymupdf.Rect(x0 + c * cw, y0 + r * ch, x0 + (c + 1) * cw, y0 + (r + 1) * ch)
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            page.insert_text((rect.x0 + 5, rect.y0 + 20), f"r{r}c{c}", fontsize=10)
    doc.save(str(path))
    doc.close()

    text = pdf_parser.parse_pdf(str(path))[0]["text"]
    assert "| r0c0 | r0c1 | r0c2 |" in text
    assert "| --- | --- | --- |" in text
    assert "| r2c0 | r2c1 | r2c2 |" in text
    # 表格里的文字只出现一次（不会既在文本块又在表格里重复）
    assert text.count("r0c0") == 1


def test_rows_to_markdown_cleans_empty_columns_and_pipes():
    md = pdf_parser._rows_to_markdown(
        [["Name", "", "Score"], ["A|B", "", "10"], ["", "", ""]]
    )
    assert md.splitlines() == [
        "| Name | Score |",
        "| --- | --- |",
        "| A\\|B | 10 |",
    ]
    assert pdf_parser._rows_to_markdown(None) == ""
    assert pdf_parser._rows_to_markdown([["", ""], [None, "  "]]) == ""


def test_scan_page_keeps_empty_record(tmp_path):
    path = tmp_path / "scan.pdf"
    doc = _new_doc()
    for _ in range(2):
        page = doc.new_page(width=400, height=500)
        page.draw_rect(pymupdf.Rect(30, 30, 300, 400), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    doc.save(str(path))
    doc.close()

    pages = pdf_parser.parse_pdf(str(path))
    assert [p["page"] for p in pages] == [0, 1]
    assert all(p["text"] == "" for p in pages)


def test_load_document_pdf_uses_headings_for_section_path(tmp_path):
    path = tmp_path / "chapters.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 80), "Chapter One Limits", fontsize=24)
    page.insert_text((50, 130), "Limits describe function behavior near a point.", fontsize=11)
    doc.save(str(path))
    doc.close()

    docs = rag_core.load_document(str(path), path.name)
    assert docs[0].metadata["page"] == 0
    chunks = rag_core.split_documents(docs, 80, 10)
    assert any(c.metadata.get("section_path") == "Chapter One Limits" for c in chunks)
    assert all(c.metadata.get("page") == 0 for c in chunks)


def test_load_document_pdf_falls_back_to_pypdf(tmp_path, monkeypatch):
    path = tmp_path / "fallback.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 72), "Fallback PDF text still searchable here.", fontsize=11)
    doc.save(str(path))
    doc.close()

    def boom(_path):
        raise RuntimeError("pymupdf broken")

    monkeypatch.setattr(pdf_parser, "parse_pdf", boom)
    docs = rag_core.load_document(str(path), path.name)
    assert "Fallback PDF text" in "".join(d.page_content for d in docs)
    assert docs[0].metadata["page"] == 0


def test_symbol_font_pua_normalized_to_readable_unicode():
    # Symbol 字体缺 ToUnicode 时 MuPDF 会吐 U+F000+c：实测试卷里的 = λ τ Δ − ×
    raw = "\uf03d\uf06c\uf074\uf044\uf02d\uf0b4"
    assert pdf_parser._normalize_symbol_text(raw, "SymbolMT") == "=λτ\u2206−×"
    # 大括号/方括号分片字形只保留首尾片
    pieces = "\uf0e9\uf0ea\uf0eb\uf0f9\uf0fa\uf0fb"
    assert pdf_parser._normalize_symbol_text(pieces, "SymbolMT") == "[]"
    # 非 Symbol 字体不做替换
    assert pdf_parser._normalize_symbol_text(raw, "SimSun") == raw


def test_merge_rows_keeps_same_band_options_in_x_order():
    items = [
        {"text": "（D） fourth", "size": 10, "bold": False, "bbox": (349, 639, 453, 663), "baseline": 659},
        {"text": "（C） third", "size": 10, "bold": False, "bbox": (242, 647, 321, 663), "baseline": 659},
        {"text": "（A） first", "size": 10, "bold": False, "bbox": (71, 648, 120, 662), "baseline": 659},
        {"text": "（B） second", "size": 10, "bold": False, "bbox": (160, 648, 208, 662), "baseline": 659},
    ]
    merged = pdf_parser._merge_rows(items)
    assert [m["text"] for m in merged] == ["（A） first", "（B） second", "（C） third", "（D） fourth"]


def test_footer_page_number_removed_and_false_headings_rejected(tmp_path):
    path = tmp_path / "furniture.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 60), "一、选择题", fontsize=10.5, fontname="china-s")
    page.insert_text((50, 90), "Body paragraph line one explains the options in detail.", fontsize=10.5)
    page.insert_text((50, 110), "Body paragraph line two continues with more normal text.", fontsize=10.5)
    page.insert_text((50, 140), "ab 1[ ( v / c ) ]", fontsize=12)
    page.insert_text((200, 770), "第 1 页（共 1 页）", fontsize=10, fontname="china-s")
    doc.save(str(path))
    doc.close()

    pages = pdf_parser.parse_pdf(str(path))
    text = pages[0]["text"]
    assert "第 1 页" not in text
    assert "Body paragraph line two" in text
    headings = pages[0]["heading_lines"]
    lines = text.splitlines()
    heading_texts = [lines[i] for i in headings]
    assert heading_texts == ["一、选择题"]
    assert headings[0] == 2


def test_pdf_page_image_description_stays_on_its_page(tmp_path, monkeypatch):
    """文本页的内嵌插图说明贴回该页正文，不再统一堆在文末附录。"""
    path = tmp_path / "with_figure.pdf"
    doc = _new_doc()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 60), "AX731 notes for the parser test page.", fontsize=11)
    page.insert_image(pymupdf.Rect(50, 100, 350, 350), stream=_image_bytes(3))
    page2 = doc.new_page(width=600, height=800)
    page2.insert_text((50, 60), "Second page has only text and no figures.", fontsize=11)
    doc.save(str(path))
    doc.close()

    calls = []

    def fake(data, *, mode="image"):
        calls.append(mode)
        return "AX731 figure caption"

    monkeypatch.setattr(doc_images, "_describe_bytes", fake)
    docs = rag_core.load_document(str(path), path.name)
    # 返回值可能是 page 0/1 的正文文档（外加可能的其他文档）；按 page 找正文
    page0 = next(d for d in docs if d.metadata.get("page") == 0 and not d.metadata.get("image_description"))
    assert "AX731 figure caption" in page0.page_content
    assert "【本页插图说明】" in page0.page_content
    assert calls == ["image"]
    assert not any(d.metadata.get("image_description") for d in docs)
