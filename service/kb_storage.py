"""Account-scoped original storage. Physical sharing never grants file access."""
import hashlib
import os
import re
import shutil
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


def _same_bytes(left, right):
    """按字节比较，避免同尺寸、同时间戳文件命中旧比较缓存。"""
    if left.stat().st_size != right.stat().st_size:
        return False
    with left.open("rb") as a, right.open("rb") as b:
        while True:
            block = a.read(128 * 1024)
            if block != b.read(128 * 1024):
                return False
            if not block:
                return True


def _resolve_uploads(owner, kid, staged):
    """持有账号文件锁时调用。已有原件、旧索引记录和同批新文件均占用名称。"""
    known = set(pipelines.get_file_names(owner, kid))
    chosen = {}
    for src, name in staged:
        stem, ext = os.path.splitext(name)

        def numbered(number, stem=stem, ext=ext):
            suffix = "" if number == 1 else f" ({number})"
            return stem[: pipelines.NAME_MAX_BODY - len(suffix)] + suffix + ext

        # 先检查原名和现存编号，避免删掉较小编号后重试又生成一份。
        candidates = {1}
        for other in known | chosen.keys():
            match = re.search(r" \(([0-9]{1,9})\)$", os.path.splitext(other)[0])
            if match and numbered(int(match[1])) == other:
                candidates.add(int(match[1]))
        for number in sorted(candidates):
            candidate = numbered(number)
            existing = chosen.get(candidate, Path(pipelines.source_path(kid, candidate)))
            if existing.is_symlink():
                raise HTTPException(409, "原件路径异常，请检查资料库")
            if existing.is_file() and _same_bytes(src, existing):
                chosen.setdefault(candidate, src)
                break
        else:
            number = 1
            while True:
                candidate = numbered(number)
                dest = Path(pipelines.source_path(kid, candidate))
                if dest.is_symlink():
                    raise HTTPException(409, "原件路径异常，请检查资料库")
                if candidate not in known and candidate not in chosen:
                    if not dest.exists() or (dest.is_file() and _same_bytes(src, dest)):
                        chosen[candidate] = src
                        break
                number += 1
    return [(src, name) for name, src in chosen.items()]


def publish(owner, kid, staged, charge=True, *, keep_both=False):
    """Commit an upload batch only after checking capacity under a cross-process lock."""
    root = Path(config.DATA_DIR)
    lock = root / ("kb-" + hashlib.sha256(owner.encode()).hexdigest() + ".lock")
    saved = []
    try:
        with FileLock(str(lock), timeout=10):
            if pipelines.owner_of(kid) != owner:
                raise HTTPException(404, "资料库不存在")
            files = list(originals(owner))
            if keep_both:
                staged = _resolve_uploads(owner, kid, staged)
            usage = storage(owner)
            delta = total = 0
            for src, name in staged:
                dest = Path(pipelines.source_path(kid, name))
                size = src.stat().st_size
                total += size
                if dest.exists():
                    if dest.is_symlink() or not _same_bytes(src, dest):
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
                        if dest.is_symlink() or not _same_bytes(src, dest):
                            raise HTTPException(409, "保存时原件已变化，请重新上传")
                        continue
                    duplicate = next(
                        (f for f in files if f.is_file() and not f.is_symlink() and _same_bytes(src, f)),
                        None,
                    )
                    try:
                        os.link(duplicate or src, dest)
                    except FileExistsError:
                        raise
                    except OSError:
                        # 不支持硬链接的文件系统也只能独占新建，禁止覆盖已有原件。
                        with src.open("rb") as reader, dest.open("xb") as writer:
                            created.append(dest)
                            shutil.copyfileobj(reader, writer)
                    else:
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
