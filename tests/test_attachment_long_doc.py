"""守卫测试：聊天附件长文档不再被小上限截断（任务 213）。

背景：用户传 100 道判断题的复习资料，单文件 12000 字 / PDF 30 页的上限把内容
截掉大半，模型只能看到前面几道。现在上限放宽到单文件 3 万字、整次 6 万字、
PDF 前 80 页；真超限时文本里明确告知模型要如实告诉用户。
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from core import doc_extract


def _long_text(n_questions: int) -> str:
    """模拟 100 道判断题：每道题干 + 答案 + 解析。"""
    lines = []
    for i in range(1, n_questions + 1):
        lines.append(
            f"{i}. 第{i}题：关于认知心理学中注意与记忆关系的说法是否正确？（×）\n"
            f"解析：注意是记忆编码的前提，第{i}题的表述把二者关系说反了，"
            f"正确说法见教材第{i}章第二节。记忆分为感觉记忆、短时记忆和长时记忆三个阶段，"
            f"复述是短时记忆进入长时记忆的必要条件，编码方式直接影响保持时间的长短。"
        )
    return "\n".join(lines)


def test_limits_are_raised():
    assert doc_extract.MAX_FILE_TEXT_CHARS >= 30000
    assert doc_extract.MAX_TOTAL_TEXT_CHARS >= 60000
    assert doc_extract.MAX_PDF_PAGES >= 80


def test_100_question_doc_reads_in_full(tmp_path):
    """100 道判断题（约 1.5 万字）必须完整读出，不触发截断。"""
    p = tmp_path / "判断题100道.txt"
    body = _long_text(100)
    p.write_text(body, encoding="utf-8")
    assert len(body) > 12000, "样本必须超过旧的 1.2 万字上限才有意义"

    res = doc_extract.extract_attachments(
        [{"filename": p.name, "path": str(p), "type": "text/plain"}],
        resolver=lambda x: x,
    )
    fc = res.files[0]
    assert fc.truncated is False
    assert "第100题" in fc.text
    assert "单文件上限" not in fc.text


def test_over_limit_truncates_and_tells_model_to_disclose(tmp_path):
    p = tmp_path / "huge.txt"
    p.write_text("啊" * (doc_extract.MAX_FILE_TEXT_CHARS + 1000), encoding="utf-8")
    res = doc_extract.extract_attachments(
        [{"filename": p.name, "path": str(p), "type": "text/plain"}],
        resolver=lambda x: x,
    )
    fc = res.files[0]
    assert fc.truncated is True
    assert "单文件上限" in fc.text

    prompt = doc_extract.format_text_for_prompt(res)
    assert "只读取了前面部分" in prompt
    assert "如实告知用户" in prompt, "截断时必须要求模型向用户说明，不能默默少读"


def test_pdf_page_limit_marks_truncated(tmp_path, monkeypatch):
    """PDF 页数超过上限也要标记截断（以前只看字数，页数超了不提示）。"""
    import fitz

    doc = fitz.open()
    for i in range(5):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} content about memory and attention.")
    p = tmp_path / "long.pdf"
    doc.save(str(p))
    doc.close()

    monkeypatch.setattr(doc_extract, "MAX_PDF_PAGES", 3)
    res = doc_extract.extract_attachments(
        [{"filename": p.name, "path": str(p), "type": "application/pdf"}],
        resolver=lambda x: x,
    )
    fc = res.files[0]
    assert fc.truncated is True, "超过 PDF 页数上限必须标记截断"
    prompt = doc_extract.format_text_for_prompt(res)
    assert "只读取了前面部分" in prompt
