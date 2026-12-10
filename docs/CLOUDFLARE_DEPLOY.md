# Deploy CAM Guard on Your Domain with Cloudflare Tunnel

This stack is FastAPI + Next.js + PostgreSQL with PDF/OCR processing. Cloudflare Pages cannot host
the backend, so the supported Cloudflare deployment is a **Cloudflare Tunnel** that exposes the
Docker Compose stack at your domain. Cloudflare provides DNS, TLS, and the edge; your server keeps
running the containers.

## Prerequisites

- Your domain is added to Cloudflare and its nameservers point to Cloudflare.
- Docker Desktop/Engine is running on the host.
- A Cloudflare account with Zero Trust access (the free plan is enough for a tunnel).

## 1. Create the tunnel

1. Open **Cloudflare Dashboard → Zero Trust → Networks → Tunnels**.
2. Click **Create a tunnel** → **Cloudflared** → give it a name such as `cam-guard`.
3. Choose **Docker** as the connector and copy the tunnel token.
4. Keep the tunnel page open; you will add public hostnames next.

## 2. Add public hostnames

In the tunnel's **Public Hostname** tab, add:

| Public hostname | Service |
|---|---|
| `app.yourdomain.com` | `HTTP` → `frontend:3000` |
| `api.yourdomain.com` | `HTTP` → `backend:8000` |

`frontend` and `backend` are Docker Compose service names. The tunnel container runs on the same
Compose network, so it resolves them directly.

Cloudflare creates proxied DNS records for these hostnames automatically. If your DNS is managed
elsewhere, create proxied `CNAME` records pointing to `<tunnel-id>.cfargotunnel.com`.

## 3. Configure `.env`

Copy `.env.example` to `.env` and set at least:

```env
CLOUDFLARE_TUNNEL_TOKEN=<tunnel token from step 1>

# Public URLs (replace with your real hostnames)
NEXT_PUBLIC_API_URL=https://api.yourdomain.com
CORS_ORIGINS=https://app.yourdomain.com
FRONTEND_BASE_URL=https://app.yourdomain.com

# Required production settings
AUTH_ENABLED=true
AUTH_SECRET=<long random secret>
BOOTSTRAP_ADMIN_EMAIL=you@yourdomain.com
BOOTSTRAP_ADMIN_PASSWORD=<strong password>

# Backend is only reachable through the tunnel: use Cloudflare's client IPs for rate limiting.
TRUST_CLOUDFLARE_IP_HEADER=true
RATE_LIMIT_PER_MINUTE=120

# Optional email (password reset, verification, dispute letters)
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=
```

`NEXT_PUBLIC_API_URL` is compiled into the frontend at build time. If you change it, rebuild the
frontend container.

`CORS_ORIGINS` must exactly match the browser origin, including `https://`.

## 4. Start the stack with the tunnel

```powershell
docker compose --profile cloudflare up -d --build
```

Verify:

```powershell
docker compose ps
docker compose logs cloudflared --tail=50
```

Open:

- `https://app.yourdomain.com` — create the first organization/owner account.
- `https://api.yourdomain.com/health` — should return `{"status":"ok", ...}`.
- `https://api.yourdomain.com/system/ocr-status` — confirms Tesseract in the backend container.

## 5. First login

1. Register an organization/owner account, or use the bootstrap admin credentials from `.env`.
2. Click **Load Sample Portfolio** to verify the audit flow.
3. Configure SMTP if you want password reset, email verification, and dispute-letter delivery.

## Security notes

- Keep `CLOUDFLARE_TUNNEL_TOKEN` and `AUTH_SECRET` out of git; `.env` is gitignored.
- Cloudflare terminates HTTPS at the edge; the apps speak HTTP only inside the Docker network.
- The Compose ports are bound to `127.0.0.1` only. Do not expose `8000` directly to the internet;
  traffic should enter through Cloudflare Tunnel.
- Set `TRUST_CLOUDFLARE_IP_HEADER=true` only when the backend is reachable solely through Cloudflare,
  so the rate limiter uses `CF-Connecting-IP` rather than the tunnel container IP.
- Consider **Cloudflare Access** in front of `app.yourdomain.com` for an additional identity layer,
  or WAF/rate-limiting rules at the edge.
- The backend rate limiter is in-process; for multi-instance deployments add edge or Redis-based
  limiting.
- Set `ENVIRONMENT=prod` (already set in Compose) so schema creation is left to Alembic.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Cloudflare 502 | `cloudflared` cannot reach the service. Confirm the tunnel is running in the same Compose project and the service names are `frontend`/`backend`. |
| API calls go to localhost | Rebuild the frontend after setting `NEXT_PUBLIC_API_URL`. |
| CORS error in browser | `CORS_ORIGINS` must exactly equal `https://app.yourdomain.com`. |
| Reset links point to localhost | Set `FRONTEND_BASE_URL=https://app.yourdomain.com`. |
| Tunnel starts, DNS not created | Add the public hostname in the tunnel dashboard, or create a proxied CNAME to `<tunnel-id>.cfargotunnel.com`. |
| 401/403 everywhere | Check `AUTH_SECRET` is stable and the user is verified (if `EMAIL_VERIFICATION_REQUIRED=true`). |

## Why not Cloudflare Pages?

The Next.js frontend could be adapted to Pages, but the backend requires Python native packages
(PyMuPDF, Tesseract, psycopg) and PostgreSQL; it cannot run on Pages/Workers as-is. Cloudflare
Tunnel keeps the current architecture intact and gives you a real domain with HTTPS now.
