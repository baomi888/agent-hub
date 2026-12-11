"""Bounded access to original images referenced by KB retrieval results.

Only ``metadata.source`` (the stored logical filename) is used to locate an
image. The ingestion-time ``source_path`` may contain an obsolete or untrusted
absolute path and is never followed. Failures leave ordinary text RAG usable.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from core import config, doc_extract

MAX_IMAGES = 3
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
_MAX_DESCRIPTION_CHARS = 500


def _safe_component(value: Any) -> bool:
    """Accept a single logical filename/KB id on both Windows and POSIX."""
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value not in {".", ".."}
        and not any(c in value for c in "/\\:")
        and all(c.isprintable() for c in value)
    )


def _image_sources(docs_scores: Iterable) -> Iterator[str]:
    seen: set[str] = set()
    for item in docs_scores:
        try:
            doc = item[0]
            metadata = doc.metadata or {}
            source = metadata.get("source")
            if not _safe_component(source) or source in seen:
                continue
            is_card = str(getattr(doc, "page_content", "") or "").lstrip().startswith("【图片】")
            if Path(source).suffix.lower() not in _IMAGE_EXTENSIONS and not (is_card or metadata.get("image")):
                continue
            seen.add(source)
            yield source
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            continue


def count_kb_image_hits(docs_scores: Iterable) -> int:
    """Count distinct retrieved image sources without touching storage/models."""
    return sum(1 for _ in _image_sources(docs_scores))


def _image_paths(uid: str, kb_id: str, docs_scores: Iterable, limit: int) -> list[tuple[str, Path]]:
    from kb import pipelines

    try:
        if not uid or limit <= 0 or not _safe_component(kb_id):
            return []
        owner = pipelines.owner_of(kb_id)
        if owner is None and kb_id.startswith("kb_") and _safe_component(kb_id[3:]):
            # Authorize the same logical ID used to read from disk.
            kb_id = kb_id[3:]
            owner = pipelines.owner_of(kb_id)
        if not owner or (owner != uid and not pipelines.is_public(kb_id)):
            return []

        # Verify the KB directory itself as well as each file: a symlink/junction
        # for a whole KB must not let its owner read a different KB's originals.
        root = (Path(config.DATA_DIR) / "kb_sources").resolve()
        directory = Path(pipelines.source_dir(kb_id)).resolve()
        if directory != root / kb_id:
            return []
        paths: list[tuple[str, Path]] = []
        for source in _image_sources(docs_scores):
            candidate = Path(pipelines.source_path(kb_id, source))
            try:
                resolved = candidate.resolve()
                if candidate.is_symlink() or resolved.parent != directory or not resolved.is_file():
                    continue
            except (OSError, RuntimeError, ValueError):
                continue
            paths.append((source, resolved))
            if len(paths) >= min(limit, MAX_IMAGES):
                break
        return paths
    except Exception:  # noqa: BLE001 -- optional image enrichment must fail closed
        return []


def images_for_docs(uid: str, kb_id: str, docs_scores: Iterable, limit: int = MAX_IMAGES) -> list[str]:
    """Return bounded, distinct image data URLs for an authorized KB reader."""
    images = []
    for _, path in _image_paths(uid, kb_id, docs_scores, limit):
        try:
            image = doc_extract.image_to_data_url(str(path))
            if image and image not in images:
                images.append(image)
        except Exception:  # noqa: BLE001 -- one damaged image cannot break chat
            continue
    return images


def describe_kb_images(
    uid: str, kb_id: str, docs_scores: Iterable, limit: int = MAX_IMAGES
) -> list[tuple[str, str]]:
    """Describe a bounded set of originals using the existing serialized vision path.

    Each pair is ``(logical source filename, description)``; unavailable or failed
    images are omitted. Callers run this synchronous work in a worker thread.
    """
    from kb import image_text

    descriptions = []
    for source, path in _image_paths(uid, kb_id, docs_scores, limit):
        try:
            body = image_text.describe_image(str(path))
            if body and body.strip():
                descriptions.append((source, body.strip()[:_MAX_DESCRIPTION_CHARS]))
        except Exception:  # noqa: BLE001 -- vision failures preserve textual RAG
            continue
    return descriptions


def describe_text(descriptions: Iterable[tuple[str, str]]) -> str:
    """Format successful descriptions as source-labelled reference material."""
    return "\n\n".join(f"【知识库图片：{source}】\n{body}" for source, body in descriptions)
