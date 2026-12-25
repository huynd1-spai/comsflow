"""Đối soát xuất kho: orders that must ship vs parcels scanned out; stale backlog; duplicate scans; handover discrepancies."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import wms as eng
from ..engines import wms_reconcile as rec
from ..engines.shopee import value as sp_value
from ..models_wms import Handover, ScanLog, Shipment
from . import orders as orders_svc
from . import wms as svc
from .wms_prescan import effective_result, with_effective

SHOPEE_LOOKBACK_DAYS = 30
CAP = 500


def shopee_tracking(db: Session, ws: uuid.UUID, d_from: date, d_to: date) -> tuple[dict[str, set[str]], set[str]]:
    """Shopee Order.all rows carry a 'Mã vận đơn' column. Returns ({order key -> {tracking codes}}, all tracking codes).
    Looks back 30 days before the period because a parcel is often scanned days after the order was placed."""
    by_order: dict[str, set[str]] = {}
    allc: set[str] = set()
    rows = db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ws, m.FactRow.kind == "shopeeRows",
                                              m.FactRow.row_date >= d_from - timedelta(days=SHOPEE_LOOKBACK_DAYS), m.FactRow.row_date <= d_to))
    for r in rows:
        oid = str(sp_value(r.payload, "Mã đơn hàng", "Order ID") or "").strip()
        tr = eng.normalize_code(sp_value(r.payload, "Mã vận đơn", "Tracking Number*", "Tracking Number"))
        if oid and tr:
            by_order.setdefault(rec.key(oid), set()).add(tr)
            allc.add(tr)
    return by_order, allc


def _candidate_shipments(db: Session, ws: uuid.UUID, orders: list[dict], order_tracking: dict[str, set[str]]) -> list[Shipment]:
    keys = sorted({k for o in orders if rec.must_ship(o) for k in (rec.key(o.get("ref")), rec.key(o.get("number"))) if k})
    found: dict[uuid.UUID, Shipment] = {}
    up = lambda c: func.upper(func.btrim(c))  # noqa: E731
    for i in range(0, len(keys), 3000):
        chunk = keys[i:i + 3000]
        for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, (up(Shipment.order_ref).in_(chunk)) | (up(Shipment.order_number).in_(chunk)))):
            found[s.id] = s
    codes = sorted({c for cs in order_tracking.values() for c in cs})
    for i in range(0, len(codes), 3000):
        for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code.in_(codes[i:i + 3000]))):
            found[s.id] = s
    return list(found.values())


def _ship_view(s: Shipment) -> dict:
    return {"tracking_code": s.tracking_code, "status": s.status, "order_ref": s.order_ref, "order_number": s.order_number}


def reconcile(db: Session, ws: uuid.UUID, d_from: str, d_to: str, stale_hours: int = 24, channels: list[str] | None = None,
              now: datetime | None = None) -> dict:
    now = now or svc.now_utc()
    now_local = now.astimezone(eng.VN_TZ)
    a, b = date.fromisoformat(d_from), date.fromisoformat(d_to)
    start, end = eng.day_bounds(a, b)

    orders = orders_svc.collect(db, ws, d_from, d_to, channels)
    order_tracking, known_codes = shopee_tracking(db, ws, a, b)
    ships = _candidate_shipments(db, ws, orders, order_tracking)
    res = rec.match(orders, [_ship_view(s) for s in ships], order_tracking, now_local)
    unshipped = res["unshipped"]

    # scanned in the period
    scanned = list(db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.status.in_(rec.SHIPPED_STATUSES),
                                                     Shipment.scanned_at >= start, Shipment.scanned_at < end)))
    unmatched = [s for s in scanned if rec.is_unlinked(_ship_view(s), known_codes) and s.tracking_code not in res["matched_codes"]]
    unmatched.sort(key=lambda s: s.scanned_at, reverse=True)
    handed = sum(1 for s in scanned if s.status == "handed_over")

    # backlog: scanned, not handed over, older than N hours (current state, not bounded by the period)
    cutoff = now - timedelta(hours=stale_hours)
    stale_q = (Shipment.workspace_id == ws, Shipment.status == "scanned", Shipment.scanned_at < cutoff)
    stale_total = db.scalar(select(func.count()).select_from(Shipment).where(*stale_q)) or 0
    stale = list(db.scalars(select(Shipment).where(*stale_q).order_by(Shipment.scanned_at).limit(CAP)))

    hand = list(db.scalars(select(Handover).where(Handover.workspace_id == ws, Handover.status == "confirmed", Handover.discrepancy != 0,
                                                  Handover.confirmed_at >= start, Handover.confirmed_at < end).order_by(Handover.confirmed_at.desc())))

    attempts = dict(db.execute(with_effective(select(effective_result, func.count()).select_from(ScanLog))
                               .where(ScanLog.workspace_id == ws, ScanLog.at >= start, ScanLog.at < end)
                               .group_by(effective_result)).all())
    dup_rows = db.execute(with_effective(select(ScanLog.code, func.count(), func.min(ScanLog.at), func.max(ScanLog.at)).select_from(ScanLog))
                          .where(ScanLog.workspace_id == ws, effective_result == "duplicate", ScanLog.at >= start, ScanLog.at < end)
                          .group_by(ScanLog.code).order_by(func.count().desc(), func.max(ScanLog.at).desc()).limit(CAP)).all()
    # scans still waiting for a source file (current state): they do not count as shipped
    pending_where = (ScanLog.workspace_id == ws, effective_result == "pending")
    pending_total, pending_codes = db.execute(with_effective(select(func.count(), func.count(func.distinct(ScanLog.code)))
                                                             .select_from(ScanLog)).where(*pending_where)).one()
    pending_old = db.scalar(with_effective(select(func.count(func.distinct(ScanLog.code))).select_from(ScanLog))
                            .where(*pending_where, ScanLog.at < cutoff)) or 0
    dup_total = attempts.get("duplicate", 0)
    attempts_total = sum(attempts.values())

    names = svc.shipment_names(db, ws, [*unmatched, *stale])
    unmatched_out = [svc.shipment_dict(s, names) for s in unmatched[:CAP]]
    stale_out = [{**svc.shipment_dict(s, names), "age_hours": eng.hours_between(s.scanned_at, now)} for s in stale]
    hn = svc.handover_names(db, ws, hand)

    expected, shipped = res["expected"], res["shipped"]
    summary = {
        "orders_expected": expected, "orders_shipped": shipped, "orders_unshipped": len(unshipped),
        "orders_unshipped_over_48h": sum(1 for o in unshipped if o["age_hours"] > 48),
        "ship_rate": eng.rate(shipped, expected),
        "scanned_in_period": len(scanned), "handed_over_in_period": handed, "handover_rate": eng.rate(handed, len(scanned)),
        "unmatched_scans": len(unmatched), "unmatched_rate": eng.rate(len(unmatched), len(scanned)),
        "stale_count": stale_total, "stale_hours": stale_hours,
        "handovers_with_discrepancy": len(hand), "discrepancy_parcels": sum(abs(h.discrepancy or 0) for h in hand),
        "discrepancy_net": sum(h.discrepancy or 0 for h in hand),
        "pending_scans": pending_total, "pending_codes": pending_codes, "pending_stale_codes": pending_old,
        "scan_attempts": attempts_total, "duplicate_scans": dup_total, "duplicate_rate": eng.rate(dup_total, attempts_total),
    }
    return {
        "from": d_from, "to": d_to, "generated_at": now.isoformat(), "summary": summary,
        "unshipped_orders": unshipped[:CAP], "unshipped_total": len(unshipped),
        "unmatched_shipments": unmatched_out, "unmatched_total": len(unmatched),
        "stale_shipments": stale_out, "stale_total": stale_total,
        "discrepancy_handovers": [svc.handover_dict(h, hn) for h in hand],
        "duplicate_scans": [{"code": c, "count": n, "first_at": svc.iso(f), "last_at": svc.iso(l)} for c, n, f, l in dup_rows],
        "notes": ["Đơn cần xuất kho: đơn TikTok/Shopee (từ file đã nhập), bán lẻ, sỉ, nội bộ trong kỳ, không tính đơn Nháp / Đã hủy / Hoàn-trả.",
                  "Khớp đơn với vận đơn theo Mã đơn hàng / số đơn đã gắn trên vận đơn, hoặc theo cột 'Mã vận đơn' trong file Shopee Order.all nếu có.",
                  "Đơn bán lẻ tại cửa hàng không giao qua vận chuyển vẫn được tính là cần xuất kho; hãy gắn vận đơn hoặc bỏ qua khi đối chiếu."],
    }
