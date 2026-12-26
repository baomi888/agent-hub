"""ima 式引用前端接线守卫（2026-12-26 P1-P3）。

后端把页码送到 sources 事件只是半截路——最后一厘米在前端：
  角标点击 → (page, 原文) → FilePreviewModal → OriginalReader 落页 + 荧光标注。
这一整条链任何一环断了都会"绿着守空气"（字段在类型里存在但没人传），
所以每一段都要有正向断言；同时钉住「按页提问」改名不回退。
"""

from __future__ import annotations

from pathlib import Path

FRONT = Path(__file__).resolve().parent.parent / "frontend" / "src"

READER = FRONT / "components" / "OriginalReader.tsx"
MODAL = FRONT / "components" / "FilePreviewModal.tsx"
CHAT = FRONT / "components" / "ChatArea.tsx"
BUBBLE = FRONT / "components" / "chat" / "Bubble.tsx"
QUOTE = FRONT / "lib" / "quoteMatch.ts"
CSS = FRONT / "components" / "original-reader.css"


def test_original_reader_supports_initial_page_and_highlight():
    src = READER.read_text(encoding="utf-8")
    assert "initialPage" in src and "highlight" in src, "OriginalReader 必须接 initialPage/highlight 两个 prop"
    # 跳页要夹到实际页数范围内，且只在首次打开生效一次
    assert "didInitPage" in src and "doc.numPages" in src
    # 荧光标注：画布上叠 .zr-hl，坐标来自 getTextContent 文字层
    assert "zr-hl" in src and "getTextContent" in src and "convertToViewportPoint" in src
    # 文字层抽不到（扫描版 PDF）必须静默降级，不能把渲染打断
    assert "catch { /* 文字层抽不到就只跳页 */ }" in src


def test_original_reader_loose_match_for_cross_page_chunk():
    """docx/pptx 的 500 字片段常横跨两页：整段 needle 在任何单页都不连续，
    必须逐级试头部/尾部截断（落地页是 P4 用头或尾锚点选的，必含其一），
    否则荧光全灭（2026-12-26 docx 场景 hlCount=0 实测踩过）。"""
    src = READER.read_text(encoding="utf-8")
    assert "findMatchRangeLoose" in src, "必须有宽松匹配（截断重试）函数"
    # 渲染高亮和邻页追高亮两处都要用宽松版
    assert src.count("findMatchRangeLoose(") >= 2
    # 头尾两端都要试（locate_page 是 head/tail 取 max，落地页可能只含尾部）
    assert "needle.slice(0, L)" in src and "needle.slice(-L)" in src


def test_original_reader_no_print_word_left():
    src = READER.read_text(encoding="utf-8")
    assert "打印版" not in src, "「打印版」改名「按页提问」后不允许残留旧文案"


def test_file_preview_modal_passes_page_and_highlight():
    src = MODAL.read_text(encoding="utf-8")
    assert "initialPage" in src and "highlightText" in src, "弹层必须把页码/原文透传给阅读器"
    # props 要真正传到 OriginalReader 上，而不是只在类型里存在
    assert "initialPage={initialPage}" in src and "highlight={highlightText}" in src
    # key 必须带上页码/高亮：同文件不同引用要重挂阅读器，否则停留旧页
    assert "initialPage||" in src
    assert "getFileContent(kbId, name, version)" in src
    assert "&version=${encodeURIComponent(version)}" in src
    assert "props.name,props.version" in src
    assert "按页提问" in src, "docx tab 名改为「按页提问」"
    assert "打印版" not in src, "「打印版」不允许残留"


def test_chat_area_state_carries_page_and_text():
    src = CHAT.read_text(encoding="utf-8")
    assert "PreviewTarget" in src, "previewFile 状态必须带页码与原文，不能再是裸文件名"
    assert "initialPage={previewFile.page}" in src
    assert "highlightText={previewFile.text}" in src
    assert "version={previewFile.version}" in src
    assert "page: page ?? null" in src, "openPreviewFile 必须接收并保存页码"


def test_bubble_passes_ref_page_and_quote():
    src = BUBBLE.read_text(encoding="utf-8")
    assert "quoteForRef" in src, "角标点击必须走摘句匹配"
    assert src.count("onPreviewFile(fileSource, refPage, hlText, live?.original_digest)") == 2
    # 摘句匹配不上必须降级为整段片段（?? full），不能传空
    assert "?? full" in src
    # 历史消息没有 sources 帧：页码要从落库 refs 文本的「 第N页」里兜出来
    assert "histPage" in src and "第(\\d+)页" in src, "历史消息必须能从 refs 文本兜出页码"
    assert "r.preview || null" in src, "历史消息高亮文本兜底用 60 字预览"


def test_quote_match_module_shape():
    src = QUOTE.read_text(encoding="utf-8")
    assert "MIN_DICE" in src and "export function quoteForRef" in src
    # 防编造底线：返回值必须是片段原文里真实匹配到的子串（best.text 来自 chunkText 切片）
    assert "chunkText.slice" in src


def test_highlight_overlay_css_exists():
    src = CSS.read_text(encoding="utf-8")
    assert ".zr-hl" in src and ".zr-canvas-box" in src, "荧光标注的定位容器与色块样式必须存在"
    assert "mix-blend-mode:multiply" in src
