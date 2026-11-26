"""Safe bulk data tasks of the WMS module."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..models_wms import Shipment
from . import wms as svc


def _stale_conds(ws: uuid.UUID, days: int):
    cutoff = svc.today_local() - timedelta(days=days)
    basis = func.coalesce(Shipment.ship_date, svc.local_day_expr(Shipment.created_at))
    return (Shipment.workspace_id == ws, Shipment.source.in_(("import", "pdf", "file")), Shipment.status == "created",
            Shipment.scanned_at.is_(None), Shipment.handover_id.is_(None), basis < cutoff)


def stale_imports_preview(db: Session, ws: uuid.UUID, days: int) -> dict:
    conds = _stale_conds(ws, days)
    total = db.scalar(select(func.count()).select_from(Shipment).where(*conds)) or 0
    sample = list(db.scalars(select(Shipment).where(*conds).order_by(Shipment.created_at).limit(20)))
    names = svc.shipment_names(db, ws, sample)
    return {"days": days, "count": total, "sample": [svc.shipment_dict(s, names) for s in sample]}


def cancel_stale_imports(db: Session, ctx: Ctx, days: int, expected_count: int) -> dict:
    ws = ctx.workspace_id
    rows = list(db.scalars(select(Shipment).where(*_stale_conds(ws, days)).with_for_update()))
    if len(rows) != expected_count:
        raise svc.conflict(f"Số vận đơn thay đổi so với bản xem trước ({expected_count} → {len(rows)}). Hãy xem trước lại.")
    for s in rows:
        s.status, s.version = "cancelled", s.version + 1
        s.note = (s.note + "\n" if s.note else "") + f"Tự hủy: nhập từ file, chưa quét sau {days} ngày."
    audit(db, ctx, "wms.shipment.cancel_stale_imports", "wms_shipment", "", {"days": days, "count": len(rows)})
    db.commit()
    return {"days": days, "cancelled": len(rows)}


def validate_days(days: int) -> int:
    if not (1 <= days <= 365):
        raise HTTPException(422, "Số ngày phải từ 1 đến 365.")
    return days
