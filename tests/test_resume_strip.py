"""首屏「继续上次」的三条不变量。

为什么值得单独守：这块内容**没有历史会话时必须整块不渲染**，而"最容易
被当成历史会话"的那一条，恰恰叫「新对话」—— 后端建会话时 title 默认就是
它（api/sessions.py:26），不是空串。于是"只判空"的写法会显示成
「继续上次 · 新对话 · 刚刚」，等于什么都没说，而且**不会报任何错**。

真实踩过：第一版按 `title.trim()` 过滤，本地截图里那一行就是「新对话」。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 2026-11-18 合并外壳：对话页搬进 (console) 路由组，URL 仍是 /
PAGE = ROOT / "frontend/src/app/(console)/page.tsx"
AREA = ROOT / "frontend/src/components/ChatArea.tsx"
STRIP = ROOT / "frontend/src/components/chat/StudyHome.tsx"
SEDIMENT = ROOT / "core/sediment_store.py"


def _py_placeholders() -> set[str]:
    """后端沉淀模块里那串占位名（与建会话默认标题同一套口径）"""
    src = SEDIMENT.read_text(encoding="utf-8")
    m = re.search(r'title not in \(([^)]+)\)', src)
    assert m, "core/sediment_store.py 里找不到占位名元组"
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def _ts_placeholders() -> set[str]:
    """首页里那份常量数组"""
    src = STRIP.read_text(encoding="utf-8")
    m = re.search(r"const PLACEHOLDER = \[([^\]]+)\]", src)
    assert m, "StudyHome.tsx 里找不到 PLACEHOLDER 常量"
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def test_placeholder_titles_match_between_frontend_and_backend():
    """占位名两边必须**逐字相等**。

    单边改动会静默失效：后端把默认名改成「未命名」而前端还排「新对话」，
    首页会把每个刚建的会话当成"上次聊的"；反过来前端漏一个，那条会话
    就永远排在候选第一位，真正的上一次永远出不来。
    """
    py, ts = _py_placeholders(), _ts_placeholders()
    assert py == ts, f"占位名不一致：后端 {sorted(py)} / 前端 {sorted(ts)}"
    # 「新对话」必须在里面 —— 它是后端的真实默认值，去掉这条守卫就失效了
    assert "新对话" in py


def test_empty_home_does_not_offer_placeholder_sessions():
    home = STRIP.read_text(encoding="utf-8")
    assert "!PLACEHOLDER.includes(s.title.trim())" in home
    assert 'recent.length ? "继续学习" : "开始学习"' in home
    assert "confirmed?.ids.includes(s.id)" in home and 'm.role === "user"' in home
    assert "!recent.length&&" in home and "从第一份课件开始" in home


def test_home_resumes_the_selected_conversation():
    page = PAGE.read_text(encoding="utf-8")
    area = AREA.read_text(encoding="utf-8")
    home = STRIP.read_text(encoding="utf-8")
    assert "onResumeSession={(sid) => void selectSession(sid)}" in page
    assert "<StudyHome" in area and "resume={onResumeSession}" in area
    assert "p.resume?.(s.id)" in home
    assert "selectSession(sessions[0].id)" not in (
        ROOT / "frontend/src/lib/hooks/useSessions.ts"
    ).read_text(encoding="utf-8")


def test_tools_and_attachments_stay_inside_study_home():
    area = AREA.read_text(encoding="utf-8")
    assert 'className="welcome"' not in area
    assert "expanded ? dock : fields" in area
    home = STRIP.read_text(encoding="utf-8")
    assert "{p.capabilities}" in home and "zs-recent" in home and "<Agenda" in home
