"""Reports & statistics of the WMS module."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import Float, cast, extract, func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import wms as eng
from ..models_wms import Handover, ScanLog, Shipment, WmsShift, WmsStaff
from . import wms as svc
from .wms_prescan import effective_result, with_effective


BUCKETS = ("accepted", "duplicate", "pending", "rejected", "total")


def _bucket() -> dict:
    return {k: 0 for k in BUCKETS}


def _add(b: dict, result: str, n: int) -> None:
    b["total"] += n
    b["accepted" if result in eng.ACCEPTED_RESULTS else result if result in ("duplicate", "pending") else "rejected"] += n


def _grouped(db: Session, ws: uuid.UUID, start: datetime, end: datetime, *cols) -> dict[tuple, dict]:
    out: dict[tuple, dict] = defaultdict(_bucket)
    q = (with_effective(select(*cols, effective_result, func.count()).select_from(ScanLog))
         .where(ScanLog.workspace_id == ws, ScanLog.at >= start, ScanLog.at < end).group_by(*cols, effective_result))
    for *key, result, n in db.execute(q):
        _add(out[tuple(key)], result, n)
    return out


def stats(db: Session, ws: uuid.UUID, d_from: str, d_to: str, now: datetime | None = None) -> dict:
    now = now or svc.now_utc()
    a, b = date.fromisoformat(d_from), date.fromisoformat(d_to)
    start, end = eng.day_bounds(a, b)

    # --- scans per day (zero-filled)
    day = svc.local_day_expr(ScanLog.at)
    per_day_raw = _grouped(db, ws, start, end, day)
    per_day = []
    for iso_day in _days(a, b):
        bk = per_day_raw.get((date.fromisoformat(iso_day),), _bucket())
        per_day.append({"date": iso_day, **bk})

    # --- per staff / shift / warehouse
    staff_raw = _grouped(db, ws, start, end, ScanLog.staff_id, ScanLog.user_id)
    staff_names = {s.id: s.name for s in db.scalars(select(WmsStaff).where(WmsStaff.workspace_id == ws))}
    user_names = {u.id: (u.full_name or u.email) for u in db.scalars(select(m.User).where(m.User.id.in_({k[1] for k in staff_raw if k[1]})))} if staff_raw else {}
    merged: dict[str, dict] = {}
    for (sid, uid), bk in staff_raw.items():
        label = staff_names.get(sid) or user_names.get(uid) or "Không rõ"
        tgt = merged.setdefault(label, {"name": label, **_bucket()})
        for k in BUCKETS:
            tgt[k] += bk[k]
    per_staff = sorted(merged.values(), key=lambda r: -r["accepted"])

    shift_names = {s.id: s.name for s in db.scalars(select(WmsShift).where(WmsShift.workspace_id == ws))}
    per_shift = sorted(({"name": shift_names.get(k[0], "Không thuộc ca"), **bk} for k, bk in _grouped(db, ws, start, end, ScanLog.shift_id).items()),
                       key=lambda r: -r["accepted"])
    wh_names = {w.id: w.name for w in db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws))}
    per_wh = sorted(({"name": wh_names.get(k[0], "Chưa chọn kho"), **bk} for k, bk in _grouped(db, ws, start, end, ScanLog.warehouse_id).items()),
                    key=lambda r: -r["accepted"])

    # --- per carrier (parcels scanned in the period)
    car: dict[str, dict] = {}
    q = (select(Shipment.carrier_name, Shipment.status, func.count()).where(Shipment.workspace_id == ws, Shipment.scanned_at >= start,
                                                                          Shipment.scanned_at < end, Shipment.status != "cancelled")
         .group_by(Shipment.carrier_name, Shipment.status))
    for name, status, n in db.execute(q):
        r = car.setdefault(name or "Chưa rõ", {"name": name or "Chưa rõ", "scanned": 0, "handed_over": 0, "backlog": 0})
        r["scanned"] += n
        r["handed_over" if status == "handed_over" else "backlog"] += n
    per_carrier = sorted(car.values(), key=lambda r: -r["scanned"])

    # --- handovers
    h = db.execute(select(func.count(), func.coalesce(func.sum(Handover.expected_count), 0), func.coalesce(func.sum(Handover.carrier_count), 0),
                          func.coalesce(func.sum(Handover.discrepancy), 0), func.coalesce(func.sum(func.abs(Handover.discrepancy)), 0),
                          func.count().filter(Handover.discrepancy != 0))
                   .where(Handover.workspace_id == ws, Handover.status == "confirmed", Handover.confirmed_at >= start, Handover.confirmed_at < end)).one()
    avg_hours = db.scalar(select(func.avg(cast(extract("epoch", Shipment.handed_over_at - Shipment.scanned_at), Float) / 3600.0))
                          .where(Shipment.workspace_id == ws, Shipment.status == "handed_over", Shipment.handed_over_at >= start,
                                 Shipment.handed_over_at < end, Shipment.scanned_at.is_not(None)))

    # --- rates
    totals = _bucket()
    for bk in per_day_raw.values():
        for k in totals:
            totals[k] += bk[k]
    scanned_n, unlinked_n = db.execute(select(func.count(), func.count().filter((Shipment.order_ref == "") & (Shipment.order_number == "")))
                                       .where(Shipment.workspace_id == ws, Shipment.scanned_at >= start, Shipment.scanned_at < end,
                                              Shipment.status != "cancelled")).one()

    # --- backlog by carrier (current state): the slowest carriers = oldest waiting parcels
    slow = []
    q = (select(Shipment.carrier_name, func.count(), func.min(Shipment.scanned_at), func.avg(cast(extract("epoch", now - Shipment.scanned_at), Float) / 3600.0))
         .where(Shipment.workspace_id == ws, Shipment.status == "scanned").group_by(Shipment.carrier_name))
    for name, n, oldest, avg_age in db.execute(q):
        slow.append({"name": name or "Chưa rõ", "backlog": n, "oldest_hours": eng.hours_between(oldest, now), "avg_hours": round(float(avg_age or 0), 1)})
    slow.sort(key=lambda r: (-(r["oldest_hours"] or 0), -r["backlog"]))

    return {
        "from": d_from, "to": d_to,
        "totals": {**totals, "duplicate_rate": eng.rate(totals["duplicate"], totals["total"]),
                   "scanned_parcels": scanned_n, "unlinked_parcels": unlinked_n, "unmatched_rate": eng.rate(unlinked_n, scanned_n)},
        "per_day": per_day, "per_staff": per_staff, "per_shift": per_shift, "per_carrier": per_carrier, "per_warehouse": per_wh,
        "handovers": {"count": h[0], "expected": int(h[1]), "carrier_count": int(h[2]), "discrepancy_net": int(h[3]),
                      "discrepancy_abs": int(h[4]), "with_discrepancy": h[5]},
        "avg_hours_scan_to_handover": round(float(avg_hours), 2) if avg_hours is not None else None,
        "slow_carriers": slow[:10],
        "notes": ["'Chưa gắn đơn' = vận đơn đã quét nhưng chưa có mã đơn hàng (đối soát chi tiết xem trang Đối soát xuất kho).",
                  "Số liệu quét tính theo giờ Việt Nam (UTC+7)."],
    }


def _days(a: date, b: date) -> list[str]:
    out, d = [], a
    while d <= b:
        out.append(d.isoformat())
        d = date.fromordinal(d.toordinal() + 1)
    return out
