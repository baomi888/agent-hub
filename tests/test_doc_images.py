"""文档内嵌插图提取的测试（2026-12-03）。

锁死四件事：
  ① docx / pptx / pdf 里的图都能抽出来
  ② 过滤生效（小图标、重复图、极端比例不转）
  ③ 超限 15 张时必须**明确告知**，且措辞不能像报错
  ④ 任何失败都不阻断上传；无图文档输出与改动前逐字节一致
"""

import io
import sys

sys.path.insert(0, ".")

import pytest
from PIL import Image

from kb import doc_images


# ---------------- 造样本工具 ----------------
def _make_image(w=400, h=300, color="white", text="quiz", seed=7):
    """造一张够大的图（超过 120×120 且 >8KB 才不会被过滤）。"""
    im = Image.new("RGB", (w, h), color)
    from PIL import ImageDraw

    d = ImageDraw.Draw(im)
    # 画点内容 + 噪声，让压缩后体积接近真实截图（纯线条的 PNG 会小到 1KB）
    import random as _r

    _r.seed(seed)
    for i in range(0, w, 7):
        d.line([(i, 0), (i, h)], fill="black")
    for _ in range(w * h // 40):
        x, y = _r.randrange(w), _r.randrange(h)
        d.point((x, y), fill=(_r.randrange(256), _r.randrange(256), _r.randrange(256)))
    d.text((20, 20), text, fill="black")
    return im


def _docx_with_images(tmp_path, n_pics=1, name="a.docx"):
    from docx import Document

    p = tmp_path / name
    doc = Document()
    doc.add_paragraph("这是正文文字。")
    for i in range(n_pics):
        buf = io.BytesIO()
        # 每张 seed 不同 —— 否则 20 张完全一样，会被去重成 1 张（那是正确行为）
        _make_image(seed=100 + i).save(buf, format="PNG")
        buf.seek(0)
        doc.add_picture(buf)
    doc.save(str(p))
    return str(p)


def _pptx_with_images(tmp_path, n_pics=1, name="b.pptx"):
    from pptx import Presentation
    from pptx.util import Inches

    p = tmp_path / name
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "标题"
    for _ in range(n_pics):
        buf = io.BytesIO()
        _make_image().save(buf, format="PNG")
        buf.seek(0)
        slide.shapes.add_picture(buf, Inches(1), Inches(1), Inches(3))
    prs.save(str(p))
    return str(p)


def _pdf_with_image(tmp_path, name="c.pdf"):
    p = tmp_path / name
    im = _make_image()
    im.save(str(p), format="PDF")
    return str(p)


@pytest.fixture(autouse=True)
def _stub_vision(monkeypatch):
    """默认把视觉调用替换成固定文本，避免测试打真接口。"""

    def fake(data: bytes, **_kw):
        return "题目：关于 self 的说法正确的是（）"

    monkeypatch.setattr(doc_images, "_describe_bytes", fake)


# ---------------- ① 三种格式都能抽图 ----------------
def test_docx_extracts_images(tmp_path):
    path = _docx_with_images(tmp_path, 1)
    imgs = doc_images.extract_images(path)
    assert len(imgs) >= 1, "docx 里的图没抽出来"


def test_pptx_extracts_images_with_slide_label(tmp_path):
    path = _pptx_with_images(tmp_path, 1)
    imgs = doc_images.extract_images(path)
    assert len(imgs) >= 1, "pptx 里的图没抽出来"
    assert any("幻灯片" in it["label"] for it in imgs), "pptx 没标到第几张幻灯片"


def test_pdf_extracts_images_with_page_label(tmp_path):
    path = _pdf_with_image(tmp_path)
    imgs = doc_images.extract_images(path)
    assert len(imgs) >= 1, "pdf 里的图没抽出来"
    assert any("页" in it["label"] for it in imgs), "pdf 没标到第几页"


def test_describe_returns_illustration_section(tmp_path):
    path = _docx_with_images(tmp_path, 1)
    text = doc_images.describe_document_images(path)
    assert "【文档插图】" in text
    assert "self" in text, "转写内容没进结果"


# ---------------- ② 过滤 ----------------
def test_tiny_icon_is_filtered():
    """100×100 的图（图标级别）不该被转写。"""
    buf = io.BytesIO()
    _make_image(w=100, h=100).save(buf, format="PNG")
    assert doc_images._is_usable(buf.getvalue()) is False


def test_extreme_aspect_is_filtered():
    """400×40 的分隔线不该被转写。"""
    buf = io.BytesIO()
    _make_image(w=400, h=40).save(buf, format="PNG")
    assert doc_images._is_usable(buf.getvalue()) is False


def test_normal_image_is_usable():
    buf = io.BytesIO()
    _make_image().save(buf, format="PNG")
    assert doc_images._is_usable(buf.getvalue()) is True


def test_duplicate_images_counted_once(tmp_path):
    """同一张图在文档里出现多次，只转写一次。

    ★ 为什么用 pptx 而不是 docx（踩过的坑）：
      Word 内部按内容哈希存 media 文件 —— 同一张图插两次，zip 里只有 1 个文件，
      所以"docx 去重测试"实际测的是 Word 的去重，代码里那段去重删掉也照样绿。
      PPT 不同：三页各放同一张图，media 只有 1 份但**抽取时会按页返回 3 条**，
      这才是真正需要我们去重的地方。
    """
    from pptx import Presentation
    from pptx.util import Inches

    import kb.doc_images as dm

    im = _make_image(seed=42)
    buf = io.BytesIO()
    im.save(buf, format="PNG")

    p = tmp_path / "dup.pptx"
    prs = Presentation()
    for _ in range(3):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        buf.seek(0)
        slide.shapes.add_picture(buf, Inches(1), Inches(1), Inches(3))
    prs.save(str(p))

    # 前提断言：确实抽到 3 条（否则这条测试就是假的）
    assert len(dm.extract_images(str(p))) == 3, "样本没造出重复位置，测试无意义"

    called = []
    orig = dm._describe_bytes
    dm._describe_bytes = lambda d: (called.append(1), "说明")[1]
    try:
        dm.describe_document_images(str(p))
    finally:
        dm._describe_bytes = orig
    assert len(called) == 1, f"重复图被转了 {len(called)} 次"


# ---------------- ③ 超限必须明确告知（用户明确要求） ----------------
def test_over_limit_is_announced(tmp_path, monkeypatch):
    """★ 关键：超过 15 张时要写明总数与上限。"""
    path = _docx_with_images(tmp_path, 20, name="many.docx")
    text = doc_images.describe_document_images(path, limit=15)
    assert "共" in text and "20" in text, "没说明文档里一共有多少张图"
    assert "已提取前 15 张" in text, "没说明只提取了前 15 张"


def test_over_limit_wording_is_not_error(tmp_path):
    """★ 措辞不能像报错 —— 用户会以为系统坏了。"""
    path = _docx_with_images(tmp_path, 20, name="many2.docx")
    text = doc_images.describe_document_images(path, limit=15)
    for bad in ("失败", "错误", "损坏", "无法读取"):
        assert bad not in text, f"超限说明里出现了「{bad}」，会被用户当成系统故障"


def test_under_limit_has_no_limit_notice(tmp_path):
    """没超限就不该出现"已提取前 N 张"，避免噪音。"""
    path = _docx_with_images(tmp_path, 2, name="few.docx")
    text = doc_images.describe_document_images(path, limit=15)
    assert "已提取前" not in text
    assert "暂未识别" not in text


# ---------------- ④ 失败不阻断 ----------------
def test_broken_file_returns_empty_not_raise(tmp_path):
    p = tmp_path / "broken.docx"
    p.write_bytes(b"not a zip at all")
    assert doc_images.extract_images(str(p)) == []


def test_vision_failure_does_not_raise(tmp_path, monkeypatch):
    """单张转写失败也不能抛，正文照常。"""
    path = _docx_with_images(tmp_path, 2, name="v.docx")

    def boom(_d):
        raise RuntimeError("upstream 500")

    monkeypatch.setattr(doc_images, "_describe_bytes", boom)
    text = doc_images.describe_document_images(path)
    # 不该抛；要么空串（全失败），要么含占位
    assert isinstance(text, str)


def test_no_image_doc_returns_empty(tmp_path):
    """无图文档必须返回空串 —— 这样 load_document 一个字都不加。"""
    from docx import Document

    p = tmp_path / "plain.docx"
    doc = Document()
    doc.add_paragraph("只有文字，没有图片。")
    doc.save(str(p))
    assert doc_images.describe_document_images(str(p)) == ""


def test_unsupported_ext_returns_empty(tmp_path):
    p = tmp_path / "x.txt"
    p.write_text("hello", encoding="utf-8")
    assert doc_images.describe_document_images(str(p)) == ""