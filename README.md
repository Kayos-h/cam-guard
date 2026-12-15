# CAM Guard

**Tenant-Side CAM & Commercial Lease Overcharge Auditor** for multi-unit operators.

## What it does

1. **Foundation:** FastAPI + SQLAlchemy + strict Pydantic schemas with mandatory clause citations.
2. **Document ingestion:** PDF parsing with PyMuPDF + `pdfplumber`, optional OCR fallback for scanned
   PDFs, and XLSX/CSV CAM-statement import. Seven synthetic Lease/Amendment/CAM PDFs live in
   `data/samples/`.
3. **Lease abstraction:** Local `DeepSeek-R1-0528-Qwen3-8B` (Ollama/GGUF), OpenAI-compatible, or a
   deterministic regex fallback. Extracts the pro-rata share, controllable cap, admin-fee cap,
   exclusions, and audit window with verbatim citations.
4. **Deterministic audit engine:** Pure `Decimal` math for pro-rata and statement share math,
   controllable-cap semantics (non-cumulative / cumulative / compounding), admin-fee caps, excluded
   CapEx, duplicate/subtotal/credit detection, printed-total tie-out, and audit-window alerts.
5. **Dispute package & REST APIs:** Portfolio dashboard APIs + clause-cited dispute-letter Markdown
   and PDF export, with a recovery tracker.
6. **Next.js frontend:** Portfolio dashboard, rulebook verification review, side-by-side PDF proof
   viewer with fuzzy highlight confidence, recovery tracker, and async extraction progress.

## Trust and verification

- A lease rulebook is **extracted but not usable** until a human confirms it.
- The backend re-verifies every citation against the uploaded source PDFs on confirmation. Fuzzy
  matches are allowed above a confidence threshold; failures block confirmation unless an explicit
  override is requested.
- Audits require a confirmed rulebook. Dispute letters require **verified** citations, so an override
  cannot leak unverified quotes into an outward-facing legal notice.
- Rulebook provenance is persisted: extraction mode, model, prompt version, per-citation match score
  and method, warnings, and override status.
- Heuristic extraction refuses to invent missing RSF, pro-rata, or exclusion terms. Material gaps are
  surfaced as `review_required` warnings instead of plausible-looking numbers.
- LLM prompts treat document text as untrusted data, and citation failures trigger a repair pass.

## Quick Start

### 1. Run Both Backend & Frontend
```powershell
.\scripts\start_dev.ps1
```
- **Web App:** `http://localhost:3000` — create an organization/owner account on first launch,
  then click **Load Sample Portfolio**
- **API Docs:** `http://127.0.0.1:8000/docs`

### 2. Optional: Register Cached Local DeepSeek-R1 Model in Ollama
```powershell
.\scripts\setup_local_ollama.ps1
```

### 3. Optional: OCR for Scanned Statement PDFs

Tesseract is a system binary, not a pip package. The Python wrapper (`pytesseract`) is already in
`backend/requirements.txt`; install the OCR engine separately:

```powershell
# Windows (installs to C:\Program Files\Tesseract-OCR)
winget install -e --id UB-Mannheim.TesseractOCR

# Python wrapper if you are not using the project requirements
.\.venv\Scripts\python.exe -m pip install pytesseract Pillow
```

The app auto-detects Tesseract from `PATH` and the common Windows install directories. If yours is
elsewhere, set `TESSERACT_CMD` in `.env`. Verify with:

```powershell
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
# or, with the API running:
curl http://127.0.0.1:8000/system/ocr-status
```

OCR is attempted only when a PDF page has little or no embedded text.

### 4. Run Verification Tests
```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -v
```

## Live sites

- **LeaseLens product site:** https://leaselens.hlenterprises.com.np (Cloudflare Worker)
- **Hira Laxmi Enterprises site:** https://hlenterprises.com.np (GitHub Pages)
- **LeaseLens app:** https://app.hlenterprises.com.np (Vercel + Neon + Blob)
- **API:** https://api.hlenterprises.com.np
- **One-click read-only demo:** https://app.hlenterprises.com.np/?demo=1

Static site source lives in [`sites/`](sites/). See [`sites/README.md`](sites/README.md) for the
hosting/deployment notes.

## Authentication & multi-tenancy

- Organizations are the tenant boundary; every portfolio, store, document, rulebook, statement,
  dispute, benchmark, and job is scoped to the authenticated user's organization.
- Roles: `owner`, `admin`, `analyst`, `viewer`.
  - `viewer` is read-only.
  - `analyst` can manage portfolios/stores, upload, audit, and handle disputes.
  - `admin`/`owner` can confirm rulebooks, manage users, and delete records.
