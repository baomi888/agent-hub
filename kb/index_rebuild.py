"""Recoverable copy-on-write rebuild for Chroma's single-collection rename API."""

import hashlib
import logging
from pathlib import Path

from chromadb.errors import InvalidCollectionException
from filelock import FileLock

_log = logging.getLogger(__name__)


def _names(name):
    key = hashlib.sha256(name.encode()).hexdigest()[:32]
    return f"ah-stage-{key}", f"ah-backup-{key}"


def _lock(name, directory):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    return FileLock(str(path / (_names(name)[0] + ".lock")), timeout=600)


def _get(client, name):
    try:
        return client.get_collection(name)
    except InvalidCollectionException:
        return None


def _remove(client, name):
    if _get(client, name) is not None:
        client.delete_collection(name)


def _restore(client, name, backup):
    live = _get(client, name)
    if live is None:
        previous = _get(client, backup)
        if previous is not None:
            previous.modify(name=name)
            live = previous
    return live


def open_collection(client, name, directory):
    """Recover a crash between the two renames; never expose staging data."""
    live = _get(client, name)
    if live is not None:
        return live
    with _lock(name, directory):
        return _restore(client, name, _names(name)[1])


def recover_interrupted(client, names, directory):
    collections = {c.name if hasattr(c, "name") else str(c) for c in client.list_collections()}
    for name in names:
        if name not in collections and _names(name)[1] in collections:
            open_collection(client, name, directory)


def replace(client, name, directory, build):
    """Build in isolation, then publish. A failed publish preserves the previous index."""
    stage, backup = _names(name)
    with _lock(name, directory):
        live = _restore(client, name, backup)
        _remove(client, stage)
        _remove(client, backup)
        vs = None
        try:
            vs = build(stage)
            if live is not None:
                live.modify(name=backup)
            vs._collection.modify(name=name)
        except Exception:
            # A backend may commit a rename and then raise. Inspect the durable
            # identity before treating publication as failed.
            published = _get(client, name)
            if vs is None or published is None or published.id != vs._collection.id:
                _restore(client, name, backup)
                _remove(client, stage)
                raise
            _log.warning("Index %s published despite rename error", name)
        try:
            _remove(client, backup)
        except Exception:
            _log.exception("Published index %s; backup cleanup deferred", name)
        return vs


def delete(client, name, directory):
    """Deletion includes any interrupted rebuild's private collections."""
    with _lock(name, directory):
        stage, backup = _names(name)
        for target in (stage, backup, name):
            _remove(client, target)
