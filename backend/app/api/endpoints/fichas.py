"""Fichas Producto REST endpoints."""
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.database import get_db

router = APIRouter(prefix="/fichas", tags=["Fichas Producto"])

_TABLE = "fichas_producto"


_SAFE_COL_CACHE: Optional[list[str]] = None

def invalidate_safe_col_cache():
    """Invalidate column cache so newly added columns are immediately visible."""
    global _SAFE_COL_CACHE
    _SAFE_COL_CACHE = None

def _safe_col(db: Session, force_refresh: bool = False) -> list[str]:
    """Return actual column names from the DB table (cached in memory)."""
    global _SAFE_COL_CACHE
    if not force_refresh and _SAFE_COL_CACHE is not None:
        return _SAFE_COL_CACHE
    try:
        rows = db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = :t ORDER BY ordinal_position"
            ),
            {"t": _TABLE},
        ).fetchall()
        _SAFE_COL_CACHE = [r[0] for r in rows]
        return _SAFE_COL_CACHE
    except Exception:
        return []


import re
import logging as _log

_logger = _log.getLogger("ceam.fichas")


def _clean_nro(k) -> str:
    if not k:
        return ""
    # Strip whitespace, quotes, brackets, parens, braces, asterisks, hashes, dots, commas, hyphens, slashes
    return str(k).strip().upper().strip('"\'[](){}*#.,;-_/ ')


def _get_candidate_keys(k: str) -> list[str]:
    """
    Generate normalized candidate keys for exact matching of part numbers:
    1. Exact cleaned key (e.g. 'A28NWLS#ABM-OH4')
    2. Without internal whitespace (e.g. 'A28NWLS # ABM - OH4' -> 'A28NWLS#ABM-OH4')
    3. Stripped of accidental trailing noise/punctuation (*#.,;-_/ )

    IMPORTANT: Never strip commercial model/bundle suffixes (such as -OH4, -OH3, -OH, -HF, -24, -M, etc.).
    Those suffixes indicate bundles with software licenses (e.g. Office Home & Business)
    or distinct hardware specs, which have significantly different market prices.
    Matching must only occur between 100% equivalent part numbers.
    """
    if not k:
        return []
    candidates = []
    norm = _clean_nro(k)
    if not norm:
        return []
    candidates.append(norm)

    # Remove internal spaces (e.g. 'A28NWLS # ABM' -> 'A28NWLS#ABM')
    no_spaces = re.sub(r'\s+', '', norm)
    if no_spaces and no_spaces not in candidates:
        candidates.append(no_spaces)

    stripped = norm.rstrip('*#.,;-_/ ')
    if stripped and stripped not in candidates:
        candidates.append(stripped)

    return candidates


def canonical_price(precios_with_orders: list) -> Optional[dict]:
    precios_valid = [x for x in precios_with_orders if x[0] > 0]
    if not precios_valid:
        return None

    precios_s = sorted(precios_valid, key=lambda x: x[0])
    precios_only = [x[0] for x in precios_s]

    EPS = 0.05  # 5% proximity tolerance
    clusters, current = [], [precios_s[0]]
    for item in precios_s[1:]:
        p = item[0]
        if current[0][0] > 0 and p <= current[0][0] * (1 + EPS):
            current.append(item)
        else:
            clusters.append(current)
            current = [item]
    clusters.append(current)
    best = max(clusters, key=len)

    med_g = statistics.median(precios_only)
    # If largest cluster is singleton and there are multiple prices, use global median consensus
    if len(best) <= 1 and len(precios_only) > 1:
        canonical = med_g
    else:
        canonical = statistics.median([x[0] for x in best])

    raw_vol = (precios_only[-1] - precios_only[0]) / med_g * 100 if med_g > 0 else 0.0
    volatilidad = round(min(max(raw_vol, 0.0), 9999999.99), 2)

    return {
        "precio_referencia": round(canonical, 4),
        "precio_min": round(precios_s[0][0], 4),
        "precio_max": round(precios_s[-1][0], 4),
        "precio_mediana": round(med_g, 4),
        "precio_volatilidad": volatilidad,
        "n_ordenes_precio": len(precios_only),
        "orden_min": precios_s[0][1],
        "monto_orden_min": round(precios_s[0][2], 4),
        "fecha_orden_min": precios_s[0][3],
        "orden_max": precios_s[-1][1],
        "monto_orden_max": round(precios_s[-1][2], 4),
        "fecha_orden_max": precios_s[-1][3],
    }


def _build_fichas_where(
    col_set: set,
    acuerdo_marco=None,
    catalogo=None,
    categoria=None,
    marca=None,
    estado=None,
    search=None,
    con_precio=None,
    nro_parte=None,
    precio_min=None,
    precio_max=None,
    volatilidad=None,
    antiguedad=None,
    fecha_orden_desde=None,
    fecha_orden_hasta=None,
) -> tuple:
    """Build WHERE clause and params dict for fichas_producto queries."""
    filters: list[str] = []
    params: dict = {}

    def _f(col: str, val, param: str):
        if col in col_set and val:
            filters.append(f'"{col}" ILIKE :{param}')
            params[param] = f"%{val}%"

    _f("acuerdo_marco", acuerdo_marco, "acuerdo")
    _f("catálogo", catalogo, "catalogo")
    _f("catalogo", catalogo, "catalogo")

    # categoria column may be stored as "categoría" (with accent), "categora" (scraped variant), or "categoria"
    if categoria:
        cat_col = next((c for c in ("categoría", "categora", "categoria") if c in col_set), None)
        if cat_col:
            filters.append(f'"{cat_col}" ILIKE :categoria')
            params["categoria"] = f"%{categoria}%"

    m_val = marca
    if m_val and str(m_val).strip().lower() == "rinobox":
        m_val = "Rhinobox"
    _f("marca", m_val, "marca")
    _f("estado_ficha_producto", estado, "estado")

    if nro_parte:
        nro_col = next((c for c in ("nro_parte_o_código_único_de_identificación",
                                    "nro_parte_o_cdigo_nico_de_identificacin",
                                    "nro_parte") if c in col_set), None)
        if nro_col:
            filters.append(f'"{nro_col}" ILIKE :nro_parte')
            params["nro_parte"] = f"%{nro_parte.strip()}%"

    if con_precio and "precio_referencia" in col_set:
        filters.append('"precio_referencia" IS NOT NULL')

    if precio_min is not None and "precio_referencia" in col_set:
        try:
            filters.append('"precio_referencia" >= :p_min')
            params["p_min"] = float(precio_min)
        except (ValueError, TypeError):
            pass

    if precio_max is not None and "precio_referencia" in col_set:
        try:
            filters.append('"precio_referencia" <= :p_max')
            params["p_max"] = float(precio_max)
        except (ValueError, TypeError):
            pass

    if volatilidad and "precio_volatilidad" in col_set:
        v_low = str(volatilidad).lower().strip()
        if "baja" in v_low:
            filters.append('"precio_volatilidad" < 20')
        elif "media" in v_low:
            filters.append('"precio_volatilidad" >= 20 AND "precio_volatilidad" <= 50')
        elif "alta" in v_low:
            filters.append('"precio_volatilidad" > 50')

    has_date_cols = "fecha_orden_min" in col_set or "fecha_orden_max" in col_set
    if has_date_cols:
        if fecha_orden_desde:
            filters.append('COALESCE("fecha_orden_max", "fecha_orden_min") >= :f_desde')
            params["f_desde"] = fecha_orden_desde
        if fecha_orden_hasta:
            filters.append('COALESCE("fecha_orden_min", "fecha_orden_max") <= :f_hasta')
            params["f_hasta"] = fecha_orden_hasta
        if antiguedad:
            ant = str(antiguedad).lower().strip()
            if ant in ("reciente", "recientes", "3m"):
                filters.append('COALESCE("fecha_orden_max", "fecha_orden_min") >= CURRENT_DATE - INTERVAL \'90 days\'')
            elif ant in ("12m", "1_ano", "ano"):
                filters.append('COALESCE("fecha_orden_max", "fecha_orden_min") >= CURRENT_DATE - INTERVAL \'365 days\' AND COALESCE("fecha_orden_max", "fecha_orden_min") < CURRENT_DATE - INTERVAL \'90 days\'')
            elif ant in ("antigua", "antiguas"):
                filters.append('COALESCE("fecha_orden_max", "fecha_orden_min") < CURRENT_DATE - INTERVAL \'365 days\'')

    if search:
        s_clean = search.strip()
        if s_clean.lower() == "rinobox":
            s_clean = "rhinobox"
        search_cols = []
        for c in ("descripción_fichaproducto", "nro_parte_o_código_único_de_identificación",
                  "descripcin_fichaproducto", "nro_parte_o_cdigo_nico_de_identificacin",
                  "marca"):
            if c in col_set:
                search_cols.append(f'"{c}" ILIKE :search')
        if search_cols:
            filters.append("(" + " OR ".join(search_cols) + ")")
            params["search"] = f"%{s_clean}%"

    where_clause = ("WHERE " + " AND ".join(filters)) if filters else ""
    return filters, params, where_clause


