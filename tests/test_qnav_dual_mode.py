"""多题回答「连排 / 单题」双阅读方式的守卫（2026-12-25）。

为什么钉这些：这两种阅读方式最怕「看起来都在、其实断了一半」——
  · 单题模式只渲染了第一题：切回连排时切分函数还在，但正文没换回来；
  · 默认规则写成 ≥2：两道题的真实会话也被拆成单题，老行为回归；
  · 偏好只读不写 / 只写不读：刷新或下一条回答就丢了用户的选择；
  · 单题模式被 md-fold 折成 6 行：历史消息里只看得到标题和一行字。
真正的切分正确性与交互由 CDP 真机走查验收（.workbuddy/tmp/verify_qmode*.mjs）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

QNAV_TS = SRC / "components" / "chat" / "QuestionNav.tsx"
BUBBLE_TSX = SRC / "components" / "chat" / "Bubble.tsx"
QNAV_CSS = SRC / "app" / "styles" / "question-nav.css"


def _read(path: Path) -> str:
    assert path.exists(), f"文件不在了：{path}"
    return path.read_text(encoding="utf-8")


# ==================== 切分：和导航条同一套扫描 ====================


def test_split_and_parse_share_one_fence_aware_scan():
    src = _read(QNAV_TS)
    assert "function scanQuestionHeads" in src
    # 围栏代码块里的 # 不能当标题；否则代码示例里的「## 第 1 题」会多出一个 chip
    assert "if (/^\\s*```/.test(line))" in src
    assert "if (fence) continue" in src
    # 解析与切分必须共用同一份扫描，chip 和单题块才不会对不上
    assert src.count("scanQuestionHeads(text)") == 2
    assert "export interface QuestionBlock extends QuestionSection" in src


def test_split_keeps_intro_and_full_fenced_sections():
    src = _read(QNAV_TS)
    body = src[src.index("export function splitQuestionMarkdown") : src.index("// DOM 里的 .md-h")]
    # 不足 2 题不切，交给连排/无导航
    assert 'if (heads.length < 2) return { intro: "", blocks: [] };' in body
    # 开场白是第一道题标题之前的原文，不能在单题模式里被吞掉
    assert "lines.slice(0, heads[0].line).join(\"\\n\").trim()" in body
    # 每节从标题行切到下一题标题行（末题到文末），整节原文交给 renderMarkdown
    assert "lines.slice(h.line, end).join(\"\\n\").trim()" in body
    assert "heads[i + 1].line : lines.length" in body
    # 单题渲染传的是整节 markdown 原文，不是再切一次或只取标题
    bubble = _read(BUBBLE_TSX)
    assert "splitQuestionMarkdown(shownFinal)" in bubble
    assert "renderMarkdown(qBlock.text" in bubble


# ==================== 默认规则 & 偏好记忆 ====================


def test_default_is_single_and_long_needs_click():
    bubble = _read(BUBBLE_TSX)
    assert 'const QMODE_KEY = "baomi.qmode";' in bubble
    # 2026-12-26：默认统一是单题（多题回答不再先排成一长串），用户点了切换才看连排
    assert '(qPref ?? "single") === "single"' in bubble
    assert 'qPref ?? (qSections.length >= 3' not in bubble
    # 流式期间不切（正文还在长、光标挂在最后一个块级子元素上）
    assert "const qDual = !m.streaming && qSections.length >= 2" in bubble


def test_preference_read_written_and_restored():
    bubble = _read(BUBBLE_TSX)
    # 读：挂载时从本地读回，无痕模式读不到也不能炸
    assert "window.localStorage.getItem(QMODE_KEY)" in bubble
    assert 'saved === "long" || saved === "single"' in bubble
    # 写：用户点切换就落本地，下一条多题回答/再进会话继续用
    assert "window.localStorage.setItem(QMODE_KEY, next)" in bubble
    assert "onModeChange={changeQMode}" in bubble


# ==================== 接线：单题只渲染当前题 + 翻页器 + 不折叠 ====================


def test_bubble_single_mode_renders_only_active_block():
    bubble = _read(BUBBLE_TSX)
    assert "const qMode: QuestionViewMode =" in bubble
    assert "const qBlock = qSplit.blocks.find((b) => b.num === qCurrent) ?? null;" in bubble
    assert 'qMode === "single" && qBlock' in bubble
    assert "qSplit.intro && renderMarkdown(qSplit.intro" in bubble
    assert "<QuestionPager sections={qSplit.blocks} activeNum={qBlock.num} onSelect={pickQuestion} />" in bubble
    # 单题模式下历史长回答不能还被折成 6 行
    assert "const qBodyCollapsed = bodyCollapsed && qMode !== \"single\";" in bubble
    assert "foldable && qMode !== \"single\"" in bubble
    # 传进导航条的开关 props
    assert "mode={qMode}" in bubble
    assert "activeNum={qCurrent}" in bubble
    assert "onSelect={pickQuestion}" in bubble
    assert "canToggle={qDual}" in bubble


def test_bubble_toggle_long_expands_fold_and_single_scrolls_to_nav():
    bubble = _read(BUBBLE_TSX)
    # 切回连排：展开历史折叠，用户要的是整串一眼看到
    seg = bubble[bubble.index("const changeQMode"):][:900]
    assert 'if (next === "long")' in seg
    assert "setBodyOpen(true);" in seg
    # 切到单题 / 点题号：滚回导航条，从新题开头读
    assert "const scrollToQNav" in bubble
    assert '.querySelector<HTMLElement>(".qnav")' in bubble
    assert '?.scrollIntoView({ behavior: "smooth", block: "start" })' in bubble


# ==================== 导航条 UI：分段切换 + 翻页器 ====================


def test_nav_has_mode_toggle_and_single_select_branch():
    src = _read(QNAV_TS)
    assert 'data-qmode={mode}' in src
    assert 'className="qnav-head"' in src
    assert 'className="qnav-mode"' in src
    assert 'role="group" aria-label="阅读方式"' in src
    assert src.count("aria-pressed={mode === ") == 2
    # 按钮顺序跟默认值走：单题在前、连排在后（默认选中实心落在第一个）
    mode_box = src[src.index('className="qnav-mode"'): src.index("</div>", src.index('aria-label="阅读方式"'))]
    assert mode_box.index("switchMode(\"single\")") < mode_box.index("switchMode(\"long\")")
    assert mode_box.index(">\n              单题") < mode_box.index(">\n              连排")
    # 单题模式点题号只切换题目，不滚动跳转；连排模式保持原 jump
    chip = src[src.index("const handleChip"): src.index("const switchMode")]
    assert 'if (mode === "single")' in chip
    assert "onSelect?.(num);" in chip
    assert "jump(num);" in chip
    # 切换时把当前题号带过去：连排看哪题→单题就是哪题；单题看哪题→连排落到哪题
    assert "const num = next === \"single\" ? active : (activeNumRef.current ?? active);" in src
    assert "onModeChange?.(next, num);" in src
    # 从单题切回连排：正文刚换成整篇，要按刚才的题号落位 + 高亮
    assert 'if (cameFrom === "single" && activeNumRef.current != null)' in src


def test_pager_prev_next_and_touch_size():
    src = _read(QNAV_TS)
    pager = src[src.index("export function QuestionPager"):]
    assert 'className="qnav-pager"' in pager
    assert 'className="qnav-page-dir">上一题' in pager or "上一题" in pager
    assert "下一题" in pager
    assert "disabled={!prev}" in pager and "disabled={!next}" in pager
    assert 'aria-live="polite"' in pager
    assert "{prev ? prev.label : \"已到第一题\"}" in pager
    assert "{next ? next.label : \"已到最后一题\"}" in pager
    # 一题时（或题号不在列表里）不渲染翻页器
    assert "if (idx < 0 || sections.length < 2) return null;" in pager


def test_css_mode_toggle_pager_and_touch_expansion():
    css = _read(QNAV_CSS)
    for sel in (".qnav-head", ".qnav-mode", ".qnav-mode-btn", ".qnav-pager", ".qnav-page-btn", ".qnav-page-pos"):
        assert sel in css, f"缺少样式 {sel}"
    # 选中态跟随主题实心色，不写死颜色
    assert '.qnav-mode-btn[aria-pressed="true"]' in css
    assert "background: var(--solid);" in css
    # 触控：桌面视觉 30px + 伪元素上下撑 7px = 44；手机本高 40 + 撑 2px = 44
    assert "min-height: 30px;" in css and "inset: -7px 0;" in css
    assert "min-height: 40px;" in css and "inset: -2px 0;" in css
    assert "min-height: 44px;" in css
    # 滚回题号条 / 跳转目标时，偏移相对 .chat-scroll 顶边（本身已在页头下）留 12px
    assert "scroll-margin-top: 12px;" in css
    # 2026-12-26 用户决定：不做吸顶（题号条随正文滚走，翻页靠底部翻页条）
    nav = _read(QNAV_TS)
    assert "position: sticky" not in css
    assert "data-stuck" not in css and "data-stuck" not in nav
    assert "setStuck" not in nav and "navRef" not in nav
    # 深色下选中态换亮金实底（--solid 在深色和卡片底几乎同色）
    assert ".dark .qnav-mode-btn[aria-pressed=\"true\"]" in css
    assert "background: var(--accent);" in css and "var(--on-accent)" in css
    # 桌面端翻页条不横跨整列
    assert "max-width: 560px;" in css
    # 圆角一律纯令牌，不许带 fallback（历史回归）
    assert re.search(r"border-radius:\s*var\(--r-ctl,\s*", css) is None
    assert re.search(r"border-radius:\s*var\(--r-pill,\s*", css) is None


# ==================== 单题切题平滑过渡（2026-12-26） ====================


def test_single_switch_animates_height_and_keeps_pager_outside():
    bubble = _read(BUBBLE_TSX)
    branch = bubble[bubble.index('qMode === "single" && qBlock'):]
    branch = branch[: branch.index(") : (")]
    # 正文包进 QuestionSwap；翻页条必须在动画容器外面，才能跟着高度一起滑
    assert "<QuestionSwap qkey={qBlock.num}>" in branch
    assert (
        branch.index("<QuestionSwap") < branch.index("renderMarkdown(qBlock.text")
        < branch.index("</QuestionSwap>") < branch.index("<QuestionPager")
    )

    nav = _read(QNAV_TS)
    swap = nav[nav.index("export function QuestionSwap("): nav.index("export function QuestionPager")]
    assert "useLayoutEffect" in swap
    # 量旧/新高度，钉住旧高再过渡到新高度；动画期间 overflow:hidden 防溢出
    assert "el.getBoundingClientRect().height" in swap
    assert 'el.style.overflow = "hidden"' in swap
    assert "height 240ms cubic-bezier(0.22, 0.61, 0.36, 1)" in swap
    # 连点切题从当前视觉高度接着走，不闪回旧高度
    assert "animating.current ? el.getBoundingClientRect().height : oldH" in swap
    # 淡入靠 qkey 重挂载触发，并尊重减弱动态
    assert "key={qkey}" in swap
    assert "(prefers-reduced-motion: reduce)" in swap
    # 初始挂载不播动画（首屏看到回答不该淡入）
    assert "const changed = oldKey !== null && oldKey !== qkey;" in swap

    css = _read(QNAV_CSS)
    assert ".qswap {" in css and "display: flow-root;" in css
    assert '.qswap[data-swap="1"] > .qswap-in' in css
    assert "@keyframes qswap-in" in css
    assert "prefers-reduced-motion: reduce" in css
    # 过渡是高度动画，不是靠 display:none 硬切
    assert "transition" in swap or "style.transition" in swap


def test_single_switch_avoids_scroll_clamp_and_nav_recenter():
    """换题时别跟滚动条抢：先钉旧高度再量新内容；题号条可见就别重定位。"""
    bubble = _read(BUBBLE_TSX)
    nav = _read(QNAV_TS)

    # 1) 量的必须是“先钉住旧高度 → 再量内层新高度”，不能先还原 auto：
    #    新题更短时那一下会把 .chat-scroll 的 scrollHeight 压塌、scrollTop 夹到顶，整页猛跳。
    swap = nav[nav.index("export function QuestionSwap("): nav.index("export function QuestionPager")]
    pin = swap.index("el.style.height = `${from}px`")
    measure = swap.index("const to = inner ? inner.getBoundingClientRect().height")
    assert pin < measure, "必须先钉住旧高度再量新内容，否则滚动容器会被夹回顶部"
    assert 'el.style.height = "auto"' not in swap
    # 内层也建 BFC，量到的高度才包含子元素 margin，动画收尾不会抖
    css = _read(QNAV_CSS)
    inner_css = css[css.index(".qswap-in {") : css.index("}", css.index(".qswap-in {"))]
    assert "display: flow-root;" in inner_css

    # 2) 切题不立刻 scrollToQNav：点题号时题号条本来就在眼前，滚一下反而像横幅在跳；
    #    等高度过渡结束（260ms），只有题号条被滚出屏幕才平滑滚回它。
    pick = bubble[bubble.index("const pickQuestion"):][:300]
    assert "setQActive(num);" in pick
    assert "revealQNavIfOffscreen();" in pick
    assert "scrollToQNav()" not in pick
    reveal = bubble[bubble.index("const revealQNavIfOffscreen"): bubble.index("const pickQuestion")]
    assert "window.setTimeout" in reveal and "260" in reveal
    assert 'qaMsgRef.current?.querySelector<HTMLElement>(".qnav")' in reveal
    assert "if (r.top >= top + 4 && r.bottom <= bottom) return;" in reveal
    assert 'nav.scrollIntoView({ behavior: "smooth", block: "start" })' in reveal
