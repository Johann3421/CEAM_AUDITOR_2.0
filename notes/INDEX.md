# Índice Principal — CEAM AUDITOR 2.0

Bóveda de conocimiento y memoria técnica persistente del sistema **CEAM AUDITOR 2.0**.

---

## Historial de Cambios y Sesiones
- [[notes/cambios/2026-12-04-auditoria-global-rutas-fix-fechas-orders-export-fichas|2026-12-04 — Auditoría Global de Rutas: Fix 500 ProgrammingError en Fechas de Órdenes (/orders) y Timeout en Exportación Excel de Fichas (/fichas/export)]]
- [[notes/cambios/2026-12-04-fix-filtros-dinamicos-export-excel-filtro-piezas|2026-12-04 — Corrección Integral de Filtro por Piezas (dynamic_filters.py, proveedores.py, FiltroPiezas.jsx, specsParser.js)]]
- [[notes/cambios/2026-12-04-fix-iframe-odoo-csp-frame-ancestors|2026-12-04 — Fix Embebido Iframe en Odoo (X-Frame-Options → CSP frame-ancestors)]]
- [[notes/cambios/2026-12-04-implementacion-privacidad-noindex-antibots-nivel-1-2|2026-12-04 — Implementación Anti-Indexación y Bloqueo de Bots (Nivel 1 y Nivel 2)]]
- [[notes/cambios/2026-12-04-investigacion-privacidad-noindex-bots|2026-12-04 — Investigación de Visibilidad Web, Indexación en Google/IA y Bots en auditor.sekaitech.com.pe]]
- [[notes/cambios/2026-11-20-remocion-flag-reload-uvicorn-produccion|2026-11-20 — Remoción de Flag --reload en Uvicorn (Ahorro ~45% CPU en Contenedor ceam_api)]]
- [[notes/cambios/2026-11-19-fix-optimizacion-scraper-ordenes-batch-upsert-telemetria|2026-11-19 — Optimización Radical y Fix del Scraper de Órdenes (/scraper): Batch Upsert PostgreSQL, Reutilización de Browser y Telemetría en Tiempo Real]]
- [[notes/cambios/2026-11-19-diagnostico-scraper-ordenes-perucompras|2026-11-19 — Diagnóstico Forense y Auditoría Profunda del Scraper de Órdenes Públicas (/scraper)]]
- [[notes/cambios/2026-11-19-rediseño-frontend-fichas-5-leyes-ux-kpis|2026-11-19 — Rediseño Integral de Fichas de Catálogo según las 5 Leyes UX (Tesler, Hick, Miller, Fitts, Jakob) y KPIs Agregados en Backend]]
- [[notes/cambios/2026-11-19-implementacion-kpis-contratacion-monto-ocam-modal-detalles|2026-11-19 — Implementación de KPIs Financieros (Monto Contratado, Cant. OCAM), Ordenamiento Inteligente y Modal de Detalles de Fichas]]
- [[notes/cambios/2026-11-19-analisis-discrepancia-fichas-perucompras-rhinobox|2026-11-19 — Análisis Forense: Discrepancia de Fichas en Perú Compras, Dualidad de Plataformas y Normalización de Marca Rhinobox]]
- [[notes/cambios/2026-11-18-fix-extraccion-fichas-nuevo-visor-monto-contratado-batch-upsert|2026-11-18 — Fix Extracción Fichas: Soporte para Nuevo Visor de Perú Compras, Auto-migración DDL y Batch Upsert]]
- [[notes/cambios/2026-11-14-fix-extraccion-proveedores-nonetype-batch-upsert|2026-11-14 — Fix Extracción Proveedores: Resolución de TypeError NoneType y Batch Upsert en BD]]
- [[notes/cambios/2026-11-05-hardening-seguridad-docker-compose-nginx-flower|2026-11-05 — Hardening de Seguridad en Docker Compose, Nginx y Flower]]
- [[notes/cambios/2026-10-15-unificacion-conteos-filtro-piezas-ley-tesler|2026-10-15 — Unificación de Conteos en Filtro por Piezas (Ley de Tesler)]]
- [[notes/cambios/2026-10-14-fix-separacion-workstations-torre-portatiles-y-extraccion-automatica|2026-10-14 — Separación Estricta de Workstations Torre vs Portátiles y Automatización de Extracción de Gráficas]]
- [[notes/cambios/2026-10-14-fix-extraccion-graficas-workstations-portatiles|2026-10-14 — Corrección de Extracción de Tarjetas Gráficas en Workstations Portátiles]]
- [[notes/cambios/2026-10-06-fix-psycopg-driver-database-celery-flower|2026-10-06 — Bugfix: Corrección de Driver PostgreSQL (psycopg / psycopg2) en Contenedores Celery, Flower y API]]
- [[notes/cambios/2026-10-05-api-b2b-integracion-kenya|2026-10-05 — Implementación de API B2B Server-to-Server e Integración con Ensamblador KENYA]]
- [[notes/cambios/2026-10-03-informe-arquitectura-modulos-ceam|2026-10-03 — Informe Técnico: Arquitectura de Módulos, Funcionalidades y Guía de Implementación Externa]]
- [[notes/cambios/2026-09-21-boton-copiar-caracteristicas-filtro-piezas|2026-09-21 — Botón de Copiar Características en Filtro por Piezas]]
- [[notes/cambios/2026-09-19-rango-fechas-ordenes|2026-09-19 — Visualización de Rango de Fechas de Extracción de Órdenes y Filtros de Fecha/Antigüedad]]

---

## Módulos y Arquitectura
- **Backend:** FastAPI, SQLAlchemy, PostgreSQL, Celery, Redis.
- **Frontend:** React + Vite, Axios, Lucide Icons, Vanilla CSS.
- **Producción:** Dokploy VPS, despliegue continuo vía rama `main`.