@router.get("/")
def list_fichas(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    acuerdo_marco: Optional[str] = Query(None),
    catalogo: Optional[str] = Query(None),
    categoria: Optional[str] = Query(None),
    marca: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    con_precio: Optional[bool] = Query(None),
    nro_parte: Optional[str] = Query(None),
    precio_min: Optional[float] = Query(None),
    precio_max: Optional[float] = Query(None),
    volatilidad: Optional[str] = Query(None),
    antiguedad: Optional[str] = Query(None),
    fecha_orden_desde: Optional[str] = Query(None),
    fecha_orden_hasta: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_dir: Optional[str] = Query("desc"),
    db: Session = Depends(get_db),
):
    """List fichas-producto with optional filters, sorting, and pagination."""
    cols = _safe_col(db)
    if not cols:
        return {"total": 0, "items": []}

    col_set = set(cols)
    _, params, where_clause = _build_fichas_where(
        col_set, acuerdo_marco, catalogo, categoria, marca, estado, search, con_precio,
        nro_parte=nro_parte, precio_min=precio_min, precio_max=precio_max, volatilidad=volatilidad,
        antiguedad=antiguedad, fecha_orden_desde=fecha_orden_desde, fecha_orden_hasta=fecha_orden_hasta,
    )
    params["skip"] = skip
    params["limit"] = limit
    quoted_cols = ", ".join(f'"{c}"' for c in cols)

    # Total count with the same filters (without limit/skip)
    count_params = {k: v for k, v in params.items() if k not in ("skip", "limit")}
    total_count = 0
    try:
        total_count = db.execute(
            text(f'SELECT COUNT(*) FROM {_TABLE} {where_clause}'),
            count_params,
        ).scalar() or 0
    except Exception:
        pass

    order_by_sql = 'ORDER BY fecha_extraccion DESC NULLS LAST'
    if sort_by and sort_by in col_set:
        direction = "ASC" if (sort_dir and sort_dir.lower() == "asc") else "DESC"
        order_by_sql = f'ORDER BY "{sort_by}" {direction} NULLS LAST'

    sql = text(
        f'SELECT {quoted_cols} FROM {_TABLE} {where_clause} '
        f'{order_by_sql} '
        f'LIMIT :limit OFFSET :skip'
    )
    rows = db.execute(sql, params).fetchall()
    items = [dict(zip(cols, row)) for row in rows]

    # Fast on-demand enrichment for returned items that are missing prices
    nro_col = next((c for c in cols if c.startswith("nro_parte")), None)
    if nro_col and items:
        missing_items = [
            it for it in items
            if it.get("precio_referencia") is None and it.get(nro_col)
        ]
        if missing_items:
            try:
                search_keys = set()
                for it in missing_items:
                    raw_k = str(it.get(nro_col) or "").strip()
                    for ck in _get_candidate_keys(raw_k):
                        if len(ck) >= 3:
                            search_keys.add(ck)

                if search_keys:
                    keys_list = list(search_keys)
                    po_rows = db.execute(text("""
                        SELECT
                            UPPER(TRIM(elem->>'nro_parte')) AS nro_parte,
                            CASE
                                WHEN COALESCE((elem->>'precio_unitario')::numeric, 0) > 0
                                     AND COALESCE((elem->>'cantidad')::numeric, 1) > 1
                                     AND ABS((elem->>'precio_unitario')::numeric - COALESCE((elem->>'total')::numeric, 0)) < 0.01
                                THEN ROUND((elem->>'precio_unitario')::numeric / (elem->>'cantidad')::numeric, 4)
                                WHEN COALESCE((elem->>'precio_unitario')::numeric, 0) > 0
                                THEN (elem->>'precio_unitario')::numeric
                                WHEN COALESCE((elem->>'cantidad')::numeric, 0) > 0 AND COALESCE((elem->>'total')::numeric, 0) > 0
                                THEN ROUND((elem->>'total')::numeric / (elem->>'cantidad')::numeric, 4)
                                WHEN COALESCE(purchase_orders.precio_unitario, 0) > 0
                                THEN purchase_orders.precio_unitario
                                ELSE NULL
                            END AS precio,
                            COALESCE(purchase_orders.orden_electronica, purchase_orders.nro_orden_fisica, '') AS orden,
                            COALESCE(purchase_orders.monto_total, 0) AS monto,
                            COALESCE(purchase_orders.fecha_publicacion, purchase_orders.fecha_aceptacion) AS fecha
                        FROM purchase_orders
                        CROSS JOIN LATERAL jsonb_array_elements(
                            CASE
                                WHEN nro_parte IS NOT NULL AND nro_parte LIKE '[%' THEN nro_parte::jsonb
                                ELSE '[]'::jsonb
                            END
                        ) AS elem
                        WHERE nro_parte IS NOT NULL
                          AND nro_parte LIKE '[%'
                          AND UPPER(TRIM(elem->>'nro_parte')) = ANY(:keys)
                          AND (COALESCE((elem->>'precio_unitario')::numeric, 0) > 0 OR COALESCE(purchase_orders.precio_unitario, 0) > 0)
                        
                        UNION ALL
                        
                        SELECT
                            UPPER(TRIM(nro_parte)) AS nro_parte,
                            COALESCE(
                                NULLIF(precio_unitario, 0),
                                NULLIF(sub_total, 0),
                                NULLIF(monto_total, 0)
                            ) AS precio,
                            COALESCE(orden_electronica, nro_orden_fisica, '') AS orden,
                            COALESCE(monto_total, 0) AS monto,
                            COALESCE(fecha_publicacion, fecha_aceptacion) AS fecha
                        FROM purchase_orders
                        WHERE nro_parte IS NOT NULL
                          AND nro_parte NOT LIKE '[%'
                          AND UPPER(TRIM(nro_parte)) = ANY(:keys)
                          AND (COALESCE(precio_unitario, 0) > 0 OR COALESCE(sub_total, 0) > 0 OR COALESCE(monto_total, 0) > 0)
                    """), {"keys": keys_list}).fetchall()

                    if po_rows:
                        found_map = defaultdict(list)
                        for r_nro, r_pr, r_ord, r_mon, r_fec in po_rows:
                            if r_pr and float(r_pr) > 0:
                                found_map[r_nro].append((float(r_pr), r_ord, float(r_mon or 0), r_fec))

                        now_utc = datetime.now(tz=timezone.utc)
                        for it in missing_items:
                            raw_k = str(it.get(nro_col) or "").strip()
                            prices = None
                            for ck in _get_candidate_keys(raw_k):
                                if ck in found_map:
                                    prices = found_map[ck]
                                    break
                            if prices:
                                cp = canonical_price(prices)
                                if cp:
                                    it["precio_referencia"] = cp["precio_referencia"]
                                    it["precio_min"] = cp["precio_min"]
                                    it["precio_max"] = cp["precio_max"]
                                    it["precio_mediana"] = cp["precio_mediana"]
                                    it["precio_volatilidad"] = cp["precio_volatilidad"]
                                    it["n_ordenes_precio"] = cp["n_ordenes_precio"]
                                    it["orden_min"] = cp["orden_min"]
                                    it["monto_orden_min"] = cp["monto_orden_min"]
                                    it["fecha_orden_min"] = cp["fecha_orden_min"]
                                    it["orden_max"] = cp["orden_max"]
                                    it["monto_orden_max"] = cp["monto_orden_max"]
                                    it["fecha_orden_max"] = cp["fecha_orden_max"]
                                    it["precio_actualizado_at"] = now_utc

                                    try:
                                        db.execute(text(f"""
                                            UPDATE {_TABLE} SET
                                                precio_referencia = :pr, precio_min = :pmin, precio_max = :pmax,
                                                precio_mediana = :pmed, precio_volatilidad = :pvol,
                                                n_ordenes_precio = :n, precio_actualizado_at = :ts,
                                                orden_min = :omin, monto_orden_min = :momin, fecha_orden_min = :fomin,
                                                orden_max = :omax, monto_orden_max = :momax, fecha_orden_max = :fomax
                                            WHERE "{nro_col}" = :orig_key
                                        """), {
                                            "pr": cp["precio_referencia"], "pmin": cp["precio_min"], "pmax": cp["precio_max"],
                                            "pmed": cp["precio_mediana"], "pvol": cp["precio_volatilidad"], "n": cp["n_ordenes_precio"],
                                            "ts": now_utc, "omin": cp["orden_min"], "momin": cp["monto_orden_min"], "fomin": cp["fecha_orden_min"],
                                            "omax": cp["orden_max"], "momax": cp["monto_orden_max"], "fomax": cp["fecha_orden_max"],
                                            "orig_key": it.get(nro_col)
                                        })
                                        db.commit()
                                    except Exception:
                                        db.rollback()
            except Exception as e_ondemand:
                _logger.warning("On-demand enrichment error: %s", e_ondemand)

    return {
        "total": total_count,
        "items": items,
    }


