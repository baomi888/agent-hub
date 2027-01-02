"""文档内嵌插图提取与转写（方案 A，2026-12-03；PDF 改 PyMuPDF 2027-01-02）。

## 为什么做

用户上传两份作业截图问"分析我知识库里的图片"，AI 回答：
「我能检索到的是知识库中的文本片段，图片本身的像素内容不在检索结果里」。

**图片文件**这一层已在 `kb/image_text.py` 修好（入库时转写）。
但课件、试卷、讲义基本都是 Word/PPT/PDF —— 里面的**插图**仍然一个字读不到。
用户原话：「就是那些插图」。

## 三种格式怎么抽

| 格式 | 方式 | 能否对到位置 |
|---|---|---|
| .docx | zipfile 读 `word/media/*` | 只能按文件名序 |
| .pptx | zipfile 读 `ppt/media/*` + 解析 slideN.xml 引用顺序 | 第 N 张幻灯片 |
| .pdf  | PyMuPDF `page.get_image_info()` + `doc.extract_image()` | 第 N 页（0 起页码回传给正文定位） |

★ 2027-01-02：PDF 从 pypdf 的 `page.images` 换成 PyMuPDF（本就是 `requirements.txt`
里的硬依赖，阅读器 `service/reader_pages.py` 在用）。一是能拿到页码随块归位，
二是对**没有文字层的扫描页**不再逐张描述位图，而是整页渲染后交视觉模型按页
输出 Markdown（见下）。当年"决定不装 PyMuPDF"的注释已作废。

## 上限与预算，而且必须让用户知道这是"设定"

用户明确要求（原话）：
> 要说明只能分析最多15张图，不然用户不知道你是因为设定才不能这样分析文档的图片的，
> 要让用户知道不是我们系统出错了

所以超限时入库文本里要写：
    【文档插图】本文档共 23 张图片，已提取前 15 张的说明。
    （其余 8 张为保证响应速度暂未识别；如需分析指定图，可单独上传该图。）

**措辞禁止出现**「失败」「错误」「损坏」「无法读取」—— 那会让用户以为产品坏了。
未超限时**不加**这句说明（避免噪音）。

扫描页（无文字层）单独计数：每篇最多识别 `MAX_SCAN_PAGES` 页，按页输出
`<!-- 第 N 页 -->` + Markdown，说明文字里同样写明"已识别前 N 页"。

## 失败绝不阻断上传

抽图抛异常、单张解码失败、视觉调用超时 —— 全都跳过并保留正文。
`_MAX_SECONDS` 兜底：到点停止转写，已转的保留。
"""

from __future__ import annotations

import hashlib
import io
import time
import zipfile
from pathlib import Path

from kb.pdf_parser import PDF_LOCK

# 每份文档最多转写几张图。
# 一份 40 页课件可能有 60 张图，全转要 60 秒；15 张通常覆盖关键图。
MAX_DOC_IMAGES = 15

# 扫描版 PDF（页面几乎无文字层）最多整页识别多少页。
# 一页一次视觉调用，10 页约 10 秒级；再多就是给成本和时延开洞。
MAX_SCAN_PAGES = 10

# 单张图最小边长（像素）与最小字节数：过滤图标、项目符号、分隔线。
#
# ★ 字节门槛从 8KB 降到 2KB 的原因（测试抓到的真问题）：
#   PNG 对纯色/简笔画压缩率极高 —— 一张 400×300 的简笔示意图只要 1.4KB。
#   8KB 会把"老师手画的流程示意图"这类**有内容的图**直接误杀，
#   只剩照片能过。改成 2KB 后这类图能正常转写，
#   而真正的图标（多为几百字节）仍然挡得住。
_MIN_SIDE = 120
_MIN_BYTES = 2 * 1024

# 宽高比超过这个值 → 多半是分隔线/边框，跳过。
_MAX_ASPECT = 8.0

# 单张图最大字节，超过不送视觉模型（顶爆请求体）。
_MAX_IMAGE_BYTES = 4 * 1024 * 1024

# 整份文档的转写时间上限（秒）。到点停止，已转的保留。
_MAX_SECONDS = 120.0

# 支持的图片扩展名（zip 内文件名）
_IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")

# 页面文字层少于这么多字（去空白后）→ 按扫描页处理。
# 与 kb/pdf_parser.py 的判定同口径。
_SCAN_MIN_CHARS = 20

# 扫描页渲染：长边像素上限与 JPEG 质量。
# 144dpi 的 A4 长边约 1684px，1800 足够看清小字又不会让图片超过 4MB。
_SCAN_MAX_SIDE = 1800
_SCAN_JPEG_QUALITY = 85

