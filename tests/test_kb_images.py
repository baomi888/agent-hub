"""知识库原图回送（core/kb_images.py）的边界测试。

这个模块只做一件事：把检索命中的「图片卡片」还原成视觉模型能吃的 data URL。
它的风险也全在"还原"这一步——还原错了就是把别人的图喂给第三方模型，
或者把任意本地文件读出来。所以下面每一条都配一个负向断言。

约定（AGENTS.md §6）：归属校验失败这条链路用 404 表达，但本模块是"加菜"，
不可读时**静默返回空**，由调用方（api/chat.py）决定要不要提示用户。
"""

from __future__ import annotations

import base64
import io
import os
import sys

import pytest
from langchain_core.documents import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import kb_images  # noqa: E402
from kb import pipelines  # noqa: E402

UID = "u-owner"
OTHER = "u-other"
KB = "kb_test_1234"


def _png_bytes(color=(200, 30, 30)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def kb_env(monkeypatch):
    """把知识库 source 目录与归属表都指到**临时目录**。

    ★ 不用 pytest 的 tmp_path：DSH 沙箱里 os.scandir/listdir 那些目录会
      WinError 5（pytest 的 cleanup 阶段直接崩）。这里自己 mkdtemp，
      用完不删也只会落在系统临时区，不影响仓库。
    ★ 必须 monkeypatch 而不是改真实 data/：真实目录里是线上用户的资料，
      测试往里写一个字节都是污染。config.DATA_DIR 也要一起换，
      source_dir() 是从它拼出来的。
    """
    import uuid

    # ★ 不用系统临时目录（AppData\Local\Temp 在此沙箱连 makedirs 都 WinError 5）。
    # ★ 也不能用 mkdtemp 再往里建子目录：这个沙箱**只允许在已存在的目录下建单层**，
    #   "临时目录/kb_sources" 这种第二层会被拒。所以直接把临时根做成
    #   .verify_shots/kbtest_<uuid>，让 source_dir 只追加一层。
    base = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".verify_shots"
    )
    tmp = os.path.join(base, "kbtest_" + uuid.uuid4().hex[:8])
    os.makedirs(tmp)
    monkeypatch.setattr(pipelines.config, "DATA_DIR", tmp)

    owners = {KB: UID, "kb_public_1": UID}
    publics = {"kb_public_1": {"on": True}}
    monkeypatch.setattr(pipelines, "_KB_OWNERS", owners, raising=False)
    monkeypatch.setattr(pipelines, "_KB_PUBLIC", publics, raising=False)
    monkeypatch.setattr(pipelines, "owner_of", lambda k: owners.get(k))
    monkeypatch.setattr(pipelines, "is_public", lambda k: k in publics)
    # 归属表有 mtime 缓存，测试里直接换掉读盘函数，避免读到真实 data/ 下的 json
    monkeypatch.setattr(pipelines, "_reload_owners_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(pipelines, "_reload_public_if_changed", lambda: None, raising=False)

    pipelines.ensure_source_dir(KB)
    pipelines.ensure_source_dir("kb_public_1")
    from pathlib import Path

    return Path(tmp)


def _put_image(name: str, kb_id: str = KB, data: bytes | None = None) -> str:
    """按入库时的真实路径规则落一张图，返回库内文件名。"""
    path = pipelines.source_path(kb_id, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if data is not None else _png_bytes())
    return name


def _img_doc(name: str, kb_id: str = KB) -> tuple[Document, float]:
    return (
        Document(page_content=f"【图片】{name}\n这是一张图片资料", metadata={"source": name, "image": True}),
        0.2,
    )


# ==================== 正向：能取回来 ====================


def test_owner_gets_image(kb_env):
    name = _put_image("第三章.png")
    urls = kb_images.images_for_docs(UID, KB, [_img_doc(name)])
    assert len(urls) == 1
    assert urls[0].startswith("data:image/jpeg;base64,")
    # 解回来必须是张真图，不是把原字节换个壳
    raw = base64.b64decode(urls[0].split(",", 1)[1])
    from PIL import Image

    assert Image.open(io.BytesIO(raw)).size == (60, 40)


def test_public_kb_image_readable_by_others(kb_env):
    """公开库的图默认可读——否则公开库里的图永远答不出，与"只读检索"语义相悖。"""
    name = _put_image("公开图.png", kb_id="kb_public_1")
    urls = kb_images.images_for_docs(OTHER, "kb_public_1", [_img_doc(name, "kb_public_1")])
    assert len(urls) == 1


def test_legacy_card_without_image_flag(kb_env):
    """老库的卡片没有 image 字段，靠扩展名也要认得出来。"""
    name = _put_image("老图.jpg")
    doc = Document(page_content="【图片】老图.jpg", metadata={"source": name})
    assert len(kb_images.images_for_docs(UID, KB, [(doc, 0.1)])) == 1


# ==================== 负向：不该给的一张都不能给 ====================


def test_other_user_gets_nothing_from_private_kb(kb_env):
    """★ 核心安全断言：别人的私有库，一张都不返回。"""
    name = _put_image("私有.png")
    assert kb_images.images_for_docs(OTHER, KB, [_img_doc(name)]) == []


def test_unknown_or_ownerless_kb_denied(kb_env):
    assert kb_images.images_for_docs(UID, "kb_not_exist", []) == []
    assert kb_images.images_for_docs(UID, "", []) == []


def test_path_traversal_rejected(kb_env):
    """文件名里带 .. / 分隔符 / 绝对路径，一律拒绝。"""
    # kb_env 就是本次的临时根；在库目录**外面**放一个真实存在的敏感文件，
    # 然后尝试从库内"读到"它。
    secret = kb_env / "secret.png"
    secret.write_bytes(_png_bytes((0, 0, 0)))
    rel = os.path.relpath(str(secret), pipelines.source_dir(KB))

    for evil in (rel, "../secret.png", str(secret), "a/../../secret.png", "..", "."):
        doc = Document(page_content="x", metadata={"source": evil, "image": True})
        assert kb_images.images_for_docs(UID, KB, [(doc, 0.1)]) == [], f"穿越未被拦截: {evil}"


def test_missing_file_skipped_not_raised(kb_env):
    """库里记录还在、磁盘文件被清理了：跳过，不抛异常。"""
    doc = Document(page_content="x", metadata={"source": "已删除.png", "image": True})
    assert kb_images.images_for_docs(UID, KB, [(doc, 0.1)]) == []


def test_corrupt_image_skipped(kb_env):
    """文件在但解不开：跳过这张，不让整轮失败。"""
    name = _put_image("坏图.png", data=b"\x89PNG\r\n\x1a\n" + b"not-a-real-png" * 20)
    assert kb_images.images_for_docs(UID, KB, [_img_doc(name)]) == []


def test_limit_caps_number_of_images(kb_env):
    """★ 上限：20 张命中只回送 3 张，防 token 账单失控。"""
    docs = []
    for i in range(20):
        name = _put_image(f"p{i}.png", data=_png_bytes((i * 10, 20, 30)))
        docs.append(_img_doc(name))
    urls = kb_images.images_for_docs(UID, KB, docs)
    assert len(urls) == kb_images.MAX_IMAGES == 3


def test_limit_zero(kb_env):
    name = _put_image("x.png")
    assert kb_images.images_for_docs(UID, KB, [_img_doc(name)], limit=0) == []


# ==================== 前缀不一致（2026-12-03 线上探针抓到的真 bug） ====================
# 线上事实：Chroma collection 叫 `kb_1b83f9ad4d55`，但 data/kb_sources/ 下的目录
# 是 `1b83f9ad4d55`（裸 id，没有 kb_ 前缀）。api/chat.py 传进 images_for_docs 的是
# **collection 名**，于是 source_dir() 拼出 kb_sources/kb_xxx/ —— 这个目录不存在，
# 取图静默全失败。
#
# 单测当初用裸 id 造环境，所以这条一开始没测出来，是线上探针发现的。
# 下面两条把"两种 id 都能取到图"钉死，并保留穿越拦截的负向断言。

PREFIXED = "kb_" + KB  # collection 名：kb_kb_test_1234


def test_prefixed_collection_id_resolves(kb_env, monkeypatch):
    """传入带 kb_ 前缀的 collection 名，也要能取到图（线上真实形态）。"""
    # 磁盘目录用**裸 id**（真实布局）
    name = _put_image("前缀图.png", kb_id=KB)
    # 归属表按 collection 名登记（真实布局：owner_of 认的是 collection 名）。
    # ★ _KB_OWNERS 是 dict、_KB_PUBLIC 是 set —— 这里分别用 setitem / add，
    #   两者混用会 AttributeError（第一次写就踩了）。
    monkeypatch.setitem(pipelines._KB_OWNERS, PREFIXED, UID)
    pipelines._KB_PUBLIC[PREFIXED] = {"on": True}

    urls = kb_images.images_for_docs(UID, PREFIXED, [_img_doc(name)])
    assert len(urls) == 1, "带 kb_ 前缀的 collection 名必须能反算到裸 id 的目录"
    assert urls[0].startswith("data:image/jpeg;base64,")


def test_prefixed_id_still_blocks_traversal(kb_env, monkeypatch):
    """加了前缀回退之后，穿越拦截不能失效。"""
    _put_image("正常.png", kb_id=KB)
    monkeypatch.setitem(pipelines._KB_OWNERS, PREFIXED, UID)
    pipelines._KB_PUBLIC[PREFIXED] = {"on": True}

    secret = kb_env / "secret2.png"
    secret.write_bytes(_png_bytes((0, 0, 0)))

    for evil in ("../secret2.png", str(secret), "a/../../secret2.png"):
        doc = Document(page_content="x", metadata={"source": evil, "image": True})
        assert kb_images.images_for_docs(UID, PREFIXED, [(doc, 0.1)]) == [], f"穿越未拦截: {evil}"


def test_non_image_docs_ignored(kb_env):
    """文本片段不该被当成图片取回来。"""
    doc = Document(page_content="矩阵的秩...", metadata={"source": "线代.pdf"})
    assert kb_images.images_for_docs(UID, KB, [(doc, 0.3)]) == []


def test_same_image_not_duplicated(kb_env):
    """同一张图被切成多个片段命中时，模型只该看到一份。"""
    name = _put_image("重复.png")
    docs = [_img_doc(name) for _ in range(5)]
    assert len(kb_images.images_for_docs(UID, KB, docs)) == 1


def test_empty_and_broken_inputs(kb_env):
    assert kb_images.images_for_docs(UID, KB, []) == []
    assert kb_images.images_for_docs(UID, KB, None) == []
    # 检索结果结构不对（不是 (doc, score) 元组）也不能炸
    assert kb_images.images_for_docs(UID, KB, ["garbage"]) == []


def test_count_kb_image_hits(kb_env):
    """统计函数：给指标用，能分清"没命中图片"和"命中但取不到"。"""
    name = _put_image("a.png")
    docs = [_img_doc(name), (Document(page_content="t", metadata={"source": "x.pdf"}), 0.4)]
    assert kb_images.count_kb_image_hits(docs) == 1
    assert kb_images.count_kb_image_hits(None) == 0