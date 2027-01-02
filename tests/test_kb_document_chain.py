"""Actual PDF/Office files, citation provenance and mixed-format retrieval."""

import zipfile

import chromadb
from langchain_core.embeddings import Embeddings
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from kb import anchors, doc_images, page_index
from kb import rag_core as rc
from service import kb_preview


def pdf_file(path, pages):
    writer = PdfWriter()
    for lines in pages:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
        })
        stream = DecodedStreamObject()
        stream.set_data(" ".join(
            f"BT /F1 12 Tf {x} {y} Td ({text}) Tj ET" for x, y, text in lines
        ).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)


def word_file(path):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = f"""<w:document xmlns:w="{ns}"><w:body>
    <w:p><w:r><w:t>AX731 inspection requirements</w:t></w:r></w:p>
    <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Inspection interval</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>7 days</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    </w:body></w:document>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="word/document.xml"/></Relationships>')


class FlatEmbedding(Embeddings):
    """Identical vectors deliberately isolate lexical ranking and file plumbing."""
    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


def test_pdf_word_csv_retrieval_and_original_citations(tmp_path, monkeypatch):
    pdf, docx, csv = (tmp_path / n for n in ("manual.pdf", "inspection.docx", "service.csv"))
    pdf_file(pdf, [[(40, 750, "Safety notes"), (340, 750, "General maintenance")],
                   [(40, 750, "AX731 warranty duration"), (340, 750, "36 months")]])
    word_file(docx)
    csv.write_text("AX731,service application,Form Z4\n", encoding="utf-8")
    loaded = rc.load_document(str(docx), docx.name)
    assert loaded[0].page_content.count("7 days") == 1

    directory = str(tmp_path / "chroma")
    monkeypatch.setattr(rc.config, "PERSIST_DIR", directory)
    monkeypatch.setattr(rc, "_CHROMA_CLIENT", chromadb.PersistentClient(path=directory))
    monkeypatch.setattr(rc, "get_embeddings", FlatEmbedding)
    monkeypatch.setattr(rc, "_embed_query", lambda _: [1.0, 0.0])
    monkeypatch.setattr(rc.config, "HYBRID_ENABLED", True)
    monkeypatch.setattr(rc.config, "TOPIC_EXTRACT_ENABLED", False)
    pipe = rc.RagPipeline("kb_mixed_document_chain")
    try:
        pipe.build_index(200, 20, [str(pdf), str(docx), str(csv)],
                         source_names=[pdf.name, docx.name, csv.name])
        hits = pipe.retrieve_with_score("AX731 warranty duration, inspection interval, service application", 3)
        cards = {c["source"]: c for c in pipe.build_sources(hits)}
        assert set(cards) == {pdf.name, docx.name, csv.name}
        assert "36 months" in cards[pdf.name]["text"] and cards[pdf.name]["page"] == 2
        assert "7 days" in cards[docx.name]["text"]
        assert "Form Z4" in cards[csv.name]["text"]
        for path in (pdf, docx, csv):
            assert cards[path.name]["original_digest"] == anchors.original_digest(str(path))
    finally:
        rc._cache_invalidate(pipe.collection_name)


def test_scanned_and_mixed_pdf_do_not_invent_page_numbers(tmp_path, monkeypatch):
    scan = tmp_path / "scan.pdf"
    image = Image.new("RGB", (900, 600), "white")
    draw = ImageDraw.Draw(image)
    for y in range(30, 560, 25):
        draw.text((40, y), "AX731 Emergency code R-19", fill="black")
    image.save(scan, "PDF")
    monkeypatch.setattr(doc_images, "_describe_bytes", lambda _d, **_kw: "AX731 emergency code R-19")
    scanned = rc.load_document(str(scan), scan.name)
    assert scanned[0].metadata["image_only"] and "R-19" in scanned[0].page_content
    assert doc_images.pdf_scan_warning(str(scan))

    text_pdf = tmp_path / "text.pdf"
    pdf_file(text_pdf, [[(40, 750, "AX731 warranty duration 36 months")]])
    mixed = tmp_path / "mixed.pdf"
    writer = PdfWriter()
    writer.add_page(PdfReader(scan).pages[0])
    writer.add_page(PdfReader(text_pdf).pages[0])
    writer.write(mixed)
    docs = rc.load_document(str(mixed), mixed.name)
    image_doc = next(d for d in docs if d.metadata.get("image_description"))
    assert "第 1 页" in image_doc.page_content and "R-19" in image_doc.page_content
    assert image_doc.metadata.get("page") is None
    assert "R-19" not in next(d for d in docs if d.metadata.get("page") == 1).page_content
    chunk = rc.split_documents([image_doc], 300, 20)[0]
    card = rc.RagPipeline.build_sources([(chunk, 0.1)])[0]
    assert card["page"] is None and card["image_description"]
    assert not {"char_start", "char_end", "text_digest"} & card.keys()
    assert "核对原图" in rc.grounding_note(rc.assess_grounding([(image_doc, 0.1)], "AX731 code"))


def test_office_page_location_avoids_ambiguous_or_stale_version(tmp_path, monkeypatch):
    repeated = "Repeated policy header"
    unique = "Unique inspection requirement"
    assert page_index.locate_page([repeated, repeated], repeated) is None
    assert page_index.locate_page([repeated, unique], unique) == 2
    docx = tmp_path / "policy.docx"
    word_file(docx)
    pdf = tmp_path / "converted.pdf"
    pdf_file(pdf, [[(40, 750, "Repeated policy header")], [(40, 750, "Unique inspection requirement")]])
    monkeypatch.setattr("kb.pipelines.source_path", lambda *_: str(docx))
    calls = []
    monkeypatch.setattr(kb_preview, "cached_pdf", lambda *_: calls.append(1) or pdf)
    digest = anchors.original_digest(str(docx))
    items = [
        {"source": docx.name, "text": "Unique inspection requirement", "page": None, "original_digest": digest},
        {"source": docx.name, "text": "Repeated policy header", "page": None, "original_digest": digest},
        {"source": docx.name, "text": "Unique inspection requirement", "page": None, "original_digest": "stale"},
    ]
    page_index.fill_doc_pages(items, "owner", "kb")
    assert [x["page"] for x in items] == [2, 1, None]
    assert calls == [1]
