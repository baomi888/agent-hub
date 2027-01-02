"""PDF 版式解析（PyMuPDF）：块级阅读顺序、标题与表格。

## 为什么需要这一层（2027-01-02）

知识库入库的 PDF 一直走 ``PyPDFLoader``（pypdf 纯字层抽取），没有版面概念：

* 双栏论文按 y 坐标把左右两栏交错拼在一起；
* 表格散成一行行文字，列关系只能靠猜；
* 标题与正文同为 12pt，切片后 ``section_path`` 永远是空。

线上部署只有 2 核 2G，装不起 MinerU 那类版面模型；而 PyMuPDF 本来就是硬依赖
（``service/reader_pages.py``），于是用它把"块级阅读顺序 / 标题 / 表格"补上。

## 约束

* 不新增依赖：``pymupdf`` 导入或解析失败由调用方（``kb/rag_core.py``）回退到
  ``PyPDFLoader``，绝不让上传失败；
* 每页返回一个 dict，``page`` 保持 **0 起**，与 ``PyPDFLoader`` 以及
  ``RagPipeline.build_sources`` 的 ``page + 1`` 口径一致；
* 文本为空也保留该页记录：调用方靠它判断扫描页 / 整篇无文字层；
* 单页解析失败（损坏页、怪字体）只让这一页变空，不影响其它页。

## 口径说明

这里不是"版面模型"：标题靠字号/粗体相对正文的**启发式**，双栏靠"两栏都有
≥2 个块且没有跨栏块"的**启发式**，表格靠 PyMuPDF 的线框检测。够用即可，
不假装比 MinerU 更准。
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from typing import Any

# PyMuPDF（MuPDF）对象不能跨线程共用。reader_pages 已有同样的锁；
# 入库解析可能被并发上传触发，这里统一串行化，避免解析期互相踩内存。
PDF_LOCK = threading.Lock()

# 单页文字少于此值视为"几乎没有文字层"（与 doc_images 的扫描页判定同口径）
_SCAN_TEXT_CHARS = 20

# 判定为标题的最大字符数与行数（长段落即使字号大也不是标题）
_MAX_HEADING_CHARS = 80
_MAX_HEADING_LINES = 2

# 同一视觉行碎片合并的最大横向间距（相对字号倍数），同时守住双栏。
_ROW_GAP_FACTOR = 2.2
# 纵向重叠达到较矮者高度的这个比例，才算同一条视觉行。
_ROW_OVERLAP_RATIO = 0.45

# 页眉页脚（页码）区域：页面上/下各 8% 以内才算
_PAGE_MARGIN_RATIO = 0.08
_PAGE_NUM_RE = re.compile(
    r"^(?:"
    r"第\s*\d+\s*页(?:\s*[（(]?\s*共\s*\d+\s*页\s*[)）]?)?"
    r"|共\s*\d+\s*页"
    r"|page\s*\d+(?:\s*(?:of|/)\s*\d+)?"
    r"|[-—–]\s*\d+\s*[-—–]"
    r"|\d{1,4}\s*/\s*\d{1,4}"
    r")$",
    re.IGNORECASE,
)

# Adobe Symbol 编码 → Unicode。PDF 里公式字体的 ToUnicode 缺失时，MuPDF 会把
# Symbol 字体的字符码直接吐成 U+F000+c（如 = 变成 \uf03d、λ 变成 \uf06c），
# 检索与阅读都变成不可见垃圾。pypdf 已是硬依赖，直接复用其官方映射表；
# 万一同版本变化取不到，再退回常见符号的兜底表。
_FALLBACK_SYMBOL = {
    0x28: "(", 0x29: ")", 0x2B: "+", 0x2D: "−", 0x2F: "/",
    0x3C: "<", 0x3D: "=", 0x3E: ">",
    0x5B: "[", 0x5D: "]",
    0x61: "α", 0x6C: "λ", 0x6E: "ν", 0x70: "π", 0x73: "σ", 0x74: "τ", 0x75: "υ",
    0xB3: "≥", 0xB4: "×", 0xD7: "⋅",
}
# Symbol 字体把大括号/方括号拆成上/中/下三片（F8E6..F8FB 一段）；
# 保留首尾片换成普通括号，中片直接丢，公式才读得成 "( ... )" 而不是一堆碎片。
_SYMBOL_PIECES = {
    "\uf8e6": "(", "\uf8e7": "", "\uf8e8": "",
    "\uf8f6": ")", "\uf8f7": "", "\uf8f8": "",
    "\uf8ee": "[", "\uf8ef": "", "\uf8f0": "",
    "\uf8f9": "]", "\uf8fa": "", "\uf8fb": "",
}
_SYMBOL_TABLE: list[str] | None = None


def _load_symbol_table() -> list[str] | None:
    global _SYMBOL_TABLE
    if _SYMBOL_TABLE is not None:
        return _SYMBOL_TABLE
    try:
        from pypdf._codecs.symbol import _symbol_encoding

        if len(_symbol_encoding) == 256:
            _SYMBOL_TABLE = list(_symbol_encoding)
    except Exception:  # noqa: BLE001 —— 私有模块变动就退回兜底表
        _SYMBOL_TABLE = []
    return _SYMBOL_TABLE


def _normalize_symbol_text(text: str, font_name: str = "") -> str:
    """把 Symbol 字体吐出的 U+F000+code 私有区字符换回可读 Unicode。"""
    if not text or not any(0xF000 <= ord(ch) <= 0xF0FF for ch in text):
        return text
    if font_name and "symbol" not in font_name.lower():
        return text
    table = _load_symbol_table()
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if not 0xF000 <= code <= 0xF0FF:
            out.append(ch)
            continue
        idx = code - 0xF000
        mapped = (
            table[idx] if table else _FALLBACK_SYMBOL.get(idx, "")
        )
        if mapped in _SYMBOL_PIECES:
            mapped = _SYMBOL_PIECES[mapped]
        elif mapped and 0xF8E5 <= ord(mapped[0]) <= 0xF8FF:
            mapped = ""
        out.append(mapped)
    return "".join(out)


def _clean_cell(value: Any) -> str:
    """表格单元格清洗：None/换行/竖线都不能破坏 Markdown 表结构。"""
    if value is None:
        return ""
    text = str(value).replace("\r", "").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("|", "\\|")


def _rows_to_markdown(rows: list[list[Any]] | None) -> str:
    """把 ``Table.extract()`` 的二维数组转成 Markdown 表格。

    实测 PyMuPDF 的 ``extract()`` 会把个别空白列也抽出来（一格文字、一格空），
    整列全空时直接去掉；整行全空也去掉，否则会出 ``| | |`` 的垃圾行。
    """
    if not rows:
        return ""
    cleaned = [[_clean_cell(c) for c in row] for row in rows if row]
    if not cleaned:
        return ""
    width = max(len(r) for r in cleaned)
    for row in cleaned:
        row.extend([""] * (width - len(row)))
    keep_cols = [i for i in range(width) if any(row[i] for row in cleaned)]
    if not keep_cols:
        return ""
    cleaned = [[row[i] for i in keep_cols] for row in cleaned]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    header = "| " + " | ".join(cleaned[0]) + " |"
    separator = "| " + " | ".join("---" for _ in cleaned[0]) + " |"
    body = ["| " + " | ".join(row) + " |" for row in cleaned[1:]]
    return "\n".join([header, separator, *body])


def _line_item(line: dict) -> dict | None:
    """文本行 → 文字 + 字号/粗体统计 + 行框。空行返回 None。

    ★ 按「行」而不是按「block」取：PyMuPDF 会把同一基线、分属左右两栏的文字
    合进同一个 block（实测双栏样本 L1/R1 同块）。按块判断栏位永远判不出双栏，
    按行才有各自独立的 x 坐标。
    """
    spans = line.get("spans", [])
    parts: list[str] = []
    sizes: list[float] = []
    bold_chars = 0
    total_chars = 0
    baseline: float | None = None
    baseline_chars = 0
    for span in spans:
        span_text = _normalize_symbol_text(str(span.get("text") or ""), str(span.get("font") or ""))
        parts.append(span_text)
        chunk = span_text.strip()
        if not chunk:
            continue
        size = float(span.get("size") or 0)
        sizes.extend([size] * len(chunk))
        total_chars += len(chunk)
        # PyMuPDF span flags: bit 4 (16) = bold
        if int(span.get("flags") or 0) & 16:
            bold_chars += len(chunk)
        origin = span.get("origin")
        if origin and len(chunk) > baseline_chars:
            baseline = float(origin[1])
            baseline_chars = len(chunk)
    text = "".join(parts).strip()
    if not text:
        return None
    bbox = tuple(line.get("bbox") or (0, 0, 0, 0))
    return {
        "text": text,
        "size": (sum(sizes) / len(sizes)) if sizes else 0.0,
        "bold": total_chars > 0 and bold_chars >= total_chars * 0.8,
        "bbox": bbox,
        "baseline": baseline if baseline is not None else bbox[3],
    }


def _table_markdown(table) -> str:
    try:
        return _rows_to_markdown(table.extract())
    except Exception:  # noqa: BLE001 —— 单张表抽不出来就跳过
        return ""


def _find_tables(page) -> list:
    try:
        finder = page.find_tables()
        return list(getattr(finder, "tables", None) or [])
    except Exception:  # noqa: BLE001 —— 版本差异/畸形页，退化为无表格
        return []


def _center_inside(bbox: tuple, container: tuple) -> bool:
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    return container[0] - 2 <= cx <= container[2] + 2 and container[1] - 2 <= cy <= container[3] + 2


def _vertical_key(item: dict) -> float:
    """视觉行排序键：优先整条视觉带的 y（同带内不同分片共用），再退基线/bbox。"""
    row_y = item.get("row_y")
    if row_y is not None:
        return float(row_y)
    baseline = item.get("baseline")
    if baseline is not None:
        return float(baseline)
    bbox = item.get("bbox") or (0, 0, 0, 0)
    return (float(bbox[1]) + float(bbox[3])) / 2


def _merge_rows(items: list[dict]) -> list[dict]:
    """把同一视觉行上的碎片合并成一行。

    PyMuPDF 会把同一行里换了字体/坐标的对象（公式里的 v、c、= 等，以及页脚的
    「第 1」+「页（共 10 页）」）拆成多个 line 项，纵向高度常因上标/分式而不同。
    直接按 (y, x) 排会把公式碎片交错打乱，``(1/2) (3/5) v c v c = = (A) (B)``。

    做法：
    1. 纵向重叠达到较矮者高度 45% 的项归入同一条「视觉带」；多条候选带时选
       纵向重叠最多、其次水平最近的（旧实现取第一条满足的就并，页脚同基线上的
       「第」「1」「页（共」「10」「页）」会被错组分家）；
    2. 带内按 x 排序，相邻碎片间距不超过 ``_ROW_GAP_FACTOR`` 倍字号才并成一块
       —— 双栏左右栏之间空隙远大于 2 倍字号，不会被拼到一起；
    3. 输出按（带内块基线, x）排序。

    ★ 为什么不能只按基线：真实试卷的公式是分式/根式排版，分子分母与选项字母
    基线相差 5~15pt，但纵向仍重叠；只按基线会把「(A) 分子/分母 ．」拆成三行。
    """
    if not items:
        return []

    ordered = sorted(items, key=lambda it: ((it["bbox"][1] + it["bbox"][3]) / 2, it["bbox"][0]))
    bands: list[list[dict]] = []
    for it in ordered:
        y0, y1 = it["bbox"][1], it["bbox"][3]
        h = max(y1 - y0, 1.0)
        best_band: list[dict] | None = None
        best_score: tuple[float, float] | None = None
        for band in bands[-8:]:
            ry0 = min(r["bbox"][1] for r in band)
            ry1 = max(r["bbox"][3] for r in band)
            overlap = min(y1, ry1) - max(y0, ry0)
            if overlap < _ROW_OVERLAP_RATIO * min(h, max(ry1 - ry0, 1.0)):
                continue
            rx0 = min(r["bbox"][0] for r in band)
            rx1 = max(r["bbox"][2] for r in band)
            gap = max(rx0 - it["bbox"][2], it["bbox"][0] - rx1, 0.0)
            score = (overlap, -gap)
            if best_score is None or score > best_score:
                best_score = score
                best_band = band
        if best_band is None:
            bands.append([it])
        else:
            best_band.append(it)

    merged: list[dict] = []
    for band in bands:
        band.sort(key=lambda it: it["bbox"][0])
        row_y = sum(_vertical_key(it) for it in band) / len(band)
        groups: list[list[dict]] = []
        for it in band:
            if groups:
                group = groups[-1]
                gap = it["bbox"][0] - max(r["bbox"][2] for r in group)
                tol = max(it["size"], max(r["size"] for r in group), 1.0) * _ROW_GAP_FACTOR
                if gap <= tol:
                    group.append(it)
                    continue
            groups.append([it])
        for group in groups:
            text = re.sub(r"\s+", " ", " ".join(it["text"] for it in group)).strip()
            if not text:
                continue
            chars = sum(len(it["text"]) for it in group) or 1
            size = sum(it["size"] * len(it["text"]) for it in group) / chars
            bold = sum(1 for it in group if it["bold"]) >= len(group) * 0.8
            bbox = (
                min(it["bbox"][0] for it in group),
                min(it["bbox"][1] for it in group),
                max(it["bbox"][2] for it in group),
                max(it["bbox"][3] for it in group),
            )
            baseline = sum(
                float(it.get("baseline") if it.get("baseline") is not None else (it["bbox"][1] + it["bbox"][3]) / 2)
                * len(it["text"])
                for it in group
            ) / chars
            merged.append({
                "text": text,
                "size": size,
                "bold": bold,
                "bbox": bbox,
                "baseline": baseline,
                "row_y": row_y,
            })
    merged.sort(key=lambda it: (_vertical_key(it), it["bbox"][0]))
    return merged


def _reading_order(items: list[dict], page_width: float) -> list[dict]:
    """按阅读顺序排块。

    两栏启发式：页面左右两半各有 ≥2 个块、且没有跨栏块时，先读完左栏再读右栏；
    其余情况一律按 (基线, x)。没把握的版面宁可按普通顺序，也不乱拆。
    """
    if not items:
        return []

    def ykey(item):
        return (round(_vertical_key(item), 1), round(item["bbox"][0], 1))

    # 表格没有基线，用 bbox 中心当基线；统一交给 _vertical_key
    for item in items:
        item.setdefault("baseline", (item["bbox"][1] + item["bbox"][3]) / 2)

    mid = page_width / 2
    left = [it for it in items if it["bbox"][2] <= mid + 2]
    right = [it for it in items if it["bbox"][0] >= mid - 2]
    wide = [it for it in items if it not in left and it not in right]
    if not wide and len(left) >= 2 and len(right) >= 2:
        return sorted(left, key=ykey) + sorted(right, key=ykey)
    return sorted(items, key=ykey)


def _is_page_furniture(item: dict, page_height: float) -> bool:
    """页眉/页脚里的页码行（如「第 1 页（共 10 页）」）不进入正文。"""
    if page_height <= 0:
        return False
    bbox = item.get("bbox") or (0, 0, 0, 0)
    cy = (float(bbox[1]) + float(bbox[3])) / 2
    if page_height * _PAGE_MARGIN_RATIO < cy < page_height * (1 - _PAGE_MARGIN_RATIO):
        return False
    text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
    return bool(_PAGE_NUM_RE.match(text))


_NUMBERED = re.compile(r"^\s*\d+\s*[、.．)）]")
_CN_SECTION = re.compile(r"^\s*[一二三四五六七八九十百]+\s*[、．.]")
_MATHISH = re.compile(r"^[\s×√±≤≥=+\-*/.,，。；;、]+$")
_MATH_CHARS = re.compile(r"[\[\]/=<>^_{}]|[−⋅×±≤≥∑∫√∞≈≠∝∂∇]")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _heading_level(
    item: dict, body_size: float, *, page_index: int = 0, page_height: float = 0.0
) -> int | None:
    """按字号相对正文的倍数判标题级别；拿不准返回 None。

    真实试卷踩到的误判：判断题的「×」（12pt 粗体）、填空答案「5、0.6a2」
    （12pt）、带冒号的「使用班级：…」、放大字号的公式碎片
    「ab 1[ − ( v / c ) ]」。所以标题必须是"有字的一句话"：至少含 2 个
    文字字符、不是纯符号/公式、不是编号开头的题目或选项。

    另外中文试卷的「一、选择题」字号与正文相同，靠字号认不出，按中文序号
    模式直接认作二级标题（section_path 能带上小节名）。
    """
    text = item["text"].strip()
    if not text or len(text) > _MAX_HEADING_CHARS or text.count("\n") + 1 > _MAX_HEADING_LINES:
        return None
    if _CN_SECTION.match(text):
        return 2 if len(text) <= 40 else None
    if text.rstrip().endswith(("。", "．", ".", "；", ";", "，", ",", "：", ":")):
        return None
    if "：" in text or ":" in text:
        return None
    if _NUMBERED.match(text) or _MATHISH.match(text):
        return None
    if re.search(r"[=≤≥≈≠]", text):
        return None
    if len(re.findall(r"[\u4e00-\u9fffA-Za-z]", text)) < 2:
        return None
    # 无中文的行若像公式（带运算符/括号，或只有零散单字母），不认作标题
    if not _CJK.search(text):
        if _MATH_CHARS.search(text):
            return None
        words = re.findall(r"[A-Za-z]{2,}", text)
        if len(words) < 2 and not any(len(w) >= 4 for w in words):
            return None
    if body_size <= 0:
        return None
    ratio = item["size"] / body_size
    level: int | None = None
    if ratio >= 1.5:
        level = 1
    elif ratio >= 1.25:
        level = 2
    elif ratio >= 1.1 or (item["bold"] and ratio >= 1.03):
        level = 3
    if level is None:
        return None
    # 首页顶部的大字标题：中文字号常常只比正文大 1~2pt，直接算一级
    bbox = item.get("bbox") or (0, 0, 0, 0)
    if page_index == 0 and page_height > 0 and float(bbox[1]) < page_height * 0.14:
        return 1
    return level


def _parse_page(page, page_index: int = 0) -> tuple[str, dict[int, int]]:
    """解析单页，返回 (文本, {行号: 标题级别})。"""
    text_items: list[dict] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            info = _line_item(line)
            if info:
                text_items.append(info)

    tables: list[dict] = []
    for table in _find_tables(page):
        md = _table_markdown(table)
        if md:
            tables.append({"text": md, "bbox": tuple(getattr(table, "bbox", (0, 0, 0, 0)))})

    # 表格里的文字也会出现在文本块里：中心落在表框内的块丢掉，避免重复。
    if tables:
        text_items = [
            it for it in text_items
            if not any(_center_inside(it["bbox"], t["bbox"]) for t in tables)
        ]

    # 合并同一视觉行的公式/换字体碎片，否则公式会被拆乱（真实试卷踩到）
    text_items = _merge_rows(text_items)

    page_height = float(getattr(getattr(page, "rect", None), "height", 0) or 0)
    # 页眉页脚里的页码不进正文（「第 1 页（共 10 页）」每页都出现会污染检索）
    text_items = [it for it in text_items if not _is_page_furniture(it, page_height)]

    # 正文字号：按字符数加权取众数（页眉页脚的极小字不会把正文口径带偏）
    sizes: list[float] = []
    for it in text_items:
        sizes.extend([round(it["size"], 1)] * len(it["text"]))
    body_size = Counter(sizes).most_common(1)[0][0] if sizes else 0.0

    for it in text_items:
        it["heading"] = _heading_level(
            it, body_size, page_index=page_index, page_height=page_height
        )

    items = text_items + tables
    page_width = float(getattr(getattr(page, "rect", None), "width", 0) or 0)
    ordered = _reading_order(items, page_width)

    parts: list[str] = []
    heading_lines: dict[int, int] = {}
    line_cursor = 0
    for item in ordered:
        text = item["text"].strip()
        if not text:
            continue
        # 行号按 join(parts) 后的真实行号算：每个 part 从当前行开始占
        # len(text.splitlines()) 行，join 的分隔符只是行间断行，不额外占一行。
        level = item.get("heading")
        if level:
            heading_lines[line_cursor] = level
        parts.append(text)
        line_cursor += len(text.splitlines())
    return "\n".join(parts), heading_lines


def parse_pdf(path: str) -> list[dict[str, Any]]:
    """解析整份 PDF。

    返回 ``[{"page": 0起页码, "text": str, "heading_lines": {行号: 级别}}]``。
    加密 / 打不开会抛异常（由调用方回退或转成可读错误）；单页出错只让该页为空。
    """
    import pymupdf

    with PDF_LOCK:
        doc = pymupdf.open(path)
        try:
            if getattr(doc, "needs_pass", False):
                raise ValueError("PDF 已加密，需要先解除密码")
            pages: list[dict[str, Any]] = []
            for index, page in enumerate(doc):
                try:
                    text, headings = _parse_page(page, index)
                except Exception:  # noqa: BLE001 —— 单页怪物不影响整篇
                    text, headings = "", {}
                pages.append({"page": index, "text": text, "heading_lines": headings})
            return pages
        finally:
            doc.close()


def page_text_lengths(path: str) -> list[int]:
    """每页文字层长度（去空白后的字符数），供扫描版检测使用。"""
    import pymupdf

    with PDF_LOCK:
        doc = pymupdf.open(path)
        try:
            if getattr(doc, "needs_pass", False):
                raise ValueError("PDF 已加密")
            out: list[int] = []
            for page in doc:
                try:
                    out.append(len((page.get_text() or "").strip()))
                except Exception:  # noqa: BLE001
                    out.append(0)
            return out
        finally:
            doc.close()


def is_text_page(text: str) -> bool:
    """页面文字层是否算"有字"（与扫描页判定共用阈值）。"""
    return len((text or "").strip()) >= _SCAN_TEXT_CHARS
