$ErrorActionPreference = "Stop"

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$envFile = Join-Path $root ".env"
$token = $env:CLOUDFLARE_TUNNEL_TOKEN

if ((!$token) -and (Test-Path $envFile)) {
    $line = Get-Content $envFile |
        Where-Object { $_ -match '^\s*CLOUDFLARE_TUNNEL_TOKEN\s*=\s*\S+' } |
        Select-Object -First 1
    if ($line) {
        $token = ($line -split '=', 2)[1].Trim()
    }
}

if (!$token) {
    Write-Error @"
CLOUDFLARE_TUNNEL_TOKEN is not set.

1. Create a tunnel in Cloudflare Zero Trust -> Networks -> Tunnels.
2. Add public hostnames:
     app.yourdomain.com -> http://frontend:3000
     api.yourdomain.com -> http://backend:8000
3. Put the tunnel token in .env as CLOUDFLARE_TUNNEL_TOKEN=...
4. Set NEXT_PUBLIC_API_URL, CORS_ORIGINS, and FRONTEND_BASE_URL to your public URLs.
5. Re-run this script.

See docs/CLOUDFLARE_DEPLOY.md for details.
"@
    exit 1
}

Push-Location $root
try {
    Write-Host "Building and starting CAM Guard with the Cloudflare Tunnel..."
    docker compose --profile cloudflare up -d --build
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose failed with exit code $LASTEXITCODE"
    }
    Write-Host ""
    Write-Host "CAM Guard is starting. Check the tunnel status with:"
    Write-Host "  docker compose logs cloudflared --tail=50"
    Write-Host ""
    Write-Host "Then open your configured app hostname and verify the API at /health."
} finally {
    Pop-Location
}
