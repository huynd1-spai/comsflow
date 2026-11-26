"""KPI + alert provider of the production module for the BI dashboard (see services/kpi_registry.py)."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..models_production import Receipt, UnmatchedReceipt
from . import production as svc
from . import production_incoming as incoming
from . import production_orders as ords

DEPT = "Sản xuất"


def _kpi(key: str, label: str, value: Any, unit: str, good: str) -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "unit": unit, "department": DEPT, "module": "production", "good_direction": good}


def _open_orders(db: Session, ws: uuid.UUID) -> list[tuple[dict, dict]]:
    """Live orders with something still pending (drafts and paused orders are not commitments yet)."""
    out = []
    for o in ords.order_rows(db, ws):
        if o["deleted"] or o["cancelled"] or o["status"] in ("Nháp", "Tạm dừng"):
            continue
        t = eng.totals(o["items"], False, o["status"])
        if t["pending"] > 0:
            out.append((o, t))
    return out


def _entries(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    return incoming.received_entries(db, ws, date.fromisoformat(d_from), date.fromisoformat(d_to))


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict[str, Any]]:
    table = svc.forecast_table(db, ws)["items"]
    open_orders = _open_orders(db, ws)
    today = eng.vn_today().isoformat()
    entries = _entries(db, ws, d_from, d_to)
    return [
        _kpi("production.critical_skus", "SKU cần gối cấp bách", sum(1 for v in table if v["forecast"]["flag"] == "critical"), "count", "down"),
        _kpi("production.suggested_units", "Số lượng đề xuất gối", sum(v["forecast"]["need"] for v in table), "units", "down"),
        _kpi("production.pending_units", "Xưởng còn nợ (chưa giao)", sum(t["pending"] for _, t in open_orders), "units", "down"),
        _kpi("production.overdue_orders", "Lệnh sản xuất quá hạn giao",
             sum(1 for o, _ in open_orders if o["delivery"] and o["delivery"] < today), "count", "down"),
        _kpi("production.units_received", "Hàng về trong kỳ", sum(r["qty"] for r in entries), "units", "up"),
        _kpi("production.unmatched_units", "Hàng về chưa đối chiếu lệnh",
             sum(r["qty"] for r in entries if r["classification"] == "unmatched"), "units", "down"),
    ]


def _names(labels: list[str], n: int = 5) -> str:
    return ", ".join(labels[:n]) + (f" và {len(labels) - n} mục khác" if len(labels) > n else "")


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(severity: str, code: str, message: str, link: str) -> None:
        out.append({"severity": severity, "module": "production", "code": code, "message": message, "link": link})

    table = svc.forecast_table(db, ws)["items"]
    sku = lambda v: f"{v['product_code']} {v['color']} {v['size']}"  # noqa: E731
    critical = [v for v in table if v["forecast"]["flag"] == "critical"]
    if critical:
        add("danger", "production.critical_skus", f"{len(critical)} SKU cần gối cấp bách: {_names([sku(v) for v in critical])}.", "/production")
    no_stock = [v for v in table if v["health"] == "Tăng trưởng" and v["stock"] is None]
    if no_stock:
        add("warning", "production.missing_stock",
            f"{len(no_stock)} SKU đang tăng trưởng nhưng chưa nhập tồn nên không tính được đề xuất: {_names([sku(v) for v in no_stock])}.",
            "/production")
    today = eng.vn_today()
    overdue = sorted(((o, t) for o, t in _open_orders(db, ws) if o["delivery"] and o["delivery"] < today.isoformat()),
                     key=lambda x: x[0]["delivery"])
    if overdue:
        worst = overdue[0][0]
        days = (today - date.fromisoformat(worst["delivery"])).days
        add("danger" if days > 7 else "warning", "production.overdue_orders",
            f"{len(overdue)} lệnh sản xuất quá hạn giao, trễ nhất {worst['code']} ({days} ngày).", "/production/history")
    lo, hi = date.fromisoformat(d_from), date.fromisoformat(d_to)
    if db.scalar(select(UnmatchedReceipt.id).where(UnmatchedReceipt.workspace_id == ws, UnmatchedReceipt.received_date >= lo,
                                                   UnmatchedReceipt.received_date <= hi).limit(1)):
        add("warning", "production.unmatched_receipts",
            f"Có {incoming.unmatched_total(db, ws, lo, hi)} sản phẩm hàng về chưa đối chiếu được lệnh trong kỳ.", "/production/receipts")
    over = [o["code"] for o in ords.order_rows(db, ws) if not o["deleted"] and any(i["received"] > i["qty"] for i in o["items"])
            and db.scalar(select(Receipt.id).where(Receipt.order_id == uuid.UUID(o["id"]), Receipt.received_date >= lo,
                                                   Receipt.received_date <= hi).limit(1))]
    if over:
        add("info", "production.over_receipts", f"{len(over)} lệnh giao vượt số đặt có nhận hàng trong kỳ: {_names(over)}.",
            "/production/orders")
    return out
