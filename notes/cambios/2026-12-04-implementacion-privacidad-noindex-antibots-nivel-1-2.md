# 2026-12-04 — Implementación Anti-Indexación y Bloqueo de Bots (Nivel 1 y Nivel 2)

- **Fecha:** 2026-12-04
- **Tipo:** Seguridad / Privacidad / SEO Opt-out (Nivel 1 + Nivel 2)
- **Estado:** Completado
- **Módulos Afectados:** `frontend/public/robots.txt`, `frontend/index.html`, `frontend/nginx.conf`, `backend/app/core/config.py`, `backend/app/main.py`

---

## 1. Contexto y Objetivo
Por requerimiento del cliente (acceso solo mediante link directo sin pantalla de credenciales), se aplicaron controles Nivel 1 (anti-indexación en buscadores/IA y cierre de documentación pública) y Nivel 2 (bloqueo activo de crawlers/scrapers por User-Agent y cabeceras de privacidad) tanto en el frontend como en el backend API.

---

## 2. Cambios Implementados

### A. Frontend (`frontend/`)
1. **`frontend/public/robots.txt`:**
   - Archivo estático `robots.txt` con `Disallow: /` para `*`, `Googlebot`, `Google-Extended`, `Bingbot`, `GPTBot`, `OAI-SearchBot`, `ChatGPT-User`, `ClaudeBot`, `Claude-Web`, `anthropic-ai`, `PerplexityBot`, `Perplexity-User`, `CCBot`, `Bytespider`, `Applebot`, `Applebot-Extended`, `Meta-ExternalAgent`, `FacebookBot`, `Amazonbot`, `cohere-ai`, `SemrushBot`, `AhrefsBot`.
2. **`frontend/index.html`:**
   - Reemplazado `<title>` a `Portal Interno` y eliminada `<meta name="description">`.
   - Añadidas etiquetas `<meta name="robots" ...>`, `<meta name="googlebot" ...>`, `<meta name="bingbot" ...>` con `noindex, nofollow, noarchive, nosnippet, noimageindex`.
3. **`frontend/nginx.conf`:**
   - `server_tokens off;` para ocultar la versión de Nginx.
   - `add_header X-Robots-Tag "noindex, nofollow, noarchive, nosnippet, noimageindex" always;` en servidor, `/robots.txt`, `/assets/` y `/`.
   - `location = /robots.txt` explícito en `text/plain` evitando el fallback SPA `index.html`.
   - Bloqueo `404` para `/sitemap.xml` y `/sitemap_index.xml`.
   - Bloqueo `404` en `/` y `/assets/` para User-Agents vacíos (`^$`), bots de búsqueda, crawlers IA, herramientas SEO y clientes CLI (`curl`, `wget`, `python-requests`, `httpx`, `Go-http-client`, `scrapy`, etc.).
   - Cabeceras `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`.

### B. Backend (`backend/`)
1. **`backend/app/core/config.py`:**
   - Añadido `ENABLE_DOCS: bool = False` en `Settings`.
2. **`backend/app/main.py`:**
   - Deshabilitados `/docs`, `/redoc` y `/openapi.json` cuando `ENABLE_DOCS` es `False`.
   - Título neutral (`"Servicio Interno"`) y raíz `GET /` simplificada a `{"status": "ok"}`.
   - Añadida ruta `GET /robots.txt` (`User-agent: *\nDisallow: /\n`).
   - Middleware `privacy_and_bot_guard` (registrado antes de `CORSMiddleware` para preservar cabeceras CORS): inyecta `X-Robots-Tag` en toda respuesta y responde `404` a crawlers web/IA (`Googlebot`, `GPTBot`, `ClaudeBot`, `PerplexityBot`, etc.) sin bloquear clientes B2B server-to-server (`curl`/n8n/KENYA en `/api/v1/integracion/*`).

---

## 3. Verificación
- **Frontend:** `npm run build` exitoso en 836ms; verificados `dist/robots.txt` y `dist/index.html`.
- **Backend:** Verificado con `TestClient` (`DATABASE_URL=sqlite:///:memory:` y stub mínimo de `celery`):
  - `GET /` → `200`, `{"status": "ok"}`, `X-Robots-Tag: noindex...`
  - `GET /robots.txt` (con `Googlebot/2.1`) → `200`, `Disallow: /`
  - `GET /` con `GPTBot`, `ClaudeBot`, `PerplexityBot`, `Googlebot`, `Google-Extended`, `Bytespider` → `404`
  - `GET /` con `curl/8.0.0` y navegador con `Origin: https://auditor.sekaitech.com.pe` → `200` con CORS correcto
  - `GET /docs`, `/redoc`, `/openapi.json` → `404`

---

## 4. Nota Operativa en Infraestructura (Opcional / Recomendado)
- Verificar en `sekaitech.com.pe` que no exista ningún enlace hacia `auditor.sekaitech.com.pe`.
- En Dokploy/Cloudflare (opcional): activar Cloudflare Proxy + *Bot Fight Mode*, y si se desea ocultar incluso el nombre histórico `auditor.` en logs `crt.sh`, migrar en el futuro a un subdominio opaco bajo certificado wildcard `*.sekaitech.com.pe`.
