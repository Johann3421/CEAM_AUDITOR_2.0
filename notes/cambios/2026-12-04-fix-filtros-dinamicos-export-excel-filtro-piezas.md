# 2026-12-04 — Corrección Integral de Filtro por Piezas (`dynamic_filters.py`, `proveedores.py`, `FiltroPiezas.jsx`, `specsParser.js`)

- **Fecha:** 2026-12-04
- **Tipo:** Bugfix / Filtros Dinámicos / Exportación Excel
- **Estado:** Completado
- **Módulos Afectados:** `backend/app/services/dynamic_filters.py`, `backend/app/api/endpoints/proveedores.py`, `frontend/src/pages/FiltroPiezas.jsx`, `frontend/src/utils/specsParser.js`

---

## 1. Hallazgos Detectados en Producción (Sondeo Python)
1. **Error `500 AttributeError` en `GET /proveedores/export-excel`:**
   - `export_proveedor_fichas_excel` llamaba directamente a `get_proveedor_fichas(...)` sin reenviar `gpu_tipo`, `fuente` ni `monitor_hz`. Al tomar los objetos `Query(None)` de FastAPI por defecto en llamada Python directa, `gpu_tipo.lower()` fallaba con `AttributeError: 'Query' object has no attribute 'lower'`.
2. **Error `400 Bad Request` en filtro de cabecera `N° Parte` (Vista Tabla):**
   - `FiltroPiezas.jsx` (`HeaderFilter column="nro_parte"`) consultaba `/proveedores/filters/nro_parte`, columna ausente en `valid_columns` de `get_column_filters`.
3. **Regex lookahead roto en `dynamic_filters.py` y `specsParser.js`:**
   - `(?=\s+[A-Z0-9\s]+:|$)` con flag `re.I` cortaba `RAM:`, `ALMACENAMIENTO:` y `PROCESADOR:` en el primer token (`'16'`, `'512'`, `'INTEL'`), dejando el filtro de Memoria RAM con **0 opciones en Escritorio y Workstations** y solo 2 opciones globales.
   - `normalizar_procesador` tampoco contemplaba la línea Intel Core sin `i` (`Intel Core 5 120U`), y `normalizar_almacenamiento` tomaba la capacidad del SSD para el HDD en discos híbridos.
4. **Filtros silenciosos sin efecto en `get_proveedor_fichas`:**
   - `disco_tipo`: frontend enviaba `solo_ssd` / `solo_hdd` (con `_`), mientras backend comparaba `'SOLO SSD'` / `'SOLO HDD'` (con espacio), devolviendo los 42,010 ítems sin filtrar.
   - `resolucion`: valores reales como `1280X800`, `1340X800`, `1366X768` o `1920X1200` no coincidían con ninguna rama `if/elif`, devolviendo los 42,010 ítems sin filtrar.
5. **Resiliencia en `extraer-specs-pdf` y UI React:**
   - Guard para `raw_json` no-objeto en `jsonb_set`, corrección de `activeCategoryConfig.label` y fallback defensivo `(filterOptions.xxx || []).map(...)`.

---

## 2. Soluciones Implementadas
- **`backend/app/services/dynamic_filters.py`:**
  - Delimitador exacto de etiquetas Perú Compras (`_next_field`) en extracción de CPU, RAM, almacenamiento, SO, GPU y fuente.
  - Soporte para `Intel Core 3/5/7/9` sin `i`, corrección en regex híbrida `SSD + HDD`, defaults de GPU/fuente extendidos a `workstation`, y respuesta `except` completa con `cpu_gens`, `ram_techs` y `disco_tipos`.
- **`backend/app/api/endpoints/proveedores.py`:**
  - Agregados `gpu_tipo`, `fuente` y `monitor_hz` a `export_proveedor_fichas_excel` y reenviados a `get_proveedor_fichas`.
  - Agregada `"nro_parte"` a `valid_columns` en `/filters/{column_name}` (con límite 500).
  - Normalización de `disco_tipo` (`replace('_', ' ')`) y rama `else` + coincidencia exacta `WxH` en `resolucion`.
  - Guard `jsonb_typeof` en `UPDATE raw_json` de `/extraer-specs-pdf`.
- **`frontend/src/utils/specsParser.js` & `frontend/src/pages/FiltroPiezas.jsx`:**
  - Mismo delimitador limpio para `gpuMatch` y `fuenteMatch`; guards `(filterOptions.xxx || [])` y `.label`.

---

## 3. Verificación
- `py_compile` sin errores en `proveedores.py` y `dynamic_filters.py`.
- Pruebas Python sobre muestras reales de producción: `CPU`, `RAM` y `STO` (`1 TB SSD + 4 TB HDD`) extraídos correctamente; firma de `export_proveedor_fichas_excel` verificada contra `get_proveedor_fichas`.
- `npm run build` en `frontend/` compilado sin errores.