# 超过上限时的说明语。
# ★ 措辞是产品要求：必须像"功能边界"，不能像"故障"。
_OVERSIZE_HINT = "（其余 {n} 张为保证响应速度暂未识别；如需分析指定图片，可单独上传该图。）"
_SCAN_PAGE_HINT = "（其余 {n} 页为保证响应速度暂未识别；如需分析指定页，可单独截图上传。）"


def _is_usable(data: bytes) -> bool:
    """过滤明显不值得转写的图：太小、太窄、解码失败。"""
    if not data or len(data) < _MIN_BYTES:
        return False
    if len(data) > _MAX_IMAGE_BYTES:
        return False
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:  # noqa: BLE001 解不开就不转，不能因此报错
        return False
    if not w or not h:
        return False
    if w < _MIN_SIDE or h < _MIN_SIDE:
        return False
    ratio = max(w / h, h / w)
    return ratio <= _MAX_ASPECT


def _docx_images(path: str) -> list[dict]:
    """Word：图片都在 word/media/ 下，按文件名排序。

    docx 没有"图片在第几页"的概念（分页是渲染期算的），
    所以只能给一个序号。够用：用户问"课件里那张架构图"时，
    转写内容本身就能被检索命中，位置标签只是辅助。
    """
    out: list[dict] = []
    with zipfile.ZipFile(path) as z:
        names = sorted(
            n for n in z.namelist()
            if n.startswith("word/media/") and n.lower().endswith(_IMG_EXT)
        )
        for n in names:
            try:
                data = z.read(n)
            except Exception:  # noqa: BLE001
                continue
            out.append({"data": data, "label": "第 {} 张图"})
    # label 里的 {} 稍后统一按序号填
    for i, it in enumerate(out, 1):
        it["label"] = it["label"].format(i)
    return out


