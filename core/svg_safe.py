"""模型生成 SVG 的消毒（2026-12-27 出题带图第三档）。

模型在题目 diagram 字段里写 SVG（受力图/电路图/几何图），这段字符串
最终会经 dangerouslySetInnerHTML 进练习卡 DOM —— **这是整条链路里唯一
把模型输出当 HTML 渲染的地方**，必须当不可信输入对待。

策略：白名单为主，宁可整段拒绝（图没了题还在）也不静默放行可疑结构。

  1. 必须以 <svg 开头、以 </svg> 结尾（只收一个完整文档片段）；
  2. 去注释 / CDATA / 危险成对元素（script、foreignObject 等连内容一起删）；
  3. **元素白名单**：任何不在白名单里的标签 → 整体拒绝返回 None
     （静默剥离可能留下结构完整的恶意骨架，拒绝更简单也更可审计）；
  4. 属性级：事件属性（on*）剥除；href/xlink:href/src 必须 # 开头
     （marker-end="url(#id)" 这类内部引用放行，外链一律剥）；
  5. **颜色剥除**：fill/stroke 的具体色值与 style 里的颜色声明剥掉，
     fill="none" 保留 —— 图的颜色统一由 .pqs-diagram CSS 按主题注入，
     模型写死的 #333 在深色皮肤里会隐形。

输出不保证"漂亮"，只保证安全：布局问题交给前端样式与提示词约束。
"""

from __future__ import annotations

import re

# 必须整体可渲染的元素白名单（线框示意图够用；image/use/a/foreignObject/
# 动画类一律拒绝 —— 引用外部位图或携带行为能力的东西不进 DOM）
_ALLOWED_TAGS = frozenset(
    {
        "svg", "g", "defs", "marker", "symbol",
        "line", "polyline", "polygon", "path",
        "rect", "circle", "ellipse",
        "text", "tspan", "title", "desc",
    }
)

# 成对删除：标签与其内容一起拿掉（script 正文也是 payload）
_PAIRED_DANGEROUS_RE = re.compile(
    r"<\s*(script|foreignObject|iframe|object|embed|animate|animateTransform|"
    r"animateMotion|set|handler|a)\b[^>]*>[\s\S]*?<\s*/\s*\1\s*>",
    re.I,
)
# 自闭合/孤立危险标签
_SOLO_DANGEROUS_RE = re.compile(
    r"<\s*(script|foreignObject|iframe|object|embed|image|use|animate|"
    r"animateTransform|animateMotion|set|handler|a)\b[^>]*/?>",
    re.I,
)

_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_CDATA_RE = re.compile(r"<!\[CDATA\[[\s\S]*?\]\]>")

# 所有开标签（用于白名单检查；闭标签在白名单检查里天然被开标签覆盖结构，
# 不匹配的孤立闭标签会被浏览器忽略，无执行面）
_OPEN_TAG_RE = re.compile(r"<\s*([a-zA-Z][a-zA-Z0-9:-]*)")

_EVENT_ATTR_RE = re.compile(r"\son[a-zA-Z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)
# href/src 类：值不以 # 开头的（外链/数据/相对路径）剥掉
_HREF_ATTR_RE = re.compile(
    r"\s(xlink:href|href|src)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I
)
# url(...) 引用：marker-end 等呈现属性里的外链（非 # 开头）剥掉整个属性值
_URL_REF_RE = re.compile(
    r"\s[\w:-]+\s*=\s*(\"[^\"]*url\(\s*[\"']?\s*(?!#)[^)]*\)[^\"]*\""
    r"|'[^']*url\(\s*[\"']?\s*(?!#)[^)]*\)[^']*')",
    re.I,
)
# 颜色呈现属性：fill/stroke 写死色值（none 保留，url(#id) 保留）
_COLOR_ATTR_RE = re.compile(
    r"\s(fill|stroke|stop-color|flood-color|lighting-color)\s*=\s*"
    r"(\"(?!none\b)(?!url\(\s*#)[^\"]*\"|'(?!none\b)(?!url\(\s*#)[^']*')",
    re.I,
)
# style 里的颜色声明
_STYLE_COLOR_RE = re.compile(r"(fill|stroke|background|color)\s*:\s*[^;\"']*;", re.I)

MAX_SVG_LENGTH = 20000


def sanitize_svg(raw: str) -> str | None:
    """消毒模型生成的 SVG。不合规返回 None（调用方剥掉 diagram 字段）。"""
    if not raw:
        return None
    s = raw.strip()
    if len(s) > MAX_SVG_LENGTH:
        return None
    low = s.lower()
    if not low.startswith("<svg") or not low.endswith("</svg>"):
        return None
    if "<script" in low or "javascript:" in low or "data:" in low:
        # 快速通道：出现最典型的 payload 直接拒绝，不做抢救性剥离
        return None

    s = _COMMENT_RE.sub("", s)
    s = _CDATA_RE.sub("", s)
    s = _PAIRED_DANGEROUS_RE.sub("", s)
    s = _SOLO_DANGEROUS_RE.sub("", s)

    # 元素白名单：任何陌生标签 → 整体拒绝
    for m in _OPEN_TAG_RE.finditer(s):
        tag = m.group(1).lower().split(":")[-1]
        if tag not in _ALLOWED_TAGS:
            return None

    s = _EVENT_ATTR_RE.sub("", s)
    s = _URL_REF_RE.sub("", s)

    def _href_guard(m: re.Match) -> str:
        value = m.group(2).strip("\"'")
        return "" if not value.startswith("#") else m.group(0)

    s = _HREF_ATTR_RE.sub(_href_guard, s)
    s = _COLOR_ATTR_RE.sub("", s)

    def _style_guard(m: re.Match) -> str:
        # 只剥颜色声明，保留其余 style（几何变换等）
        cleaned = _STYLE_COLOR_RE.sub("", m.group(0))
        return cleaned

    s = re.sub(r"\sstyle\s*=\s*(\"[^\"]*\"|'[^']*')", _style_guard, s, flags=re.I)

    # 消毒后可能剩下空壳（如整个 <svg/> 被剥空）
    if not s.strip() or "<svg" not in s.lower():
        return None
    return s.strip()
