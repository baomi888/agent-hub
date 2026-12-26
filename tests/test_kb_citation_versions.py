"""引用预览只能打开原件的对应版本。"""

import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from api import kb as kb_api
from kb import anchors, pipelines, rag_core
from service.kb_citations import verified_copy


@pytest.fixture
def original(tmp_path, monkeypatch):
    path = tmp_path / "讲义.txt"
    path.write_bytes("甲版内容".encode())
    monkeypatch.setattr(pipelines, "owner_of", lambda kid: "owner")
    monkeypatch.setattr(pipelines, "get_file_names", lambda uid, kid: [path.name])
    monkeypatch.setattr(pipelines, "get_or_create", lambda uid, kid: object())
    monkeypatch.setattr(pipelines, "source_path", lambda kid, name: str(path))
    return path


def preview(path, version, uid="owner"):
    return asyncio.run(kb_api.get_file_content("kb", path.name, uid, version=version))


def test_citation_rejects_same_name_changed_content(original):
    docs = rag_core.load_document(str(original), original.name)
    chunk = rag_core.split_documents(docs, 100, 10)[0]
    card = rag_core.RagPipeline.build_sources([(chunk, 0.1)])[0]
    version = card["original_digest"]
    assert version == anchors.original_digest(str(original))
    assert preview(original, version)["content"] == "甲版内容"
    original.write_bytes("乙版内容".encode())
    with pytest.raises(HTTPException) as conflict:
        preview(original, version)
    assert conflict.value.status_code == 409
    assert preview(original, anchors.original_digest(str(original)))["content"] == "乙版内容"


def test_citation_checks_permissions_and_registration_first(original, monkeypatch):
    version = anchors.original_digest(str(original))
    with pytest.raises(HTTPException) as denied:
        preview(original, version, "other")
    assert denied.value.status_code == 404
    with pytest.raises(HTTPException) as invalid:
        preview(original, "invalid")
    assert invalid.value.status_code == 400
    monkeypatch.setattr(pipelines, "get_file_names", lambda uid, kid: [])
    with pytest.raises(HTTPException) as unlisted:
        preview(original, version)
    assert unlisted.value.status_code == 404


def test_snapshot_cannot_follow_replaced_file(original):
    version = anchors.original_digest(str(original))
    folder, snapshot = verified_copy(original, version)
    with folder:
        original.write_bytes(b"new")
        assert snapshot.read_bytes() == "甲版内容".encode()
    assert not snapshot.exists()
    original.unlink()
    with pytest.raises(HTTPException) as missing:
        preview(original, version)
    assert missing.value.status_code == 404


def test_download_snapshot_cleanup(original):
    version = anchors.original_digest(str(original))
    response = kb_api.private_original("kb", original.name, "download", "owner", version)
    try:
        original.write_bytes(b"new")
        assert Path(response.path).read_bytes() == "甲版内容".encode()
    finally:
        asyncio.run(response.background())
    assert not Path(response.path).exists()
    with pytest.raises(HTTPException) as conflict:
        kb_api.private_original("kb", original.name, "info", "owner", version)
    assert conflict.value.status_code == 409
