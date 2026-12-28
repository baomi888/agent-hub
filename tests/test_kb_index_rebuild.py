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
