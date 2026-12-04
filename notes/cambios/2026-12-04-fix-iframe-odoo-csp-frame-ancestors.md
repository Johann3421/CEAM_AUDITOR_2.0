# 2026-12-04 — Fix Embebido Iframe en Odoo (`X-Frame-Options` → `CSP frame-ancestors`)

- **Fecha:** 2026-12-04
- **Tipo:** Bugfix / Nginx Headers / Integración Odoo
- **Estado:** Completado
- **Módulo Afectado:** `frontend/nginx.conf`

---

## 1. Contexto y Causa Raíz
Tras aplicar el endurecimiento de cabeceras en `frontend/nginx.conf`, al abrir el sistema embebido dentro de Odoo (`odoo.sekaitech.com.pe`), el navegador mostraba:
> *"La página auditor.sekaitech.com.pe ha rechazado la conexión."*

### Causa Raíz
La cabecera `X-Frame-Options: SAMEORIGIN` impide que cualquier subdominio distinto (`odoo.sekaitech.com.pe`) cargue `auditor.sekaitech.com.pe` dentro de un `<iframe>`.

---

## 2. Solución Aplicada
En `frontend/nginx.conf`:
- Se eliminó `add_header X-Frame-Options "SAMEORIGIN" always;`.
- Se reemplazó por Content Security Policy restrictiva que permite iframes únicamente desde la propia empresa y dominios autorizados:
  ```nginx
  add_header Content-Security-Policy "frame-ancestors 'self' https://*.sekaitech.com.pe https://sekaitech.com.pe https://*.abadgroup.tech http://localhost:*;" always;
  ```
- Se mantienen intactos `robots.txt`, `X-Robots-Tag: noindex...` y el bloqueo de bots/IA.