@router.get("/export")
def export_fichas_excel(
    acuerdo_marco: Optional[str] = Query(None),
    catalogo: Optional[str] = Query(None),
    categoria: Optional[str] = Query(None),
    marca: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    con_precio: Optional[bool] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_dir: Optional[str] = Query("desc"),
    db: Session = Depends(get_db),
):
    """Export fichas producto as a styled Excel file respecting active filters and sorting."""
    import io
    from datetime import datetime
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    cols = _safe_col(db)
    if not cols:
        raise HTTPException(status_code=404, detail="No hay datos de fichas")

    col_set = set(cols)
    _, params, where_clause = _build_fichas_where(
        col_set, acuerdo_marco, catalogo, categoria, marca, estado, search, con_precio
    )
    params["limit"] = 100_000
    params["skip"] = 0

    order_by_sql = 'ORDER BY fecha_extraccion DESC NULLS LAST'
    if sort_by and sort_by in col_set:
        direction = "ASC" if (sort_dir and sort_dir.lower() == "asc") else "DESC"
        order_by_sql = f'ORDER BY "{sort_by}" {direction} NULLS LAST'

    quoted_cols = ", ".join(f'"{c}"' for c in cols)
    sql = text(
        f'SELECT {quoted_cols} FROM {_TABLE} {where_clause} '
        f'{order_by_sql} '
        f'LIMIT :limit OFFSET :skip'
    )
    try:
        rows = db.execute(sql, params).fetchall()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al consultar fichas: {e}")

    # ── Friendly column labels ─────────────────────────────────────────────
    COL_LABELS = {
        "nro_parte_o_código_único_de_identificación": "Nro. Parte / Código",
        "nro_parte_o_cdigo_nico_de_identificacin":   "Nro. Parte / Código",
        "descripción_fichaproducto":  "Descripción",
        "descripcin_fichaproducto":   "Descripción",
        "marca":                      "Marca",
        "categoría":                  "Categoría",
        "categora":                   "Categoría",
        "estado_ficha_producto":      "Estado",
        "acuerdo_marco":              "Acuerdo Marco",
        "catálogo":                   "Catálogo",
        "catalogo":                   "Catálogo",
        "monto_contratado":           "Monto Contratado (S/)",
        "cant_ocam":                  "Cant. OCAM",
        "precio_min":                 "Precio Mín. (S/)",
        "monto_orden_min":           "Total Orden Mín. (S/)",
        "precio_max":                 "Precio Máx. (S/)",
        "monto_orden_max":           "Total Orden Máx. (S/)",
        "precio_mediana":             "Precio Mediana (S/)",
        "precio_volatilidad":         "Volatilidad (%)",
        "n_ordenes_precio":           "Nro. Órdenes",
        "ficha_tcnica":               "Ficha Técnica (URL)",
        "ficha_técnica":              "Ficha Técnica (URL)",
        "imagen":                     "Imagen (URL)",
        "fecha_extraccion":           "Fecha Extracción",
        "fecha_primera_carga":        "Fecha Primera Carga",
        "precio_actualizado_at":      "Precios actualizados",
    }
    COL_WIDTHS = {
        "Nro. Parte / Código":  24,
        "Descripción":          52,
        "Marca":                22,
        "Categoría":            32,
        "Estado":               14,
        "Acuerdo Marco":        28,
        "Catálogo":             20,
        "Precio Ref. (S/)":     17,
        "Precio Mín. (S/)":     17,
        "Precio Máx. (S/)":     17,
        "Precio Mediana (S/)":  17,
        "Volatilidad (%)":      16,
        "Nro. Órdenes":         14,
        "Ficha Técnica (URL)":  14,
        "Imagen (URL)":         14,
    }
    MONEY_COLS = {"Precio Ref. (S/)", "Precio Mín. (S/)", "Precio Máx. (S/)", "Precio Mediana (S/)"}
    PCT_COLS   = {"Volatilidad (%)"}

    display_cols = [COL_LABELS.get(c, c.replace("_", " ").title()) for c in cols]

    # ── Styles ─────────────────────────────────────────────────────────────
    HDR_FILL   = PatternFill("solid", fgColor="1E3A8A")
    TITLE_FILL = PatternFill("solid", fgColor="0F172A")
    ALT_FILL   = PatternFill("solid", fgColor="EFF6FF")
    HDR_FONT   = Font(bold=True, color="FFFFFF", size=10, name="Calibri")
    TITLE_FONT = Font(bold=True, color="FFFFFF", size=11, name="Calibri")
    BOLD       = Font(bold=True, name="Calibri")
    BASE_FONT  = Font(name="Calibri", size=9)
    thin       = Side(style="thin", color="CBD5E1")
    BORDER     = Border(left=thin, right=thin, top=thin, bottom=thin)
    CENTER     = Alignment(horizontal="center", vertical="center", wrap_text=True)
    WRAP       = Alignment(wrap_text=True, vertical="top")
    TOP        = Alignment(vertical="top")
    MONEY_FMT  = '#,##0.00'
    PCT_FMT    = '0.00"%"'

    # ── Data rows helpers ─────────────────────────────────────────────────
    import decimal as _decimal
    def _safe_val(v):
        """Normalize PostgreSQL types to values openpyxl can handle."""
        if v is None:
            return None
        if isinstance(v, _decimal.Decimal):
            return float(v)
        # strip timezone from datetime so openpyxl doesn't choke
        if hasattr(v, 'tzinfo') and hasattr(v, 'replace') and v.tzinfo is not None:
            return v.replace(tzinfo=None)
        return v

    # ── Title text ────────────────────────────────────────────────────────
    active_filters_info = []
    if marca:        active_filters_info.append(f"Marca: {marca}")
    if categoria:    active_filters_info.append(f"Categoría: {categoria}")
    if estado:       active_filters_info.append(f"Estado: {estado}")
    if search:       active_filters_info.append(f"Búsqueda: {search}")
    if acuerdo_marco:active_filters_info.append(f"Acuerdo Marco: {acuerdo_marco}")
    if con_precio:   active_filters_info.append("Solo con precio")

    title_txt = "Fichas Producto — CEAM AUDITOR"
    if active_filters_info:
        title_txt += f"  |  Filtros: {' · '.join(active_filters_info)}"
    title_txt += f"  |  {len(rows):,} registros  |  Exportado: {datetime.now().strftime('%d/%m/%Y %H:%M')}"

    ncols = len(cols)
    if len(rows) > 2000:
        from openpyxl.cell import WriteOnlyCell
        wb = Workbook(write_only=True)
        ws = wb.create_sheet(title="Fichas Producto")
        for ci, label in enumerate(display_cols, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = COL_WIDTHS.get(label, 18)

        tcell = WriteOnlyCell(ws, value=title_txt)
        tcell.fill = TITLE_FILL
        tcell.font = TITLE_FONT
        ws.append([tcell])

        hdr_cells = []
        for label in display_cols:
            hc = WriteOnlyCell(ws, value=label)
            hc.fill = HDR_FILL
            hc.font = HDR_FONT
            hc.alignment = CENTER
            hdr_cells.append(hc)
        ws.append(hdr_cells)

        for row in rows:
            ws.append([_safe_val(v) for v in row])
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Fichas Producto"

        ws.merge_cells(f"A1:{get_column_letter(ncols)}1")
        tc = ws["A1"]
        tc.value = title_txt
        tc.fill = TITLE_FILL
        tc.font = TITLE_FONT
        tc.alignment = CENTER
        ws.row_dimensions[1].height = 24

        # ── Header row ────────────────────────────────────────────────────────
        for ci, label in enumerate(display_cols, start=1):
            cell = ws.cell(row=2, column=ci, value=label)
            cell.fill = HDR_FILL
            cell.font = HDR_FONT
            cell.alignment = CENTER
            cell.border = BORDER
            ws.column_dimensions[get_column_letter(ci)].width = COL_WIDTHS.get(label, 18)
        ws.row_dimensions[2].height = 22

        # ── Data rows ─────────────────────────────────────────────────────────
        for ri, row in enumerate(rows, start=3):
            is_alt = ri % 2 == 0
            for ci, (val, label) in enumerate(zip(row, display_cols), start=1):
                cell = ws.cell(row=ri, column=ci, value=_safe_val(val))
                if is_alt:
                    cell.fill = ALT_FILL
                cell.border = BORDER
                cell.font = BASE_FONT
                if label in MONEY_COLS:
                    cell.number_format = MONEY_FMT
                    cell.alignment = Alignment(horizontal="right", vertical="top")
                elif label in PCT_COLS:
                    cell.number_format = '0.00'
                    cell.alignment = Alignment(horizontal="right", vertical="top")
                elif label in ("Descripción", "Acuerdo Marco"):
                    cell.alignment = WRAP
                else:
                    cell.alignment = TOP

        ws.freeze_panes = "A3"
        ws.auto_filter.ref = f"A2:{get_column_letter(ncols)}2"

    try:
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al generar Excel: {e}")

    parts = [x[:20].replace(" ", "_") for x in [marca, categoria] if x]
    slug = "_".join(parts) if parts else "todas"
    fname = f"fichas_{slug}_{datetime.now().strftime('%Y%m%d')}.xlsx"

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export-json")
def export_fichas_json(
    acuerdo_marco: Optional[str] = Query(None),
    catalogo: Optional[str] = Query(None),
    categoria: Optional[str] = Query(None),
    marca: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    con_precio: Optional[bool] = Query(None),
    nro_parte: Optional[str] = Query(None),
    precio_min: Optional[float] = Query(None),
    precio_max: Optional[float] = Query(None),
    volatilidad: Optional[str] = Query(None),
    antiguedad: Optional[str] = Query(None),
    fecha_orden_desde: Optional[str] = Query(None),
    fecha_orden_hasta: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Export fichas producto as a JSON file respecting active filters."""
    cols = _safe_col(db)
    if not cols:
        raise HTTPException(status_code=404, detail="No hay datos de fichas")

    col_set = set(cols)
    _, params, where_clause = _build_fichas_where(
        col_set, acuerdo_marco, catalogo, categoria, marca, estado, search, con_precio,
        nro_parte=nro_parte, precio_min=precio_min, precio_max=precio_max, volatilidad=volatilidad,
        antiguedad=antiguedad, fecha_orden_desde=fecha_orden_desde, fecha_orden_hasta=fecha_orden_hasta,
    )
    params["limit"] = 100_000
    params["skip"] = 0

    quoted_cols = ", ".join(f'"{c}"' for c in cols)
    sql = text(
        f"SELECT {quoted_cols} FROM {_TABLE} {where_clause}"
        f" ORDER BY fecha_extraccion DESC NULLS LAST"
        f" LIMIT :limit OFFSET :skip"
    )
    try:
        rows = db.execute(sql, params).fetchall()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al consultar fichas: {e}")

    items = []
    for row in rows:
        d = dict(zip(cols, row))
        # Convert datetime/decimal types to JSON serializable formats
        import decimal
        from datetime import datetime
        for k, v in d.items():
            if isinstance(v, decimal.Decimal):
                d[k] = float(v)
            elif isinstance(v, datetime):
                d[k] = v.isoformat()
        items.append(d)

    return items



@router.get("/catalog")
def get_catalog_api(
    marca: Optional[str] = Query(None, description="Filter by brand, e.g. 'KENYA TECHNOLOGY'"),
    categoria: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """
    Product catalog API — returns fichas as a clean, normalized JSON list.

    - Results are **deduplicated by nro_parte** (latest extraction wins).
    - All spec columns are mapped to standard snake_case keys.
    - Designed to be consumed by external agents and product websites.

    Example:
        GET /api/v1/fichas/catalog?marca=KENYA+TECHNOLOGY&limit=500
    """
    import unicodedata
    import re as _re

    cols = _safe_col(db)
    if not cols:
        return {"marca": marca, "total": 0, "page": {"skip": skip, "limit": limit}, "items": []}

    col_set = set(cols)

    # ── Column finder (exact → substring) ────────────────────────────────
    def find_col(*candidates) -> Optional[str]:
        for c in candidates:
            if c in col_set:
                return c
        for c in candidates:
            m = next((col for col in col_set if c.lower() in col.lower()), None)
            if m:
                return m
        return None

    # ── Identify key columns ─────────────────────────────────────────────
    NRO_PARTE_COL = find_col(
        "nro_parte_o_código_único_de_identificación",
        "nro_parte_o_cdigo_nico_de_identificacin",
        "nro_parte", "codigo", "código",
    )
    MODELO_COL = find_col("modelo", "denominación_comercial", "denominacion_comercial", "nombre_comercial")
    DESC_COL   = find_col(
        "descripción_fichaproducto", "descripcin_fichaproducto", "descripcion", "descripción",
    )
    CAT_COL    = find_col("categoría", "categora", "categoria")
    MARCA_COL  = find_col("marca")
    ESTADO_COL = find_col("estado_ficha_producto", "estado")
    IMG_COL    = find_col("imagen", "imagen_url", "imagen_producto", "foto")
    PDF_COL    = find_col("ficha_técnica", "ficha_tcnica", "ficha_tecnica")
    MODEL_SRC  = MODELO_COL or DESC_COL

    # ── Spec key patterns (pattern_substring → clean_key) ─────────────────
    SPEC_PATTERNS: dict = {
        "procesador":        ["procesador", "cpu", "tipo_de_procesador"],
        "ram":               ["ram", "memoria_ram", "memoria"],
        "almacenamiento":    ["almacenamiento", "disco_duro", "ssd", "hdd", "nvme",
                              "unidad_de_almacenamiento", "unidad_de_estado"],
        "lan":               ["lan", "ethernet", "red_alambrica", "red_alámbrica"],
        "wlan":              ["wlan", "wifi", "wi-fi", "wireless", "inalámbrico", "inalambrico"],
        "usb":               ["usb", "puertos_usb"],
        "vga":               ["vga", "salida_vga", "puerto_vga"],
        "hdmi":              ["hdmi", "salida_hdmi", "puerto_hdmi"],
        "sistema_operativo": ["sistema_operativo", "s.o.", "sistema_op"],
        "unidad_optica":     ["unidad_óptica", "unidad_optica", "dvd", "grabadora",
                              "unidad_de_disco"],
        "teclado":           ["teclado"],
        "mouse":             ["mouse", "ratón", "raton"],
        "suite_ofimatica":   ["suite_ofimática", "suite_ofimatica", "ofimatica", "suite",
                              "microsoft_office", "libreoffice"],
        "garantia_fabrica":  ["garantía", "garantia", "garantía_de_fábrica", "garantia_de_fabrica",
                              "garantía_del_fabricante", "garantia_del_fabricante",
                              "tiempo_de_garantía", "tiempo_de_garantia"],
        "pantalla":          ["pantalla", "display", "monitor", "tamaño_de_pantalla",
                              "tamaño_pantalla", "resolución_de_pantalla"],
    }

    col_to_spec: dict = {}
    for skey, patterns in SPEC_PATTERNS.items():
        for p in patterns:
            col_to_spec[p.lower()] = skey

    META_COLS = {c for c in [
        NRO_PARTE_COL, MODELO_COL, DESC_COL, CAT_COL, MARCA_COL, ESTADO_COL,
        IMG_COL, PDF_COL, "fecha_extraccion", "fecha_primera_carga",
        "acuerdo_marco", "catálogo", "catalogo",
        "precio_referencia", "precio_min", "precio_max", "precio_mediana",
        "precio_volatilidad", "n_ordenes_precio", "precio_actualizado_at",
    ] if c}

    # ── WHERE clause ──────────────────────────────────────────────────────
    filters: list = []
    params: dict = {}

    if MARCA_COL and marca:
        filters.append(f'"{MARCA_COL}" ILIKE :marca')
        params["marca"] = f"%{marca}%"
    if CAT_COL and categoria:
        filters.append(f'"{CAT_COL}" ILIKE :categoria')
        params["categoria"] = f"%{categoria}%"
    if ESTADO_COL and estado:
        filters.append(f'"{ESTADO_COL}" ILIKE :estado')
        params["estado"] = f"%{estado}%"
    if search:
        sc = [f'"{c}" ILIKE :search' for c in [NRO_PARTE_COL, MODEL_SRC] if c]
        if sc:
            filters.append("(" + " OR ".join(sc) + ")")
            params["search"] = f"%{search}%"

    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    # ── Total count (distinct nro_parte) ──────────────────────────────────
    try:
        if NRO_PARTE_COL:
            total_count = int(
                db.execute(
                    text(f'SELECT COUNT(DISTINCT "{NRO_PARTE_COL}") FROM {_TABLE} {where}'),
                    params,
                ).scalar() or 0
            )
        else:
            total_count = int(
                db.execute(text(f"SELECT COUNT(*) FROM {_TABLE} {where}"), params).scalar() or 0
            )
    except Exception:
        total_count = 0

    # ── Query — deduplicated: one row per nro_parte (latest extraction) ───
    quoted = ", ".join(f'"{c}"' for c in cols)
    has_date = "fecha_extraccion" in col_set

    if NRO_PARTE_COL and has_date:
        sql = text(
            f'SELECT DISTINCT ON ("{NRO_PARTE_COL}") {quoted} '
            f'FROM {_TABLE} {where} '
            f'ORDER BY "{NRO_PARTE_COL}", fecha_extraccion DESC NULLS LAST '
            f'LIMIT :limit OFFSET :skip'
        )
    else:
        sql = text(
            f"SELECT {quoted} FROM {_TABLE} {where} "
            f"ORDER BY fecha_extraccion DESC NULLS LAST "
            f"LIMIT :limit OFFSET :skip"
        )

    params["limit"] = limit
    params["skip"] = skip

    try:
        rows = db.execute(sql, params).fetchall()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query error: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────
    def normalize_key(col: str) -> str:
        k = _re.sub(r'\s*\([^)]*\)', '', col)
        k = _re.sub(r'[^\w]+', '_', k, flags=_re.UNICODE)
        k = ''.join(
            c for c in unicodedata.normalize('NFD', k.strip('_').lower())
            if unicodedata.category(c) != 'Mn'
        )
        return k or col.lower()

    def resolve_spec_key(col: str) -> str:
        cl = col.lower()
        if cl in col_to_spec:
            return col_to_spec[cl]
        for pattern, skey in col_to_spec.items():
            if pattern in cl:
                return skey
        return normalize_key(col)

    def clean_text(v) -> Optional[str]:
        if v is None:
            return None
        s = str(v).strip()
        return s.upper() if s else None

    def clean_url(v) -> Optional[str]:
        if v is None:
            return None
        s = str(v).strip()
        return s if s else None

    # Pre-compute spec key per column (first match wins — no duplicates)
    col_spec_keys: dict = {}
    seen_spec_keys: set = set()
    for col in cols:
        if col in META_COLS:
            continue
        key = resolve_spec_key(col)
        if key not in seen_spec_keys:
            col_spec_keys[col] = key
            seen_spec_keys.add(key)

    # ── Monitor specs lookup (pre-computed from PDF extraction) ──────────
    import json as _json
    from pathlib import Path as _Path

    _monitor_specs: dict = {}
    _monitor_data_file = _Path(__file__).parent.parent.parent / "data" / "kenya_monitor_specs_dict.json"
    if _monitor_data_file.exists():
        try:
            _monitor_specs = _json.loads(_monitor_data_file.read_text(encoding="utf-8"))
        except Exception:
            _monitor_specs = {}

    # Campos de monitors con valor negativo que se omiten si dicen "No"
    _MONITOR_CONNECTIVITY = {"hdmi", "displayport", "vga", "usb", "lan", "wlan"}

    def build_monitor_specs(nro_parte: str | None, desc_raw: str | None) -> dict:
        """
        Para monitores: devuelve specs desde el JSON pre-computado o, como
        fallback, parsea el campo descripción. Omite conectividad con valor 'No'.
        """
        key = (nro_parte or "").upper().strip()
        if key and key in _monitor_specs:
            raw = _monitor_specs[key]
            return {
                k: v for k, v in raw.items()
                if k not in ("nro_parte", "modelo", "ficha_tecnica_url")
                and v is not None
                and not (k in _MONITOR_CONNECTIVITY and str(v).strip().upper() == "NO")
            }
        # Fallback: parsear descripción básica
        import re as _re2
        specs: dict = {}
        desc = (desc_raw or "").upper()
        size_m = _re2.search(r'(\d+(?:\.\d+)?)"', desc)
        if size_m:
            specs["tamano_pantalla"] = f'{size_m.group(1)} Pulgadas'
        res_m = _re2.search(r'(\d{3,4})[Xx](\d{3,4})\s*PIXELES', desc)
        if res_m:
            specs["resolucion"] = f'{res_m.group(1)} x {res_m.group(2)} Pixeles'
        if "IPS" in desc:
            specs["panel"] = "IPS"
        elif " VA" in desc or desc.startswith("VA"):
            specs["panel"] = "VA"
        if "LCD" in desc and "LED" in desc:
            specs["tecnologia_pantalla"] = "LCD con Retroiluminación LED"
        return specs

    # ── Build response items ──────────────────────────────────────────────
    items = []
    for row in rows:
        d = dict(zip(cols, row))
        cat_val = (clean_text(d.get(CAT_COL)) or "") if CAT_COL else ""
        is_monitor = "MONITOR" in cat_val.upper()

        if is_monitor:
            nro = clean_text(d.get(NRO_PARTE_COL)) if NRO_PARTE_COL else None
            desc_raw = d.get(DESC_COL) if DESC_COL else None
            specs = build_monitor_specs(nro, str(desc_raw) if desc_raw else None)
        else:
            specs = {skey: clean_text(d.get(col)) for col, skey in col_spec_keys.items()}

        items.append({
            "nro_parte":         clean_text(d.get(NRO_PARTE_COL)) if NRO_PARTE_COL else None,
            "modelo":            clean_text(d.get(MODEL_SRC))      if MODEL_SRC     else None,
            "categoria":         clean_text(d.get(CAT_COL))        if CAT_COL       else None,
            "estado":            clean_text(d.get(ESTADO_COL))     if ESTADO_COL    else None,
            "imagen_url":        clean_url(d.get(IMG_COL))         if IMG_COL       else None,
            "ficha_tecnica_url": clean_url(d.get(PDF_COL))         if PDF_COL       else None,
            "specs":             specs,
        })

    return {
        "marca":  marca,
        "total":  total_count,
        "page":   {"skip": skip, "limit": limit},
        "items":  items,
    }


# ---------------------------------------------------------------------------
# GET /fichas/video-specs
# ---------------------------------------------------------------------------
@router.get("/video-specs")
def fichas_video_specs():
    """
    Devuelve los specs de video/gráficos extraídos de las fichas técnicas PDF
    de Kenya Technology.

    Los datos son generados por scripts/extract_video_specs.py y almacenados
    en backend/app/data/kenya_video_specs.json.
    """
    import json
    from pathlib import Path

    data_file = Path(__file__).parent.parent.parent / "data" / "kenya_video_specs.json"

    if not data_file.exists():
        return {
            "detail": "No hay datos. Ejecuta el script scripts/extract_video_specs.py primero.",
            "marca": "KENYA TECHNOLOGY",
            "total": 0,
            "items": [],
        }

    try:
        items = json.loads(data_file.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error leyendo datos: {exc}")

    return {
        "marca": "KENYA TECHNOLOGY",
        "total": len(items),
        "items": items,
    }


@router.get("/summary")
def fichas_summary(
    acuerdo_marco: Optional[str] = Query(None),
    catalogo: Optional[str] = Query(None),
    categoria: Optional[str] = Query(None),
    marca: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    con_precio: Optional[bool] = Query(None),
    nro_parte: Optional[str] = Query(None),
    precio_min: Optional[float] = Query(None),
    precio_max: Optional[float] = Query(None),
    volatilidad: Optional[str] = Query(None),
    antiguedad: Optional[str] = Query(None),
    fecha_orden_desde: Optional[str] = Query(None),
    fecha_orden_hasta: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Filtered aggregate stats for KPI cards (total, con_precio, sin_precio, volatility, and order date range)."""
    cols = _safe_col(db)
    col_set = set(cols)
    _, params, where_clause = _build_fichas_where(
        col_set, acuerdo_marco, catalogo, categoria, marca, estado, search, con_precio,
        nro_parte=nro_parte, precio_min=precio_min, precio_max=precio_max, volatilidad=volatilidad,
        antiguedad=antiguedad, fecha_orden_desde=fecha_orden_desde, fecha_orden_hasta=fecha_orden_hasta,
    )
    has_ref = "precio_referencia" in col_set
    has_vol = "precio_volatilidad" in col_set
    has_dates = "fecha_orden_min" in col_set and "fecha_orden_max" in col_set
    try:
        rango_min = None
        rango_max = None
        if has_dates:
            dt_where = f"{where_clause} AND precio_referencia IS NOT NULL" if where_clause else "WHERE precio_referencia IS NOT NULL"
            dt_row = db.execute(text(
                f"SELECT MIN(LEAST(fecha_orden_min, fecha_orden_max)), "
                f"MAX(GREATEST(fecha_orden_min, fecha_orden_max)) "
                f"FROM {_TABLE} {dt_where}"
            ), params).fetchone()
            if dt_row:
                rango_min = str(dt_row[0]) if dt_row[0] else None
                rango_max = str(dt_row[1]) if dt_row[1] else None

        monto_total = 0.0
        ocam_total = 0
        con_ventas = 0
        if "monto_contratado" in col_set:
            m_row = db.execute(text(
                f"SELECT COALESCE(SUM(monto_contratado), 0), "
                f"COALESCE(SUM(cant_ocam), 0), "
                f"COUNT(*) FILTER (WHERE monto_contratado > 0) "
                f"FROM {_TABLE} {where_clause}"
            ), params).fetchone()
            if m_row:
                monto_total = float(m_row[0] or 0)
                ocam_total = int(m_row[1] or 0)
                con_ventas = int(m_row[2] or 0)

        if has_ref and has_vol:
            row = db.execute(text(
                f"SELECT COUNT(*) as total, "
                f"COUNT(precio_referencia) as con_precio, "
                f"COUNT(*) FILTER (WHERE precio_volatilidad < 20) as vol_baja, "
                f"COUNT(*) FILTER (WHERE precio_volatilidad BETWEEN 20 AND 50) as vol_media, "
                f"COUNT(*) FILTER (WHERE precio_volatilidad > 50) as vol_alta "
                f"FROM {_TABLE} {where_clause}"
            ), params).fetchone()
            total, con_p, v_baja, v_media, v_alta = [x or 0 for x in row]
        elif has_ref:
            row = db.execute(text(
                f"SELECT COUNT(*), COUNT(precio_referencia) FROM {_TABLE} {where_clause}"
            ), params).fetchone()
            total, con_p = row[0] or 0, row[1] or 0
            v_baja = v_media = v_alta = 0
        else:
            total = db.execute(text(f"SELECT COUNT(*) FROM {_TABLE} {where_clause}"), params).scalar() or 0
            con_p = v_baja = v_media = v_alta = 0
        return {
            "total": total,
            "con_precio": con_p,
            "sin_precio": total - con_p,
            "coverage_pct": round(con_p / total * 100, 1) if total > 0 else 0.0,
            "volatilidad": {"baja": v_baja, "media": v_media, "alta": v_alta},
            "rango_fechas": {"min": rango_min, "max": rango_max},
            "monto_total": monto_total,
            "ocam_total": ocam_total,
            "con_ventas": con_ventas,
        }
    except Exception:
        return {
            "total": 0, "con_precio": 0, "sin_precio": 0, "coverage_pct": 0.0,
            "volatilidad": {"baja": 0, "media": 0, "alta": 0},
            "rango_fechas": {"min": None, "max": None},
        }


@router.get("/filters/{col_name}")
def get_fichas_filter_values(col_name: str, db: Session = Depends(get_db)):
    """Return distinct non-null values for a fichas column (for Excel-like dropdowns)."""
    allowed = {"marca", "categoría", "categora", "categoria", "acuerdo_marco", "estado_ficha_producto", "catálogo", "catalogo", "nro_parte"}
    cols = _safe_col(db)
    col_set = set(cols)

    # Accept either spelling; find actual column name in DB
    candidates = [col_name]
    if col_name in ("categoria", "categoría", "categora"):
        candidates = ["categoría", "categora", "categoria"]
    elif col_name in ("catalogo", "catálogo"):
        candidates = ["catálogo", "catalogo"]
    elif col_name in ("nro_parte", "codigo"):
        candidates = [
            "nro_parte_o_código_único_de_identificación",
            "nro_parte_o_cdigo_nico_de_identificacin",
            "nro_parte"
        ]

    matched = next((c for c in candidates if c in col_set), None)
    if matched is None:
        return {"values": []}

    try:
        limit_sql = " LIMIT 500" if col_name in ("nro_parte", "codigo") else ""
        rows = db.execute(
            text(f'SELECT DISTINCT "{matched}" FROM {_TABLE} WHERE "{matched}" IS NOT NULL AND "{matched}" != \'\' ORDER BY "{matched}"{limit_sql}')
        ).fetchall()
        return {"values": [r[0] for r in rows if r[0]]}
    except Exception:
        return {"values": []}


@router.get("/stats")
def get_fichas_stats(db: Session = Depends(get_db)):
    """Aggregated statistics for the fichas dashboard panel."""
    cols = _safe_col(db)
    if not cols:
        return {
            "total_fichas": 0,
            "by_acuerdo": [],
            "by_categoria": [],
            "by_estado": [],
            "by_marca": [],
        }

    col_set = set(cols)

    def _agg(col: str, label: str):
        if col not in col_set:
            return []
        try:
            rows = db.execute(
                text(
                    f'SELECT "{col}", COUNT(*) as total FROM {_TABLE}'
                    f' GROUP BY "{col}" ORDER BY total DESC LIMIT 20'
                )
            ).fetchall()
            return [{"name": r[0] or "S/D", "total": r[1]} for r in rows]
        except Exception:
            return []

    total = 0
    try:
        total = db.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar() or 0
    except Exception:
        pass

    return {
        "total_fichas": total,
        "by_acuerdo": _agg("acuerdo_marco", "acuerdo"),
        "by_categoria": _agg("categoría" if "categoría" in col_set else "categora", "categoria"),
        "by_estado": _agg("estado_ficha_producto", "estado"),
        "by_marca": _agg("marca", "marca"),
    }


@router.get("/precio-stats")
def get_precio_stats(db: Session = Depends(get_db)):
    """Coverage and volatility stats for enriched prices."""
    cols = _safe_col(db)
    if "precio_referencia" not in cols:
        return {"total": 0, "con_precio": 0, "sin_precio": 0, "coverage_pct": 0.0, "enriquecido_at": None, "volatilidad": {"baja": 0, "media": 0, "alta": 0}}
    try:
        total = db.execute(text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar() or 0
        con_precio = db.execute(text(f"SELECT COUNT(*) FROM {_TABLE} WHERE precio_referencia IS NOT NULL")).scalar() or 0
        last_upd = db.execute(text(f"SELECT MAX(precio_actualizado_at) FROM {_TABLE}")).scalar()
        vol = db.execute(text(
            f"SELECT "
            f"COUNT(*) FILTER (WHERE precio_volatilidad < 20) as baja, "
            f"COUNT(*) FILTER (WHERE precio_volatilidad BETWEEN 20 AND 50) as media, "
            f"COUNT(*) FILTER (WHERE precio_volatilidad > 50) as alta "
            f"FROM {_TABLE} WHERE precio_referencia IS NOT NULL"
        )).fetchone()
        # Global purchase_orders extraction date range
        po_dates = None
        try:
            po_dates = db.execute(text(
                "SELECT MIN(COALESCE(fecha_publicacion, fecha_aceptacion)), "
                "MAX(COALESCE(fecha_publicacion, fecha_aceptacion)) FROM purchase_orders"
            )).fetchone()
        except Exception:
            pass

        # Fichas-producto matched order date range
        fichas_dates = None
        if "fecha_orden_min" in cols and "fecha_orden_max" in cols:
            try:
                fichas_dates = db.execute(text(
                    f"SELECT MIN(LEAST(fecha_orden_min, fecha_orden_max)), "
                    f"MAX(GREATEST(fecha_orden_min, fecha_orden_max)) "
                    f"FROM {_TABLE} WHERE precio_referencia IS NOT NULL"
                )).fetchone()
            except Exception:
                pass

        return {
            "total": total,
            "con_precio": con_precio,
            "sin_precio": total - con_precio,
            "coverage_pct": round(con_precio / total * 100, 1) if total > 0 else 0.0,
            "enriquecido_at": str(last_upd) if last_upd else None,
            "volatilidad": {"baja": vol[0] or 0, "media": vol[1] or 0, "alta": vol[2] or 0},
            "rango_ordenes": {
                "min": str(po_dates[0]) if po_dates and po_dates[0] else None,
                "max": str(po_dates[1]) if po_dates and po_dates[1] else None,
            },
            "rango_fichas_precios": {
                "min": str(fichas_dates[0]) if fichas_dates and fichas_dates[0] else None,
                "max": str(fichas_dates[1]) if fichas_dates and fichas_dates[1] else None,
            },
        }
    except Exception:
        return {
            "total": 0, "con_precio": 0, "sin_precio": 0, "coverage_pct": 0.0,
            "enriquecido_at": None, "volatilidad": {"baja": 0, "media": 0, "alta": 0},
            "rango_ordenes": {"min": None, "max": None},
            "rango_fichas_precios": {"min": None, "max": None},
        }


@router.post("/enrich-precios")
def enrich_precios(db: Session = Depends(get_db)):
    """
    Match fichas_producto <-> purchase_orders by nro_parte and compute a
    canonical reference price using epsilon-neighborhood mode clustering.

    Optimized for high performance (< 2s) with atomic bulk updates.
    """
    # 1. Add price columns to fichas_producto if not present
    price_cols = [
        ("precio_referencia", "NUMERIC(14,4)"),
        ("precio_min", "NUMERIC(14,4)"),
        ("precio_max", "NUMERIC(14,4)"),
        ("precio_mediana", "NUMERIC(14,4)"),
        ("precio_volatilidad", "NUMERIC(14,2)"),
        ("n_ordenes_precio", "INTEGER"),
        ("precio_actualizado_at", "TIMESTAMP WITH TIME ZONE"),
        ("orden_min", "TEXT"),
        ("orden_max", "TEXT"),
        ("monto_orden_min", "NUMERIC(14,4)"),
        ("monto_orden_max", "NUMERIC(14,4)"),
        ("fecha_orden_min", "DATE"),
        ("fecha_orden_max", "DATE"),
    ]
    try:
        for col_name, col_type in price_cols:
            db.execute(text(f"ALTER TABLE {_TABLE} ADD COLUMN IF NOT EXISTS {col_name} {col_type}"))
        db.execute(text(f"ALTER TABLE {_TABLE} ALTER COLUMN precio_volatilidad TYPE NUMERIC(14,2)"))
        db.commit()
    except Exception:
        db.rollback()

    # 2. Detect nro_parte key column in fichas_producto
    cols = _safe_col(db)
    nro_col = next((c for c in cols if c.startswith("nro_parte")), None)
    if not nro_col:
        raise HTTPException(status_code=422, detail="No se encontró columna nro_parte en fichas_producto")

    try:
        db.execute(text(f'CREATE INDEX IF NOT EXISTS ix_fichas_producto_norm_nro ON {_TABLE} (UPPER(TRIM("{nro_col}")))'))
        db.commit()
    except Exception:
        db.rollback()

    # 3. Gather all prices from purchase_orders grouped by nro_parte
    # Fast query: filters rows before lateral join and avoids regex on full table
    raw = db.execute(text(
        """
        -- 1. nro_parte como JSON
        SELECT
            UPPER(TRIM(elem->>'nro_parte'))                      AS nro_parte,
            CASE
                WHEN COALESCE((elem->>'precio_unitario')::numeric, 0) > 0
                     AND COALESCE((elem->>'cantidad')::numeric, 1) > 1
                     AND ABS((elem->>'precio_unitario')::numeric - COALESCE((elem->>'total')::numeric, 0)) < 0.01
                THEN ROUND((elem->>'precio_unitario')::numeric / (elem->>'cantidad')::numeric, 4)
                WHEN COALESCE((elem->>'precio_unitario')::numeric, 0) > 0
                THEN (elem->>'precio_unitario')::numeric
                WHEN COALESCE((elem->>'cantidad')::numeric, 0) > 0 AND COALESCE((elem->>'total')::numeric, 0) > 0
                THEN ROUND((elem->>'total')::numeric / (elem->>'cantidad')::numeric, 4)
                WHEN COALESCE(purchase_orders.precio_unitario, 0) > 0
                THEN purchase_orders.precio_unitario
                WHEN COALESCE(purchase_orders.sub_total, 0) > 0
                THEN purchase_orders.sub_total
                WHEN COALESCE(purchase_orders.monto_total, 0) > 0
                THEN purchase_orders.monto_total
                ELSE NULL
            END                                                   AS precio_efectivo,
            orden_electronica,
            nro_orden_fisica,
            COALESCE(monto_total, 0)                              AS monto_total,
            COALESCE(fecha_publicacion, fecha_aceptacion)         AS fecha_orden
        FROM purchase_orders
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE
                WHEN nro_parte IS NOT NULL
                     AND nro_parte NOT IN ('', 'null', '[]')
                     AND nro_parte LIKE '[%'
                THEN nro_parte::jsonb
                ELSE '[]'::jsonb
            END
        ) AS elem
        WHERE nro_parte IS NOT NULL
          AND nro_parte LIKE '[%'
          AND elem->>'nro_parte' IS NOT NULL
          AND elem->>'nro_parte' <> ''
          AND (
            COALESCE((elem->>'precio_unitario')::numeric, 0) > 0
            OR (COALESCE((elem->>'cantidad')::numeric, 0) > 0 AND COALESCE((elem->>'total')::numeric, 0) > 0)
            OR COALESCE(purchase_orders.precio_unitario, 0) > 0
            OR COALESCE(purchase_orders.sub_total, 0) > 0
            OR COALESCE(purchase_orders.monto_total, 0) > 0
          )

        UNION ALL

        -- 2. Para órdenes con nro_parte simple (no JSON)
        SELECT
            UPPER(TRIM(nro_parte))                                AS nro_parte,
            COALESCE(
                NULLIF(precio_unitario, 0),
                NULLIF(sub_total, 0),
                NULLIF(monto_total, 0)
            )                                                     AS precio_efectivo,
            orden_electronica,
            nro_orden_fisica,
            COALESCE(monto_total, 0)                              AS monto_total,
            COALESCE(fecha_publicacion, fecha_aceptacion)         AS fecha_orden
        FROM purchase_orders
        WHERE nro_parte IS NOT NULL
          AND nro_parte NOT IN ('', 'null', '[]')
          AND nro_parte NOT LIKE '[%'
          AND (
            COALESCE(precio_unitario, 0) > 0
            OR COALESCE(sub_total, 0) > 0
            OR COALESCE(monto_total, 0) > 0
          )

        UNION ALL

        -- 3. Para órdenes donde nro_parte vino vacío pero está en detalle_producto
        SELECT
            UPPER(TRIM(SUBSTRING(detalle_producto FROM '([A-Za-z0-9\\-\\*\\#]{6,25})\\s+(?i)sist'))) AS nro_parte,
            COALESCE(
                NULLIF(precio_unitario, 0),
                NULLIF(sub_total, 0),
                NULLIF(monto_total, 0)
            )                                                     AS precio_efectivo,
            orden_electronica,
            nro_orden_fisica,
            COALESCE(monto_total, 0)                              AS monto_total,
            COALESCE(fecha_publicacion, fecha_aceptacion)         AS fecha_orden
        FROM purchase_orders
        WHERE detalle_producto IS NOT NULL
          AND (
            nro_parte IS NULL 
            OR nro_parte IN ('', 'null', '[]', 'S/N', 'SN', 'NO APLICA', 'NO TIENE')
          )
          AND detalle_producto ~* '([A-Za-z0-9\\-\\*\\#]{6,25})\\s+sist'
          AND (
            COALESCE(precio_unitario, 0) > 0
            OR COALESCE(sub_total, 0) > 0
            OR COALESCE(monto_total, 0) > 0
          )
        """
    )).fetchall()

    price_map: dict = defaultdict(list)
    for nro, precio, orden_elec, orden_fis, monto_tot, fecha_ord in raw:
        if precio and float(precio) > 0:
            order_ref = orden_elec or orden_fis or ""
            item_tuple = (float(precio), order_ref, float(monto_tot or 0), fecha_ord)
            cands = _get_candidate_keys(nro)
            for c in cands:
                price_map[c].append(item_tuple)

    _logger.info(
        "price_map built: %d indexed keys from purchase_orders.",
        len(price_map)
    )

    now = datetime.now(tz=timezone.utc)

    # 4. Fetch distinct nro_parte values from fichas_producto
    fichas_keys = db.execute(
        text(f'SELECT DISTINCT UPPER(TRIM("{nro_col}")) FROM {_TABLE} WHERE "{nro_col}" IS NOT NULL AND TRIM("{nro_col}") != \'\'')
    ).fetchall()

    enriched = 0
    not_found = 0
    update_batch = []
    for (norm_key,) in fichas_keys:
        if not norm_key or norm_key in ("NAN", "NONE"):
            not_found += 1
            continue

        cands = _get_candidate_keys(norm_key)
        prices = None
        for c in cands:
            if c in price_map:
                prices = price_map[c]
                break

        if not prices:
            not_found += 1
            continue
        cp = canonical_price(prices)
        if not cp:
            not_found += 1
            continue
        update_batch.append({
            "pr": cp["precio_referencia"],
            "pmin": cp["precio_min"],
            "pmax": cp["precio_max"],
            "pmed": cp["precio_mediana"],
            "pvol": cp["precio_volatilidad"],
            "n": cp["n_ordenes_precio"],
            "ts": now,
            "omin": cp["orden_min"],
            "momin": cp["monto_orden_min"],
            "fomin": cp["fecha_orden_min"],
            "omax": cp["orden_max"],
            "momax": cp["monto_orden_max"],
            "fomax": cp["fecha_orden_max"],
            "key": norm_key,
        })
        enriched += 1

    # 5. Atomic high-speed update via temporary table (completes in ~150ms)
    try:
        if update_batch:
            conn = db.connection()
            conn.execute(text("""
                CREATE TEMP TABLE tmp_price_updates (
                    key_norm TEXT PRIMARY KEY,
                    pr NUMERIC(14,4),
                    pmin NUMERIC(14,4),
                    pmax NUMERIC(14,4),
                    pmed NUMERIC(14,4),
                    pvol NUMERIC(14,2),
                    n INTEGER,
                    ts TIMESTAMP WITH TIME ZONE,
                    omin TEXT,
                    momin NUMERIC(14,4),
                    fomin DATE,
                    omax TEXT,
                    momax NUMERIC(14,4),
                    fomax DATE
                ) ON COMMIT DROP;
            """))

            insert_stmt = text("""
                INSERT INTO tmp_price_updates 
                (key_norm, pr, pmin, pmax, pmed, pvol, n, ts, omin, momin, fomin, omax, momax, fomax)
                VALUES (:key, :pr, :pmin, :pmax, :pmed, :pvol, :n, :ts, :omin, :momin, :fomin, :omax, :momax, :fomax)
            """)
            conn.execute(insert_stmt, update_batch)

            conn.execute(text(f"""
                UPDATE {_TABLE} f
                SET precio_referencia = t.pr,
                    precio_min = t.pmin,
                    precio_max = t.pmax,
                    precio_mediana = t.pmed,
                    precio_volatilidad = t.pvol,
                    n_ordenes_precio = t.n,
                    precio_actualizado_at = t.ts,
                    orden_min = t.omin,
                    monto_orden_min = t.momin,
                    fecha_orden_min = t.fomin,
                    orden_max = t.omax,
                    monto_orden_max = t.momax,
                    fecha_orden_max = t.fomax
                FROM tmp_price_updates t
                WHERE UPPER(TRIM(f."{nro_col}")) = t.key_norm;
            """))

            # Clear obsolete prices that were not matched in this batch
            conn.execute(text(f"""
                UPDATE {_TABLE} f
                SET precio_referencia = NULL, precio_min = NULL, precio_max = NULL,
                    precio_mediana = NULL, precio_volatilidad = NULL, n_ordenes_precio = NULL,
                    orden_min = NULL, monto_orden_min = NULL, fecha_orden_min = NULL,
                    orden_max = NULL, monto_orden_max = NULL, fecha_orden_max = NULL,
                    precio_actualizado_at = NULL
                WHERE f.precio_referencia IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM tmp_price_updates t WHERE t.key_norm = UPPER(TRIM(f."{nro_col}"))
                  );
            """))
            db.commit()
    except Exception as exc:
        db.rollback()
        _logger.error("Error in update_batch: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error al actualizar precios en base de datos: {exc}")

    total = len(fichas_keys)
    return {
        "enriched": enriched,
        "not_found": not_found,
        "total_fichas": total,
        "coverage_pct": round(enriched / total * 100, 1) if total > 0 else 0.0,
        "_debug": {
            "price_map_size": len(price_map),
            "sample_po_keys": list(price_map.keys())[:5],
        },
    }


@router.delete("/all")
def delete_all_fichas(db: Session = Depends(get_db)):
    """Truncate the fichas_producto table. Used to clear duplicates before a clean re-scrape."""
    try:
        db.execute(text(f"TRUNCATE TABLE {_TABLE} RESTART IDENTITY"))
        db.commit()
        return {"deleted": True, "message": "Tabla fichas_producto vaciada correctamente."}
    except Exception as e:
        db.rollback()
        raise


@router.get("/alertas-suspendidas")
async def get_alertas_suspendidas(
    acuerdo_marco: str = Query("EXT-CE-2022-5", description="Código del Acuerdo Marco a escanear"),
    db: Session = Depends(get_db)
):
    """
    Endpoint para n8n. Ejecuta el scraper de Módulo 2 en vivo y
    devuelve las fichas que pasaron de 'Ofertada' → 'Suspendida'.
    """
    from app.services.fichas_scraper import run_module_2, AGREEMENT_SELECTOR

    # Build the CSS selector from the agreement code
    selector = f'div[data-agreement*="{acuerdo_marco}"]'
            
    try:
        from app.db.database import engine as app_engine
        result = await run_module_2(
            engine=app_engine,
            agreement_selector=selector,
            agreement_code=acuerdo_marco,
            cleanup=True
        )
        
        deltas = result.get("deltas_suspendidas", [])
        
        # Agrupar por marca
        datos = {}
        for d in deltas:
            marca = d["marca"].upper() if d["marca"] else "OTRAS"
            if marca not in datos:
                datos[marca] = []
            datos[marca].append({
                "nro_parte": d["nro_parte"],
                "descripcion": d["descripcion"],
                "anterior": d["anterior"],
                "actual": d["actual"]
            })
            
        resumen = {}
        # Para cada marca que tuvo caídas, consultar en base de datos cuántas 'Ofertadas' le quedan
        cols = _safe_col(db)
        if "marca" in cols and "estado_ficha_producto" in cols:
            for marca in datos.keys():
                count = db.execute(
                    text(
                        f"SELECT COUNT(*) FROM {_TABLE} "
                        f"WHERE UPPER(marca) = :m AND UPPER(estado_ficha_producto) LIKE '%OFERTADA%'"
                    ),
                    {"m": marca}
                ).scalar() or 0
                resumen[marca] = {"ofertadas_actuales": count}
                
        return {
            "hayAlertas": len(deltas) > 0,
            "total_suspendidas": len(deltas),
            "datos": datos,
            "resumen": resumen,
            "meta": {
                "filepath": result.get("filepath"),
                "rows_processed": result.get("rows_processed"),
                "inserted": result.get("inserted"),
                "updated": result.get("updated")
            }
        }
    except Exception as e:
        return {
            "error": True,
            "message": str(e),
            "trace": traceback.format_exc()
        }


# ==============================================================================
# ALIASES DE PROVEEDORES (/fichas/proveedores, /fichas/proveedores-kpis)
# ==============================================================================

@router.get("/proveedores")
def get_fichas_proveedores_alias(
    proveedor: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    marca: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """Alias secundario para obtener fichas de proveedores."""
    from app.api.endpoints.proveedores import get_proveedor_fichas
    return get_proveedor_fichas(proveedor=proveedor, search=search, marca=marca, page=page, limit=limit, db=db)


@router.get("/proveedores-kpis")
def get_fichas_proveedores_kpis_alias(
    proveedor: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias secundario para obtener KPIs de proveedores."""
    from app.api.endpoints.proveedores import get_proveedor_kpis
    return get_proveedor_kpis(proveedor=proveedor, db=db)


@router.post("/scrape-proveedores")
async def trigger_fichas_scrape_proveedores_alias(
    background_tasks: BackgroundTasks,
    n_acuerdo: str = Query("249"),
    n_catalogo: str = Query("252"),
    n_categoria: str = Query("11736"),
    db: Session = Depends(get_db)
):
    """Alias secundario para iniciar la extracción por proveedor."""
    from app.api.endpoints.proveedores import trigger_scrape_proveedores
    return await trigger_scrape_proveedores(background_tasks=background_tasks, n_acuerdo=n_acuerdo, n_catalogo=n_catalogo, n_categoria=n_categoria, db=db)

