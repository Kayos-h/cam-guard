"""Create a consistent database + uploaded-files backup snapshot."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import settings  # noqa: E402


def _sqlite_path(database_url: str) -> Path | None:
    if not database_url.startswith("sqlite:///"):
        return None
    raw = database_url.removeprefix("sqlite:///")
    path = Path(raw)
    return path if path.is_absolute() else (REPO_ROOT / path)


def backup_database(dest: Path) -> str:
    url = settings.database_url
    sqlite_path = _sqlite_path(url)
    if sqlite_path is not None:
        if not sqlite_path.exists():
            raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")
        target = dest / sqlite_path.name
        with sqlite3.connect(sqlite_path) as source, sqlite3.connect(target) as target_db:
            source.backup(target_db)
        return target.name

    dump = dest / "database.dump"
    try:
        subprocess.run(
            ["pg_dump", url, "-Fc", "-f", str(dump)],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "pg_dump was not found. Install PostgreSQL client tools or back up the database separately."
        ) from exc
    return dump.name


def copy_directory(source: Path, dest: Path) -> int:
    if not source.exists():
        return 0
    target = dest / source.name
    shutil.copytree(source, target, dirs_exist_ok=True)
    return sum(1 for path in target.rglob("*") if path.is_file())


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up the CAM Guard database and files.")
    parser.add_argument("--output", default=str(REPO_ROOT / "data" / "backups"))
    args = parser.parse_args()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = Path(args.output) / timestamp
    destination.mkdir(parents=True, exist_ok=False)

    manifest: dict[str, object] = {
        "created_at": timestamp,
        "database_url_kind": settings.database_url.split(":", 1)[0],
    }
    try:
        manifest["database_file"] = backup_database(destination)
        if settings.storage_backend == "local":
            manifest["upload_files"] = copy_directory(settings.upload_dir, destination)
            manifest["export_files"] = copy_directory(settings.export_dir, destination)
        else:
            manifest["files_backup"] = "skipped (documents live in Vercel Blob)"
    except Exception as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1

    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(f"Backup written to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
