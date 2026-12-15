"""Delete expired exports and orphaned upload files after a retention window.

Database records are intentionally not deleted here; use the organization/portfolio
delete APIs for a documented, reviewed record-deletion process.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models.entities import Dispute, Document  # noqa: E402


def _referenced_paths(db) -> set[str]:
    paths: set[str] = set()
    for (path,) in db.query(Document.file_path).all():
        paths.add(str(Path(path).resolve()))
    for (path,) in db.query(Dispute.letter_file_path).filter(Dispute.letter_file_path.isnot(None)).all():
        paths.add(str(Path(path).resolve()))
    return paths


def _older_than(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean expired CAM Guard files.")
    parser.add_argument("--days", type=int, default=365, help="Retention window in days.")
    parser.add_argument("--apply", action="store_true", help="Delete files; default is dry-run.")
    args = parser.parse_args()
    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 2

    if settings.storage_backend != "local":
        print(
            "Retention cleanup only operates on the local storage backend. "
            "Vercel Blob objects are removed through the portfolio/store delete APIs "
            "or a Blob lifecycle policy.",
            file=sys.stderr,
        )
        return 2

    cutoff = time.time() - args.days * 86400
    db = SessionLocal()
    try:
        referenced = _referenced_paths(db)
    finally:
        db.close()

    candidates: list[Path] = []
    if settings.upload_dir.exists():
        for path in settings.upload_dir.rglob("*"):
            if not path.is_file() or not _older_than(path, cutoff):
                continue
            if str(path.resolve()) not in referenced:
                candidates.append(path)

    if settings.export_dir.exists():
        for path in settings.export_dir.glob("*.pdf"):
            if not _older_than(path, cutoff):
                continue
            if str(path.resolve()) not in referenced:
                candidates.append(path)

    if not candidates:
        print("No expired or orphaned files found.")
        return 0

    for path in candidates:
        action = "DELETE" if args.apply else "WOULD DELETE"
        print(f"{action} {path}")
        if args.apply:
            path.unlink(missing_ok=True)

    print(f"{len(candidates)} file(s) {'deleted' if args.apply else 'would be deleted'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
