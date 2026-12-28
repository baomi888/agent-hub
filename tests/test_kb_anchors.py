import json
import zipfile
from pathlib import Path

from kb import anchors, rag_core
from tools.eval_campus import evaluate


def test_markdown_roundtrip_and_citations(tmp_path):
    path = tmp_path / "notice.md"
    path.write_text("前言\n# 校规\n## 评奖\n普通补考\n~~~py\n# 示例\n~~~\n## 例外\n缓考\n", encoding="utf-8")
    docs = rag_core.load_document(str(path), source_name="原始名称.md")
    chunks = rag_core.split_documents(docs, 100, 10)
    assert [d.metadata.get("section_path") for d in chunks] == [None, "校规", "校规 / 评奖", "校规 / 例外"]
    assert "# 示例" in chunks[2].page_content
    for chunk in chunks:
        m = chunk.metadata
        assert docs[0].page_content[m["char_start"] : m["char_end"]] == chunk.page_content
    card = rag_core.RagPipeline.build_sources([(chunks[2], 0.2)])[0]
    assert card["section_path"] == "校规 / 评奖"
    assert card["text_digest"] == anchors.text_digest(docs)
    assert "source_path" not in card
    assert card["source"] == "原始名称.md"


def test_word_heading_styles_and_policy_articles_preserve_original_text(tmp_path):
    path = tmp_path / "policy.docx"
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = f"""<w:document xmlns:w="{ns}"><w:body>
    <w:p><w:pPr><w:pStyle w:val="custom"/></w:pPr><w:r><w:t>借阅规定</w:t></w:r></w:p>
    <w:p><w:r><w:t>第一条 普通条款</w:t></w:r></w:p>
    <w:p><w:r><w:t>本科生可借十册。</w:t></w:r></w:p>
    <w:p><w:r><w:t>第二条 例外</w:t></w:r></w:p>
    <w:p><w:r><w:t>研究生可借二十册。</w:t></w:r></w:p>
    <w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>离校手续</w:t></w:r></w:p>
    <w:p><w:r><w:t>归还所有借书。</w:t></w:r></w:p>
    </w:body></w:document>"""
    styles = f"""<w:styles xmlns:w="{ns}"><w:style w:styleId="custom">
    <w:name w:val="heading 1"/></w:style></w:styles>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
        z.writestr("word/styles.xml", styles)
    docs = rag_core.load_document(str(path), path.name)
    chunks = rag_core.split_documents(docs, 100, 10)
    assert [d.metadata["section_path"] for d in chunks] == [
        "借阅规定", "借阅规定 / 第一条", "借阅规定 / 第二条", "离校手续"
    ]
    for chunk in chunks:
        meta = chunk.metadata
        assert "_heading_lines" not in meta
        assert docs[0].page_content[meta["char_start"]:meta["char_end"]] == chunk.page_content
    assert "第二条" not in chunks[1].page_content
    assert "第二条" not in chunks[1].metadata.get("context_right", "")


def test_markdown_tables_and_code_keep_blocks_when_they_fit(tmp_path):
    table = "| 项目 | 限额 |\n| --- | --- |\n| 本科 | 10 |\n| 研究生 | 20 |"
    code = "~~~text\n# 非标题\n第一条 不是规章\n~~~"
    text = "# 说明\n" + "前文内容。" * 18 + "\n\n" + table + "\n\n" + code + "\n\n" + "后文内容。" * 18
    path = tmp_path / "blocks.md"
    path.write_text(text, encoding="utf-8")
    docs = rag_core.load_document(str(path), path.name)
    chunks = rag_core.split_documents(docs, 65, 10)
    assert any(c.page_content == table for c in chunks)
    assert any(c.page_content == code for c in chunks)
    assert all(c.metadata["section_path"] == "说明" for c in chunks)
    for chunk in chunks:
        m = chunk.metadata
        assert len(chunk.page_content) <= 65
        assert docs[0].page_content[m["char_start"]:m["char_end"]] == chunk.page_content
    # Overlong code still uses the bounded fallback; it never silently disappears.
    overlong = rag_core.Document(page_content="~~~\n" + "abcde" * 40 + "\n~~~",
                                metadata={"source": "long.md"})
    parts = rag_core.split_documents([overlong], 30, 5)
    assert len(parts) > 1 and all(len(c.page_content) <= 30 for c in parts)
    assert parts[-1].metadata["char_end"] == len(overlong.page_content)


def test_explicit_pdf_articles_keep_page_local_offsets():
    docs = [
        rag_core.Document(page_content="第一条 适用范围\n本科生\n第二条 例外\n研究生",
                          metadata={"source": "rules.pdf", "page": 0}),
        rag_core.Document(page_content="第三条 生效日期\n下学期", metadata={"source": "rules.pdf", "page": 1}),
    ]
    chunks = rag_core.split_documents(docs, 60, 5)
    assert [c.metadata["section_path"] for c in chunks] == ["第一条", "第二条", "第三条"]
    assert chunks[-1].metadata["char_start"] == 0 and chunks[-1].metadata["page"] == 1


def test_page_local_offsets_and_empty_page():
    docs = [
        rag_core.Document(page_content=t, metadata={"page": i, "source": "a.pdf"})
        for i, t in enumerate(["  ", "abcde" * 30, "abcde"])
    ]
    chunks = rag_core.split_documents(docs, 15, 5)
    assert chunks[0].metadata["page"] == 1
    assert [c.metadata["char_start"] for c in chunks[:3]] == [0, 10, 20]
    assert chunks[-1].metadata["char_start"] == 0
    assert rag_core.RagPipeline.build_sources([(chunks[-1], 0.2)])[0]["page"] == 3
    assert anchors.text_digest(docs) != anchors.text_digest(docs[1:])


def test_campus_labels_and_missing_evidence():
    fixture = Path(__file__).resolve().parents[1] / "tools" / "campus_cases.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    report = evaluate(data, k=1)
    assert report["questions"] == 12
    assert report["with_evidence"] == 10
    assert report["unanswerable_with_hits"] >= 1
    assert all(r["missing"] for r in report["rows"] if r["kind"] == "跨文件")
    assert report["model_calls"] == 0


def test_expand_hits_exact_parent_within_section(tmp_path):
    path = tmp_path / "policy.md"
    text = "# 资格\n" + "申请人必须满足要求。\n" * 12 + "普通补考不得参评。获批缓考属于例外。\n# 其他\n" + "另一章" * 50
    path.write_text(text, encoding="utf-8")
    docs = rag_core.load_document(str(path), path.name)
    chunks = rag_core.split_documents(docs, 35, 5)
    child = next(c for c in chunks if "普通补考" in c.page_content)
    expanded, score = anchors.expand_hits([(child, 0.2)])[0]
    assert score == 0.2
    assert len(expanded.page_content) > len(child.page_content)
    assert "获批缓考属于例外" in expanded.page_content
    assert "# 其他" not in expanded.page_content
    assert child.metadata["char_start"] >= expanded.metadata["char_start"]
    assert expanded.metadata["section_path"] == "资格"
    m = expanded.metadata
    assert expanded.page_content == docs[0].page_content[m["char_start"]:m["char_end"]]
    assert rag_core.RagPipeline.build_sources([(expanded, score)])[0]["text"] == expanded.page_content


def test_expansion_limits_budget_and_overlap(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("".join(f"{i:04d}条款。\n" for i in range(240)), encoding="utf-8")
    docs = rag_core.load_document(str(path), path.name)
    chunks = rag_core.split_documents(docs, 100, 0)
    child_a, child_b = chunks[3:5]
    hits = [(child_a, 0.2), (child_b, 0.3)]
    expanded = anchors.expand_hits(hits, extra_budget=120)
    assert sum(len(d.page_content) for d, _ in expanded) <= sum(len(d.page_content) for d, _ in hits) + 120
    first, second = [d for d, _ in expanded]
    assert first.metadata["char_end"] <= second.metadata["char_start"]
    assert child_a.metadata["char_start"] != first.metadata["char_start"]
    legacy = rag_core.Document(page_content="旧片段", metadata={"source": "old"})
    assert anchors.expand_hits([(legacy, None)])[0][0] is legacy


def test_expansion_never_crosses_page():
    docs = [
        rag_core.Document(page_content="甲" * 400, metadata={"source": "a.pdf", "page": 0}),
        rag_core.Document(page_content="乙" * 400, metadata={"source": "a.pdf", "page": 1}),
    ]
    for d in docs:
        d.metadata.update(original_digest="raw", text_digest="text")
    chunks = rag_core.split_documents(docs, 50, 10)
    child = next(c for c in chunks if c.metadata["page"] == 1)
    expanded, _ = anchors.expand_hits([(child, 0.1)])[0]
    assert "甲" not in expanded.page_content
    assert expanded.metadata["char_start"] == 0
