"""对带版本的引用制作只用于本次预览的原件副本。"""

import hashlib
import re
import tempfile
from pathlib import Path

from fastapi import HTTPException


def verified_copy(source: Path, version: str) -> tuple[tempfile.TemporaryDirectory, Path]:
    """调用者先检查库权限与登记名称，使用完毕后释放临时目录。"""
    if not re.fullmatch(r"[0-9a-f]{64}", version):
        raise HTTPException(400, "引用版本格式错误")
    if source.is_symlink() or not source.is_file():
        raise HTTPException(404, "引用原件已移除")
    folder = tempfile.TemporaryDirectory(prefix="kb-citation-")
    snapshot = Path(folder.name) / source.name
    try:
        digest = hashlib.sha256()
        with source.open("rb") as reader, snapshot.open("xb") as writer:
            for block in iter(lambda: reader.read(256 * 1024), b""):
                digest.update(block)
                writer.write(block)
        if digest.hexdigest() != version:
            raise HTTPException(409, "原件已更新，当前文件与引用版本不同。请重新提问获取最新依据。")
        return folder, snapshot
    except FileNotFoundError as exc:
        folder.cleanup()
        raise HTTPException(404, "引用原件已移除") from exc
    except BaseException:
        folder.cleanup()
        raise
