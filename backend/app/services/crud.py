"""CRUD operations for PurchaseOrder."""
from datetime import date, datetime
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, text, or_

from app.models.purchase_order import PurchaseOrder
from app.schemas.purchase_order import PurchaseOrderCreate


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------

def get_order(db: Session, order_id: int) -> Optional[PurchaseOrder]:
    return db.query(PurchaseOrder).filter(PurchaseOrder.id == order_id).first()


def get_order_by_electronica(db: Session, orden: str) -> Optional[PurchaseOrder]:
    return db.query(PurchaseOrder).filter(
        PurchaseOrder.orden_electronica == orden
    ).first()


def _parse_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return datetime.strptime(str(val).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _apply_order_filters(
    q,
    catalogo: Optional[str] = None,
    categoria: Optional[str] = None,
    estado_orden: Optional[str] = None,
    search: Optional[str] = None,
    entidad: Optional[str] = None,
    proveedor: Optional[str] = None,
    marca: Optional[str] = None,
    fecha_inicio: Optional[str] = None,
    fecha_fin: Optional[str] = None,
):
    if catalogo:
        q = q.filter(PurchaseOrder.catalogo.ilike(f"%{catalogo}%"))
    if categoria:
        q = q.filter(PurchaseOrder.categoria.ilike(f"%{categoria}%"))
    if estado_orden:
        q = q.filter(PurchaseOrder.estado_orden == estado_orden)
    if entidad:
        q = q.filter(PurchaseOrder.nombre_entidad == entidad)
    if proveedor:
        q = q.filter(PurchaseOrder.nombre_proveedor == proveedor)
    if marca:
        q = q.filter(PurchaseOrder.marca == marca)

    dt_inicio = _parse_date(fecha_inicio)
    dt_fin = _parse_date(fecha_fin)
    if dt_inicio or dt_fin:
        order_date = func.coalesce(PurchaseOrder.fecha_publicacion, PurchaseOrder.fecha_aceptacion)
        if dt_inicio:
            q = q.filter(order_date >= dt_inicio)
        if dt_fin:
            q = q.filter(order_date <= dt_fin)

    if search:
        q = q.filter(
            or_(
                PurchaseOrder.nombre_entidad.ilike(f"%{search}%"),
                PurchaseOrder.nombre_proveedor.ilike(f"%{search}%"),
                PurchaseOrder.nro_orden_fisica.ilike(f"%{search}%"),
                PurchaseOrder.orden_electronica.ilike(f"%{search}%"),
                PurchaseOrder.nro_parte.ilike(f"%{search}%"),
                PurchaseOrder.detalle_producto.ilike(f"%{search}%"),
            )
        )
    return q


def get_orders(
    db: Session,
    skip: int = 0,
    limit: int = 100,
    catalogo: Optional[str] = None,
    categoria: Optional[str] = None,
    estado_orden: Optional[str] = None,
    search: Optional[str] = None,
    entidad: Optional[str] = None,
    proveedor: Optional[str] = None,
    marca: Optional[str] = None,
    fecha_inicio: Optional[str] = None,
    fecha_fin: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = "desc",
) -> List[PurchaseOrder]:
    q = _apply_order_filters(
        db.query(PurchaseOrder),
        catalogo=catalogo,
        categoria=categoria,
        estado_orden=estado_orden,
        search=search,
        entidad=entidad,
        proveedor=proveedor,
        marca=marca,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
    )

    SORTABLE_COLS = {
        "monto_total": PurchaseOrder.monto_total,
        "fecha_publicacion": PurchaseOrder.fecha_publicacion,
        "fecha_aceptacion": PurchaseOrder.fecha_aceptacion,
        "nro_orden_fisica": PurchaseOrder.nro_orden_fisica,
        "orden_electronica": PurchaseOrder.orden_electronica,
        "nombre_entidad": PurchaseOrder.nombre_entidad,
        "nombre_proveedor": PurchaseOrder.nombre_proveedor,
        "estado_orden": PurchaseOrder.estado_orden,
    }

    sort_col = SORTABLE_COLS.get(sort_by) if sort_by else None
    if sort_col is not None:
        if sort_dir and sort_dir.lower() == "asc":
            q = q.order_by(sort_col.asc().nullslast())
        else:
            q = q.order_by(sort_col.desc().nullslast())
    else:
        q = q.order_by(PurchaseOrder.fecha_publicacion.desc())

    return q.offset(skip).limit(limit).all()


def count_orders(db: Session) -> int:
    return db.query(func.count(PurchaseOrder.id)).scalar()


def count_orders_filtered(
    db: Session,
    catalogo: Optional[str] = None,
    categoria: Optional[str] = None,
    estado_orden: Optional[str] = None,
    search: Optional[str] = None,
    entidad: Optional[str] = None,
    proveedor: Optional[str] = None,
    marca: Optional[str] = None,
    fecha_inicio: Optional[str] = None,
    fecha_fin: Optional[str] = None,
) -> int:
    """Return the total number of orders matching optional filters."""
    q = _apply_order_filters(
        db.query(func.count(PurchaseOrder.id)),
        catalogo=catalogo,
        categoria=categoria,
        estado_orden=estado_orden,
        search=search,
        entidad=entidad,
        proveedor=proveedor,
        marca=marca,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
    )
    return int(q.scalar() or 0)


# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------

def create_order(db: Session, order: PurchaseOrderCreate) -> PurchaseOrder:
    db_obj = PurchaseOrder(**order.model_dump())
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def upsert_order(db: Session, order: PurchaseOrderCreate) -> PurchaseOrder:
    """Insert or update by orden_electronica (idempotent scrape import)."""
    existing = get_order_by_electronica(db, order.orden_electronica)
    if existing:
        for key, value in order.model_dump().items():
            setattr(existing, key, value)
        db.commit()
        db.refresh(existing)
        return existing
    return create_order(db, order)


def delete_order(db: Session, order_id: int) -> bool:
    obj = get_order(db, order_id)
    if not obj:
        return False
    db.delete(obj)
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Analytics aggregates
# ---------------------------------------------------------------------------

def get_stats(db: Session) -> dict:
    total_orders = count_orders(db)
    total_amount = db.query(func.sum(PurchaseOrder.monto_total)).scalar() or 0

    by_catalogo = (
        db.query(PurchaseOrder.catalogo, func.count(PurchaseOrder.id).label("count"))
        .group_by(PurchaseOrder.catalogo)
        .order_by(func.count(PurchaseOrder.id).desc())
        .limit(10)
        .all()
    )
    by_categoria = (
        db.query(PurchaseOrder.categoria, func.count(PurchaseOrder.id).label("count"))
        .group_by(PurchaseOrder.categoria)
        .order_by(func.count(PurchaseOrder.id).desc())
        .limit(10)
        .all()
    )
    top_providers = (
        db.query(
            PurchaseOrder.nombre_proveedor,
            func.sum(PurchaseOrder.monto_total).label("total"),
        )
        .group_by(PurchaseOrder.nombre_proveedor)
        .order_by(func.sum(PurchaseOrder.monto_total).desc())
        .limit(5)
        .all()
    )

    # Providers count
    providers_count = db.query(
        func.count(func.distinct(PurchaseOrder.nombre_proveedor))
    ).scalar() or 0

    # Success rate: orders with estado containing 'acept'
    try:
        accepted = db.query(func.count(PurchaseOrder.id)).filter(
            PurchaseOrder.estado_orden.ilike('%acept%')
        ).scalar() or 0
        success_rate = round((accepted / total_orders) * 100, 1) if total_orders else None
    except Exception:
        success_rate = None

    # Order date range: min and max across all purchase orders
    fecha_orden_min = None
    fecha_orden_max = None
    try:
        order_date_expr = func.coalesce(PurchaseOrder.fecha_publicacion, PurchaseOrder.fecha_aceptacion)
        date_range = db.query(
            func.min(order_date_expr),
            func.max(order_date_expr),
        ).first()
        if date_range:
            fecha_orden_min = date_range[0].isoformat() if date_range[0] else None
            fecha_orden_max = date_range[1].isoformat() if date_range[1] else None
    except Exception:
        pass

    # Last update: from purchase_orders fecha_publicacion
    try:
        last_orders_update = db.query(
            func.max(PurchaseOrder.fecha_publicacion)
        ).scalar()
    except Exception:
        last_orders_update = None

    # Last update from fichas_producto if table exists
    try:
        last_fichas_update = db.execute(
            text("SELECT MAX(fecha_primera_carga) FROM fichas_producto")
        ).scalar()
    except Exception:
        last_fichas_update = None

    # Choose the most recent source safely
    last_update_date = None
    last_update_source = None
    try:
        if last_fichas_update and last_orders_update:
            f_date = last_fichas_update.date() if hasattr(last_fichas_update, 'date') else last_fichas_update
            o_date = last_orders_update.date() if hasattr(last_orders_update, 'date') else last_orders_update
            if f_date >= o_date:
                last_update_date = last_fichas_update
                last_update_source = "fichas"
            else:
                last_update_date = last_orders_update
                last_update_source = "orders"
        elif last_fichas_update:
            last_update_date = last_fichas_update
            last_update_source = "fichas"
        elif last_orders_update:
            last_update_date = last_orders_update
            last_update_source = "orders"
    except Exception:
        if last_fichas_update:
            last_update_date = last_fichas_update
            last_update_source = "fichas"
        elif last_orders_update:
            last_update_date = last_orders_update
            last_update_source = "orders"

    return {
        "total_orders": total_orders,
        "total_amount": float(total_amount),
        "providers_count": int(providers_count),
        "success_rate": success_rate,
        "by_catalogo": [{"catalogo": r[0], "count": r[1]} for r in by_catalogo],
        "by_categoria": [{"categoria": r[0], "count": r[1]} for r in by_categoria],
        "top_providers": [
            {"nombre_proveedor": r[0], "total": float(r[1] or 0)}
            for r in top_providers
        ],
        "fecha_orden_min": fecha_orden_min,
        "fecha_orden_max": fecha_orden_max,
        "last_orders_update": last_orders_update.isoformat() if last_orders_update else None,
        "last_fichas_update": last_fichas_update.isoformat() if last_fichas_update else None,
        "last_update": last_update_date.isoformat() if last_update_date else None,
        "last_update_source": last_update_source,
    }