def _pptx_images(path: str) -> list[dict]:
    """PPT：media 在 ppt/media/，但要按 slide 顺序给"第 N 张幻灯片"。

    做法：先读出每个 slideN.xml，按里面出现的 `r:embed="rIdX"` 顺序拿关系 id，
    再用 slideN.xml.rels 映射到 media 文件名。这样同一张图在两张幻灯片上
    出现两次时，两个位置都会记下来（去重交给上层按字节做）。
    """
    import re

    out: list[dict] = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        slides = sorted(
            (n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=lambda n: int(re.search(r"slide(\d+)", n).group(1)),
        )
        for sname in slides:
            idx = int(re.search(r"slide(\d+)", sname).group(1))
            rels_name = f"ppt/slides/_rels/{Path(sname).name}.rels"
            if rels_name not in names:
                continue
            try:
                rels = z.read(rels_name).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                continue
            # rId -> media 路径
            rid_map = dict(
                re.findall(
                    r'Id="(rId\d+)"[^>]*Target="(\.\./media/[^"]+)"', rels
                )
            )
            try:
                slide_xml = z.read(sname).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                continue
            # 按出现顺序收集
            for rid in re.findall(r'r:embed="(rId\d+)"', slide_xml):
                target = rid_map.get(rid)
                if not target:
                    continue
                media = "ppt/" + target.replace("../", "")
                if media not in names:
                    continue
                try:
                    data = z.read(media)
                except Exception:  # noqa: BLE001
                    continue
                out.append({"data": data, "label": f"第 {idx} 张幻灯片"})
    return out


def _render_page_jpeg(page) -> bytes | None:
    """整页渲染成 JPEG（长边 ≤ _SCAN_MAX_SIDE）。失败返回 None。"""
    try:
        import pymupdf

        rect = page.rect
        longest = max(float(rect.width), float(rect.height), 1.0)
        scale = min(2.0, _SCAN_MAX_SIDE / longest)
        scale = max(scale, 0.5)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return pix.tobytes("jpeg", jpg_quality=_SCAN_JPEG_QUALITY)
    except Exception:  # noqa: BLE001
        return None


def _pdf_collect(path: str, limit: int) -> dict:
    """PDF 抽图/扫描页收集（PyMuPDF），带预算与懒读取字节。

    文本页 → 抽内嵌位图（`doc.extract_image` 只在候选未满时才读字节）并记 0 起页码；
    无文字层的页（扫描页）→ 整页渲染 JPEG，按页产出 `kind="scan_page"`。

    返回 dict：
      items        已选中的条目（含 kind / page / label / data）
      images_total 文档里所有文本页上的位图总数（只计数，不读字节）
      scan_total   扫描页总数（只数页，不渲染）
      capped       是否因限额还有未选条目
    """
    import pymupdf

    limit = max(0, int(limit))
    items: list[dict] = []
    images_total = 0
    scan_total = 0
    scan_picked = 0
    capped = False

    with PDF_LOCK:
        doc = pymupdf.open(path)
        try:
            if getattr(doc, "needs_pass", False):
                return {"items": [], "images_total": 0, "scan_total": 0, "capped": False}
            for i, page in enumerate(doc):
                try:
                    text = (page.get_text() or "").strip()
                except Exception:  # noqa: BLE001
                    text = ""
                if len(text) >= _SCAN_MIN_CHARS:
                    # —— 文本页：抽内嵌位图（按页序，字节只在未达上限时读取）——
                    try:
                        infos = page.get_image_info(xrefs=True) or []
                    except Exception:  # noqa: BLE001
                        infos = []
                    for info in infos:
                        images_total += 1
                        if len(items) >= limit:
                            capped = True
                            continue
                        xref = info.get("xref") if isinstance(info, dict) else 0
                        if not xref:
                            continue
                        try:
                            extracted = doc.extract_image(xref) or {}
                        except Exception:  # noqa: BLE001
                            extracted = {}
                        data = extracted.get("image")
                        if not data or not _is_usable(data):
                            continue
                        key = hashlib.sha1(data).hexdigest()
                        if any(it.get("_sha1") == key for it in items):
                            continue
                        items.append({
                            "data": data,
                            "label": f"第 {i + 1} 页",
                            "page": i,
                            "kind": "image",
                            "_sha1": key,
                        })
                else:
                    # —— 无文字层：扫描页（空白页跳过，不占预算）——
                    has_visual = True
                    try:
                        has_visual = bool(page.get_image_info() or page.get_drawings())
                    except Exception:  # noqa: BLE001
                        has_visual = True
                    if not has_visual:
                        continue
                    scan_total += 1
                    if len(items) >= limit or scan_picked >= MAX_SCAN_PAGES:
                        capped = True
                        continue
                    data = _render_page_jpeg(page)
                    if not data or not _is_usable(data):
                        continue
                    scan_picked += 1
                    items.append({
                        "data": data,
                        "label": f"第 {i + 1} 页",
                        "page": i,
                        "kind": "scan_page",
                    })
        finally:
            doc.close()

    return {
        "items": items,
        "images_total": images_total,
        "scan_total": scan_total,
        "capped": capped,
    }


def _pdf_images_limited(path: str, limit: int) -> tuple[list[dict], int, bool]:
    """PDF 流式抽图的兼容入口：返回 (picked, total, capped)。

    2026-12-16 内存保护：候选满 limit 后不再读后面的图片字节（否则内存随页数增长）。
    2027-01-02 起底层改 PyMuPDF：扫描页按页渲染（计入 total），文本页位图照旧抽。
    """
    meta = _pdf_collect(path, limit)
    total = meta["images_total"] + meta["scan_total"]
    return meta["items"], total, meta["capped"]


def _pdf_images(path: str) -> list[dict]:
    """PDF 全部可转写图（受 MAX_DOC_IMAGES 封顶；完整预算版见 `_pdf_collect`）。"""
    return _pdf_images_limited(path, MAX_DOC_IMAGES)[0]


def extract_images(file_path: str) -> list[dict]:
    """按扩展名抽文档内嵌图。返回 [{data: bytes, label: str}]。

    **不抛异常**：任何失败都返回空列表，让调用方照常入库正文。
    """
    ext = Path(file_path).suffix.lower()
    try:
        if ext == ".docx":
            return _docx_images(file_path)
        if ext == ".pptx":
            return _pptx_images(file_path)
        if ext == ".pdf":
            return _pdf_images(file_path)
    except Exception:  # noqa: BLE001
        return []
    return []


def _save_media(kb_id: str | None, data: bytes) -> str:
    """落盘到 kb_media，返回带 kbimg 标记的 tag；无 kb 上下文返回空串。"""
    if not kb_id:
        return ""
    try:
        from kb import kb_media as _km

        media_name = _km.save_media(kb_id, data, _ext_of(data))
        return f"〔kbimg:{kb_id}:{media_name}〕" if media_name else ""
    except Exception:  # noqa: BLE001
        return ""


def _describe_pdf(file_path: str, limit: int) -> tuple[dict[int, str], str, str]:
    """PDF 描述核心：返回 (by_page, appendix, images_text)。

    by_page   文本页内嵌插图的说明（0 起页码 → 说明块，供 load_document 贴回该页正文）
    appendix  扫描页识别结果（整页 Markdown，带 `<!-- 第 N 页 -->` 锚点）
    images_text 所有内嵌插图的汇总段（旧式附录；供 describe_document_images 平铺）
    """
    meta = _pdf_collect(file_path, limit)
    items = meta["items"]
    images_total = meta["images_total"]
    scan_total = meta["scan_total"]
    if not items and not scan_total:
        return {}, "", ""

    from kb import kb_media as _km

    kb_id = _km.kb_id_from_path(file_path)

    started = time.time()
    by_page: dict[int, list[str]] = {}
    image_lines: list[str] = []
    scan_lines: list[str] = []
    image_done = scan_done = 0
    timed_out = False

    for it in items:
        if time.time() - started > _MAX_SECONDS:
            timed_out = True
            break
        tag = _save_media(kb_id, it["data"])
        kind = it["kind"]
        desc = _describe_bytes(it["data"], mode=("page" if kind == "scan_page" else "image"))
        if kind == "image":
            image_done += 1
            line = (
                f"图 {image_done}（{it['label']}）{tag}：{desc}"
                if desc else
                f"图 {image_done}（{it['label']}）{tag}：〔图片，未生成说明〕"
            )
            image_lines.append(line)
            by_page.setdefault(it["page"], []).append(line)
        else:
            scan_done += 1
            body = desc if desc else "〔本页未生成文字说明〕"
            scan_lines.append(f"<!-- 第 {it['page'] + 1} 页 -->\n{tag}{body}")

    # —— 内嵌插图汇总段 ——
    images_text = ""
    if images_total:
        header = f"【文档插图】本文档共 {images_total} 张图片"
        missing = max(images_total - image_done, 0)
        if missing > 0:
            header += f"，已提取前 {image_done} 张的说明。\n" + _OVERSIZE_HINT.format(n=missing)
        elif image_done > 0:
            header += f"，共 {image_done} 张，均附说明。"
        images_text = "\n".join([header, *image_lines])

    # —— 扫描页识别段 ——
    appendix = ""
    if scan_total:
        missing_scan = max(scan_total - scan_done, 0)
        if missing_scan == 0:
            head = f"【扫描页识别】本文档共 {scan_total} 页缺少文字层，均已识别。"
        elif scan_done > 0:
            head = f"【扫描页识别】本文档共 {scan_total} 页缺少文字层，已识别前 {scan_done} 页。"
        else:
            head = f"【扫描页识别】本文档共 {scan_total} 页缺少文字层，本次未生成页面说明。"
        parts = [head]
        if missing_scan > 0:
            parts.append(_SCAN_PAGE_HINT.format(n=missing_scan))
        if timed_out:
            parts.append("（本次识别到此为止，其余页面暂未识别。）")
        parts.extend(scan_lines)
        appendix = "\n".join(parts)

    return {k: "\n".join(v) for k, v in by_page.items()}, appendix, images_text


def describe_pdf_illustrations(file_path: str, limit: int = MAX_DOC_IMAGES) -> tuple[dict[int, str], str]:
    """PDF 插图/扫描页说明，拆成「按页内嵌插图」与「附录（扫描页）」。

    `load_document` 用 by_page 把插图说明贴回对应页正文（引用页码才准）；
    扫描页没有文字层、没有对应正文页，统一进 appendix（`image_description`）。
    """
    by_page, appendix, _ = _describe_pdf(file_path, limit)
    return by_page, appendix


def describe_document_images(file_path: str, limit: int = MAX_DOC_IMAGES) -> str:
    """抽图 → 过滤去重 → 转写 → 拼成可入库的一段文字。

    返回空串表示"这篇文档没有值得写的图"（调用方据此不加任何段落，
    保证无图文档的入库内容与改动前完全一致）。

    ★ 2026-12-27（出题带图第二档）：路径在 kb_sources/kb_media 下时解析出
    kb_id，每张图转写前先把字节落盘（kb/kb_media.py），行里带
    〔kbimg:{kb_id}:{filename}〕引用标记 —— 标记随片段进 Chroma，出题时
    模型据此把原图引用进题目 images 字段。解析不出 kb_id 时保持旧行格式。
    """
    ext = Path(file_path).suffix.lower()
    if ext == ".pdf":
        # 平铺版：内嵌插图 + 扫描页都拼成一段附录（旧调用方 / 测试用）；
        # 入库主路径走 describe_pdf_illustrations 做页内归位。
        _, appendix, images_text = _describe_pdf(file_path, limit)
        return "\n\n".join(p for p in (images_text, appendix) if p)
    if ext not in (".docx", ".pptx"):
        return ""

    # kb_id 解析不出 → media_name 全 None，行格式与改前逐字节一致
    from kb import kb_media as _km

    kb_id = _km.kb_id_from_path(file_path)

    raw = extract_images(file_path)
    if not raw:
        return ""

    total_found = len(raw)

    # 过滤 + 按字节去重（PPT 每页同一 logo 只转一次，但位置标签保留第一个）
    seen: set[str] = set()
    usable: list[dict] = []
    for it in raw:
        data = it.get("data") or b""
        if not _is_usable(data):
            continue
        key = hashlib.sha1(data).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        usable.append(it)

    if not usable:
        return ""

    picked = usable[:limit]
    truncated = len(usable) - len(picked)

    started = time.time()
    lines: list[str] = []
    done = 0
    # 表头：先说总数与上限，让模型和用户都清楚这是"设定"
    header = f"【文档插图】本文档共 {total_found} 张图片"
    if truncated > 0:
        header += f"，已提取前 {len(picked)} 张的说明。\n" + _OVERSIZE_HINT.format(
            n=truncated
        )
    else:
        header += f"，共 {len(picked)} 张，均附说明。"
    lines.append(header)

    for it in picked:
        if time.time() - started > _MAX_SECONDS:
            # 超时：写明"因篇幅/时间"停在这里，同样不能说成失败
            lines.append(f"（其余 {len(picked) - done} 张为保证响应速度暂未识别。）")
            break
        # 落盘在转写之前：转写失败（没配 key / 超时）图也在，只是暂时没说明
        tag = _save_media(kb_id, it["data"])
        try:
            desc = _describe_bytes(it["data"])
        except Exception:  # noqa: BLE001 单张失败继续下一张
            desc = None
        done += 1
        if desc:
            lines.append(f"图 {done}（{it['label']}）{tag}：{desc}")
        else:
            # 单张没转出来也要留位置，但措辞中性
            lines.append(f"图 {done}（{it['label']}）{tag}：〔图片，未生成说明〕")

    return "\n".join(lines) if len(lines) > 1 else ""


def pdf_scan_warning(file_path: str, name: str | None = None) -> str | None:
    """扫描版 PDF 入库提示：文字层几乎没有、只能按页识别前若干页。

    只对 .pdf 生效；抽前 5 页文字层判断（扫描件前几页通常就没字）。
    读不动 / 非 PDF / 有正常文字层一律返回 None —— 提示检测绝不阻断上传。

    ★ 2027-01-02 起文案对齐新行为：不再说"最多 15 张图片的说明"，而是
    "最多识别前 MAX_SCAN_PAGES 页"；扫描页本身由 `describe_pdf_illustrations`
    整页渲染后转写。
    """
    if Path(file_path).suffix.lower() != ".pdf":
        return None
    try:
        from kb import pdf_parser

        lengths = pdf_parser.page_text_lengths(file_path)
        pages = len(lengths)
        if pages <= 0:
            return None
        sample = lengths[: min(pages, 5)]
        if sum(sample) >= len(sample) * _SCAN_MIN_CHARS:
            return None
    except Exception:  # noqa: BLE001
        return None
    label = f"「{name}」" if name else "这份 PDF"
    return (
        f"{label}看起来是扫描版（共 {pages} 页，几乎没有文字层）："
        f"系统最多识别前 {MAX_SCAN_PAGES} 页的页面内容，其余页面无法检索，内容可能不全。"
        f"如需完整识别，请提供带文字层的 PDF/Word，或按页拆分成多个文件上传。"
    )


def _ext_of(data: bytes) -> str:
    """从图片字节探测真实格式（PIL 失败退 .png）。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "").lower()
        return {"jpeg": ".jpg", "png": ".png", "gif": ".gif", "bmp": ".bmp", "webp": ".webp"}.get(fmt, ".png")
    except Exception:  # noqa: BLE001
        return ".png"


def _describe_bytes(data: bytes, *, mode: str = "image") -> str | None:
    """把内存里的图片字节交给视觉模型转写。失败返回 None。

    mode="image" 普通插图/截图；mode="page" 扫描页整页（要求输出 Markdown）。
    """
    try:
        import tempfile

        from kb import image_text as image_text_mod

        # describe_image 收的是路径（内部会走 doc_extract 的容错解码），
        # 这里落一个临时文件再调，用完即删。
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(data)
            tmp = f.name
        try:
            # describe_image 内部已吞异常，但万一它自己炸（比如模块导入问题），
            # 这里再兜一层：单张图转不出来绝不能中断整份文档。
            return image_text_mod.describe_image(tmp, mode=mode)
        except Exception:  # noqa: BLE001
            return None
        finally:
            try:
                Path(tmp).unlink()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None
