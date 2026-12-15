# Deploy LeaseLens (CAM Guard) on Vercel

Two Vercel projects from this one repository:

| Project | Root directory | Runtime |
|---|---|---|
| `leaselens-api` | `backend/` | Python 3.12 / FastAPI |
| `leaselens-app` | `frontend/` | Next.js 15 |

Storage: **Neon Postgres** (Vercel Marketplace) + **Vercel Blob** (private).
OCR: **RapidOCR** (ONNX), bundled in the Python function. No system binary.
LLM: any OpenAI-compatible endpoint; Gemini's free tier is supported.

Everything below runs on Vercel Hobby without a credit card. Hobby is
non-commercial by Vercel's terms; upgrade to Pro if the app starts generating
revenue.

## 1. Link the projects

```bash
cd backend
vercel link --yes --project leaselens-api

cd ../frontend
vercel link --yes --project leaselens-app
```

## 2. Provision Neon Postgres

```bash
cd backend
vercel integration add neon --name leaselens-db --plan free_v3 \
  -e production -e preview -e development
```

This injects `DATABASE_URL` (and several Neon variables) into `leaselens-api`.
Copy the pooled `DATABASE_URL` into a local shell for migrations:

```bash
cd backend
vercel env pull .env.production.local --environment=production
# or: vercel env pull .env.local
```

## 3. Create the private Blob store

```bash
cd backend
vercel blob create-store leaselens-docs --access private --yes
```

This links `BLOB_READ_WRITE_TOKEN` to `leaselens-api`.

Connect the **same** store to the frontend project (the Next.js route needs the
token to issue client upload tokens):

```bash
cd ../frontend
vercel storage connect leaselens-docs --project leaselens-app \
  --environment production --environment preview --environment development \
  --auth token --add-rw-token --yes
```

## 4. Backend environment variables

Set these on `leaselens-api` (Production + Preview):

```bash
cd backend
vercel env add ENVIRONMENT production        # value: prod
vercel env add AUTH_SECRET production        # long random string
vercel env add AUTH_TOKEN_MINUTES production # 1440
vercel env add CORS_ORIGINS production      # https://<frontend-domain>
vercel env add FRONTEND_BASE_URL production # https://<frontend-domain>
vercel env add STORAGE_BACKEND production   # vercel_blob
vercel env add UPLOAD_DIR production        # /tmp/uploads
vercel env add EXPORT_DIR production        # /tmp/exports
vercel env add OCR_PROVIDER production      # rapidocr
vercel env add OCR_ENABLED production       # true
vercel env add OCR_DPI production           # 200
vercel env add RATE_LIMIT_PER_MINUTE production # 120
vercel env add AUTH_RATE_LIMIT_PER_MINUTE production # 20 (durable, per IP)
vercel env add TRUST_FORWARDED_FOR production # true on Vercel
vercel env add LLM_PROVIDER production      # openai_compat
vercel env add LLM_BASE_URL production      # Gemini/OpenRouter/OpenAI base
vercel env add LLM_CHAT_PATH production     # /chat/completions (Gemini) or /v1/chat/completions
vercel env add LLM_MODEL production         # e.g. gemini-3.5-flash-lite
vercel env add LLM_API_KEY production       # provider key
```

Optional: `BOOTSTRAP_ADMIN_EMAIL` + `BOOTSTRAP_ADMIN_PASSWORD` to create the
first owner at cold start. Delete them after the first successful login.

### Gemini key (free tier)

Create a key at <https://aistudio.google.com/app/apikey>, then set these on
`leaselens-api` and redeploy:

```bash
vercel env rm LLM_PROVIDER production --yes
printf '%s' "openai_compat" | vercel env add LLM_PROVIDER production
printf '%s' "https://generativelanguage.googleapis.com/v1beta/openai" | vercel env add LLM_BASE_URL production
printf '%s' "/chat/completions" | vercel env add LLM_CHAT_PATH production
printf '%s' "gemini-3.5-flash-lite" | vercel env add LLM_MODEL production
printf '%s' "<your key>" | vercel env add LLM_API_KEY production
vercel --prod
```

The key stays server-side; never prefix it with `NEXT_PUBLIC_`. If the model
name changes, list what the key can use:
`curl "https://generativelanguage.googleapis.com/v1beta/models?key=$KEY"`.

