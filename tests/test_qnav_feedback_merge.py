"""一轮多题题号导航 + 「提交反馈/我的反馈」合并的前端守卫（2026-12-25）。

两个功能都是"看起来在、实际断掉却没人发现"的类型：
  · 题号导航：删掉 Bubble 里一行挂载，解析函数还在，界面上就没了；
  · 反馈合并：把空态改回「去对话页」，新用户又得回主页找那个不起眼的按钮。
所以这里钉**接线与分支**，真正的行为由 CDP 真机走查验收。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

QNAV_TS = SRC / "components" / "chat" / "QuestionNav.tsx"
BUBBLE_TSX = SRC / "components" / "chat" / "Bubble.tsx"
QNAV_CSS = SRC / "app" / "styles" / "question-nav.css"
GLOBALS = SRC / "app" / "globals.css"
CHAT_PY = ROOT / "api" / "chat.py"
MYFB_TSX = SRC / "app" / "(console)" / "my-feedback" / "page.tsx"
FB_CARD = SRC / "components" / "FeedbackCard.tsx"
MYFB_CSS = SRC / "app" / "styles" / "my-feedback.css"


def _read(path: Path) -> str:
    assert path.exists(), f"文件不在了：{path}"
    return path.read_text(encoding="utf-8")


# ==================== 多题题号导航 ====================


def test_qnav_parser_only_accepts_heading_forms():
    src = _read(QNAV_TS)
    assert "export function parseQuestionSections" in src
    # 三类标题形态：# 第 N 题、**第 N 题**、# N. / N、
    for pat in ("Q_HEAD_NUM", "Q_BOLD_NUM", "Q_HEAD_ORD"):
        assert f"const {pat} =" in src, f"题号解析缺少 {pat}"
    # 只有 ≥2 道不同题号才挂载，单题/普通列表不出现
    assert "return out.length >= 2 ? out : []" in src
    assert "if (sections.length < 2) return null" in src
    # 去重：同一题号重复出现不能变成两个 chip
    assert "seen.has(num)" in src and "seen.add(num)" in src


def test_qnav_dom_anchor_matches_rendered_headings():
    """markdown 渲染后 # 和 ** 已被吃掉，DOM 定位必须用无标记正则。"""
    src = _read(QNAV_TS)
    assert "Q_TEXT_NUM" in src and "Q_TEXT_ORD" in src
    assert "querySelectorAll<HTMLElement>(\".md-h\")" in src
    body = src[src.index("function collectTargets") : src.index("interface Props")]
    assert "Q_HEAD_NUM.test(t)" not in body
    assert "Q_TEXT_NUM.test(t)" in body
    assert "dataset.qsec" in src


def test_qnav_wired_in_bubble_without_wrapper():
    bubble = _read(BUBBLE_TSX)
    assert "import QuestionNav, { parseQuestionSections } from \"./QuestionNav\"" in bubble
    assert "<QuestionNav" in bubble
    assert "sections={qSections}" in bubble
    assert "bodyRef={qaBodyRef}" in bubble
    assert "onBeforeJump={() => setBodyOpen(true)}" in bubble
    # 锚点绑在既有 .md-fold 上，不新增 wrapper（流式光标靠 :last-child::after）
    assert "ref={qaBodyRef}" in bubble
    assert "md-fold" in bubble


def test_qnav_style_and_import():
    src = _read(QNAV_TS)
    assert "共识别并解决了 {sections.length} 道题" in src
    # 无障碍名跟阅读方式走：连排是「跳到」，单题是「只看」
    assert "`只看${s.label}` : `跳到${s.label}`" in src
    css = _read(QNAV_CSS)
    assert ".qnav-lead" in css
    assert "var(--r-pill)" in css
    assert ".qnav-chip.is-on" in css
    assert ".md-h.is-q-hit" in css
    # 圆角一律纯令牌，不许带 fallback（历史回归）
    assert re.search(r"border-radius:\s*var\(--r-ctl,\s*", css) is None
    assert "var(--r-ctl)" in css
    assert '@import "./styles/question-nav.css";' in _read(GLOBALS)


def test_vision_prompt_asks_for_numbered_sections():
    chat = _read(CHAT_PY)
    assert "## 第 N 题" in chat
    # 只加在视觉链路，不能混进纯文本主 system prompt
    start = chat.index("vision_system = ")
    end = chat.index("vision_system += data_boundary.clause()", start)
    assert "## 第 N 题" in chat[start:end]


# ==================== 提交反馈与我的反馈合并 ====================


def test_my_feedback_empty_state_has_inline_submit_form():
    src = _read(MYFB_TSX)
    assert "import FeedbackCard from \"@/components/FeedbackCard\"" in src
    assert "count === 0" in src
    # 空态内嵌提交表单，而不是把用户打发回对话页
    empty = src[src.index("count === 0") : src.index(") : (", src.index("count === 0"))]
    assert "<FeedbackCard" in empty
    assert 'page="/my-feedback"' in empty
    assert "showMine={false}" in empty
    assert "去对话页" not in empty
    assert "对话页右下角" not in empty


def test_my_feedback_nonempty_state_can_submit():
    src = _read(MYFB_TSX)
    assert "+ 提一条" in src
    assert "composeOpen" in src
    assert "setComposeOpen(true)" in src
    assert "onSubmitted" in src
    # 有反馈时页面内也应能直接展开提交
    assert "{composeOpen && (" in src
    assert "直接在本页填写" in src


def test_feedback_card_supports_inline_mode():
    src = _read(FB_CARD)
    assert "showMine = true" in src
    assert "onSubmitted," in src
    assert "onSubmitted?.()" in src
    assert "{showMine && mine.length > 0 ?" in src
    # 内嵌模式下不再让用户跳去另一个页面看进度
    assert "{msg.kind === \"ok\" && showMine ?" in src


def test_my_feedback_css_has_compose_styles():
    css = _read(MYFB_CSS)
    for sel in (".mfx-head-r", ".mfx-add", ".mfx-compose-wrap", ".mfx-compose-head"):
        assert sel in css, f"缺少样式 {sel}"
    assert re.search(r"border-radius:\s*var\(--r-ctl,\s*", css) is None