- JWT access tokens are issued by `/auth/login`; the frontend stores them locally and attaches them
  to API and file requests.
- File downloads and the PDF viewer use authenticated blob fetches rather than unauthenticated URLs.
- Set `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` to create the first owner automatically,
  or register through the UI.
- Password reset and email verification are available when SMTP is configured. Set
  `EMAIL_VERIFICATION_REQUIRED=true` to require verification before workspace access.
- Audit actions are written to `/audit-log` (admin/owner only).

## Production deployment

The app deploys as two Vercel projects from this repository: `backend/`
(FastAPI + Python 3.12) and `frontend/` (Next.js). Documents live in a private
Vercel Blob store, the database is Neon Postgres, OCR runs in-process with
RapidOCR, and extraction jobs use Vercel Queues.

See [Deploy LeaseLens on Vercel](docs/VERCEL_DEPLOY.md) for the full walkthrough
(projects, Blob store, Neon, environment variables, migrations, cutover).

There is no Dockerfile or Compose stack in the repository. Local development is
unchanged:

```powershell
.\scripts\start_dev.ps1
```

CI runs the backend tests, an Alembic upgrade on SQLite, and the frontend
production build (`.github/workflows/ci.yml`).

## Product features

- Editable rulebook values (pro-rata dimensions/share, cap type/percentage, admin fee, audit window,
  and exclusion keywords) with citation re-verification before re-confirmation.
- **Manual rulebook entry** for leases where automated extraction fails, with required clause
  quotes/pages for pro-rata and exclusions.
- **CAM line-item correction**: edit, add, or delete parsed line items; the deterministic audit
  re-runs immediately and statement totals are refreshed.
- Excel audit workbook export (summary, findings, and normalized line items).
- Portfolio bulk re-audit and landlord-level benchmark analytics.
- Dispute activity timeline with status/recovery events, reviewer notes, and **email delivery** of
  the dispute-letter PDF when SMTP is configured.
- File hashing and duplicate-upload detection; delete/edit endpoints for portfolios, stores,
  documents, statements, and disputes.
- Dispute letters include a legal notice that the output is software-assisted, not legal advice.

## Configuration

Copy `.env.example` to `.env` and adjust as needed:

- `AUTH_ENABLED`, `AUTH_SECRET`, `AUTH_TOKEN_MINUTES`, `BOOTSTRAP_ADMIN_*` — authentication
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`,
  `SMTP_SSL`, `FRONTEND_BASE_URL` — email delivery and reset/verification links
- `EMAIL_VERIFICATION_REQUIRED`, `PASSWORD_RESET_MINUTES`, `EMAIL_VERIFICATION_HOURS`
- `RATE_LIMIT_PER_MINUTE` — in-process per-IP limit (0 disables)
- `STORAGE_BACKEND` — `local` or `vercel_blob` (private Blob store)
- `LLM_PROVIDER` — `ollama`, `openai_compat`, or `mock`
- `LLM_CHAT_PATH` — chat completion path (`/v1/chat/completions` or Gemini's `/chat/completions`)
- `LLM_MAX_INPUT_CHARS` — page-retrieval budget for large leases
- `LLM_MAX_RETRIES` — transient LLM retry count
- `OCR_PROVIDER` — `tesseract`, `rapidocr` (bundled ONNX, Vercel-safe), or `none`
- `OCR_ENABLED`, `OCR_DPI`, `OCR_MAX_PIXELS`, `TESSERACT_CMD` — OCR fallback
- `DATABASE_URL` — SQLite or `postgresql+psycopg://...`
- `UPLOAD_DIR`, `EXPORT_DIR` — optional absolute-path overrides (use `/tmp/...` on Vercel)

## Operations

- [Deploy LeaseLens on Vercel](docs/VERCEL_DEPLOY.md)
- [Data retention policy](docs/DATA_RETENTION.md)
- [Backup and restore](docs/BACKUP.md)
- `scripts/backup.py` — Postgres dump (+ local uploads when `STORAGE_BACKEND=local`)
- `scripts/retention_cleanup.py` — local-only cleanup of expired exports and orphaned uploads

## Scope notes

Implemented: P0 trust/correctness, P1 ingestion, P2 auth/multi-tenancy/RBAC, Postgres + Alembic,
serverless deployment (Vercel + Blob + Queues), CI, request IDs/access logs, rate limiting, file
dedupe, delete/edit APIs, audit logging, editable rulebooks, audit workbook export, bulk re-audit,
benchmark analytics, and dispute timelines.

Transactional email delivery is implemented through SMTP. Still intentionally not wired in because
they require external accounts or contractual setup: Stripe billing, SSO/OIDC, and
property-management/accounting system connectors. The data model and API are ready to attach those
services.
