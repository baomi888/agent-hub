"""Account-scoped original storage. Physical sharing never grants file access."""
import filecmp
import hashlib
import os
import tempfile
from pathlib import Path

from fastapi import HTTPException
from filelock import FileLock, Timeout

from core import config, quota
from kb import pipelines

MB = 1024 ** 2


def originals(owner):
    for kid in pipelines.owned_kb_ids(owner):
        for f in Path(pipelines.source_dir(kid)).glob("*"):
            if f.is_file() and not f.is_symlink():
                yield f


def storage(owner):
    limit = None if quota._is_admin(owner) else (500 if quota._vip_ok(owner) else 100) * MB
    return {"used": sum(f.stat().st_size for f in originals(owner)), "limit": limit}


def publish(owner, kid, staged, charge=True):
    """Commit an upload batch only after checking capacity under a cross-process lock."""
    root = Path(config.DATA_DIR)
    lock = root / ("kb-" + hashlib.sha256(owner.encode()).hexdigest() + ".lock")
    saved = []
    try:
        with FileLock(str(lock), timeout=10):
            if pipelines.owner_of(kid) != owner:
                raise HTTPException(404, "资料库不存在")
            files = list(originals(owner))
            usage = storage(owner)
            delta = total = 0
            for src, name in staged:
                dest = Path(pipelines.source_path(kid, name))
                size = src.stat().st_size
                total += size
                if dest.exists():
                    if dest.is_symlink() or not filecmp.cmp(src, dest, shallow=False):
                        raise HTTPException(409, "已有同名文件，请改名后再上传")
                else:
                    delta += size
                saved.append((str(dest), name))
            if usage["limit"] and delta and usage["used"] + delta > usage["limit"]:
                raise HTTPException(413, "资料库空间不足，请先删除不需要的资料")
            if charge and total:
                quota.consume(owner, "upload", (total + MB - 1) // MB)
            created = []
            try:
                for (src, _), (path, _) in zip(staged, saved, strict=True):
                    dest = Path(path)
                    if dest.exists():
                        continue
                    duplicate = next((f for f in files if f.exists() and filecmp.cmp(src, f, shallow=False)), None)
                    if duplicate:
                        try:
                            os.link(duplicate, dest)
                        except FileExistsError:
                            raise
                        except OSError:
                            os.link(src, dest)
                    else:
                        os.link(src, dest)
                    created.append(dest)
                    files.append(dest)
            except Exception:
                for f in created:
                    f.unlink(missing_ok=True)
                raise
            return saved
    except Timeout as exc:
        raise HTTPException(503, "资料库正在保存其他文件，请稍后重试") from exc


def import_bytes(owner, kid, name, content):
    with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as folder:
        src = Path(folder) / "incoming"
        src.write_bytes(content)
        publish(owner, kid, [(src, name)], charge=False)
