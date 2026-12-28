"""出题带图第二档（2026-12-27）：图片落盘 / kbimg 引用 / 防编造闸门 / 图片端点。

覆盖四条链路：
  1. kb/kb_media.py —— 落盘、复用、路径安全（穿越/分隔符/非法名一律 None）；
  2. kb/doc_images.py —— kb_sources 路径下转写行带 〔kbimg:...〕 标记且图片
     真的落了盘；路径解析不出 kb_id 时行格式与第二档上线前一致；
  3. api/practice_review.py::_strip_fake_images —— 模型编造的 src 被剥光，
     材料里真实存在的标记保留，无材料时全部剥掉；
  4. api/kb.py::get_kb_media —— 库主 200、他人 404（不泄露存在性）、公开库
     放行、非法文件名 404。

不联网、不调真视觉模型（describe_image 用替身）、数据目录落临时盘。
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.config as config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="baomi_kb_media_")
config.PROJECT_ROOT = os.path.join(_TMP, "proj")
config.PERSIST_DIR = os.path.join(_TMP, "proj", "chroma_db")
config.DATA_DIR = os.path.join(_TMP, "proj", "data")
os.makedirs(config.DATA_DIR, exist_ok=True)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

import api.kb as kb_api  # noqa: E402
import api.practice_review as practice_review  # noqa: E402
import kb.doc_images as doc_images  # noqa: E402
import kb.kb_media as kb_media  # noqa: E402
import kb.pipelines as pipelines  # noqa: E402

OWNER = "u_owner"
OTHER = "u_other"
KB = "kbmedia1"

import io as _io

import pytest as _pytest  # noqa: F401


def _png_bytes(width=200, height=150, noise=True):
    """造一张真实 PNG。_is_usable 要求最小边 120px、字节 >2KB（都是线上
    抓过真问题定的门槛），纯色小图过不了 —— 用噪声字节保量。"""
    from PIL import Image

    img = Image.new("RGB", (width, height), (240, 235, 225))
    if noise:
        import random

        rnd = random.Random(42)
        px = img.load()
        for x in range(width):
            for y in range(height):
                px[x, y] = (rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255))
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


PNG_1PX = _png_bytes(noise=False)[:200] if False else bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff03000006000557bfabd40000000049454e44ae426082"
)


# ==================== 1. kb_media 落盘与路径安全 ====================


def test_save_media_roundtrip_and_reuse(tmp_path):
    name1 = kb_media.save_media(KB, PNG_1PX, ".png")
    assert name1 and name1.startswith("img-") and name1.endswith(".png")
    path = os.path.join(kb_media.media_dir(KB), name1)
    assert os.path.isfile(path)
    with open(path, "rb") as f:
        assert f.read() == PNG_1PX
    # 同字节再存 → 同名（hash 命名幂等），不产生第二份
    name2 = kb_media.save_media(KB, PNG_1PX, ".png")
    assert name2 == name1


def test_save_media_rejects_bad_kb_id():
    assert kb_media.save_media("../evil", PNG_1PX) is None
    assert kb_media.save_media(KB, b"") is None


def test_kb_id_from_path():
    sep = os.sep
    p = f"{config.DATA_DIR}{sep}kb_sources{sep}{KB}{sep}abc_def.png"
    assert kb_media.kb_id_from_path(p) == KB
    assert kb_media.kb_id_from_path(f"{config.DATA_DIR}{sep}kb_media{sep}kb2{sep}img-x.png") == "kb2"
    assert kb_media.kb_id_from_path(tempfile.mkdtemp()) is None
    assert kb_media.kb_id_from_path("") is None


def test_resolve_media_security(tmp_path):
    name = kb_media.save_media(KB, PNG_1PX, ".png")
    assert name
    # 合法命中
    resolved = kb_media.resolve_media(OWNER, KB, name)
    assert resolved and resolved[1] == "image/png"
    # 穿越 / 分隔符 / Unicode / 非图片扩展 一律 None
    assert kb_media.resolve_media(OWNER, KB, "..%2Fevil") is None
    assert kb_media.resolve_media(OWNER, KB, "..") is None
    assert kb_media.resolve_media(OWNER, KB, "a/b.png") is None
    assert kb_media.resolve_media(OWNER, KB, "图.png") is None
    assert kb_media.resolve_media(OWNER, KB, "notimage.txt") is None
    assert kb_media.resolve_media(OWNER, KB, "missing.png") is None


def test_resolve_media_falls_back_to_source_original(tmp_path):
    """整文件是图片：原件直引用（kb_sources 下）也能解析出。"""
    import re as _re

    src_dir = pipelines.source_dir(KB)
    os.makedirs(src_dir, exist_ok=True)
    original = _re.sub(r"[^\w.\-]", "_", "受力图.png")
    with open(os.path.join(src_dir, original), "wb") as f:
        f.write(PNG_1PX)
    resolved = kb_media.resolve_media(OWNER, KB, original)
    assert resolved and resolved[1] == "image/png"


# ==================== 2. doc_images 标记行 ====================


def test_describe_document_images_tags_media_when_under_kb_sources(monkeypatch):
    """kb_sources 路径下：每行带 kbimg 标记，且落盘文件真实存在。"""
    monkeypatch.setattr(
        doc_images, "_describe_bytes", lambda data: "一个直角三角形，斜边长 5。"
    )
    src_dir = pipelines.source_dir(KB)
    os.makedirs(src_dir, exist_ok=True)
    docx_path = os.path.join(src_dir, "abc_doc.docx")

    # 造一个最小 docx（zip + word/media/一张图）
    import zipfile

    with zipfile.ZipFile(docx_path, "w") as z:
        z.writestr("[Content_Types].xml", "")
        z.writestr("word/document.xml", "")
        z.writestr("word/media/image1.png", _png_bytes())

    text = doc_images.describe_document_images(docx_path)
    assert "kbimg:" in text and f"kbimg:{KB}:" in text
    # 标记里的文件真的落了盘
    import re as _re

    m = _re.search(r"kbimg:" + KB + r":([A-Za-z0-9._-]+)", text)
    assert m and os.path.isfile(os.path.join(kb_media.media_dir(KB), m.group(1)))


def test_describe_document_images_untagged_without_kb_context(monkeypatch):
    """路径不在 kb_sources 下（旧上传路径/测试临时目录）：行格式与改前一致，无标记。"""
    monkeypatch.setattr(
        doc_images, "_describe_bytes", lambda data: "一个直角三角形，斜边长 5。"
    )
    import zipfile

    tmp_docx = os.path.join(_TMP, "plain.docx")
    with zipfile.ZipFile(tmp_docx, "w") as z:
        z.writestr("[Content_Types].xml", "")
        z.writestr("word/document.xml", "")
        z.writestr("word/media/image1.png", _png_bytes())

    text = doc_images.describe_document_images(tmp_docx)
    assert text and "kbimg:" not in text
    assert "图 1" in text and "一个直角三角形" in text


def test_describe_document_images_empty_for_imageless_doc():
    import zipfile

    tmp_docx = os.path.join(_TMP, "noimg.docx")
    with zipfile.ZipFile(tmp_docx, "w") as z:
        z.writestr("[Content_Types].xml", "")
        z.writestr("word/document.xml", "")
    assert doc_images.describe_document_images(tmp_docx) == ""


# ==================== 3. 防编造闸门 ====================


def _q(images):
    return {"question_id": "q1", "images": images}


def test_strip_fake_images_keeps_only_material_refs():
    part = {
        "introduction": "做下面的题",
        "questions": [
            _q([{"src": f"kbimg:{KB}:img-real.png"}, {"src": "kbimg:kbfake:img-nope.png"}]),
            _q([{"src": "kbimg:kbfake:x.png"}]),
        ],
    }
    material = f"图 1（第 3 页）〔kbimg:{KB}:img-real.png〕：受力示意图。"
    out = practice_review._strip_fake_images(part, material)
    assert [i["src"] for i in out["questions"][0]["images"]] == [f"kbimg:{KB}:img-real.png"]
    # 第二题的编造 src 被剥光，题还在
    assert out["questions"][1]["images"] == []
    assert len(out["questions"]) == 2


def test_strip_fake_images_clears_all_without_material():
    part = {"introduction": "x", "questions": [_q([{"src": f"kbimg:{KB}:a.png"}])]}
    out = practice_review._strip_fake_images(part, "")
    assert out["questions"][0]["images"] == []


def test_strip_fake_images_tolerates_malformed():
    part = {"introduction": "x", "questions": [None, "not-a-dict", {"images": "bad"}]}
    assert practice_review._strip_fake_images(part, "") == part
    # questions 不是列表：原样返回不炸
    assert practice_review._strip_fake_images({"questions": "x"}, "") == {"questions": "x"}


# ==================== 4. 图片访问端点 ====================


def _fake_ownership(monkeypatch, owner_of, is_public):
    monkeypatch.setattr(pipelines, "owner_of", lambda kb_id: owner_of)
    monkeypatch.setattr(pipelines, "is_public", lambda kb_id: is_public)
    monkeypatch.setattr(
        pipelines, "public_meta", lambda kb_id: {"on": True} if is_public else {}
    )


def test_media_endpoint_owner_ok(monkeypatch):
    name = kb_media.save_media(KB, PNG_1PX, ".png")
    assert name
    _fake_ownership(monkeypatch, OWNER, False)
    resp = asyncio.run(kb_api.get_kb_media(KB, name, OWNER))
    assert resp.media_type == "image/png"
    with open(resp.path, "rb") as f:
        assert f.read() == PNG_1PX


def test_media_endpoint_other_user_404(monkeypatch):
    name = kb_media.save_media(KB, PNG_1PX, ".png")
    _fake_ownership(monkeypatch, OWNER, False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(kb_api.get_kb_media(KB, name, OTHER))
    assert exc.value.status_code == 404


def test_media_endpoint_public_kb_allowed(monkeypatch):
    name = kb_media.save_media(KB, PNG_1PX, ".png")
    _fake_ownership(monkeypatch, OWNER, True)
    resp = asyncio.run(kb_api.get_kb_media(KB, name, OTHER))
    assert resp.media_type == "image/png"


def test_media_endpoint_bad_name_404(monkeypatch):
    _fake_ownership(monkeypatch, OWNER, False)
    for bad in ("..", "a/b.png", "notimage.txt", "missing.png"):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(kb_api.get_kb_media(KB, bad, OWNER))
        assert exc.value.status_code == 404
