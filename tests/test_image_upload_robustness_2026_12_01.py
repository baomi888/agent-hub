"""2026-12-01 两个线上事故的回归测试。

事故 A（用户看到「服务暂时不可用 / 暂时无法完成请求」）：
  用户从手机相册上传的 jpg 在服务端落盘时尾部被截断（实测少 8 字节），
  `doc_extract.load_image_bytes` 里 `except Exception: pass` 把 Pillow 的
  `image file is truncated` 静默吞掉，退回原始字节发给 DeepSeek，上游回
  400 `invalid image / corrupted or truncated`，整轮回答失败。
  修法：截断图先走 LOAD_TRUNCATED_IMAGES 容错解码（实测能救回，且上游接受）；
  真解不开的抛 ImageDecodeError，由 api.chat 跳过或给出"请重新上传"的明确提示。

事故 B（工具守卫 ContextVar 跨 Context 抛 ValueError）：
  ToolNode 在别处 set 了 `tool_guard_state`，外层 guard_scope 的 finally
  用另一个 Context 的 token 去 reset，抛
  `ValueError: <Token ...> was created in a different Context`，打断整条 SSE。
  修法：reset 前判归属（见 core.tool_guard._reset_if_owned）。
"""

import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from core import doc_extract  # noqa: E402


def _make_jpeg(path: str, size=(600, 400), color=(200, 40, 40)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    data = buf.getvalue()
    with open(path, "wb") as f:
        f.write(data)
    return data


def test_truncated_image_is_recovered_not_sent_raw():
    """截断的图必须能救回来（这是线上那张真实的图）。"""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.jpg")
        raw = _make_jpeg(p)
        cut = os.path.join(d, "t_cut.jpg")
        with open(cut, "wb") as f:
            f.write(raw[: len(raw) - 8])  # 少 8 字节，复刻线上情况

        data, mime = doc_extract.load_image_bytes(cut)
        assert data, "截断 8 字节的图应当能容错解码"
        assert mime == "image/jpeg"
        # 救回来的必须是**重新编码过的干净 JPEG**，不是原始坏字节
        assert data[:2] == b"\xff\xd8", "输出应是有效 JPEG 头"
        Image.open(io.BytesIO(data)).load()  # 能完整解码


def test_undecodable_image_raises_typed_error():
    """真不是图片的字节：抛 ImageDecodeError，而不是把垃圾发给上游。"""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "junk.jpg")
        with open(p, "wb") as f:
            f.write(b"not an image" * 50)
        try:
            doc_extract.load_image_bytes(p)
        except doc_extract.ImageDecodeError:
            pass
        else:
            raise AssertionError("垃圾字节应当抛 ImageDecodeError")
        # image_to_data_url 对这类返回 None（调用方据此跳过/提示）
        assert doc_extract.image_to_data_url(p) is None


def test_normal_image_still_works():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "ok.png")
        Image.new("RGB", (300, 200), (10, 200, 10)).save(p, "PNG")
        url = doc_extract.image_to_data_url(p)
        assert url and url.startswith("data:image/jpeg")


def test_any_image_usable_contract():
    """api.chat._any_image_usable 的口径：能解码才算数。"""
    from api import chat

    with tempfile.TemporaryDirectory() as d:
        good = os.path.join(d, "good.png")
        Image.new("RGB", (100, 100), (0, 0, 255)).save(good, "PNG")
        junk = os.path.join(d, "junk.jpg")
        with open(junk, "wb") as f:
            f.write(b"broken")
        raw = _make_jpeg(os.path.join(d, "src.jpg"))
        cut = os.path.join(d, "cut.jpg")
        with open(cut, "wb") as f:
            f.write(raw[: len(raw) - 8])

        # 直接构造 attachments，绕过上传目录校验。
        # ★ 不能用 del 恢复：_resolve_upload_path 是模块级真函数，del 会把它
        #   从 api.chat 永久抹掉，后面同一进程里的 test_upload_attachments_formats
        #   再引用就 AttributeError/NameError（全量里两条红了好几轮）。必须存原件还回去。
        original_resolver = chat._resolve_upload_path
        chat._resolve_upload_path = lambda p: p  # type: ignore[assignment]
        try:
            assert chat._any_image_usable([{"type": "image/png", "path": good}])
            assert chat._any_image_usable([{"type": "image/jpeg", "path": cut}]), "截断但可救的图也应算可用"
            assert not chat._any_image_usable([{"type": "image/jpeg", "path": junk}])
            assert not chat._any_image_usable([])
        finally:
            chat._resolve_upload_path = original_resolver