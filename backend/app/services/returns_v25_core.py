"""Shared plumbing of the V25 work (delivery hub, refund classification, reporting): extras rows, the append-only V25 audit,
error mapping and the SQL expressions that classify a case the way V25 does.

Reads never create rows. A write creates the ``ret2_case_extras`` row of an ERP-native case on first use."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import returns_v25 as rules
from ..models_returns import ReturnCase
from ..models_returns_v25 import ReturnCaseExtras, V25Audit
from . import returns as svc

C, E = ReturnCase, ReturnCaseExtras


def actor_name(ctx: Ctx) -> str:
    return (ctx.user.full_name or ctx.user.email or "")[:250]


def http_error(e: rules.RuleError) -> HTTPException:
    return HTTPException(e.status, {"message": str(e), "errors": [str(e)], **({"code": e.code} if e.code else {})})


def blank_extras(case_id: uuid.UUID, ws: uuid.UUID) -> ReturnCaseExtras:
    """An in-memory extras row with the column defaults filled in (never added to the session)."""
    e = ReturnCaseExtras(case_id=case_id, workspace_id=ws)
    for col in ReturnCaseExtras.__table__.columns:
        if getattr(e, col.key, None) is not None or col.default is None:
            continue
        arg = col.default.arg
        if col.default.is_scalar:
            setattr(e, col.key, arg)
        elif col.key in ("v25_import_keys", "v25_lines"):
            setattr(e, col.key, [])
        elif col.key in ("v25_source", "v25_extra"):
            setattr(e, col.key, {})
    e.version = 1
    return e


def get_extras(db: Session, c: ReturnCase, *, lock: bool = False) -> ReturnCaseExtras | None:
    q = select(ReturnCaseExtras).where(ReturnCaseExtras.case_id == c.id)
    if lock:
        q = q.with_for_update()
    return db.scalar(q.execution_options(populate_existing=True))


def ensure_extras(db: Session, c: ReturnCase, *, lock: bool = True) -> ReturnCaseExtras:
    """The extras row of a case, created (empty) when the case never came from V25. Caller holds ``lock_returns``."""
    e = get_extras(db, c, lock=lock)
    if e is None:
        e = blank_extras(c.id, c.workspace_id)
        db.add(e)
        db.flush()
    return e


def touch(e: ReturnCaseExtras, ctx: Ctx) -> None:
    e.version = (e.version or 0) + 1
    e.updated_at = svc.now()


def add_audit(db: Session, ctx: Ctx, c: ReturnCase | None, source_table: str, event_type: str, before: Any, after: Any, *,
              state: str = "completed", subject_key: str = "", event_id: str = "") -> V25Audit:
    """One append-only row. ``before`` / ``after`` are JSON snapshots (they can hold phones: audit_dict masks them)."""
    a = V25Audit(workspace_id=ctx.workspace_id, source_table=source_table, event_id=event_id or str(uuid.uuid4()), event_type=event_type,
                 case_id=c.id if c else None, subject_key=subject_key, order_id=c.order_number if c else "",
                 return_order_id=c.external_id if c else "", sales_channel=c.order_channel if c else "", state=state,
                 performed_by_name=actor_name(ctx), performed_at=svc.now(), before=before, after=after, v25_record_id="")
    db.add(a)
    db.flush()
    return a


def conflict(message: str, current: dict | None = None) -> HTTPException:
    return HTTPException(409, {"message": message, **({"current": current} if current is not None else {})})


# ----------------------------------------------------------------------------- SQL classification of a case (V25 rules)

def _extra(col):
    return func.coalesce(col, "")


def rejected_sql():
    return C.platform_status.ilike("%reject%")


def redelivered_sql():
    return and_(func.coalesce(E.redelivery_confirmed, False), ~C.has_receipt)


def received_sql():
    return and_(C.has_receipt, or_(C.parcel_count == 0, C.received_parcels >= C.parcel_count))


def no_return_sql():
    """The request needs no physical return (refund only, rejected, a manager's decision, nothing handed over)."""
    return or_(C.refund_only, C.no_physical_return, C.obligation == "not_required", rejected_sql())


def eligible_sql():
    """Cases that belong to the delivery hub: V25 deliveryCases keeps lines that need a parcel back, are received, or are marked
    as redelivered to the customer."""
    return and_(~C.source_inactive, or_(C.has_receipt, redelivered_sql(), ~no_return_sql()))


def status_sql():
    stored = func.coalesce(func.nullif(E.delivery_status, ""), rules.DEFAULT_DELIVERY_STATUS)
    return case((received_sql(), rules.RECEIVED_DELIVERY), (redelivered_sql(), rules.REDELIVERED),
                (stored == rules.RECEIVED_DELIVERY, rules.DEFAULT_DELIVERY_STATUS), else_=stored)


def reported_sql():
    return or_(func.coalesce(E.platform_return_reported, False), E.delivery_status == rules.PLATFORM_UNRECEIVED)


def closed_sql():
    return or_(received_sql(), redelivered_sql(), status_sql().in_(rules.TERMINAL_DELIVERY))


def mismatch_sql():
    return and_(reported_sql(), ~received_sql(), ~redelivered_sql())


def needs_followup_sql():
    group = _extra(E.logistics_import_group)
    return and_(~closed_sql(), or_(mismatch_sql(), status_sql().in_(rules.FOLLOWUP_STATUSES),
                                   and_(group != "", group != rules.LOGISTICS_RETURNING)))


def unassigned_sql():
    return or_(_extra(E.delivery_contact_id) == "", _extra(E.delivery_branch_name) == "")


def stage_sql():
    inspected = and_(C.inspection_status != "pending", ~C.inspection_partial)
    return case((and_(C.has_receipt, inspected), "inspected"), (C.has_receipt, "received_unchecked"),
                (redelivered_sql(), "redelivered"), (no_return_sql(), "not_required"), else_="waiting")


def day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Start and end (exclusive) of today in Vietnam time."""
    now = (now or svc.now()).astimezone(rules.VN_TZ)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


# ----------------------------------------------------------------------------- the same rules in Python (one case)

def has_warehouse_receipt(c: ReturnCase, e: ReturnCaseExtras) -> bool:
    """V25 hasWarehouseReceipt: any trace of the parcel having reached the warehouse."""
    return bool(c.has_receipt or c.received_at or c.inspection_status != "pending" or e.receipt_confirmed or e.receipt_batch_id
                or e.inspection_result or e.quality_status or e.condition_class or e.inspected_by_name
                or e.v25_warehouse_status in ("Đã nhận kiện - Chưa kiểm", "Đã nhận hoàn - Hàng nguyên vẹn", "Đã nhận hoàn - Lỗi/Hư hỏng",
                                              "Đã nhập lại tồn kho", "Kiểm xong - Thiếu hàng", "Kiểm xong - Thừa hàng",
                                              "Kiểm xong - Cần tái xử lý")
                or e.v25_processing_stage in ("Đã kiểm", "Đã nhận chưa kiểm"))


def is_rejected(c: ReturnCase) -> bool:
    return "reject" in (c.platform_status or "").lower()


def no_return(c: ReturnCase) -> bool:
    return bool(c.refund_only or c.no_physical_return or c.obligation == "not_required" or is_rejected(c))


def hub_flags(c: ReturnCase, e: ReturnCaseExtras, now: datetime | None = None) -> dict:
    """What V25 deliveryCases computes for one case, from ERP columns and the extras row."""
    now = now or svc.now()
    received = bool(c.has_receipt and (c.parcel_count == 0 or c.received_parcels >= c.parcel_count))
    partially = bool(c.has_receipt and not received)
    redelivered = bool(e.redelivery_confirmed and not c.has_receipt)
    eligible = bool(not c.source_inactive and (c.has_receipt or redelivered or not no_return(c)))
    stored = e.delivery_status or rules.DEFAULT_DELIVERY_STATUS
    status = (rules.RECEIVED_DELIVERY if received else rules.REDELIVERED if redelivered
              else rules.DEFAULT_DELIVERY_STATUS if stored == rules.RECEIVED_DELIVERY else stored)
    closed = bool(received or redelivered or status in rules.TERMINAL_DELIVERY)
    reported = bool(e.platform_return_reported or e.delivery_status == rules.PLATFORM_UNRECEIVED)
    mismatch = bool(reported and not received and not redelivered)
    group = e.logistics_import_group or ""
    needs = bool(not closed and (mismatch or status in rules.FOLLOWUP_STATUSES or (group and group != rules.LOGISTICS_RETURNING)))
    followup_at = e.delivery_followup_at
    start, end = day_bounds(now)
    inspected = c.inspection_status != "pending" and not c.inspection_partial
    stage = ("inspected" if c.has_receipt and inspected else "received_unchecked" if c.has_receipt else "redelivered" if redelivered
             else "not_required" if no_return(c) else "waiting")
    can_redeliver = bool(c.workflow == "delivery_failed" and not c.refund_only and not is_rejected(c) and not has_warehouse_receipt(c, e))
    return {
        "eligible": eligible, "status": status, "received": received, "partially_received": partially, "redelivered": redelivered,
        "closed": closed, "reported": reported, "mismatch": mismatch and not closed, "needs_followup": needs,
        "unassigned": bool(needs and (not e.delivery_contact_id or not e.delivery_branch_name)),
        "overdue": bool(needs and followup_at is not None and followup_at <= now),
        "due_today": bool(needs and followup_at is not None and start <= followup_at < end),
        "stage": stage, "stage_label": rules.STAGE_LABEL[stage], "can_redeliver": can_redeliver,
        "status_options": rules.delivery_status_options(received=received, can_redeliver=can_redeliver)}
