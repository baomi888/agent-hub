"""Question-bank associations: positive and adversarial cases, plus real storage."""

import chromadb
import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from core.practice_evidence import ChoiceEvidence, check_original_answers
from core.practice_schema import PracticeDraft
from kb import pipelines, rag_core
from service.practice import _fit_material
from service.practice_material import kb_material

STEM = "1. Kettle的图形化设计工具是什么？\nA. Spoon\nB. Word"
KEY = "A卷参考答案\n第1题：答案：A\n解析：Spoon用于图形化设计。"


def draft(answer="B", shuffled=False):
    options = ["Word", "Spoon"] if shuffled else ["Spoon", "Word"]
    return PracticeDraft.model_validate({
        "title": "练习", "introduction": "作答", "questions": [{
            "question_id": "q1", "kind": "single_choice", "prompt": "Kettle的图形化设计工具是什么？",
            "options": [{"id": label, "text": text} for label, text in zip("AB", options, strict=True)],
            "answers": [answer],
        }],
    })


def material(*blocks):
    return "\n\n".join(f"【材料{i}】{name} [文档D{group}]\n{text}"
                       for i, (name, group, text) in enumerate(blocks, 1))


@pytest.mark.parametrize("source", [
    material(("A卷.pdf", 1, STEM), ("A卷参考答案.pdf", 2, KEY)),
    material(("A卷.pdf", 1, STEM), ("A卷.pdf", 1, "1. 答案：A")),
    material(("A卷.pdf", 1, STEM.replace("\nB.", " B.") + "\n答案：A解析：Spoon用于图形化设计。")),
    material(("A卷.pdf", 1, STEM.replace("\nA.", " A.").replace("\nB.", " B.") + "\n答案：Ａ")),
    material(("A卷.pdf", 1, STEM + "\n【答案】A【解析】Spoon用于图形化设计。")),
])
def test_wrong_key_rejected_on_common_layouts(source):
    with pytest.raises(ValueError, match="标准答案不一致"):
        check_original_answers(draft(), source)
    check_original_answers(draft("A"), source)
    check_original_answers(draft("B", shuffled=True), source)


@pytest.mark.parametrize("source", [
    material(("A卷.pdf", 1, STEM), ("B卷参考答案.pdf", 2, KEY.replace("A卷", "B卷"))),
    material(("A卷.pdf", 1, STEM), ("A卷参考答案.pdf", 2, KEY.replace("A卷", "A卷补考"))),
    material(("A卷.pdf", 1, STEM), ("A卷参考答案.pdf", 2, "B卷参考答案\n第1题：答案：A")),
    material(("A卷.pdf", 1, STEM), ("A卷.pdf", 3, "1. 其他题目是什么？\nA. X\nB. Y"),
             ("A卷参考答案.pdf", 2, KEY)),
    material(("A卷.pdf", 1, STEM), ("A卷.pdf", 1, "1. 其他题目是什么？\nA. X\nB. Y"),
             ("A卷.pdf", 1, "1. 答案：A")),
    STEM + "\n\n1. 答案：A",  # unscoped chat history is not an answer table
])
def test_unrelated_or_ambiguous_keys_are_not_bound(source):
    assert ChoiceEvidence(source).match(draft().questions[0])[0] == set()


def test_conflicting_keys_are_not_silently_resolved():
    source = material(("A卷.pdf", 1, STEM + "\n答案：B"), ("A卷参考答案.pdf", 2, KEY))
    with pytest.raises(ValueError, match="标准答案不一致"):
        check_original_answers(draft("A"), source)


def test_original_explanation_only_for_verified_answer_and_without_stale_labels():
    source = material(("A卷.pdf", 1, STEM), ("A卷参考答案.pdf", 2, KEY))
    evidence = ChoiceEvidence(source)
    assert evidence.explanation(draft("A").questions[0]) == "Spoon用于图形化设计。"
    assert evidence.explanation(draft("B").questions[0]) == ""
    labeled = ChoiceEvidence(material(("A卷.pdf", 1, STEM + "\n答案：A\n解析：A项是图形化设计工具。")))
    assert labeled.explanation(draft("A").questions[0])
    assert labeled.explanation(draft("B", shuffled=True).questions[0]) == ""


