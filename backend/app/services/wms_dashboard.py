"""Outbound dashboard of the reference app: parcels are selected by the date they must ship ("ngày cần xuất"); scan
attempts, staff productivity and the hourly / daily curves come from the scan events of the same period. Rates are
fractions 0..1, or None when there is no eligible parcel (never a misleading 0 %)."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from ..engines import wms as eng
from ..models_wms import ScanLog, ScanReconciliation, Shipment
from . import wms as svc
from .wms_prescan import effective_result, with_effective


def _counters():
    live = svc.status_condition
    return [func.count().label("total"),
            func.count().filter(live("eligible")).label("eligible"),
            func.count().filter(Shipment.scanned_at.is_not(None)).label("scanned"),
            func.count().filter(Shipment.scanned_at.is_not(None) & live("eligible")).label("scanned_eligible"),
            func.count().filter(Shipment.scanned_at.is_(None) & live("eligible")).label("unscanned"),
            func.count().filter(live("waiting")).label("waiting"),
            func.count().filter(Shipment.handed_over_at.is_not(None)).label("handed"),
            func.count().filter(Shipment.handed_over_at.is_not(None) & live("eligible")).label("handed_eligible"),
            func.count().filter(live("exceptions")).label("exceptions")]


def _view(row: Any) -> dict:
    d = dict(row._mapping)
    eligible = d["eligible"]
    d["scan_rate"] = eng.rate(d.pop("scanned_eligible"), eligible) if eligible else None
    d["handover_rate"] = eng.rate(d.pop("handed_eligible"), eligible) if eligible else None
    return d


def _result_key(result: str) -> str:
    return "success" if result in eng.ACCEPTED_RESULTS else result if result in ("duplicate", "pending") else "error"


def dashboard(db: Session, ws: uuid.UUID, d_from: str, d_to: str, *, channel: str = "", carrier_id: uuid.UUID | None = None,
              warehouse_id: int | None = None, shop: str = "", staff_id: uuid.UUID | None = None,
              shift_id: uuid.UUID | None = None) -> dict:
    a, b = date.fromisoformat(d_from), date.fromisoformat(d_to)
    due = svc.due_expr()
    conds = [Shipment.workspace_id == ws, due >= a, due <= b]
    if channel:
        conds.append(Shipment.order_channel == channel)
    if carrier_id:
        conds.append(Shipment.carrier_id == carrier_id)
    if warehouse_id:
        conds.append(Shipment.warehouse_id == warehouse_id)
    if shop:
        conds.append(Shipment.shop == shop)
    if staff_id:
        conds.append(Shipment.scanned_staff_id == staff_id)
    if shift_id:
        conds.append(Shipment.scanned_shift_id == shift_id)

    totals = _view(db.execute(select(*_counters()).where(*conds)).one())

    def grouped(col):
        rows = db.execute(select(col.label("name"), *_counters()).where(*conds).group_by(col).order_by(col))
        return [_view(r) for r in rows]

    # --- scan events of the period
    start, end = eng.day_bounds(a, b)
    shipment_ref = func.coalesce(ScanLog.shipment_id, ScanReconciliation.shipment_id)
    event_conds = [ScanLog.workspace_id == ws, ScanLog.at >= start, ScanLog.at < end]
    if staff_id:
        event_conds.append(ScanLog.staff_id == staff_id)
    if shift_id:
        event_conds.append(ScanLog.shift_id == shift_id)
    if warehouse_id:
        event_conds.append(ScanLog.warehouse_id == warehouse_id)
    in_selection = shipment_ref.in_(select(Shipment.id).where(*conds))
    if not (channel or carrier_id or shop):  # attempts without a parcel only make sense without parcel filters
        in_selection = in_selection | shipment_ref.is_(None)
    event_conds.append(in_selection)
    local = func.timezone(eng.TZ_NAME, ScanLog.at)
    hour = cast(func.extract("hour", local), Integer)
    day = svc.local_day_expr(ScanLog.at)
    rows = db.execute(with_effective(
        select(ScanLog.user_id, ScanLog.staff_id, effective_result, day, hour, func.count(), func.min(ScanLog.at), func.max(ScanLog.at))
        .select_from(ScanLog)).where(*event_conds).group_by(ScanLog.user_id, ScanLog.staff_id, effective_result, day, hour)).all()
    names = svc.Names(db, ws, users=(r[0] for r in rows), staff=(r[1] for r in rows))
    staff: dict[str, dict] = {}
    hours = [0] * 24
    scanned_days: dict[date, int] = defaultdict(int)
    attempts = {"success": 0, "duplicate": 0, "pending": 0, "error": 0}
    for user_id, sid, result, on_day, on_hour, n, first, last in rows:
        key = _result_key(result)
        attempts[key] += n
        label = names.person(sid, user_id) or "Không rõ"
        row = staff.setdefault(str(user_id or sid or label), {"name": label, "success": 0, "duplicate": 0, "pending": 0, "error": 0,
                                                              "first": first, "last": last})
        row[key] += n
        row["first"], row["last"] = min(row["first"], first), max(row["last"], last)
        if key == "success":
            hours[on_hour] += n
            scanned_days[on_day] += n
    people = [{**r, "first": svc.iso(r["first"]), "last": svc.iso(r["last"])} for r in staff.values()]
    people.sort(key=lambda r: (-r["success"], r["name"]))

    expected_days = dict(db.execute(select(due, func.count()).where(*conds, svc.status_condition("eligible")).group_by(due)).all())
    days, d = [], a
    while d <= b:
        days.append({"date": d.isoformat(), "expected": expected_days.get(d, 0), "scanned": scanned_days.get(d, 0)})
        d += timedelta(days=1)
    return {"from": d_from, "to": d_to, "totals": totals, "attempts": attempts,
            "channels": grouped(Shipment.order_channel), "carriers": grouped(Shipment.carrier_name), "staff": people,
            "hours": [{"hour": f"{h:02d}:00", "scanned": hours[h]} for h in range(24)], "days": days}
