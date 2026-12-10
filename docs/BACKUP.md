# Backup and Restore

## What must be backed up

1. **Database** — organizations, users, portfolios, stores, documents metadata, rulebooks, statements,
   line items, findings, disputes, events, jobs, audit log.
2. **Uploaded files** — `UPLOAD_DIR` (default `data/uploads`).
3. **Generated exports** — `EXPORT_DIR` (default `data/exports`). These can be regenerated, but
   back them up if they are treated as records.

Use the helper script to snapshot SQLite databases and copy file directories:

```powershell
.\.venv\Scripts\python.exe scripts\backup.py --output data\backups
```

The script:
- uses SQLite's online backup API for a consistent copy;
- invokes `pg_dump` for PostgreSQL when available;
- copies `UPLOAD_DIR` and `EXPORT_DIR`;
- writes a `manifest.json` with timestamps and counts.

## Recommended schedule

- **Daily** incremental/automated database + file backup.
- **Weekly** full backup copied off-host.
- **Monthly** restore test into a non-production environment.
- **Before upgrades** take a manual backup and record the Alembic revision
  (`alembic current`).

## Restore procedure

1. Stop the backend.
2. Restore the database (SQLite file or `pg_restore`/`psql` for PostgreSQL).
3. Restore `UPLOAD_DIR` and `EXPORT_DIR` to the configured paths.
4. Run `alembic upgrade head`.
5. Start the backend and verify `/health`, login, and a known statement audit.

## Security

- Backups contain lease and financial documents. Encrypt backups at rest (BitLocker, disk encryption,
  or an encrypted object store) and restrict access.
- Do not commit backups to git. `data/backups/` is gitignored.
- Store `AUTH_SECRET` and SMTP credentials in a secrets manager, not in the backup manifest.
