# Put the LeaseLens App on the Web (VPS)

The marketing sites are static and already hosted on Cloudflare/GitHub. The **app and API** are
FastAPI + PostgreSQL + native PDF/OCR dependencies, so they need a real container host. The simplest
path is a small VPS running the existing `docker-compose.yml` with the same Cloudflare Tunnel.

Cloudflare Workers/Pages **cannot** run this backend as-is: PyMuPDF, Tesseract, psycopg, and the
filesystem/PostgreSQL workload require containers or a VM.

## 1. Create the VPS

- Ubuntu 24.04 LTS
- 2 vCPU / 4 GB RAM recommended (2 GB minimum; Tesseract/PDF work is memory-hungry)
- 40 GB disk
- Providers: Hetzner, DigitalOcean, Vultr, Linode, AWS Lightsail
- Allow only SSH (port 22) in the firewall. Do **not** expose ports 3000/8000.

## 2. Push the app code

From your machine:

```powershell
cd C:\Users\Nitro\Desktop\cam-guard
git push origin main
```

The repository is public, so the VPS can clone it without a deploy key.

## 3. Install Docker on the VPS

```bash
sudo apt update && sudo apt upgrade -y
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
newgrp docker
docker --version
docker compose version
```

## 4. Clone and configure

```bash
git clone https://github.com/Kayos-h/cam-guard.git
cd cam-guard
cp .env.example .env
nano .env
```

Set at least:

```env
CLOUDFLARE_TUNNEL_TOKEN=<existing tunnel token>
NEXT_PUBLIC_API_URL=https://api.hlenterprises.com.np
CORS_ORIGINS=https://app.hlenterprises.com.np,https://camguard.hlenterprises.com.np
FRONTEND_BASE_URL=https://app.hlenterprises.com.np

AUTH_ENABLED=true
AUTH_SECRET=<long random secret>
BOOTSTRAP_ADMIN_EMAIL=<your email>          # optional
BOOTSTRAP_ADMIN_PASSWORD=<strong password>  # optional

TRUST_CLOUDFLARE_IP_HEADER=true
RATE_LIMIT_PER_MINUTE=120

SMTP_HOST=                                  # optional
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=
```

`DATABASE_URL` is set by Compose to the bundled PostgreSQL container. The frontend's API URL is
compiled at build time, so changing `NEXT_PUBLIC_API_URL` requires a rebuild.

## 5. Start it

```bash
docker compose --profile cloudflare up -d --build
docker compose ps
docker compose logs -f cloudflared
```

The backend runs `alembic upgrade head` on startup, then FastAPI. The cloudflared container connects
outbound to Cloudflare and serves:

- `app.hlenterprises.com.np` → frontend
- `api.hlenterprises.com.np` → backend
- `camguard.hlenterprises.com.np` / `camguard-api...` → aliases

No inbound ports or TLS certificates are needed on the VPS.

## 6. Stop the local stack

**Important:** the same tunnel token must not run against two separate databases. Stop the local
stack before relying on the VPS:

```powershell
cd C:\Users\Nitro\Desktop\cam-guard
docker compose --profile cloudflare stop
```

Do **not** use `down -v` if you still need local data.

If both connectors run, Cloudflare may send requests to either machine, and users could see
different data. Use one active environment.

## 7. Verify

```bash
curl https://api.hlenterprises.com.np/health
# {"status":"ok","app":"LeaseLens API",...}

curl https://api.hlenterprises.com.np/system/ocr-status
# {"available":true,...}

curl -I https://app.hlenterprises.com.np
```

Open the app, register an owner account, and try the read-only demo:

`https://app.hlenterprises.com.np/?demo=1`

## 8. Migrate existing data (optional)

For a fresh deployment you do not need this; the demo reseeds itself.

For real data, dump the local database:

```powershell
docker compose exec -T db pg_dump -U camguard -d camguard -Fc > camguard.dump
docker run --rm -v cam-guard_camguard_data:/data -v ${PWD}:/backup alpine tar czf /backup/files.tgz -C /data uploads exports
```

Copy both files to the VPS, then:

```bash
docker compose stop backend
cat camguard.dump | docker compose exec -T db pg_restore -U camguard -d camguard --clean --if-exists
docker run --rm -v cam-guard_camguard_data:/data -v "$PWD:/backup" alpine sh -c "cd /data && tar xzf /backup/files.tgz"
docker compose start backend
```

Verify that document IDs in the database point at files that exist under `/app/data/uploads`.

## 9. Updates

```bash
cd cam-guard
git pull
docker compose --profile cloudflare up -d --build
```

## 10. Backups

Use the included script on the VPS:

```bash
python3 scripts/backup.py --output data/backups
```

Schedule it with cron and copy backups off-host. See [BACKUP.md](BACKUP.md) and
[DATA_RETENTION.md](DATA_RETENTION.md).

## Alternative: managed containers

If you do not want to manage a VPS, the same images can run on Render, Railway, or Fly.io with a
managed Postgres (Neon/Supabase/RDS). You would deploy the backend Docker image and the frontend
separately, set `DATABASE_URL`, `NEXT_PUBLIC_API_URL`, and `CORS_ORIGINS`, then point the
`app`/`api` DNS records at the providers instead of the tunnel. It costs more than a small VPS but
removes server maintenance.

Cloudflare Containers is another option, but it is a paid/limited product and is not the
lowest-risk path for PyMuPDF + Tesseract + PostgreSQL today.