`DATABASE_URL` and `BLOB_READ_WRITE_TOKEN` come from steps 2–3. Do not set them
by hand.

## 5. Frontend environment variables

Set on `leaselens-app`:

```bash
cd frontend
vercel env add NEXT_PUBLIC_API_URL production  # https://<backend-domain>
vercel env add NEXT_PUBLIC_DIRECT_UPLOAD production # 1
```

`BLOB_READ_WRITE_TOKEN` is added by `vercel storage connect` in step 3.

`NEXT_PUBLIC_*` values are compiled at build time: redeploy after changing them.

## 6. Run migrations before the first deploy

The Python function does not run Alembic on cold start. Apply migrations once
(and after any schema change):

```bash
cd backend
DATABASE_URL="$(grep '^DATABASE_URL=' .env.local | cut -d= -f2-)" \
  alembic upgrade head
```

On Windows PowerShell:

```powershell
cd backend
$env:DATABASE_URL = (Select-String -Path .env.local -Pattern '^DATABASE_URL=').Line -replace '^DATABASE_URL=',''
..\.venv\Scripts\python.exe -m alembic upgrade head
```

Alternatively trigger the **Migrate production database** GitHub Action with
the `PROD_DATABASE_URL` secret.

## 7. Deploy

```bash
cd backend
vercel --prod

cd ../frontend
vercel --prod
```

After the backend URL exists, update `CORS_ORIGINS` and `FRONTEND_BASE_URL` on
`leaselens-api`, then update `NEXT_PUBLIC_API_URL` on `leaselens-app` and
redeploy the frontend.

## 8. Verify

- `GET https://<backend-domain>/health` → `{"status":"ok"}`
- `GET https://<backend-domain>/system/ocr-status` → `"provider":"rapidocr"`
- Open `https://<frontend-domain>/?demo=1` — the demo seeds fixtures into Blob
  and generates three stores with audits.
- Upload a scanned PDF larger than 5 MB: the browser uploads directly to Blob,
  then the API parses it with RapidOCR.
- Open the PDF proof pane, generate a dispute letter, download the Excel audit.

## Notes and limits

- **Request bodies:** 4.5 MB per function request on Hobby. The direct-to-Blob
  path is required for larger files; the multipart endpoints remain for local
  development.
- **Function duration:** 300 s on Hobby (the default and maximum). A multi-page
  scanned statement can take tens of seconds under RapidOCR.
- **Large functions:** `rapidocr` + `onnxruntime` + headless OpenCV push the
  Python bundle over the standard 500 MB limit. Set
  `VERCEL_SUPPORT_LARGE_FUNCTIONS=1` on the project (already set here) so Vercel
  uses the 5 GB large-function path. Without it a redeploy fails with
  "Total bundle size ... exceeds the maximum function size".
- **`/tmp`:** per-instance and ephemeral. Blobs are materialized there for
  parsing and highlight lookup; the cache is capped at 300 MB.
- **Queues:** `backend/queues/jobs.py` is built into a private queue-triggered
  function via `[[tool.vercel.subscribers]]`. Local development falls back to
  FastAPI `BackgroundTasks`.
- **LLM:** the deployment runs `openai_compat` against Gemini
  (`LLM_MODEL=gemini-3.5-flash-lite`, `LLM_CHAT_PATH=/chat/completions`). The
  key lives only on `leaselens-api` as `LLM_API_KEY`; the frontend never sees
  it. Verified live: extraction returns `extraction_mode: llm` with the Gemini
  model and all citations verified. To change provider/model, update the env
  vars and redeploy; no code change is needed.
- **Blob free tier:** 1 GB storage, 10 GB transfer, 10k simple / 2k advanced
  operations per month. Exceeding it pauses Blob until the cycle resets.
- **Neon free tier:** scale-to-zero compute; the first request after idle is
  slower.
- **Current deployment:** frontend `https://app.hlenterprises.com.np`,
  API `https://api.hlenterprises.com.np` (Vercel aliases
  `leaselens-app-zeta.vercel.app` / `leaselens-api-mu.vercel.app`). Redeploy
  with `vercel --prod --yes` from each directory.
