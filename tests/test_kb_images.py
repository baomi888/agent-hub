"""Retrieved KB images use the same read permission and storage boundary as KB search."""

import base64
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from core import config, doc_extract, kb_images
from kb import image_text, pipelines


def hit(source, text="", **metadata):
    return (SimpleNamespace(metadata={"source": source, **metadata}, page_content=text), 0.8)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(pipelines, "owner_of", lambda _: "owner")
    monkeypatch.setattr(pipelines, "is_public", lambda _: False)
    pipelines.ensure_source_dir("library")

    def save(name, color="green"):
        path = Path(pipelines.source_path("library", name))
        Image.new("RGB", (16, 12), color).save(path, format="PNG")
        return path

    return save


def test_missing_module_is_a_real_image_bridge():
    assert callable(kb_images.images_for_docs)
    assert callable(kb_images.describe_kb_images)
    assert callable(kb_images.describe_text)


@pytest.mark.parametrize("public,uid", [(False, "owner"), (True, "reader")])
def test_owner_and_public_reader_receive_real_image(storage, monkeypatch, public, uid):
    storage("notes.png")
    monkeypatch.setattr(pipelines, "is_public", lambda _: public)
    result = kb_images.images_for_docs(uid, "library", [hit("notes.png")])
    assert len(result) == 1
    header, encoded = result[0].split(",", 1)
    assert header == "data:image/jpeg;base64"
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        assert image.size == (16, 12)


@pytest.mark.parametrize("uid", ["reader", "", None])
def test_private_or_anonymous_access_does_not_read_files_or_call_model(storage, monkeypatch, uid):
    disk = Mock(side_effect=AssertionError("must not inspect disk"))
    vision = Mock(side_effect=AssertionError("must not invoke model"))
    monkeypatch.setattr(pipelines, "source_dir", disk)
    monkeypatch.setattr(image_text, "describe_image", vision)
    assert kb_images.images_for_docs(uid, "library", [hit("notes.png")]) == []
    assert kb_images.describe_kb_images(uid, "library", [hit("notes.png")]) == []
    disk.assert_not_called()
    vision.assert_not_called()


def test_count_deduplicates_image_hits_and_does_not_count_text_mentions():
    docs = [hit("a.PNG"), hit("a.PNG"), hit("notes.txt", "look at image.png")]
    docs += [hit("legacy", "【图片】旧截图（20 KB）"), hit("b.webp"), hit("", "【图片】")]
    assert kb_images.count_kb_image_hits(docs) == 3


def test_duplicate_chunks_and_many_sources_have_bounded_image_and_vision_work(storage, monkeypatch):
    docs = []
    for i in range(10):
        name = f"{i}.png"
        storage(name, (i * 25, 30, 40))
        docs.extend([hit(name), hit(name)])
    vision = Mock(return_value="图片中真实的题干与选项")
    monkeypatch.setattr(image_text, "describe_image", vision)
    assert len(kb_images.images_for_docs("owner", "library", docs)) == kb_images.MAX_IMAGES == 3
    descriptions = kb_images.describe_kb_images("owner", "library", docs)
    assert len(descriptions) == kb_images.MAX_IMAGES
    assert vision.call_count == kb_images.MAX_IMAGES
    rendered = kb_images.describe_text(descriptions)
    assert "0.png" in rendered
    assert "图片中真实的题干与选项" in rendered
    assert "9.png" not in rendered


def test_legacy_collection_name_uses_permissions_for_the_actual_library(storage, monkeypatch):
    storage("notes.png")
    monkeypatch.setattr(pipelines, "owner_of", lambda kb_id: "owner" if kb_id == "library" else None)
    docs = [hit("notes.png")]
    assert len(kb_images.images_for_docs("owner", "kb_library", docs)) == 1
    assert kb_images.images_for_docs("other", "kb_library", docs) == []


def test_identical_decoded_images_are_returned_once(storage):
    storage("a.png")
    storage("b.png")
    docs = [hit("a.png"), hit("b.png")]
    assert len(kb_images.images_for_docs("owner", "library", docs)) == 1


