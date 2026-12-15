"""Storage abstraction for local disk and Vercel Blob.

Document rows persist an opaque *reference*:

- local backend: an absolute filesystem path (backwards compatible)
- Vercel Blob: ``blob:<pathname>``

Call sites must resolve references through :func:`get_storage` instead of
calling ``Path``/``open`` directly so the same code works in both modes.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Iterator, Protocol, runtime_checkable
from urllib.parse import quote

from app.config import settings

BLOB_SCHEME = "blob:"


class StorageError(RuntimeError):
    """Raised when a storage operation cannot be completed."""


class StorageNotFound(StorageError):
    """Raised when a referenced object does not exist."""


def is_blob_ref(ref: str) -> bool:
    return ref.startswith(BLOB_SCHEME)


def make_blob_ref(pathname: str) -> str:
    return f"{BLOB_SCHEME}{pathname.lstrip('/')}"


def blob_pathname(ref: str) -> str:
    if not is_blob_ref(ref):
        raise StorageError(f"Not a blob reference: {ref}")
    return ref[len(BLOB_SCHEME) :]


def content_disposition(filename: str) -> str:
    """Build an RFC 6266 attachment header that survives non-ASCII names."""
    return f"attachment; filename*=UTF-8''{quote(filename)}"


@runtime_checkable
class Storage(Protocol):
    def save_upload(
        self, store_id: int, filename: str, data: bytes, content_type: str | None = None
    ) -> str:
        """Persist a store document and return its reference."""

    def save_export(
        self, filename: str, data: bytes, content_type: str = "application/pdf"
    ) -> str:
        """Persist a generated export (dispute letter) and return its reference."""

    def save_demo(self, filename: str, source: Path) -> str:
        """Persist a generated demo fixture and return its reference."""

    def materialized(self, ref: str) -> AbstractContextManager[Path]:
        """Yield a local path for parsing/reading.

        Implementations may cache the downloaded copy; the path is valid for the
        lifetime of the process's temp directory, not just the context block.
        """

    def read_bytes(self, ref: str) -> bytes: ...

    def open_chunks(self, ref: str, chunk_size: int = 256 * 1024) -> Iterator[bytes]: ...

    def exists(self, ref: str) -> bool: ...

    def size(self, ref: str) -> int | None: ...

    def delete(self, ref: str) -> None: ...

    def delete_store(self, store_id: int) -> None: ...


def _storage_backend() -> str:
    return settings.storage_backend


_storage: Storage | None = None


def get_storage() -> Storage:
    """Return the configured storage backend (cached per process)."""
    global _storage
    if _storage is None:
        if _storage_backend() == "vercel_blob":
            from app.storage.blob import VercelBlobStorage

            _storage = VercelBlobStorage()
        else:
            from app.storage.local import LocalStorage

            _storage = LocalStorage()
    return _storage


def reset_storage() -> None:
    """Clear the cached backend (used by tests when settings change)."""
    global _storage
    _storage = None


__all__ = [
    "BLOB_SCHEME",
    "Storage",
    "StorageError",
    "StorageNotFound",
    "blob_pathname",
    "content_disposition",
    "get_storage",
    "is_blob_ref",
    "make_blob_ref",
    "reset_storage",
]
