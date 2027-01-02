"""守卫测试：大 PDF 抽图内存保护（任务 212）。

背景：252 页扫描版 PDF 原先会被 _pdf_images 一次性把所有页的图片字节读进内存，
2G 内存部署机有 OOM 风险。现在 PDF 走流式抽图：候选满 limit 后只计数不读 bytes。
"""

from __future__ import annotations

import io
import sys

sys.path.insert(0, ".")

from PIL import Image, ImageDraw

from kb import doc_images


def _make_image(seed: int) -> Image.Image:
    w, h = 400, 300
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    import random as _r

    _r.seed(seed)
    for i in range(0, w, 7):
        d.line([(i, 0), (i, h)], fill="black")
    for _ in range(w * h // 40):
        x, y = _r.randrange(w), _r.randrange(h)
        d.point((x, y), fill=(_r.randrange(256), _r.randrange(256), _r.randrange(256)))
    d.text((20, 20), f"p{seed}", fill="black")
    return im


def _pdf_with_n_images(tmp_path, n: int, name: str = "many.pdf") -> str:
    import fitz

    doc = fitz.open()
    for i in range(n):
        buf = io.BytesIO()
        _make_image(seed=300 + i).save(buf, format="PNG")
        page = doc.new_page()
        page.insert_image(fitz.Rect(50, 50, 350, 300), stream=buf.getvalue())
    p = str(tmp_path / name)
    doc.save(p)
    doc.close()
    return p


def test_limited_pdf_stops_reading_after_limit(tmp_path, monkeypatch):
    """候选满 limit 后不再读后面的图片字节（否则内存仍随页数增长）。"""
    path = _pdf_with_n_images(tmp_path, 20)
    calls = []
    orig = doc_images._is_usable

    def counted(data: bytes) -> bool:
        calls.append(len(data))
        return orig(data)

    monkeypatch.setattr(doc_images, "_is_usable", counted)
    picked, total, capped = doc_images._pdf_images_limited(path, 3)

    assert len(picked) == 3
    assert total == 20, "总数要数全，超限提示才知道「共 N 张」"
    assert capped is True
    assert len(calls) == 3, f"只该读前 3 张图的字节，实际读了 {len(calls)} 张"


def test_describe_pdf_over_limit_announces(tmp_path, monkeypatch):
    """无文字层的 PDF 按扫描页计数：20 页只识别前 3 页，并明确告诉用户。"""
    path = _pdf_with_n_images(tmp_path, 20)
    monkeypatch.setattr(doc_images, "_describe_bytes", lambda d, **_kw: "说明")
    text = doc_images.describe_document_images(path, limit=3)
    assert "共 20 页" in text
    assert "已识别前 3 页" in text
    assert "其余 17 页" in text
    for bad in ("失败", "错误", "损坏", "无法读取"):
        assert bad not in text


def test_describe_pdf_under_limit_has_no_notice(tmp_path, monkeypatch):
    path = _pdf_with_n_images(tmp_path, 2)
    monkeypatch.setattr(doc_images, "_describe_bytes", lambda d, **_kw: "说明")
    text = doc_images.describe_document_images(path, limit=15)
    assert "共 2 页" in text
    assert "已提取前" not in text and "暂未识别" not in text
