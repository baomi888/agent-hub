"""On-demand rendering. Never persist pages across requests or users."""
import hashlib
import re
import threading
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response

# MuPDF objects must never be shared between simultaneous threads.
_lock = threading.Lock()
_headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def render_page(path, page, mode, width):
    import pymupdf
    if not _lock.acquire(timeout=8):
        raise HTTPException(503, "预览繁忙，请稍后重试")
    try:
        snapshot = Path(path).read_bytes() if mode == "exercise" else None
        document = (
            pymupdf.open(stream=snapshot, filetype="pdf") if snapshot is not None else pymupdf.open(path)
        )
        with document as doc:
            if not doc.is_pdf or doc.needs_pass or not len(doc):
                raise HTTPException(422, "文件加密或无法读取")
            if page < 1 or page > len(doc):
                raise HTTPException(404, "页码不存在")
            p = doc[page-1]
            w, h = p.rect.width, p.rect.height
            if mode == "info":
                return JSONResponse(dict(count=len(doc), ratio=w/h), headers=_headers)
            if mode in ("read", "ocr"):
                if mode == "ocr":
                    if w*h > 4000000:
                        raise HTTPException(413, "页面过大，请查看原页")
                    try:
                        tp = p.get_textpage_ocr(language="chi_sim+eng", dpi=144, full=True)
                        text = p.get_text(textpage=tp, sort=True)
                    except Exception as exc:
                        raise HTTPException(503, "暂时无法识别，请查看原页") from exc
                    return JSONResponse({"text":text[:30000]}, headers=_headers)
                blocks = []
                # Only reflow prose. Preserve diagrams, formulae and tables as original page regions.
                rows = list(p.get_text("blocks", sort=True, flags=pymupdf.TEXT_PRESERVE_IMAGES))
                rows.extend((*d["rect"], "", 0, 1) for d in p.get_drawings())
                bands = []
                for _x, y, _r, b, text, _, kind, *_ in sorted(rows, key=lambda v: v[1]):
                    if y >= h or b < 0:
                        continue
                    if bands and y < bands[-1][1] + 1:
                        bands[-1][1] = max(bands[-1][1], b)
                        bands[-1][2] = None
                    else:
                        bands.append([y,b,None if kind else text.strip()])
                margin = min(.14, max(0, min((min(row[0], w-row[2]) for row in rows),default=0)/w-.02))
                symbols = re.compile(r"[=∑√∫±≤≥∂∞]|[\ue000-\uf8ff�]|\d\s+\d|\s{3,}")
                for y, b, text in bands:
                    if (
                        not text
                        or ("\n" in text and min(map(len, text.splitlines())) <= 3)
                        or symbols.search(text)
                    ):
                        top = max(0,y-1)
                        blocks.append(dict(box=[margin,top/h,1-2*margin,(min(h,b+1)-top)/h]))
                    else:
                        blocks.append(dict(text=re.sub(r"(?<=[\u4e00-\u9fff])\n(?=[\u4e00-\u9fff])","",text)))
                if p.rotation or len(blocks)>180:
                    blocks = []
                return JSONResponse(dict(blocks=blocks, scan=not p.get_text().strip(), ratio=w/h), headers=_headers)
            scale = min(width/w, 3200/h, (4800000/(w*h))**0.5)
            pix = p.get_pixmap(matrix=pymupdf.Matrix(scale,scale), alpha=False)
            image = pix.tobytes("jpeg", jpg_quality=90)
            if snapshot is not None:
                return p.get_text(sort=True)[:30000], image, hashlib.sha256(snapshot).hexdigest()
            return Response(image, media_type="image/jpeg", headers=_headers)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, "无法读取这一页") from e
    finally:
        _lock.release()
