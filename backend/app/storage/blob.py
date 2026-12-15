"""Vercel Blob storage for serverless deployments.

Private blobs are written with ``put_blob`` and read back through authenticated
app routes (the browser never receives a direct blob URL). Parsers need a local
file, so blobs are materialized into the function's ``/tmp`` directory with a
small etag-free cache and size-capped eviction.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import mimetypes
from pathlib import Path
import tempfile
import uuid
from typing import Any, Iterator

from app.config import settings
from app.storage.base import (
    StorageError,
    StorageNotFound,
    blob_pathname,
    make_blob_ref,
)

_TEMP_ROOT = Path(tempfile.gettempdir()) / "camguard"
_TEMP_BUDGET_BYTES = 300 * 1024 * 1024


def _blob_module() -> Any:
    """Import the sync Blob SDK lazily so local installs stay lightweight."""
    try:
        from vercel.blob import sync as blob
    except ImportError as exc:  # pragma: no cover - deployment misconfiguration
        raise StorageError(
            "vercel-blob is not installed. Run `pip install vercel-blob`."
        ) from exc
    return blob


def _is_not_found(exc: Exception) -> bool:
    return type(exc).__name__ in {"BlobNotFoundError", "NotFoundError"}


def _guess_content_type(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def _temp_path(pathname: str) -> Path:
    suffix = Path(pathname).suffix or ".bin"
    return _TEMP_ROOT / f"{hashlib.sha1(pathname.encode('utf-8')).hexdigest()[:24]}{suffix}"


def _evict_temp_cache() -> None:
    """Keep the materialized cache below the budget; oldest files go first."""
    if not _TEMP_ROOT.exists():
        return
    entries: list[tuple[float, int, Path]] = []
    total = 0
    for path in _TEMP_ROOT.glob("*"):
        try:
            stat = path.stat()
        except OSError:
            continue
        if path.is_file():
            entries.append((stat.st_mtime, stat.st_size, path))
            total += stat.st_size
    if total <= _TEMP_BUDGET_BYTES:
        return
    for _mtime, size, path in sorted(entries):
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        if total <= _TEMP_BUDGET_BYTES:
            break


class VercelBlobStorage:
    """Private-object storage backed by Vercel Blob."""

    def __init__(self) -> None:
        self._prefix = settings.blob_prefix.strip("/")

    def _key(self, pathname: str) -> str:
        pathname = pathname.lstrip("/")
        return f"{self._prefix}/{pathname}" if self._prefix else pathname

    def save_upload(
        self, store_id: int, filename: str, data: bytes, content_type: str | None = None
    ) -> str:
        blob = _blob_module()
        pathname = self._key(
            f"stores/{store_id}/{uuid.uuid4().hex[:8]}_{Path(filename).name or 'upload.pdf'}"
        )
        blob.put_blob(
            pathname,
            data,
            access="private",
            content_type=content_type or _guess_content_type(filename),
        )
        return make_blob_ref(pathname)

    def save_export(
        self, filename: str, data: bytes, content_type: str = "application/pdf"
    ) -> str:
        blob = _blob_module()
        pathname = self._key(f"exports/{Path(filename).name}")
        blob.put_blob(
            pathname,
            data,
            access="private",
            content_type=content_type,
            allow_overwrite=True,
        )
        return make_blob_ref(pathname)

    def save_demo(self, filename: str, source: Path) -> str:
        blob = _blob_module()
        pathname = self._key(f"demo/{Path(filename).name}")
        blob.put_blob(
            pathname,
            source.read_bytes(),
            access="private",
            content_type=_guess_content_type(filename),
            allow_overwrite=True,
        )
        return make_blob_ref(pathname)

    @contextmanager
    def materialized(self, ref: str) -> Iterator[Path]:
        pathname = blob_pathname(ref)
        target = _temp_path(pathname)
        if target.exists():
            yield target
            return

        blob = _blob_module()
        _TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        try:
            result = blob.get_blob(pathname, access="private")
        except Exception as exc:  # noqa: BLE001 - mapped to a domain error
            if _is_not_found(exc):
                raise StorageNotFound(f"Blob not found: {pathname}") from exc
            raise StorageError(f"Could not download blob {pathname}: {exc}") from exc

        target.write_bytes(result.body)
        _evict_temp_cache()
        yield target

    def read_bytes(self, ref: str) -> bytes:
        pathname = blob_pathname(ref)
        blob = _blob_module()
        try:
            return blob.get_blob(pathname, access="private").body
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                raise StorageNotFound(f"Blob not found: {pathname}") from exc
            raise StorageError(f"Could not download blob {pathname}: {exc}") from exc

    def open_chunks(self, ref: str, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
        pathname = blob_pathname(ref)
        blob = _blob_module()
        try:
            with blob.stream_blob(pathname, access="private") as chunks:
                for chunk in chunks:
                    yield chunk
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                raise StorageNotFound(f"Blob not found: {pathname}") from exc
            raise StorageError(f"Could not stream blob {pathname}: {exc}") from exc

    def exists(self, ref: str) -> bool:
        pathname = blob_pathname(ref)
        blob = _blob_module()
        try:
            blob.head_blob(pathname)
            return True
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return False
            raise StorageError(f"Could not inspect blob {pathname}: {exc}") from exc

    def size(self, ref: str) -> int | None:
        pathname = blob_pathname(ref)
        blob = _blob_module()
        try:
            return int(blob.head_blob(pathname).size)
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return None
            raise StorageError(f"Could not inspect blob {pathname}: {exc}") from exc

    def delete(self, ref: str) -> None:
        pathname = blob_pathname(ref)
        blob = _blob_module()
        try:
            blob.delete_blob([pathname])
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return
            raise StorageError(f"Could not delete blob {pathname}: {exc}") from exc

    def delete_store(self, store_id: int) -> None:
        blob = _blob_module()
        prefix = self._key(f"stores/{store_id}/")
        pending: list[str] = []
        for entry in blob.query_blobs(prefix=prefix):
            pathname = getattr(entry, "pathname", None)
            if pathname:
                pending.append(pathname)
            if len(pending) >= 900:
                blob.delete_blob(pending)
                pending = []
        if pending:
            blob.delete_blob(pending)
