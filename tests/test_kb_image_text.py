"""KB 图片入库转文字的测试（2026-12-03）。

事故：用户上传两张作业截图问"分析我知识库里的图片"，AI 回答
「图片本身的像素内容不在检索结果里」。根因是 _image_text 只落一张
文件名+尺寸的卡片，图片内容一个字都没有。

这里锁死三件事：
  ① 视觉转写成功 → 入库文本里要有真实内容（不是卡片）
  ② 视觉转写失败 → 必须退回卡片，**不能让上传失败**
  ③ 卡片本身仍然带文件名/尺寸，至少能被"我传的那张图"检索到
"""

import sys

sys.path.insert(0, ".")

import pytest

from kb import image_text as it


@pytest.fixture(autouse=True)
def _clear_cache():
    """缓存按内容哈希跨用例复用，每个用例前清一次，避免互相串结果。"""
    it.clear_cache()
    yield
    it.clear_cache()


# ---------------- describe_image：失败一律 None，绝不抛 ----------------
def test_describe_missing_file_returns_none():
    assert it.describe_image("/nonexistent/a.png") is None


def test_describe_unreadable_file_returns_none(tmp_path):
    """不是图片的文件：返回 None，不能抛。"""
    p = tmp_path / "bad.png"
    p.write_bytes(b"not an image at all")
    assert it.describe_image(str(p)) is None


def test_describe_too_large_returns_none(tmp_path, monkeypatch):
    """超大文件直接跳过转写（送去会顶爆请求体）。"""
    p = tmp_path / "big.png"
    p.write_bytes(b"x" * 1024)
    monkeypatch.setattr(it, "_MAX_BYTES", 10)
    assert it.describe_image(str(p)) is None


def test_describe_swallows_model_exception(tmp_path, monkeypatch):
    """★ 最关键：视觉模型抛异常时也要安静返回 None。"""
    p = tmp_path / "ok.png"
    p.write_bytes(b"x")

    class Boom:
        def invoke(self, *a, **k):
            raise RuntimeError("upstream 500")

    monkeypatch.setattr(it, "_to_data_url", lambda _p: "data:image/png;base64,AA")
    monkeypatch.setattr(it.llm_mod, "get_vision_llm", lambda *a, **k: Boom())
    assert it.describe_image(str(p)) is None


def test_describe_rejects_too_short_output(tmp_path, monkeypatch):
    """模型只回一句"无法识别"时当作没转成，别把垃圾写进库。"""

    class Short:
        def invoke(self, *a, **k):
            class M:
                content = "无法识别"

            return M()

    p = tmp_path / "ok.png"
    p.write_bytes(b"x")
    monkeypatch.setattr(it, "_to_data_url", lambda _p: "data:image/png;base64,AA")
    monkeypatch.setattr(it.llm_mod, "get_vision_llm", lambda *a, **k: Short())
    assert it.describe_image(str(p)) is None


def test_describe_returns_real_content(tmp_path, monkeypatch):
    """转写成功要原样返回正文。"""
    body = (
        "单选题 第2题：关于类中方法的第一个参数 self，下列说法正确的是（）\n"
        "A. 必须命名为 self\nB. 它代表实例对象本身"
    )

    class Good:
        def invoke(self, *a, **k):
            class M:
                content = body

            return M()

    p = tmp_path / "ok.png"
    p.write_bytes(b"x")
    monkeypatch.setattr(it, "_to_data_url", lambda _p: "data:image/png;base64,AA")
    monkeypatch.setattr(it.llm_mod, "get_vision_llm", lambda *a, **k: Good())
    got = it.describe_image(str(p))
    assert got == body


def test_describe_image_caches_by_content_and_mode(tmp_path, monkeypatch):
    """同一份内容重复调用只请求一次视觉模型；image/page 两种模式分开缓存。"""
    calls: list[int] = []

    class Good:
        def invoke(self, *a, **k):
            calls.append(1)

            class M:
                content = "第一章 函数极限：当 x 趋近于 a 时，f(x) 趋近于 L。"

            return M()

    p = tmp_path / "repeat.png"
    p.write_bytes(b"same-image-bytes")
    monkeypatch.setattr(it, "_to_data_url", lambda _p: "data:image/png;base64,AA")
    monkeypatch.setattr(it.llm_mod, "get_vision_llm", lambda *a, **k: Good())

    assert it.describe_image(str(p)) is not None
    assert it.describe_image(str(p)) is not None
    assert len(calls) == 1, "同内容第二次调用没有命中缓存"

    assert it.describe_image(str(p), mode="page") is not None
    assert len(calls) == 2, "page 模式应与 image 模式分开缓存"



# ---------------- _image_text 接线 ----------------
def test_image_text_uses_vision_when_available(tmp_path, monkeypatch):
    """转写成功时，卡片要带上真实内容 —— 这才可能被检索命中。"""
    import kb.rag_core as rc

    p = tmp_path / "作业截图.png"
    p.write_bytes(b"x")
    monkeypatch.setattr(it, "describe_image", lambda _p: "题干：self 代表实例对象本身")
    out = rc._image_text(str(p))
    assert "self 代表实例对象本身" in out
    assert "作业截图.png" in out


def test_image_text_falls_back_when_vision_fails(tmp_path, monkeypatch):
    """转写失败时退回卡片，且**不抛异常**（上传不能因此失败）。"""
    import kb.rag_core as rc

    p = tmp_path / "笔记.png"
    p.write_bytes(b"x")
    monkeypatch.setattr(it, "describe_image", lambda _p: None)
    out = rc._image_text(str(p))
    assert "笔记.png" in out
    assert "图片" in out


def test_image_text_never_raises_on_garbage(tmp_path, monkeypatch):
    """连视觉模块自身都炸了，也只能退回卡片。"""
    import kb.rag_core as rc

    def boom(_p):
        raise RuntimeError("module exploded")

    p = tmp_path / "x.png"
    p.write_bytes(b"x")
    monkeypatch.setattr(it, "describe_image", boom)
    out = rc._image_text(str(p))
    assert "x.png" in out