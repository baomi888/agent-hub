import json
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
