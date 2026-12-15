# Cloudflare Worker Deployment

The LeaseLens marketing site is served by a Worker at
**https://leaselens.hlenterprises.com.np**, fully independent of the app deployment.

## How it works

- Worker script: `leaselens-worker.js`
- Worker name: `leaselens-site`
- Custom domain: `leaselens.hlenterprises.com.np`
- Origin: `https://raw.githubusercontent.com/Kayos-h/leaselens-site/main`
- Static source: `sites/leaselens/`

The Worker proxies a small allowlist of static paths and sets the correct content types. It does
not run the app or any backend code.

## Updating the site

1. Edit files under `sites/leaselens/`.
2. Copy them to the `Kayos-h/leaselens-site` repository and push to `main`.
3. The Worker serves the new files on the next uncached request.

The Worker source in this repo is the deployed version. If the proxy logic changes, upload it again
with the Cloudflare API or Wrangler and redeploy the `leaselens-site` Worker.

## App hosting

The LeaseLens **app and API** now run on Vercel at
`https://app.hlenterprises.com.np` and `https://api.hlenterprises.com.np` with
Neon Postgres and Vercel Blob. The old Docker + Cloudflare Tunnel stack has been
removed from this repository; see [`docs/VERCEL_DEPLOY.md`](../docs/VERCEL_DEPLOY.md).
