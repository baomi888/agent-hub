"""Private Office renditions. Only enable a trusted, isolated converter."""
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


def office_pdf(owner: str, kb_id: str, source: Path) -> Path:
    program = os.getenv("KB_PREVIEW_SOFFICE")
    if not program:
        raise HTTPException(503, "打印版暂未启用，请下载原件查看")
    if source.stat().st_size > MAX_SOURCE:
        raise HTTPException(413, "超过 30 MB，请下载原件查看")
    root = Path(config.DATA_DIR).resolve() / "kb_preview_cache"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with FileLock(str(root / "convert.lock"), timeout=2):
            _trim(root)
            digest = hashlib.sha256(repr((owner, kb_id, source.name)).encode())
            original_digest = digest.copy()
            with source.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            target = root / (digest.hexdigest() + ".pdf")
            if target.exists():
                return target
            if shutil.disk_usage(root).free < 5 * 1024 ** 3:
                raise HTTPException(503, "预览空间不足，请下载原件")
            with tempfile.TemporaryDirectory(dir=root) as tmp:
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
    except Timeout as exc:
        raise HTTPException(429, "正在转换其他文档，请稍后重试") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, "转换未完成，请重试或下载原件") from exc
