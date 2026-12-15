"""Local filesystem storage (development, tests, and the pre-serverless default)."""

from __future__ import annotations

from contextlib import contextmanager
import shutil
from pathlib import Path
import uuid
from typing import Iterator

from app.config import settings
from app.storage.base import StorageNotFound


def _safe_filename(filename: str) -> str:
    return Path(filename).name or "upload.pdf"


class LocalStorage:
    """Stores uploads under ``upload_dir`` and exports under ``export_dir``."""

    def save_upload(
        self, store_id: int, filename: str, data: bytes, content_type: str | None = None
    ) -> str:
        dest_dir = settings.upload_dir / f"store_{store_id}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{uuid.uuid4().hex[:8]}_{_safe_filename(filename)}"
        dest.write_bytes(data)
        return str(dest.resolve())

    def save_export(
        self, filename: str, data: bytes, content_type: str = "application/pdf"
    ) -> str:
        settings.export_dir.mkdir(parents=True, exist_ok=True)
        dest = settings.export_dir / _safe_filename(filename)
        dest.write_bytes(data)
        return str(dest.resolve())

    def save_demo(self, filename: str, source: Path) -> str:
        dest_dir = settings.upload_dir / "demo"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / _safe_filename(filename)
        shutil.copyfile(source, dest)
        return str(dest.resolve())

    @contextmanager
    def materialized(self, ref: str) -> Iterator[Path]:
        path = Path(ref)
        if not path.exists():
            raise StorageNotFound(f"File not found: {path.name}")
        yield path

    def read_bytes(self, ref: str) -> bytes:
        path = Path(ref)
        if not path.exists():
            raise StorageNotFound(f"File not found: {path.name}")
        return path.read_bytes()

    def open_chunks(self, ref: str, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
        path = Path(ref)
        if not path.exists():
            raise StorageNotFound(f"File not found: {path.name}")
        with path.open("rb") as handle:
            while chunk := handle.read(chunk_size):
                yield chunk

    def exists(self, ref: str) -> bool:
        return Path(ref).exists()

    def size(self, ref: str) -> int | None:
        try:
            return Path(ref).stat().st_size
        except OSError:
            return None

    def delete(self, ref: str) -> None:
        Path(ref).unlink(missing_ok=True)

    def delete_store(self, store_id: int) -> None:
        shutil.rmtree(settings.upload_dir / f"store_{store_id}", ignore_errors=True)
