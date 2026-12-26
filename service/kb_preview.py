"""Private Office renditions. Only enable a trusted, isolated converter."""
import contextlib
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from fastapi import HTTPException
from filelock import FileLock, Timeout

from core import config

LIMIT = 1024 ** 3
MAX_SOURCE = 30 * 1024 ** 2
TTL = 86400


def _trim(root: Path, reserve: int = 0):
    total = reserve
    for item in sorted(root.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = item.stat()
        if time.time() - stat.st_mtime > TTL or total + stat.st_size > LIMIT:
            try:
                item.unlink()
                continue
            except OSError:  # Windows may still be streaming this file
                pass
        total += stat.st_size
    if total > LIMIT:
        raise HTTPException(503, "预览空间不足，请下载原件")


def _cache_root() -> Path:
    return (Path(config.DATA_DIR).resolve() / "kb_preview_cache").resolve()


def _digest(owner: str, kb_id: str, source: Path):
    """缓存键：repr((owner, kb_id, 文件名)) + 整个文件内容。"""
    d = hashlib.sha256(repr((owner, kb_id, source.name)).encode())
    with source.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            d.update(block)
    return d


def cached_pdf(owner: str, kb_id: str, source: Path) -> Path | None:
    """返回**已缓存**的转换 PDF；没有就返回 None，绝不触发转换。

    kb/page_index.fill_doc_pages 用它做 cache-only 的页码反查——引用角标
    反查页码发生在回答流式路径上，现场转换（LibreOffice 几秒）会把首字
    延迟拉爆，所以这里只认现成的缓存。读文件算 digest 对 docx（≤30MB）
    是毫秒级，可以接受。
    """
    try:
        if source.stat().st_size > MAX_SOURCE:
            return None
        target = _cache_root() / (_digest(owner, kb_id, source).hexdigest() + ".pdf")
        return target if target.is_file() else None
    except OSError:
        return None


def office_pdf(owner: str, kb_id: str, source: Path) -> Path:
    program = os.getenv("KB_PREVIEW_SOFFICE")
    if not program:
        raise HTTPException(503, "打印版暂未启用，请下载原件查看")
    if source.stat().st_size > MAX_SOURCE:
        raise HTTPException(413, "超过 30 MB，请下载原件查看")
    root = _cache_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with FileLock(str(root / "convert.lock"), timeout=2):
            _trim(root)
            digest = _digest(owner, kb_id, source)
            # ★ original_digest 必须从「仅头部」出发（保持原语义）：转换前把拷贝
            #   的内容补进去，与 digest（头部+原件内容）对比才能检出转换窗口里
            #   文件被替换的情况。2026-12-26 重构时曾误从完整 digest.copy() 出发，
            #   内容加了两次 → 恒 409「文件已更新」——线上 docx 打印版会全挂。
            original_digest = hashlib.sha256(repr((owner, kb_id, source.name)).encode())
            target = root / (digest.hexdigest() + ".pdf")
            if target.exists():
                return target
            if shutil.disk_usage(root).free < 5 * 1024 ** 3:
                raise HTTPException(503, "预览空间不足，请下载原件")
            tmp_ctx = tempfile.TemporaryDirectory(dir=root)
            try:
                tmp = tmp_ctx.name
                folder = Path(tmp)
                doc = folder / ("input" + source.suffix.lower())
                shutil.copyfile(source, doc)
                with doc.open("rb") as stream:
                    while block := stream.read(1024 * 1024):
                        original_digest.update(block)
                if original_digest.digest() != digest.digest():
                    raise HTTPException(409, "文件已更新，请重新打开")
                subprocess.run(
                    [program, "-env:UserInstallation=" + (folder / "profile").as_uri(),
                     "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp, str(doc)],
                    timeout=60, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env={**os.environ, "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp},
                )
                result = folder / "input.pdf"
                with result.open("rb") as stream:
                    if stream.read(5) != b"%PDF-":
                        raise HTTPException(422, "无法生成打印版，请下载原件")
                _trim(root, result.stat().st_size)
                result.replace(target)
                return target
            finally:
                # ★ 转换产物已进缓存，临时目录清不掉不能让整次请求变 500
                #   （2026-12-26 实测：LibreOffice profile 50+ 文件会撞上
                #   批量删除保护，清理抛异常把已成功的转换吞成 500）。
                with contextlib.suppress(Exception):
                    tmp_ctx.cleanup()
    except Timeout as exc:
        raise HTTPException(429, "正在转换其他文档，请稍后重试") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, "转换未完成，请重试或下载原件") from exc
