"""Rebuild failure injection against real Chroma, without network calls."""

import chromadb
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from kb import index_rebuild, rag_core


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    directory = str(tmp_path / "chroma")
    client = chromadb.PersistentClient(path=directory)
    monkeypatch.setattr(rag_core.config, "PERSIST_DIR", directory)
    monkeypatch.setattr(rag_core, "_CHROMA_CLIENT", client)
    monkeypatch.setattr(rag_core, "get_embeddings", lambda: DeterministicFakeEmbedding(size=16))
    monkeypatch.setattr(rag_core.config, "EMBED_BATCH_SIZE", 1)
    monkeypatch.setattr(rag_core.config, "EMBED_CONCURRENCY", 1)
    pipe = rag_core.RagPipeline("kb_rebuild_test")
    return client, directory, pipe


def _chunks(*texts):
    return [rag_core.Document(page_content=t, metadata={"source": "a.txt", "chunk_index": i})
            for i, t in enumerate(texts)]


def _store(pipe, *texts):
    return pipe.store_chunks(_chunks(*texts), "rebuild", 100, 10, defer_topics=True)


@pytest.mark.parametrize("failure", ["embedding", "upsert", "publish"])
def test_failed_rebuild_preserves_old_ids_and_content(isolated, monkeypatch, failure):
    client, _, pipe = isolated
    _store(pipe, "old")
    previous = client.get_collection(pipe.collection_name).get()
    if failure == "publish":
        cls = type(pipe._vs._collection)
        original = cls.modify

        def fail(self, *args, **kwargs):
            if self.name.startswith("ah-stage-") and kwargs.get("name") == pipe.collection_name:
                raise RuntimeError("publish failed")
            return original(self, *args, **kwargs)

        monkeypatch.setattr(cls, "modify", fail)
    else:
        cls = type(pipe._vs._collection if failure == "upsert" else pipe._vs._embedding_function)
        method = "upsert" if failure == "upsert" else "embed_documents"
        original = getattr(cls, method)
        calls = 0

        def fail(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            result = original(self, *args, **kwargs)
            if calls == 2:
                raise RuntimeError("write failed")
            return result

        monkeypatch.setattr(cls, method, fail)
    with pytest.raises(RuntimeError):
        _store(pipe, "new one", "new two")
    assert client.get_collection(pipe.collection_name).get() == previous
    assert pipe.count() == 1
    assert {c.name for c in client.list_collections()} == {pipe.collection_name}


def test_other_pipeline_refreshes_published_generation_before_cache_hit(isolated, monkeypatch):
    client, _, writer = isolated
    _store(writer, "old")
    reader = rag_core.RagPipeline(writer.collection_name)
    reader.get_or_open()
    original_id = reader._vs._collection.id
    _store(writer, "new")
    assert client.get_collection(writer.collection_name).id != original_id
    # Simulate the other process's cache, which was not invalidated by the writer.
    rag_core._cache_set(writer.collection_name, "new", 1, ["stale"],
                        revision=rag_core._cache_revision())
    monkeypatch.setattr(rag_core, "_embed_query",
                        lambda q: DeterministicFakeEmbedding(size=16).embed_query(q))
    hits = reader.retrieve_with_score("new", 1)
    assert hits[0][0].page_content == "new"
    assert reader._vs._collection.id == client.get_collection(writer.collection_name).id
    assert reader.get_source_chunks("a.txt")[0]["text"] == "new"


def _write_from_other_process(directory, collection_name, *, doc, source, old_ids=()):
    """模拟 worker 进程：换一套 Chroma 系统写入同一 collection（不碰本进程缓存）。"""
    from chromadb.api.shared_system_client import SharedSystemClient

    SharedSystemClient.clear_system_cache()
    other = chromadb.PersistentClient(path=directory)
    col = other.get_collection(collection_name)
    if old_ids:
        col.delete(ids=list(old_ids))
    vec = DeterministicFakeEmbedding(size=16).embed_documents([doc])[0]
    col.upsert(
        ids=["other-1"],
        embeddings=[vec],
        documents=[doc],
        metadatas=[{"source": source, "chunk_index": 0}],
    )
    bump = getattr(rag_core, "_bump_index_rev", None)
    if bump is not None:
        bump(collection_name)


def test_cross_process_append_is_visible_immediately(isolated, monkeypatch):
    client, directory, writer = isolated
    _store(writer, "海豚星系协议旧资料")
    reader = rag_core.RagPipeline(writer.collection_name)
    reader.get_or_open()
    assert reader._vs is not None
    assert reader._vs_count == 1

    new_doc = "海豚星系协议新资料 UPLOADFLOW-CROSS-PROC"
    _write_from_other_process(directory, writer.collection_name, doc=new_doc, source="b.txt")
    assert client.get_collection(writer.collection_name).count() == 2

    monkeypatch.setattr(
        rag_core, "_embed_query", lambda q: DeterministicFakeEmbedding(size=16).embed_query(q)
    )
    hits = reader.retrieve_with_score(new_doc, 1)
    assert hits[0][0].page_content == new_doc
    assert reader._vs_count == 2
    assert reader.get_source_chunks("b.txt")[0]["text"] == new_doc


def test_cross_process_same_count_replacement_refreshes(isolated, monkeypatch):
    client, directory, writer = isolated
    _store(writer, "old")
    reader = rag_core.RagPipeline(writer.collection_name)
    reader.get_or_open()
    old_ids = client.get_collection(writer.collection_name).get()["ids"]
    assert reader._vs_count == 1

    new_doc = "new same count"
    _write_from_other_process(
        directory, writer.collection_name, doc=new_doc, source="a.txt", old_ids=old_ids
    )
    assert client.get_collection(writer.collection_name).count() == 1

    monkeypatch.setattr(
        rag_core, "_embed_query", lambda q: DeterministicFakeEmbedding(size=16).embed_query(q)
    )
    hits = reader.retrieve_with_score(new_doc, 1)
    assert hits[0][0].page_content == new_doc
    assert reader.get_source_chunks("a.txt")[0]["text"] == new_doc


def test_interrupted_publish_restores_backup_then_rebuilds(isolated):
    client, directory, pipe = isolated
    _store(pipe, "old")
    stage, backup = index_rebuild._names(pipe.collection_name)
    previous = client.get_collection(pipe.collection_name)
    previous.modify(name=backup)
    client.create_collection(stage)
    fresh = rag_core.RagPipeline(pipe.collection_name)
    assert fresh.peek() == 1
    fresh.get_or_open()
    assert fresh.get_source_chunks("a.txt")[0]["text"] == "old"
    assert _store(fresh, "new one", "new two") == 2
    assert {c.name for c in client.list_collections()} == {pipe.collection_name}
    assert fresh.count() == 2
    assert client.get_collection(pipe.collection_name).id != previous.id
    client.create_collection(stage)
    fresh.delete()
    assert not client.list_collections()
