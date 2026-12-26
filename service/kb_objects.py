"""Optional private S3 archive. Explicit operator sync only, never export on startup."""
import hashlib
import os
import tempfile
from pathlib import Path

from kb import pipelines


def client():
    import boto3  # Optional operator dependency: pip install boto3

    return boto3.client("s3", endpoint_url=os.environ.get("KB_S3_ENDPOINT"))


def sync(owner, kid, name, *, restore_digest=None, store=None):
    """Archive an owned original or restore a missing file from a known SHA-256."""
    if pipelines.owner_of(kid) != owner or name not in pipelines.get_file_names(owner, kid):
        raise FileNotFoundError(name)
    source = Path(pipelines.source_path(kid, name))
    if source.is_symlink():
        raise ValueError("invalid original")
    bucket = os.environ["KB_S3_BUCKET"]
    prefix = "originals/" + hashlib.sha256(owner.encode()).hexdigest() + "/"
    remote = store if store is not None else client()
    if restore_digest is None:
        with source.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
            remote.upload_fileobj(stream, bucket, prefix + digest)
            return digest
    if len(restore_digest) != 64 or any(c not in "0123456789abcdef" for c in restore_digest):
        raise ValueError("invalid digest")
    if source.exists():
        raise FileExistsError(name)
    from service.kb_storage import publish

    source.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        candidate = Path(tmp) / "original"
        remote.download_file(bucket, prefix + restore_digest, str(candidate))
        with candidate.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != restore_digest:
                raise ValueError("checksum mismatch")
        publish(owner, kid, [(candidate, name)], charge=False)
    return restore_digest
