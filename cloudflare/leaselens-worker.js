/**
 * LeaseLens marketing-site Worker.
 *
 * Serves the static build committed to github.com/Kayos-h/leaselens-site.
 * The Worker is attached to leaselens.hlenterprises.com.np via a Workers
 * custom domain, so the marketing page no longer depends on the local PC.
 *
 * Update flow: edit sites/leaselens/, push the files to the leaselens-site
 * repo's main branch, and the Worker picks them up through GitHub raw.
 */
const ORIGIN = "https://raw.githubusercontent.com/Kayos-h/leaselens-site/main";

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".xml": "application/xml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8"
};

const ALLOWED = /^\/index\.html$|^\/(styles\.css|script\.js|robots\.txt|sitemap\.xml)$|^\/assets\/[A-Za-z0-9._-]+$/;

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const path = url.pathname === "/" ? "/index.html" : url.pathname;
    if (!ALLOWED.test(path)) {
      return new Response("Not found", {
        status: 404,
        headers: { "content-type": "text/plain" }
      });
    }

    const upstream = await fetch(ORIGIN + path, {
      cf: { cacheEverything: true, cacheTtl: 300 }
    });
    if (!upstream.ok) {
      return new Response("Upstream error", { status: upstream.status });
    }

    const ext = path.slice(path.lastIndexOf("."));
    const headers = new Headers();
    headers.set(
      "content-type",
      TYPES[ext] || upstream.headers.get("content-type") || "application/octet-stream"
    );
    headers.set("cache-control", "public, max-age=300");
    headers.set("x-content-type-options", "nosniff");
    return new Response(upstream.body, { status: 200, headers });
  }
};
