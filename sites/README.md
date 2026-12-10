# Marketing Sites

Two static sites live here:

| Site | Folder | Live URL | Host |
|---|---|---|---|
| LeaseLens | `leaselens/` | https://leaselens.hlenterprises.com.np | Cloudflare Tunnel → `landing` nginx container |
| Hira Laxmi Enterprises | `hlenterprises/` | https://hlenterprises.com.np | GitHub Pages (`Kayos-h/hlenterprises-site`) |

The LeaseLens GitHub Pages repo (`Kayos-h/leaselens-site`) is also built and ready. Its custom-domain
certificate was still pending, so the live LeaseLens site is served through the existing Cloudflare
Tunnel as an immediate HTTPS fallback. Switch DNS back to `kayos-h.github.io` once GitHub issues the
certificate if you prefer GitHub Pages hosting.

## Local preview

From the repository root:

```powershell
cd sites
python -m http.server 8080
```

- http://localhost:8080/leaselens/
- http://localhost:8080/hlenterprises/

## Links

- App / demo: https://app.hlenterprises.com.np/?demo=1
- API: https://api.hlenterprises.com.np
- Khata Sathi: https://kathasathi.hlenterprises.com.np

## SEO included

- Unique title/description, canonical, Open Graph/Twitter cards, and generated OG images
- JSON-LD Organization / SoftwareApplication / FAQPage
- `sitemap.xml`, `robots.txt`, semantic headings, alt text, and reduced-motion support