def test_budget_retains_linked_sheet_before_unrelated_material():
    primary = "【材料1】A卷.pdf [文档D1]\n" + STEM
    distractor = "【材料2】B卷.pdf [文档D2]\n" + "无关" * 50
    answer = "【答案解析1】A卷参考答案.pdf [文档D3] [对应文档D1]\n" + KEY
    text = "\n\n".join((primary, distractor, answer))
    result = _fit_material(text, len(primary) + len(answer) + 4)
    assert primary in result and answer in result and distractor not in result
    assert _fit_material(text, len(distractor) + 2).count("[对应文档D1]") == 0


@pytest.mark.parametrize("ambiguous", [False, True])
@pytest.mark.parametrize("public", [False, True])
def test_real_chroma_named_answer_lookup(tmp_path, monkeypatch, ambiguous, public):
    directory = str(tmp_path / "vectors")
    monkeypatch.setattr(rag_core.config, "PERSIST_DIR", directory)
    monkeypatch.setattr(rag_core, "_CHROMA_CLIENT", chromadb.PersistentClient(path=directory))
    monkeypatch.setattr(rag_core, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    monkeypatch.setattr(rag_core.config, "EMBED_BATCH_SIZE", 1)
    monkeypatch.setattr(rag_core.config, "EMBED_CONCURRENCY", 1)
    monkeypatch.setattr(rag_core.config, "RETRIEVAL_BIAS_ENABLED", False)
    pipe = rag_core.RagPipeline(f"kb_practice_named_sheet_{ambiguous}")
    documents = {"A卷.md": STEM, "A卷参考答案.md": KEY,
                 "B卷参考答案.md": "B卷参考答案\n第1题：答案：B"}
    if ambiguous:
        documents["another/A卷.md"] = "1. 其他题目是什么？\nA. X\nB. Y"
    paths = []
    for name, content in documents.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        paths.append(str(path))
    pipe.build_index(450, 0, paths, defer_topics=True)
    if public:
        monkeypatch.setattr(pipelines, "visible_names", lambda _: None)
    reader = pipelines.public_reader("kb", pipe) if public else pipe
    monkeypatch.setattr("kb.pipelines.get_or_create", lambda *a, **k: reader)
    try:
        result = kb_material("audit", "kb", STEM, top_k=1)
        assert STEM in result
        assert "B卷参考答案" not in result
        if ambiguous:
            assert "[对应文档D1]" not in result
        else:
            assert "[对应文档D1]" in result
            with pytest.raises(ValueError, match="标准答案不一致"):
                check_original_answers(draft(), result)
    finally:
        pipe.delete()


def test_real_chroma_split_source_uses_exact_version(tmp_path, monkeypatch):
    directory = str(tmp_path / "vectors")
    monkeypatch.setattr(rag_core.config, "PERSIST_DIR", directory)
    monkeypatch.setattr(rag_core, "_CHROMA_CLIENT", chromadb.PersistentClient(path=directory))
    monkeypatch.setattr(rag_core, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    monkeypatch.setattr(rag_core.config, "RETRIEVAL_BIAS_ENABLED", False)
    pipe = rag_core.RagPipeline("kb_practice_split_version")

    def doc(text, version, index):
        return Document(page_content=text, metadata={"source": "A卷.pdf", "source_path": version,
                                                    "original_digest": version, "chunk_index": index})

    pipe.store_chunks([doc(STEM, "v1", 0), doc("1. 答案：A", "v1", 1),
                      doc("1. 答案：B", "v2", 1)], "rebuild", 100, 0, defer_topics=True)
    monkeypatch.setattr("kb.pipelines.get_or_create", lambda *a, **k: pipe)
    try:
        result = kb_material("audit", "kb", STEM, top_k=1)
        assert "答案：A" in result and "答案：B" not in result
        with pytest.raises(ValueError, match="标准答案不一致"):
            check_original_answers(draft(), result)
    finally:
        pipe.delete()


def test_public_reader_rechecks_visibility_after_versioned_read(monkeypatch):
    from types import SimpleNamespace

    visible = {"A卷.md"}
    monkeypatch.setattr(pipelines, "visible_names", lambda _: set(visible))

    def chunks(source, *, include_identity=False):
        assert include_identity and source == "A卷.md"
        visible.clear()
        return [{"text": STEM, "original_digest": "v1"}]

    reader = pipelines.public_reader("kb", SimpleNamespace(get_source_chunks=chunks))
    assert reader.get_source_chunks("A卷.md", include_identity=True) == []
