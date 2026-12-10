# Data Retention Policy

This is an operational template, not legal advice. Confirm retention periods with counsel for each
jurisdiction and lease/audit obligation.

## Data categories

| Data | Location | Default behavior |
|---|---|---|
| Organizations, users, portfolios, stores | Database | Retained until deleted by an owner/admin or the organization is deleted. |
| Lease PDFs, amendments, CAM statements | `UPLOAD_DIR/store_*` | Retained while the document/statement exists. |
| Audit findings, rulebooks, statements | Database | Retained while the portfolio/store/statement exists. |
| Dispute letters and audit workbooks | `EXPORT_DIR` | Regenerated on demand; may be cleaned by the retention script. |
| Access/audit log | `audit_logs` table | Retained for security review; recommend 12–24 months minimum. |

## Recommended policy

1. **Active matters:** retain lease, CAM statement, audit, and dispute records for the full audit
   lookback period plus the applicable statute of limitations (often 3–7 years; confirm locally).
2. **Closed matters:** retain for the contractual/statutory period, then delete in a documented
   batch process.
3. **Backups:** keep encrypted backups for at least the same period as the underlying records.
4. **Deletion requests:** an organization owner can delete portfolios/stores/documents through the
   API. Deleting a portfolio cascades its stores, documents, statements, findings, disputes, and
   jobs. Audit-log entries are retained for security purposes and are organization-scoped.
5. **Legal hold:** suspend retention deletion for any matter under audit, dispute, litigation, or
   regulatory hold. This software does not implement legal holds automatically.

## Cleanup script

`scripts/retention_cleanup.py` removes **orphaned upload files** and **expired export PDFs** only.
It does not delete database records by default. Run it in dry-run mode first:

```powershell
.\.venv\Scripts\python.exe scripts\retention_cleanup.py --days 365
```

Apply deletion:

```powershell
.\.venv\Scripts\python.exe scripts\retention_cleanup.py --days 365 --apply
```

Review the output and keep a log of every applied run. Database record deletion should be a
separate, reviewed operation tied to a documented retention schedule.
