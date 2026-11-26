"""Scan first, file later: "pending" scans are matched when a source for the same code arrives.

Rules (reference app): same code, same warehouse, the carrier the operator filtered on (if any) must match, and the parcel
is waiting to be scanned or already scanned. The EARLIEST pending scan becomes the successful one and gives the parcel its
original time / person / shift; later ones become duplicates. Original scan rows are never modified. Held or cancelled
parcels are not matched, and nothing is ever handed over automatically."""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..models_wms import ScanException, ScanLog, ScanReconciliation, Shipment

effective_result = func.coalesce(ScanReconciliation.result, ScanLog.result)


def with_effective(stmt):
    """Join reconciliations so that ``effective_result`` can be used in a statement over ScanLog."""
    return stmt.outerjoin(ScanReconciliation, ScanReconciliation.scan_id == ScanLog.id)


def lock_codes(db: Session, ws: uuid.UUID, codes: Iterable[str]) -> None:
    """Transaction locks on tracking codes, always taken in the same order, before any shipment row is locked or created
    (a parcel that does not exist yet has no row to lock)."""
    keys = sorted({f"wms:{ws}:{c}" for c in codes if c})
    if keys:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(k, 0)) FROM (SELECT unnest(CAST(:keys AS text[])) AS k "
                        "ORDER BY 1) AS s"), {"keys": keys})


def _pending(ws: uuid.UUID, codes: list[str]):
    return (with_effective(select(ScanLog)).where(ScanLog.workspace_id == ws, ScanLog.result == "pending",
                                                  ScanReconciliation.scan_id.is_(None), ScanLog.code.in_(codes))
            .order_by(ScanLog.at, ScanLog.id))


def _matches(log: ScanLog, warehouse_id: int | None, carrier_id) -> bool:
    if warehouse_id is not None and log.warehouse_id != warehouse_id:
        return False
    wanted = (log.request_payload or {}).get("carrier_id")
    return not (wanted and carrier_id and str(carrier_id) != str(wanted))


def pending_count(db: Session, ws: uuid.UUID, codes: list[str], warehouse_id: int | None, carrier_id) -> int:
    """How many distinct codes of a source about to be saved already have a waiting scan."""
    found: set[str] = set()
    for i in range(0, len(codes), 2000):
        found |= {x.code for x in db.scalars(_pending(ws, codes[i:i + 2000])) if _matches(x, warehouse_id, carrier_id)}
    return len(found)


def reconcile_prescans(db: Session, ctx: Ctx, codes: Iterable[str]) -> dict:
    """Caller holds lock_codes for ``codes``."""
    ws = ctx.workspace_id
    code_list = sorted({c for c in codes if c})
    matched = duplicates = 0
    done: list[int] = []
    for i in range(0, len(code_list), 2000):
        chunk = code_list[i:i + 2000]
        logs = list(db.scalars(_pending(ws, chunk)))
        if not logs:
            continue
        db.flush()
        shipments = {s.tracking_code: s for s in db.scalars(
            select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code.in_({x.code for x in logs}))
            .order_by(Shipment.id).with_for_update())}
        for log in logs:
            s = shipments.get(log.code)
            if s is None or s.hold or not _matches(log, s.warehouse_id, s.carrier_id):
                continue
            if s.scanned_at is None:
                if s.status != "created":
                    continue
                result = "ok"
                s.status, s.version = "scanned", s.version + 1
                s.scanned_at, s.scanned_by = log.at, log.user_id
                s.scanned_staff_id, s.scanned_shift_id = log.staff_id, log.shift_id
                if s.warehouse_id is None:
                    s.warehouse_id = log.warehouse_id
                matched += 1
            elif s.status in ("scanned", "handed_over"):
                result = "duplicate"
                duplicates += 1
            else:
                continue
            db.add(ScanReconciliation(scan_id=log.id, workspace_id=ws, shipment_id=s.id, result=result, reconciled_by=ctx.user.id))
            done.append(log.id)
            db.flush()
    if done:
        for x in db.scalars(select(ScanException).where(ScanException.workspace_id == ws, ScanException.scan_id.in_(done),
                                                        ScanException.status == "open", ScanException.kind == "pending")):
            x.status, x.resolved_by, x.resolved_at = "resolved", ctx.user.id, func.now()
            x.reason = "Tự đối soát mã quét trước với file nguồn; giữ nguyên lượt quét gốc."
        audit(db, ctx, "wms.prescan.reconcile", "wms_scan", "", {"matched": matched, "duplicates": duplicates})
        db.flush()
    return {"matched": matched, "duplicates": duplicates}