@pytest.mark.parametrize("source", ["../out.png", "..\\out.png", "/out.png", "C:\\out.png", "file:out.png"])
def test_source_paths_are_rejected_before_disk_lookup(storage, monkeypatch, source):
    disk = Mock(side_effect=AssertionError("untrusted source"))
    monkeypatch.setattr(pipelines, "source_path", disk)
    assert kb_images.images_for_docs("owner", "library", [hit(source)]) == []
    disk.assert_not_called()


@pytest.mark.parametrize("kb_id", ["../library", "..\\library", "/library", "C:\\library", ".."])
def test_kb_path_traversal_is_rejected_before_disk_lookup(storage, monkeypatch, kb_id):
    disk = Mock(side_effect=AssertionError("untrusted KB"))
    monkeypatch.setattr(pipelines, "source_dir", disk)
    assert kb_images.images_for_docs("owner", kb_id, [hit("notes.png")]) == []
    disk.assert_not_called()


def test_metadata_source_path_cannot_redirect_the_file(storage, tmp_path):
    storage("notes.png")
    docs = [hit("notes.png", source_path=str(tmp_path / "private.png"))]
    assert len(kb_images.images_for_docs("owner", "library", docs)) == 1


def test_resolved_source_path_outside_kb_is_rejected(storage, tmp_path, monkeypatch):
    outside = tmp_path / "outside.png"
    Image.new("RGB", (8, 8)).save(outside)
    monkeypatch.setattr(pipelines, "source_path", lambda *args: str(outside))
    decoder = Mock()
    monkeypatch.setattr(doc_extract, "image_to_data_url", decoder)
    assert kb_images.images_for_docs("owner", "library", [hit("notes.png")]) == []
    decoder.assert_not_called()


def test_symlink_to_another_file_is_not_decoded(storage, tmp_path, monkeypatch):
    outside = tmp_path / "private.png"
    Image.new("RGB", (8, 8)).save(outside)
    link = Path(pipelines.source_path("library", "linked.png"))
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    decoder = Mock()
    monkeypatch.setattr(doc_extract, "image_to_data_url", decoder)
    assert kb_images.images_for_docs("owner", "library", [hit("linked.png")]) == []
    decoder.assert_not_called()


def test_symlink_marker_is_rejected_even_when_resolution_stays_inside_kb(storage, monkeypatch):
    path = storage("linked.png")
    is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == path or is_symlink(self))
    decoder = Mock()
    monkeypatch.setattr(doc_extract, "image_to_data_url", decoder)
    assert kb_images.images_for_docs("owner", "library", [hit("linked.png")]) == []
    decoder.assert_not_called()


def test_symlink_or_windows_junction_for_entire_kb_is_rejected(storage, tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    Image.new("RGB", (8, 8)).save(private / Path(pipelines.source_path("linked", "notes.png")).name)
    junction = Path(pipelines.source_dir("linked"))
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(private), str(junction))
    else:
        junction.symlink_to(private, target_is_directory=True)
    decoder = Mock()
    monkeypatch.setattr(doc_extract, "image_to_data_url", decoder)
    assert kb_images.images_for_docs("owner", "linked", [hit("notes.png")]) == []
    decoder.assert_not_called()


def test_missing_and_corrupt_images_fail_gracefully(storage, monkeypatch):
    bad = Path(pipelines.source_path("library", "bad.png"))
    bad.write_bytes(b"not a decoded image")
    storage("valid.png")
    docs = [hit("missing.png"), hit("bad.png"), hit("valid.png")]
    assert len(kb_images.images_for_docs("owner", "library", docs)) == 1
    monkeypatch.setattr(image_text, "describe_image", Mock(side_effect=RuntimeError("offline")))
    assert kb_images.describe_kb_images("owner", "library", docs) == []
    assert kb_images.describe_text([]) == ""


def test_description_uses_existing_vision_and_formats_source(storage, monkeypatch):
    path = storage("题目.png")
    vision = Mock(return_value="题目给出长度为三米的绳子，要求计算摆动周期。")
    monkeypatch.setattr(image_text, "describe_image", vision)
    descriptions = kb_images.describe_kb_images("owner", "library", [hit("题目.png")])
    vision.assert_called_once_with(str(path.resolve()))
    assert descriptions == [("题目.png", "题目给出长度为三米的绳子，要求计算摆动周期。")]
    assert "题目.png" in kb_images.describe_text(descriptions)
