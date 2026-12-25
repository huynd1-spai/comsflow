"""Inputs of the reorder formula that come from the order and sales layers: waiting goods with a delivery date (slide 21)
and the 5-day sales speed with its completeness guard (slide 22)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..engines import production_sales as sales
from ..models_production import SalesImport, SalesLine
from . import production_ledger as ledgers
from . import production_orders as ords
from . import production_standards as standards


def waiting_goods(db: Session, ws: uuid.UUID, today: date, horizon: date) -> dict[int, dict[str, Any]]:
    """Per SKU: what workshops still have to deliver. A quantity counts in the formula only with a valid ETA, that is a
    date from today to the end of the cover window. Drafts, paused, cancelled, closed and deleted orders do not count.

    The ETA comes from the delivery batches; a line without a schedule uses the order's promised date.
    """
    closed, confirmed = ledgers.closures(db, ws), ledgers.confirmations(db, ws)
    batches: dict[tuple, list[dict]] = {}
    for b in standards.batch_progress(db, ws):
        batches.setdefault((b["order_id"], b["line_id"]), []).append(b)
    out: dict[int, dict[str, Any]] = {}
    for o in ords.all_orders(db, ws):
        if o.deleted_at or o.cancelled or o.id in closed or o.status == "Tạm dừng" or (o.status == "Nháp" and o.id not in confirmed):
            continue
        for ln in o.lines:
            parts: list[tuple[int, date | None, str]] = []
            mine = batches.get((o.id, ln.id), [])
            owed = max(0, ln.qty - ln.received)
            for b in sorted((b for b in mine if b["kind"] == "original"), key=lambda b: b["due_at"]):
                take = min(owed, max(0, b["qty"] - b["assigned"]))
                if take:
                    parts.append((take, eng.vn_day(b["due_at"]), f"đợt {b['batch_no']}"))
                    owed -= take
            if owed:
                parts.append((owed, o.delivery, "ngày hẹn của lệnh" if o.delivery else "chưa có ngày hẹn"))
            for b in (b for b in mine if b["kind"] == "replacement"):
                if b["qty"] > b["assigned"]:
                    parts.append((b["qty"] - b["assigned"], eng.vn_day(b["due_at"]), "giao bù"))
            for qty, eta, how in parts:
                slot = out.setdefault(ln.variant_id, {"valid": 0, "other": 0, "earliest_eta": None, "sources": []})
                reason = ("" if eta and today <= eta <= horizon else "chưa có ngày hẹn" if eta is None
                          else "đã quá ngày hẹn" if eta < today else "về sau cửa sổ tính")
                slot["other" if reason else "valid"] += qty
                if not reason and (slot["earliest_eta"] is None or eta.isoformat() < slot["earliest_eta"]):
                    slot["earliest_eta"] = eta.isoformat()
                slot["sources"].append({"order_id": str(o.id), "code": o.code, "qty": qty, "eta": eta.isoformat() if eta else None,
                                        "basis": how, "counted": not reason, "reason": reason})
    return out


def five_day_rates(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    """Units per day over the five complete days ending at the last full day. "Complete" means every one of those days is
    inside the period of an imported file that was exported after the day ended (days without sales count as zero)."""
    last = db.scalar(select(func.max(SalesLine.sale_date)).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True)))
    if last is None:
        return {"complete": False, "days": [], "missing": [], "rates": {}}
    exports = db.scalars(select(SalesImport.exported_at).join(SalesLine, SalesLine.import_id == SalesImport.id)
                         .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.sale_date == last).distinct())
    full = date.fromisoformat(sales.last_full_day(last.isoformat(), exports))
    days = [full - timedelta(days=n) for n in range(4, -1, -1)]
    imports = list(db.scalars(select(SalesImport).where(SalesImport.workspace_id == ws)))

    def covered(day: date) -> bool:
        end = datetime.combine(day, time(23, 55), eng.VN_TZ)
        return any(i.period_start <= day <= i.period_end and i.exported_at >= end for i in imports)

    missing = [d.isoformat() for d in days if not covered(d)]
    rates: dict[tuple, float] = {}
    if not missing:
        base = (SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.kind == "single")
        for code, color, size in db.execute(select(SalesLine.product_code, SalesLine.color, SalesLine.size).where(*base).distinct()):
            rates[(code.upper(), eng.color_key(color), size)] = 0.0
        for code, color, size, units in db.execute(
                select(SalesLine.product_code, SalesLine.color, SalesLine.size, func.sum(SalesLine.qty))
                .where(*base, SalesLine.sale_date >= days[0], SalesLine.sale_date <= days[-1])
                .group_by(SalesLine.product_code, SalesLine.color, SalesLine.size)):
            rates[(code.upper(), eng.color_key(color), size)] += int(units) / 5
    return {"complete": not missing, "days": [d.isoformat() for d in days], "missing": missing, "rates": rates}


def sales_window(db: Session, ws: uuid.UUID, days: int = 7) -> dict[str, Any]:
    """Best-seller figures per SKU over the ``days`` complete days ending at the last full day of the imported file:
    ``orders`` = order lines, ``qty`` = units. Only single-SKU lines count (combos have no size of their own)."""
    last = db.scalar(select(func.max(SalesLine.sale_date)).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True)))
    if last is None:
        return {"end": None, "start": None, "days": days, "by_sku": {}}
    exports = db.scalars(select(SalesImport.exported_at).join(SalesLine, SalesLine.import_id == SalesImport.id)
                         .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.sale_date == last).distinct())
    end = date.fromisoformat(sales.last_full_day(last.isoformat(), exports))
    start = end - timedelta(days=days - 1)
    by_sku: dict[tuple, dict[str, int]] = {}
    for code, color, size, n, units in db.execute(
            select(SalesLine.product_code, SalesLine.color, SalesLine.size, func.count(), func.sum(SalesLine.qty))
            .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.kind == "single",
                   SalesLine.sale_date >= start, SalesLine.sale_date <= end)
            .group_by(SalesLine.product_code, SalesLine.color, SalesLine.size)):
        slot = by_sku.setdefault((code.upper(), eng.color_key(color), size), {"orders": 0, "qty": 0})
        slot["orders"] += int(n)
        slot["qty"] += int(units)
    return {"end": end.isoformat(), "start": start.isoformat(), "days": days, "by_sku": by_sku}
