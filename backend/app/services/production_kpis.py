"""KPI + alert provider of the production module for the BI dashboard (see services/kpi_registry.py).

Percentages are expressed 0..100 (unit "pct"). Delivery KPIs are omitted (not faked as 0) while no order has been completed in the period.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..models_production import GoodsReceipt, ProductionOrder
from . import production as svc, production_orders as ords

DEPT = "Sản xuất"


def _kpi(key: str, label: str, value: Any, unit: str, good: str) -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "unit": unit, "department": DEPT, "module": "production", "good_direction": good}


def _as_of(d_to: str) -> date:
    try:
        return min(date.fromisoformat(d_to), date.today())
    except ValueError:
        return date.today()


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict[str, Any]]:
    fc = svc.forecast(db, ws, _as_of(d_to))
    open_orders = list(db.scalars(select(ProductionOrder).where(ProductionOrder.workspace_id == ws, ProductionOrder.status.in_(eng.OPEN_STATUSES))))
    open_value = sum(eng.order_value([ords.line_dict(x) for x in o.lines])["expected"] for o in open_orders)
    stats = eng.delivery_stats([ords._perf_row(o) for o in ords.delivery_orders(db, ws, d_from, d_to)], date.today())
    lo = svc.local_start(d_from)
    hi = svc.local_start(d_to) + timedelta(days=1)
    received = sum(ln.qty_received for r in db.scalars(select(GoodsReceipt).where(
        GoodsReceipt.workspace_id == ws, GoodsReceipt.status == "posted", GoodsReceipt.received_at >= lo, GoodsReceipt.received_at < hi)) for ln in r.lines)
    out = [
        _kpi("production.stockout_risk", "Sản phẩm nguy cơ hết hàng", fc["counts"]["stockout-risk"], "count", "down"),
        _kpi("production.overstock", "Sản phẩm tồn dư", fc["counts"]["overstock"], "count", "down"),
        _kpi("production.open_order_value", "Giá trị lệnh sản xuất đang mở", int(open_value), "vnd", "down"),
        _kpi("production.overdue_orders", "Lệnh sản xuất quá hạn giao", stats["overdue_open"], "count", "down"),
        _kpi("production.units_received", "Hàng nhập về trong kỳ", int(received), "units", "up"),
    ]
    if stats["on_time_rate"] is not None:
        out.append(_kpi("production.on_time_rate", "Tỷ lệ giao đúng hạn", round(stats["on_time_rate"] * 100, 1), "pct", "up"))
    if stats["fill_rate"] is not None:
        out.append(_kpi("production.fill_rate", "Tỷ lệ đáp ứng số lượng đặt", round(stats["fill_rate"] * 100, 1), "pct", "up"))
    return out


def _codes(rows: list[dict[str, Any]], n: int = 5) -> str:
    c = [r["product_code"] for r in rows[:n]]
    return ", ".join(c) + (f" và {len(rows) - n} sản phẩm khác" if len(rows) > n else "")


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fc = svc.forecast(db, ws, _as_of(d_to))
    below = [r for r in fc["items"] if r["status"] in ("low", "stockout-risk") and r["suggested_qty"] > 0]
    if below:
        risky = [r for r in below if r["status"] == "stockout-risk"]
        out.append({"severity": "danger" if risky else "warning", "module": "production", "code": "production.below_reorder_point",
                    "message": f"{len(below)} sản phẩm dưới điểm đặt hàng ({len(risky)} nguy cơ hết hàng): {_codes(below)}.", "link": "/production"})
    zero = [r for r in fc["items"] if r["velocity"]["units7"] > 0 and r["on_hand"] <= 0]
    if zero:
        out.append({"severity": "warning", "module": "production", "code": "production.selling_without_stock",
                    "message": f"{len(zero)} sản phẩm đang bán nhưng tồn sổ kho bằng 0: {_codes(zero)}. Kiểm tra nhập kho / đồng bộ xuất bán.",
                    "link": "/production/stock"})
    today = date.today()
    overdue = [o for o in db.scalars(select(ProductionOrder).where(ProductionOrder.workspace_id == ws, ProductionOrder.status.in_(eng.OPEN_STATUSES)))
               if o.due_date and o.due_date < today]
    if overdue:
        worst = min(overdue, key=lambda o: o.due_date)
        days = (today - worst.due_date).days
        out.append({"severity": "danger" if days > 7 else "warning", "module": "production", "code": "production.overdue_orders",
                    "message": f"{len(overdue)} lệnh sản xuất quá hạn giao, trễ nhất {worst.number} ({days} ngày).",
                    "link": "/production/orders"})
    lo = svc.local_start(d_from)
    hi = svc.local_start(d_to) + timedelta(days=1)
    over = [r for r in db.scalars(select(GoodsReceipt).where(GoodsReceipt.workspace_id == ws, GoodsReceipt.status == "posted",
                                                             GoodsReceipt.received_at >= lo, GoodsReceipt.received_at < hi)) if any(x.over_receipt for x in r.lines)]
    if over:
        out.append({"severity": "info", "module": "production", "code": "production.over_receipts",
                    "message": f"{len(over)} phiếu nhập vượt số lượng đặt trong kỳ (trong dung sai): {', '.join(r.number for r in over[:5])}.",
                    "link": "/production/receipts"})
    return out
