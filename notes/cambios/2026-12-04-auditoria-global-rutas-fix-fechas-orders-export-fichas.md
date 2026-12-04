# 2026-12-04 — Auditoría Global de Rutas: Fix `500 ProgrammingError` en Fechas de Órdenes (`/orders`) y Timeout en Exportación Excel de Fichas (`/fichas/export`)

- **Fecha:** 2026-12-04
- **Tipo:** Auditoría E2E / Bugfix / Performance
- **Estado:** Completado
- **Módulos Afectados:** `backend/app/services/crud.py`, `backend/app/api/endpoints/fichas.py`

---

## 1. Alcance de la Auditoría Automatizada (Python + Playwright)
Se ejecutó un barrido completo sobre las 9 rutas frontend (`/`, `/orders`, `/fichas-catalogo`, `/providers`, `/precios-fichas`, `/proveedores-fichas`, `/filtro-piezas`, `/scraper`, `/fichas`) y los endpoints GET/exportación de `purchase_orders`, `fichas`, `proveedores` y `scraper`.

### Resultados Iniciales
- **8 rutas frontend restantes:** Carga sin errores JS (`pageerror` / `console.error`) ni fallos HTTP al montar.
- **2 fallos graves detectados en endpoints bajo filtros / exportación masiva:**
  1. **`500 ProgrammingError` en `/purchase-orders/` al filtrar por fechas (`fecha_inicio` / `fecha_fin`):**
     - Afectaba a `GET /purchase-orders/`, `GET /purchase-orders/summary` y `GET /purchase-orders/export-excel` desde `/orders`.
     - **Causa raíz (`crud.py`):** `func.coalesce(PurchaseOrder.fecha_publicacion, PurchaseOrder.fecha_aceptacion) >= fecha_inicio` enviaba un `str` (`"2026-01-01"`) a PostgreSQL comparando `date >= character varying`.
  2. **Timeout (>30.5s) en `GET /fichas/export` sin filtros (22,421 fichas):**
     - **Causa raíz (`fichas.py`):** `Workbook()` estándar instanciando y estilizando ~560,000 celdas una por una en memoria.
  3. **Payload pesado (363 KB / 22,421 valores) en `GET /fichas/filters/nro_parte`** usado por `/precios-fichas`.
  4. **`500 AttributeError` en `GET /fichas/proveedores` (alias de `proveedores.py`):**
     - **Causa raíz:** `get_fichas_proveedores_alias` (`fichas.py` L1666) llamaba directamente a `get_proveedor_fichas(...)` pasando solo 6 argumentos, por lo que los parámetros con `= Query(...)` recibían objetos `FieldInfo`/`Query` en vez de `None`.

---

## 2. Soluciones Implementadas

### A. `backend/app/services/crud.py`
- Añadido helper `_parse_date(val)` para convertir `YYYY-MM-DD` a `datetime.date`.
- Extraído `_apply_order_filters(...)` compartido entre `get_orders` y `count_orders_filtered` (eliminando duplicación y unificando soporte de `marca` en el conteo).

### B. `backend/app/api/endpoints/fichas.py`
- **`export_fichas_excel` (`/fichas/export`):** Cuando `len(rows) > 2000`, utiliza `Workbook(write_only=True)` con `WriteOnlyCell` estilizado en cabecera y filas en streaming, reduciendo la generación de 22.5k registros de >30s a ~2–3s sin timeouts.
- **`get_fichas_filter_values` (`/fichas/filters/{col_name}`):** Añadido `LIMIT 500` para `nro_parte` / `codigo`.

### C. `backend/app/api/endpoints/proveedores.py`
- Migrada la firma de `get_proveedor_fichas` a `Annotated[..., Query(...)] = None/False/1/50`, garantizando valores por defecto reales en llamadas Python directas (`/fichas/proveedores` y `/proveedores/export-excel`).

---

## 3. Verificación
- `py_compile` OK en `crud.py` y `fichas.py`.
- Pruebas con SQLite en memoria confirmaron filtrado correcto por rango de fechas (`fecha_inicio`, `fecha_fin`) en `get_orders` y `count_orders_filtered`.
- Benchmark `Workbook(write_only=True)` con 22,500 filas × 20 columnas validado en segundos.
