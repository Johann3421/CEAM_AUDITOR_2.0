# 2026-12-04 — Investigación de Visibilidad Web, Indexación en Google/IA y Bots en `auditor.sekaitech.com.pe`

- **Fecha:** 2026-12-04
- **Tipo:** Investigación / Seguridad / Privacidad y Anti-Indexación
- **Estado:** Diagnóstico Completado (pendiente decisión del cliente sobre nivel de restricción)
- **Módulos Analizados:** `frontend/index.html`, `frontend/nginx.conf`, `backend/app/main.py`, `backend/app/api/endpoints/`

---

## 1. Contexto y Solicitud
El cliente solicita que el sistema (`auditor.sekaitech.com.pe`) no aparezca en búsquedas de Google, herramientas de IA ni crawlers/bots externos, permaneciendo discreto y accesible solo mediante enlace directo de la empresa.

---

## 2. Hallazgos Verificados en Código y Producción

### A. Estado actual en Google / Búsquedas IA
- `site:auditor.sekaitech.com.pe` y `site:api-auditor.sekaitech.com.pe` no muestran resultados directos por `site:`.
- Sin embargo, la búsqueda `"auditor.sekaitech.com.pe"` ya asocia el subdominio con **Sekai Tech S.C.R.L.** y lo describe como sistema de auditoría de órdenes de compra de Perú Compras (con fuente referenciada en `sekaitech.com.pe`).

### B. Brechas Técnicas Detectadas
1. **Sin `robots.txt` real (`frontend/nginx.conf`):**
   - `https://auditor.sekaitech.com.pe/robots.txt` y `/sitemap.xml` devuelven **HTTP 200 (`text/html`)** sirviendo `index.html` debido al fallback `try_files $uri $uri/ /index.html;`.
   - `https://api-auditor.sekaitech.com.pe/robots.txt` devuelve **HTTP 404**.
2. **Sin bloqueo de indexación en HTML ni cabeceras HTTP:**
   - `frontend/index.html` expone `<title>CEAM Auditor · Perú Compras</title>` y `<meta name="description" ...>` sin `<meta name="robots" content="noindex, nofollow, noarchive, nosnippet" />`.
   - `frontend/nginx.conf` y `backend/app/main.py` no envían la cabecera `X-Robots-Tag: noindex, nofollow, noarchive, nosnippet`.
3. **API y Swagger abiertos sin autenticación:**
   - `https://api-auditor.sekaitech.com.pe/docs` y `/openapi.json` responden **HTTP 200** públicamente (`docs_url="/docs"`, `redoc_url="/redoc"` en `backend/app/main.py`).
   - Pruebas directas con User-Agent `GPTBot/1.0`, `ClaudeBot/1.0`, `PerplexityBot/1.0` y `curl/8.0.0` contra `https://auditor.sekaitech.com.pe/` devuelven **HTTP 200**.
   - Solo `/api/v1/integracion/*` (`backend/app/api/endpoints/integracion.py`) exige `X-API-KEY` (`verificar_api_key_b2b`). Los endpoints en `purchase_orders.py`, `fichas.py`, `proveedores.py` y `scraper.py` son públicos.
   - En contraste, `https://flower-auditor.sekaitech.com.pe/` ya responde **HTTP 401 Unauthorized** por Basic Auth.
4. **Exposición inevitable por Certificate Transparency (`crt.sh`):**
   - Los certificados TLS públicos emitidos (Let's Encrypt) registraron en `crt.sh` los nombres `auditor.sekaitech.com.pe`, `api-auditor.sekaitech.com.pe` y `flower-auditor.sekaitech.com.pe` (además de `*.sekaitech.com.pe`). Bots de reconocimiento (Shodan, Censys, scrapers agresivos) monitorean estos logs aunque `robots.txt` prohíba el rastreo.

---

## 3. Opciones de Solución Recomendadas

1. **Nivel 1 — Ocultar de Google e IA respetuosos (sin login, link directo):**
   - Crear `frontend/public/robots.txt` bloqueando `*`, `Googlebot`, `GPTBot`, `Google-Extended`, `ClaudeBot`, `PerplexityBot`, `CCBot`, `Bytespider`, `OAI-SearchBot`.
   - Configurar `location = /robots.txt` en `frontend/nginx.conf` y añadir `add_header X-Robots-Tag "noindex, nofollow, noarchive, nosnippet, noimageindex" always;`.
   - Limpiar `<title>` / `<meta name="description">` en `frontend/index.html` y añadir `<meta name="robots" content="noindex, nofollow, noarchive, nosnippet" />`.
   - Desactivar `/docs`, `/redoc` y `/openapi.json` en `backend/app/main.py` y añadir cabecera `X-Robots-Tag` + `/robots.txt` en la API.
   - Retirar cualquier enlace hacia `auditor.sekaitech.com.pe` desde `sekaitech.com.pe`.
   - *Limitación:* Evita indexación en buscadores/IA que respetan `robots.txt`/`noindex`, pero cualquiera con el link o bots no cooperativos siguen pudiendo abrir la app y consultar la API.

2. **Nivel 2 — Discreción reforzada contra bots + link menos obvio:**
   - Bloquear User-Agents de bots/scrapers en Nginx (404/403) y activar proxy/WAF de Cloudflare (Bot Fight Mode).
   - Opcional: usar certificado wildcard (`*.sekaitech.com.pe`) y un subdominio no descriptivo en lugar de `auditor.*` si se quiere evitar que nuevos subdominios revelen su propósito en `crt.sh`.

3. **Nivel 3 — Privacidad real (recomendado para datos internos):**
   - Activar autenticación (Basic Auth en Traefik/Dokploy, Cloudflare Zero Trust Access, o login JWT/sesión en app) dejando libre únicamente `/api/v1/integracion/*` (que ya valida `X-API-KEY`). Con `401 Unauthorized`, ni buscadores ni bots pueden leer HTML ni datos aunque conozcan la URL.

---

## 4. Próximos Pasos
- Confirmar con el usuario si implementamos **Nivel 1 (solo noindex/robots/cerrar Swagger)** o **Nivel 1 + Autenticación (Nivel 3)** para blindar acceso y datos.
