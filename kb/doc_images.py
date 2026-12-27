"""文档内嵌插图提取与转写（方案 A，2026-12-03）。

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
| .pdf  | `pypdf` 的 `page.images` | 第 N 页 |

**决定不装 PyMuPDF**：`pypdf 6.19.0` 已装且实测能抽图，
二进制包有兼容风险，没必要为了同一件事多一个重依赖。

## 上限 15 张，而且必须让用户知道这是"设定"

用户明确要求（原话）：
> 要说明只能分析最多15张图，不然用户不知道你是因为设定才不能这样分析文档的图片的，
> 要让用户知道不是我们系统出错了

所以超限时入库文本里要写：
    【文档插图】本文档共 23 张图片，已提取前 15 张的说明。
    （其余 8 张为保证响应速度暂未识别；如需分析指定图片，可单独上传该图。）

**措辞禁止出现**「失败」「错误」「损坏」「无法读取」—— 那会让用户以为产品坏了。
未超限时**不加**这句话（避免噪音）。

## 失败绝不阻断上传

抽图抛异常、单张解码失败、视觉调用超时 —— 全都跳过并保留正文。
`_MAX_SECONDS` 兜底：到点停止转写，已转的保留。
"""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

# 每份文档最多转写几张图。
# 一份 40 页课件可能有 60 张图，全转要 60 秒；15 张通常覆盖关键图。
MAX_DOC_IMAGES = 15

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

# 超过上限时的说明语。
# ★ 措辞是产品要求：必须像"功能边界"，不能像"故障"。
_OVERSIZE_HINT = "（其余 {n} 张为保证响应速度暂未识别；如需分析指定图片，可单独上传该图。）"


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


def _pdf_images(path: str) -> list[dict]:
    """PDF：pypdf 的 page.images 逐页取（已实测 6.19.0 可抽图）。"""
    out: list[dict] = []
    from pypdf import PdfReader

    reader = PdfReader(path)
    for i, page in enumerate(reader.pages, 1):
        try:
            imgs = list(page.images)
        except Exception:  # noqa: BLE001 某页取不到就跳，不影响其它页
            continue
        for im in imgs:
            try:
                data = im.data
            except Exception:  # noqa: BLE001
                continue
            if data:
                out.append({"data": data, "label": f"第 {i} 页"})
    return out


def _pdf_images_limited(path: str, limit: int) -> tuple[list[dict], int, bool]:
    """PDF 流式抽图：边遍历边过滤去重，只保留前 limit 张可用图。

    2026-12-16 内存保护：扫描版 PDF 动辄两三百页，原先把所有页的图片字节
    一次性读进内存再过滤（252 页 × 每页整页截图），2G 内存的部署机有 OOM 风险。
    现在图片字节只在需要时读取；候选满 limit 后只计数、不再读 bytes。

    返回 (picked, total_found, capped)：
      - total_found：文档里图片总数（只计数，不读内容）
      - capped：因达到上限提前停止提取（后面还有图没看）
    """
    from pypdf import PdfReader

    out: list[dict] = []
    seen: set[int] = set()
    total = 0
    capped = False
    reader = PdfReader(path)
    for i, page in enumerate(reader.pages, 1):
        try:
            imgs = list(page.images)
        except Exception:  # noqa: BLE001 某页取不到就跳，不影响其它页
            continue
        total += len(imgs)
        if len(out) >= limit:
            if imgs:
                capped = True
            continue
        for im in imgs:
            if len(out) >= limit:
                capped = True
                break
            try:
                data = im.data
            except Exception:  # noqa: BLE001
                continue
            if not data or not _is_usable(data):
                continue
            key = hash(data)
            if key in seen:
                continue
            seen.add(key)
            out.append({"data": data, "label": f"第 {i} 页"})
    return out, total, capped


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
    if ext not in (".docx", ".pptx", ".pdf"):
        return ""

    # kb_id 解析不出 → media_name 全 None，行格式与改前逐字节一致
    from kb import kb_media as _km

    kb_id = _km.kb_id_from_path(file_path)

    if ext == ".pdf":
        # ★ 2026-12-16 内存保护：PDF 走流式抽图（见 _pdf_images_limited），
        #   不再把所有页的图片字节一次读进内存。
        picked, total_found, capped = _pdf_images_limited(file_path, limit)
        if not picked:
            return ""
        truncated = max(0, total_found - len(picked)) if capped else 0
    else:
        raw = extract_images(file_path)
        if not raw:
            return ""

        total_found = len(raw)

        # 过滤 + 按字节去重（PPT 每页同一 logo 只转一次，但位置标签保留第一个）
        seen: set[int] = set()
        usable: list[dict] = []
        for it in raw:
            data = it.get("data") or b""
            if not _is_usable(data):
                continue
            key = hash(data)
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
        media_name = _km.save_media(kb_id, it["data"], _ext_of(it["data"])) if kb_id else None
        tag = f"〔kbimg:{kb_id}:{media_name}〕" if (kb_id and media_name) else ""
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
    """扫描版 PDF 入库提示：文字层几乎没有、只能靠转写少量图片。

    只对 .pdf 生效；抽前 5 页文字层判断（扫描件前几页通常就没字）。
    读不动 / 非 PDF / 有正常文字层一律返回 None —— 提示检测绝不阻断上传。
    """
    if Path(file_path).suffix.lower() != ".pdf":
        return None
    try:
        from pypdf import PdfReader

        reader = PdfReader(file_path)
        pages = len(reader.pages)
        if pages <= 0:
            return None
        sample = min(pages, 5)
        chars = 0
        for page in reader.pages[:sample]:
            try:
                chars += len((page.extract_text() or "").strip())
            except Exception:  # noqa: BLE001 单页读不到就跳过，不影响判定
                continue
        # 前几页平均每页不到 20 个字 → 视为扫描版 / 图片版
        if chars >= sample * 20:
            return None
    except Exception:  # noqa: BLE001
        return None
    label = f"「{name}」" if name else "这份 PDF"
    return (
        f"{label}看起来是扫描版（共 {pages} 页，几乎没有文字层）："
        f"系统最多转写其中前 {MAX_DOC_IMAGES} 张图片的说明，其余页面无法检索，内容可能不全。"
        f"如需完整识别，请提供带文字层的 PDF/Word，或先做 OCR 后再上传。"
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


def _describe_bytes(data: bytes) -> str | None:
    """把内存里的图片字节交给视觉模型转写。失败返回 None。"""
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
            return image_text_mod.describe_image(tmp)
        except Exception:  # noqa: BLE001
            return None
        finally:
            try:
                Path(tmp).unlink()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None