from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import kb
from core import config
from service import kb_preview


def test_private_original(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(kb.pipelines, "owner_of", lambda key: "alice")
    monkeypatch.setattr(kb.pipelines, "get_file_names", lambda uid, key: ["课件.pdf", "未留档.docx"])
    monkeypatch.delenv("KB_PREVIEW_SOFFICE", raising=False)
    path = tmp_path / "kb_sources" / "demo"
    path.mkdir(parents=True)
    data = b"%PDF-1.5"
    for name in ("课件.pdf", "隐藏.pdf"):
        with open(kb.pipelines.source_path("demo", name), "wb") as f:
            f.write(data)
    app = FastAPI()
    app.include_router(kb.router)
    app.dependency_overrides[kb.get_current_user] = lambda: "alice"
    cli = TestClient(app)
    url = "/demo/original?name=课件.pdf"
    res = cli.get(url)
    assert res.content == data and "attachment" in res.headers["content-disposition"]
    assert cli.get(url + "&view=inline").headers["content-type"] == "application/pdf"
    assert cli.get(url + "&view=print").status_code == 400
    for name in ("隐藏.pdf", "未留档.docx", "../课件.pdf"):
        assert cli.get("/demo/original", params={"name": name}).status_code == 404
    app.dependency_overrides[kb.get_current_user] = lambda: "bob"
    for view in ("info", "download", "inline", "print"):
        assert cli.get(url + "&view=" + view).status_code == 404


def test_cache_trim(tmp_path, monkeypatch):
    monkeypatch.setattr(kb_preview, "LIMIT", 10)
    for i in range(3):
        (tmp_path / f"{i}.pdf").write_bytes(b"123456")
    kb_preview._trim(tmp_path)
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    monkeypatch.setattr(kb_preview, "TTL", -1)
    kb_preview._trim(tmp_path)
    assert not list(tmp_path.glob("*.pdf"))

def test_conversion_limits(tmp_path, monkeypatch):
    import shutil

    import pytest
    from fastapi import HTTPException

    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KB_PREVIEW_SOFFICE", "must-not-run")
    path = tmp_path / "demo.pptx"
    path.write_bytes(b"test")
    monkeypatch.setattr(kb_preview, "MAX_SOURCE", 3)
    with pytest.raises(HTTPException) as exc:
        kb_preview.office_pdf("alice", "demo", path)
    assert exc.value.status_code == 413
    monkeypatch.setattr(kb_preview, "MAX_SOURCE", 4)
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage._replace(free=0))
    with pytest.raises(HTTPException) as exc:
        kb_preview.office_pdf("alice", "demo", path)
    assert exc.value.status_code == 503 and "空间不足" in exc.value.detail


def test_storage_ownership_quota_and_archive(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    import pytest
    from fastapi import HTTPException

    from service import kb_objects, kb_storage

    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(kb.pipelines, "owner_of", lambda _: "alice")
    monkeypatch.setattr(kb.pipelines, "owned_kb_ids", lambda _: {"demo"})
    monkeypatch.setattr(kb.pipelines, "get_file_names", lambda *_: ["a.pdf"])
    monkeypatch.setattr(kb_storage.quota, "_is_admin", lambda _: False)
    monkeypatch.setattr(kb_storage.quota, "_vip_ok", lambda _: False)
    monkeypatch.setattr(kb_storage, "MB", 1)
    monkeypatch.setenv("KB_S3_BUCKET", "fake")
    kb.pipelines.ensure_source_dir("demo")
    data = b"x" * 50
    for name in ("a.pdf", "b.pdf"):
        kb_storage.import_bytes("alice", "demo", name, data)
    src = Path(kb.pipelines.source_path("demo", "a.pdf"))
    other = Path(kb.pipelines.source_path("demo", "b.pdf"))
    assert os.path.samefile(src, other)
    assert kb_storage.storage("alice") == {"used": 100, "limit": 100}
    for name, status in (("a.pdf", 409), ("c.pdf", 413)):
        with pytest.raises(HTTPException) as e:
            kb_storage.import_bytes("alice", "demo", name, b"new")
        assert e.value.status_code == status
    assert src.read_bytes() == data

    class Fake:
        def upload_fileobj(self, stream, bucket, key):
            self.value = stream.read()
            self.key = key

        def download_file(self, bucket, key, dest):
            assert key == self.key
            Path(dest).write_bytes(self.value)

    fake = Fake()
    with pytest.raises(FileNotFoundError):
        kb_objects.sync("bob", "demo", "a.pdf", store=fake)
    digest = kb_objects.sync("alice", "demo", "a.pdf", store=fake)
    src.unlink()
    assert other.read_bytes() == data
    fake.value = b"bad"
    with pytest.raises(ValueError):
        kb_objects.sync("alice", "demo", "a.pdf", restore_digest=digest, store=fake)
    assert not src.exists()
    fake.value = data
    kb_objects.sync("alice", "demo", "a.pdf", restore_digest=digest, store=fake)
    assert src.read_bytes() == data
