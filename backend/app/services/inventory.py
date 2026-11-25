"""Stock ledger helpers shared by modules. Always go through add_movement() so rules stay in one place."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines.common import as_num, norm, parse_num
from ..engines.shopee import revenue_line, value as sp_value  # noqa: F401  (revenue_line kept for callers)
from ..engines.variant_cost import family_from_title
from ..models_inventory import MOVEMENT_REASONS, StockMovement


def add_movement(db: Session, ws: uuid.UUID, product_code: str, qty: int, reason: str, *, warehouse_id: int | None = None,
                 variation: str = "", ref_type: str = "", ref_id: str = "", ref_key: str | None = None, unit_cost: int | None = None,
                 note: str = "", user_id: uuid.UUID | None = None, at=None) -> StockMovement | None:
    """Append a movement. With ``ref_key`` the call is idempotent (an existing movement with that key is returned unchanged)."""
    if reason not in MOVEMENT_REASONS:
        raise ValueError(f"reason must be one of {MOVEMENT_REASONS}")
    if not int(qty):
        return None
    code = product_code.strip().upper()
    if ref_key:
        existing = db.scalar(select(StockMovement).where(StockMovement.workspace_id == ws, StockMovement.ref_key == ref_key))
        if existing:
            return existing
    mv = StockMovement(workspace_id=ws, product_code=code, variation=variation, warehouse_id=warehouse_id, qty=int(qty), reason=reason,
                       ref_type=ref_type, ref_id=str(ref_id), ref_key=ref_key, unit_cost=unit_cost, note=note, created_by=user_id)
    if at is not None:
        mv.at = at
    db.add(mv)
    return mv


def stock_levels(db: Session, ws: uuid.UUID, warehouse_id: int | None = None) -> dict[str, int]:
    q = select(StockMovement.product_code, func.sum(StockMovement.qty)).where(StockMovement.workspace_id == ws)
    if warehouse_id:
        q = q.where(StockMovement.warehouse_id == warehouse_id)
    return {code: int(total or 0) for code, total in db.execute(q.group_by(StockMovement.product_code))}


def units_sold_by_day_code(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict[tuple[str, str], dict[str, int]]:
    """Sale units leaving stock per (date, product code), split by channel.

    TikTok: rows with revenue; Shopee: non-cancelled lines minus returned qty; Retail: completed orders;
    wholesale/internal: confirmed + completed orders. Quantities are SALE UNITS (a set counts 1).
    """
    out: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    df, dt = date.fromisoformat(d_from), date.fromisoformat(d_to)

    def facts(kind: str):
        return db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ws, m.FactRow.kind == kind,
                                                  m.FactRow.row_date >= df, m.FactRow.row_date <= dt))

    for r in facts("tiktokRows"):
        p = r.payload
        if as_num(p.get("Tổng doanh thu")) <= 0:
            continue
        code = family_from_title(str(p.get("Tên sản phẩm") or ""))
        q = max(0, int(as_num(p.get("Số lượng"))))
        if code and q:
            out[(r.row_date.isoformat(), code)]["tiktok"] += q
    for r in facts("shopeeRows"):
        f = r.payload
        if "HUY" in norm(str(sp_value(f, "Trạng Thái Đơn Hàng") or "")) or "CANCEL" in norm(str(sp_value(f, "Trạng Thái Đơn Hàng") or "")):
            continue
        title = str(sp_value(f, "Tên sản phẩm") or "")
        code = family_from_title(title)
        if not code:
            import re
            found = re.findall(r"(?:MIU|MAN)\d{2,6}", str(sp_value(f, "SKU phân loại hàng") or "").upper())
            code = found[-1] if found else ""
        q = max(0, int(parse_num(sp_value(f, "Số lượng")))) - max(0, int(parse_num(sp_value(f, "Số lượng sản phẩm được hoàn trả"))))
        if code and q > 0:
            out[(r.row_date.isoformat(), code)]["shopee"] += q
    for o in db.scalars(select(m.RetailOrder).where(m.RetailOrder.workspace_id == ws, m.RetailOrder.status == "completed",
                                                    m.RetailOrder.date >= df, m.RetailOrder.date <= dt)):
        for ln in o.lines:
            out[(o.date.isoformat(), ln.product_code.upper())]["retail"] += ln.quantity
    for o in db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.status.in_(("confirmed", "completed")),
                                                   m.SalesOrder.date >= df, m.SalesOrder.date <= dt)):
        for ln in o.lines:
            out[(o.date.isoformat(), ln.product_code.upper())][o.order_type] += ln.quantity
    return {k: dict(v) for k, v in out.items()}


def units_sold(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict[str, int]:
    tot: dict[str, int] = defaultdict(int)
    for (_, code), by in units_sold_by_day_code(db, ws, d_from, d_to).items():
        tot[code] += sum(by.values())
    return dict(tot)


def sync_sales(db: Session, ws: uuid.UUID, d_from: str, d_to: str, user_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Write 'sale' movements per (day, code). Idempotent per day: re-running replaces that day's synced rows."""
    sold = units_sold_by_day_code(db, ws, d_from, d_to)
    db.execute(delete(StockMovement).where(StockMovement.workspace_id == ws, StockMovement.reason == "sale",
                                           StockMovement.ref_type == "order_sync", StockMovement.ref_id >= d_from, StockMovement.ref_id <= d_to))
    n = 0
    for (day, code), by in sold.items():
        q = sum(by.values())
        add_movement(db, ws, code, -q, "sale", ref_type="order_sync", ref_id=day, ref_key=f"sale-sync:{day}:{code}", user_id=user_id,
                     note="Đồng bộ xuất bán từ đơn hàng " + ", ".join(f"{k}:{v}" for k, v in sorted(by.items())))
        n += 1
    return {"movements": n, "units": sum(sum(v.values()) for v in sold.values())}
