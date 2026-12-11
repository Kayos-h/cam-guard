# Marketing Sites

Two static sites live here:

| Site | Folder | Live URL | Host |
|---|---|---|---|
| LeaseLens | `leaselens/` | https://leaselens.hlenterprises.com.np | Cloudflare Worker `leaselens-site` |
| Hira Laxmi Enterprises | `hlenterprises/` | https://hlenterprises.com.np | GitHub Pages (`Kayos-h/hlenterprises-site`) |

The LeaseLens Worker serves the static files committed to `Kayos-h/leaselens-site` through GitHub
raw. It is independent of the local Docker machine. See `cloudflare/README.md` for the deployment.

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
