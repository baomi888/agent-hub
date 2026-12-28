"""出题带图第三档（2026-12-27）：模型生成 SVG 的消毒与接线。

core/svg_safe.py 是整条链路里唯一把模型输出当 HTML 渲染的地方，
这里的负向断言（payload 必须被剥/拒）比正向（合法 SVG 原样）更重要 ——
消毒闸门"绿着放行"比"红着拒绝"危险得多。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import practice_review  # noqa: E402
from core.svg_safe import sanitize_svg  # noqa: E402

# 一段干净的受力图：线框 + 箭头 marker + 中文标注 + fill=none
CLEAN_SVG = (
    '<svg viewBox="0 0 400 240">'
    "<defs>"
    '<marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" '
    'markerHeight="6" orient="auto-start-reverse">'
    '<path d="M2 1L8 5L2 9" fill="none"/>'
    "</marker></defs>"
    '<polygon points="60,200 300,80 300,200"/>'
    '<rect x="150" y="120" width="40" height="24"/>'
    '<line x1="170" y1="132" x2="170" y2="200" marker-end="url(#ah)"/>'
    '<text x="178" y="190">mg</text>'
    "</svg>"
)


# ==================== 正向：合法 SVG 尽量原样 ====================


def test_clean_svg_passes_with_internals_kept():
    out = sanitize_svg(CLEAN_SVG)
    assert out is not None
    assert "url(#ah)" in out  # marker 内部引用保留
    assert 'fill="none"' in out  # 透明填充保留
    assert "mg" in out and "受力" not in out  # 文本内容不动


# ==================== 负向：payload 必须被拒/剥 ====================


def test_script_block_rejected_outright():
    """含 <script> 的输出走快速通道**整段拒绝**（最高危 payload 不做抢救性
    剥离 —— 模型输出里出现 script 就是污染，图没了题还在）。"""
    evil = CLEAN_SVG.replace(
        "<defs>", "<script>alert(document.cookie)</script><defs>"
    )
    assert sanitize_svg(evil) is None


def test_event_handlers_stripped():
    evil = CLEAN_SVG.replace("<rect ", '<rect onload="alert(1)" onerror=alert(2) ')
    out = sanitize_svg(evil)
    assert out is not None and "onload" not in out and "onerror" not in out


def test_javascript_url_rejected_outright():
    evil = CLEAN_SVG.replace("<rect", '<rect href="javascript:alert(1)"')
    assert sanitize_svg(evil) is None
    evil2 = CLEAN_SVG.replace("<rect", '<image xlink:href="data:text/html,<script>"/>')
    assert sanitize_svg(evil2) is None


def test_external_href_stripped_internal_kept():
    evil = CLEAN_SVG.replace(
        '<line x1="170"',
        '<a href="https://evil.example"><line x1="170"',
    )
    # <a> 在危险元素清单里：成对剥除（这里没有闭标签 → 孤立剥）
    out = sanitize_svg(evil)
    assert out is not None and "evil.example" not in out and "<a" not in out.lower()


def test_foreign_object_rejected():
    evil = CLEAN_SVG.replace(
        "</svg>",
        '<foreignObject><body><img src=x onerror=alert(1)></body></foreignObject></svg>',
    )
    out = sanitize_svg(evil)
    assert out is not None and "foreignObject" not in out and "onerror" not in out


def test_unknown_element_rejects_whole_svg():
    # 白名单外的标签 → 整体拒绝（不静默剥离，宁可没图）
    evil = CLEAN_SVG.replace("</svg>", '<myTag x="1"/></svg>')
    assert sanitize_svg(evil) is None


def test_hardcoded_colors_stripped_fill_none_kept():
    colored = CLEAN_SVG.replace("<rect ", '<rect fill="#ff0000" stroke="rgb(0,0,0)" ')
    out = sanitize_svg(colored)
    assert out is not None and "#ff0000" not in out and "rgb(0,0,0)" not in out
    assert 'fill="none"' in out  # 透明不受影响
    assert 'marker-end="url(#ah)"' in out  # 内部引用不受影响


def test_style_color_declarations_stripped():
    colored = CLEAN_SVG.replace("<rect ", "<rect style=\"fill:#333;transform:rotate(5deg)\" ")
    out = sanitize_svg(colored)
    assert out is not None and "#333" not in out
    assert "rotate(5deg)" in out  # 非颜色的 style 保留


def test_non_svg_and_oversize_rejected():
    assert sanitize_svg("") is None
    assert sanitize_svg("画一个受力图") is None
    assert sanitize_svg("<div>not svg</div>") is None
    assert sanitize_svg("<g>x</g>") is None  # 必须以 <svg 开头
    assert sanitize_svg(CLEAN_SVG + "a" * 20001) is None


def test_empty_shell_after_sanitize_rejected():
    assert sanitize_svg("<svg><script>boom</script></svg>") is None


# ==================== 接线：_sanitize_diagrams ====================


def test_sanitize_diagrams_keeps_clean_clears_evil():
    part = {
        "introduction": "x",
        "questions": [
            {"question_id": "q1", "diagram": CLEAN_SVG},
            {"question_id": "q2", "diagram": '<svg><script>alert(1)</script></svg>'},
            {"question_id": "q3"},
        ],
    }
    out = practice_review._sanitize_diagrams(part)
    assert out["questions"][0]["diagram"] == sanitize_svg(CLEAN_SVG)
    assert out["questions"][1]["diagram"] == ""  # 恶意 → 剥字段，题还在
    # 无 diagram 键的题零触碰（不新增键：库里 freeze 的 part 与 SSE 逐键一致）
    assert "diagram" not in out["questions"][2]


def test_sanitize_diagrams_tolerates_malformed_part():
    assert practice_review._sanitize_diagrams({"questions": "x"}) == {"questions": "x"}
    part = {"questions": [None, "bad", {"diagram": 123}]}
    out = practice_review._sanitize_diagrams(part)
    assert out["questions"][2]["diagram"] == ""


# ==================== 题数上限放宽（2026-12-27 线上事故回归） ====================
# 用户实测「出 10 道题」：模型出 10 道 → questions max_length=6 → validate
# 失败 → 重试也 10 道 → 整次出题失败（线上日志 questions...not 10 实锤）。
# 12-27 二次放宽到 50（用户明确要求"想出多少题就出多少题"，50 保留滥用闸）。
# 整组批阅 items 上限与题目上限同步（旧 12 会把大组卡在批阅入口）。


def _draft_with_n_questions(n):
    from core.practice_schema import validate_draft

    def q(i):
        return {
            "question_id": f"q{i}",
            "kind": "single_choice",
            "prompt": f"第 {i} 题题干",
            "options": [
                {"id": "A", "text": "甲"},
                {"id": "B", "text": "乙"},
            ],
            "answers": ["A"],
        }

    return validate_draft(
        {"title": "题组", "introduction": "完成以下练习。", "questions": [q(i) for i in range(1, n + 1)]}
    )


def test_draft_accepts_fifty_questions():
    assert len(_draft_with_n_questions(50).questions) == 50


def test_draft_accepts_hundred_questions():
    assert len(_draft_with_n_questions(100).questions) == 100


def test_draft_rejects_over_hundred_questions():
    import pytest as _pytest
    from pydantic import ValidationError

    with _pytest.raises(ValidationError):
        _draft_with_n_questions(101)


def test_batch_review_accepts_fifty_items():
    from core.practice_schema import validate_batch_review

    payload = {
        "overview": "整组总评。",
        "items": [
            {"question_id": f"q{i}", "verdict": "correct", "feedback": f"第 {i} 题考点讲解。"}
            for i in range(1, 51)
        ],
    }
    review = validate_batch_review(payload, [f"q{i}" for i in range(1, 51)])
    assert len(review.items) == 50
