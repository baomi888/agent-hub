"""守卫测试：扫描版 PDF 入库提示（任务 206）。

背景：线上「公共心理学.pdf」252 页扫描版，前 5 页文字层为空，入库只转写了
前 15 张图的说明（30 chunks）。用户以为整本资料都已入库，问「几十道判断题」
只能答出几道。现在入库结果带 warnings，前端在上传完成后明确提示。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.config as config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="baomi_scan_pdf_")
config.PROJECT_ROOT = os.path.join(_TMP, "proj")
config.PERSIST_DIR = os.path.join(_TMP, "proj", "chroma_db")
config.DATA_DIR = os.path.join(_TMP, "proj", "data")
os.makedirs(config.DATA_DIR, exist_ok=True)

import pytest  # noqa: E402

from core import scheduler as sched  # noqa: E402
from kb import doc_images  # noqa: E402
from service import kb_upload  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, "frontend", "src", rel), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture(autouse=True)
def _isolate():
    d = tempfile.mkdtemp(prefix="case_")
    config.DATA_DIR = d
    sched._READY.clear()
    if hasattr(sched._LOCAL, "conn") and sched._LOCAL.conn:
        try:
            sched._LOCAL.conn.close()
        except Exception:
            pass
        sched._LOCAL.conn = None
    yield
    config.DATA_DIR = os.path.join(_TMP, "proj", "data")
    if hasattr(sched._LOCAL, "conn") and sched._LOCAL.conn:
        try:
            sched._LOCAL.conn.close()
        except Exception:
            pass
        sched._LOCAL.conn = None
    sched._READY.clear()


def _scan_pdf(path: str, pages: int = 8) -> None:
    """无文字层 PDF：每页只有一个灰色矩形，extract_text 为空。"""
    import fitz

    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        page.draw_rect(fitz.Rect(50, 50, 300, 300), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    doc.save(path)
    doc.close()


def _text_pdf(path: str, pages: int = 6) -> None:
    """带正常文字层的 PDF。"""
    import fitz

    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Chapter {i + 1}: cognitive psychology defines memory and attention clearly.",
        )
    doc.save(path)
    doc.close()


def test_scan_pdf_returns_warning(tmp_path):
    p = str(tmp_path / "scan.pdf")
    _scan_pdf(p)
    w = doc_images.pdf_scan_warning(p, "公共心理学.pdf")
    assert w is not None
    assert "扫描版" in w and "公共心理学.pdf" in w
    assert f"最多识别前 {doc_images.MAX_SCAN_PAGES} 页" in w
    assert "内容可能不全" in w
    # 措辞不能像产品故障
    for bad in ("失败", "错误", "损坏"):
        assert bad not in w


def test_text_pdf_has_no_warning(tmp_path):
    p = str(tmp_path / "text.pdf")
    _text_pdf(p)
    assert doc_images.pdf_scan_warning(p, "讲义.pdf") is None


def test_non_pdf_has_no_warning(tmp_path):
    p = tmp_path / "note.txt"
    p.write_text("hello", encoding="utf-8")
    assert doc_images.pdf_scan_warning(str(p), "note.txt") is None


def test_broken_pdf_never_raises(tmp_path):
    p = tmp_path / "broken.pdf"
    p.write_bytes(b"not a pdf at all")
    assert doc_images.pdf_scan_warning(str(p), "broken.pdf") is None


def test_collect_warnings_aggregates(tmp_path):
    scan = str(tmp_path / "scan.pdf")
    _scan_pdf(scan)
    text = str(tmp_path / "text.pdf")
    _text_pdf(text)
    out = kb_upload.collect_warnings([(scan, "扫描件.pdf"), (text, "讲义.pdf")])
    assert len(out) == 1 and "扫描件.pdf" in out[0]


def test_load_warnings_parses_and_survives_bad_data():
    assert kb_upload._load_warnings(None) == []
    assert kb_upload._load_warnings("") == []
    assert kb_upload._load_warnings('["a", "b"]') == ["a", "b"]
    assert kb_upload._load_warnings("not json") == []


def test_get_job_returns_warnings():
    """job 完成时把入库提示带回前端；老库缺 warnings 列也要能自动补上。"""
    kb_upload._ensure_upload_table()
    job_id = "kbup_test_warn"
    with sched._get_conn() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO kb_upload_jobs "
            "(job_id, uid, kb_id, payload, status, chunks, warnings, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'succeeded', 30, ?, 1, 1)",
            (job_id, "u1", "kb1", "{}", json.dumps(["扫描版提示"], ensure_ascii=False)),
        )
    job = kb_upload.get_job(job_id, "u1")
    assert job is not None
    assert job["status"] == "done"
    assert job["warnings"] == ["扫描版提示"]


# ==================== 前端提示接线 ====================


def test_frontend_shows_upload_warnings():
    api = _read("lib/api.ts")
    assert "warnings?: string[]" in api, "UploadJob 类型要带 warnings"
    assert "warnings: job.warnings ?? []" in api, "pollUploadJob 要把 warnings 带出终态"
    page = _read("app/(console)/knowledge/page.tsx")
    assert "result.warnings" in page and "showToast(\"info\", w" in page, (
        "资料库页上传完成后要展示扫描版提示"
    )
    hook = _read("lib/hooks/useKnowledge.ts")
    assert "result.warnings" in hook and "showToast(\"info\", w" in hook, (
        "首页面板上传完成后也要展示扫描版提示"
    )
    # 警告提示要比普通 toast 留更久，否则 2.8 秒看不完
    assert "9000" in page and "9000" in hook
    toast = _read("lib/hooks/useToast.ts")
    assert re.search(r"durationMs\s*=\s*2800", toast), "showToast 要支持自定义时长"
