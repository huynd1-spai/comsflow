"""DB glue of the returns module, core part: configuration, access, derived state, serialisation, listing.

Business rules live in ``engines/returns*.py``; routers stay thin. Receiving is in ``returns_receipts``, warehouse and
manager actions in ``returns_work``, source files in ``returns_sources``.

Every change to a case goes through ``refresh()`` which recomputes its primary state and flags.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import returns as eng
from ..engines import returns_facts as facts
from ..engines.common import norm
from ..engines.wms import VN_TZ, day_bounds
from ..models_returns import (ReturnCase, ReturnClaim, ReturnCondition, ReturnEvent, ReturnInspection, ReturnItem, ReturnMedia,
                              ReturnParcel, ReturnReason, ReturnReceipt)

MANAGER_ROLES = ("owner", "admin", "manager")
DEFAULT_REASONS = [  # code, label, side
    ("khach_doi_y", "Khách đổi ý", "customer"),
    ("sai_size", "Sai size", "customer"),
    ("khach_khong_nhan", "Khách không nhận", "customer"),
    ("khong_dung_mo_ta", "Hàng không đúng mô tả", "customer"),
    ("loi_san_xuat", "Lỗi sản xuất", "seller"),
    ("giao_sai_hang", "Giao sai hàng", "seller"),
    ("giao_that_bai", "Giao thất bại", "carrier"),
    ("hu_hong_van_chuyen", "Hư hỏng khi vận chuyển", "carrier"),
    ("that_lac", "Thất lạc / mất kiện", "carrier"),
]
WORKFLOW_LABEL = {"customer_return": "Trả hàng – Hoàn tiền", "delivery_failed": "Đơn giao thất bại"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def today_local() -> date:
    return datetime.now(VN_TZ).date()


def iso(v: datetime | date | None) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return v.isoformat()


def fail(message: str, errors: list[str] | None = None, status: int = 422):
    raise HTTPException(status, {"message": message, "errors": errors or [message]})


def lock_returns(db: Session, ws: uuid.UUID) -> None:
    """Serialise physical receipts, source imports and matching inside one workspace (held until commit)."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"returns:{ws}"})


# ----------------------------------------------------------------------------- configuration

def ensure_defaults(db: Session, ws: uuid.UUID) -> None:
    """Seed conditions / reasons the first time the module is used in a workspace."""
    added = False
    have = set(db.scalars(select(ReturnCondition.code).where(ReturnCondition.workspace_id == ws)))
    for i, (code, label, restockable, disposition) in enumerate(eng.CONDITIONS):
        if code not in have:
            db.add(ReturnCondition(workspace_id=ws, code=code, label=label, restockable=restockable, default_disposition=disposition,
                                   sort_order=i + 1, version=1))
            added = True
    if not db.scalar(select(func.count()).select_from(ReturnReason).where(ReturnReason.workspace_id == ws)):
        for i, (code, label, side) in enumerate(DEFAULT_REASONS):
            db.add(ReturnReason(workspace_id=ws, code=code, label=label, side=side, sort_order=i + 1))
        added = True
    if added:
        try:
            db.commit()  # called at the start of a request: nothing else is pending
        except IntegrityError:  # another request seeded the same workspace first
            db.rollback()


def condition_dict(c: ReturnCondition) -> dict:
    return {"id": c.id, "code": c.code, "label": c.label, "restockable": c.restockable, "default_disposition": c.default_disposition,
            "version": c.version}


def reason_dict(r: ReturnReason) -> dict:
    return {"id": r.id, "code": r.code, "label": r.label, "side": r.side, "active": r.active, "sort_order": r.sort_order, "version": r.version}


def conditions_by_code(db: Session, ws: uuid.UUID) -> dict[str, dict]:
    return {c.code: condition_dict(c) for c in db.scalars(select(ReturnCondition).where(ReturnCondition.workspace_id == ws))}


def reasons_map(db: Session, ws: uuid.UUID) -> dict[int, dict]:
    return {r.id: reason_dict(r) for r in db.scalars(select(ReturnReason).where(ReturnReason.workspace_id == ws))}


def match_reason(text_: str, reasons: dict[int, dict]) -> int | None:
    n = norm(text_)
    if not n:
        return None
    best = None
    for rid, r in reasons.items():
        if not r["active"]:
            continue
        ln, cn = norm(r["label"]), norm(r["code"].replace("_", " "))
        if n == ln or n == cn:
            return rid
        if best is None and (ln in n or n in ln):
            best = rid
    return best


def check_warehouse(db: Session, ws: uuid.UUID, wid: int | None) -> None:
    if wid is not None:
        w = db.get(m.Warehouse, wid)
        if not w or w.workspace_id != ws:
            fail("Kho không tồn tại trong workspace này.")


def check_reason(db: Session, ws: uuid.UUID, rid: int | None) -> None:
    if rid is not None:
        r = db.get(ReturnReason, rid)
        if not r or r.workspace_id != ws:
            fail("Lý do không tồn tại trong workspace này.")


def check_member(db: Session, ws: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if user_id is not None and not db.get(m.Member, (ws, user_id)):
        fail("Người phụ trách chưa là thành viên của workspace.")


# ----------------------------------------------------------------------------- access (reference "staff" = warehouse role)

def is_staff(ctx: Ctx) -> bool:
    return ctx.role == "warehouse"


def require_manager(ctx: Ctx) -> None:
    if ctx.role not in MANAGER_ROLES:
        raise HTTPException(403, "Chỉ Quản lý trở lên được thực hiện thao tác này.")


def own_case_condition(user_id: uuid.UUID):
    """SQL condition: cases a warehouse employee may see (assigned to them, or they received a parcel of it)."""
    return or_(ReturnCase.assigned_to == user_id,
               exists().where(ReturnParcel.case_id == ReturnCase.id, ReturnParcel.received_by == user_id),
               exists().where(ReturnReceipt.case_id == ReturnCase.id, ReturnReceipt.recorded_by == user_id, ReturnReceipt.active,
                              ReturnReceipt.match_state == "matched"))


def require_case_access(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    if is_staff(ctx) and not db.scalar(select(ReturnCase.id).where(ReturnCase.id == c.id, own_case_condition(ctx.user.id))):
        raise HTTPException(403, "Bạn chỉ được thao tác hồ sơ được phân công hoặc kiện do bạn nhận.")


def get_case(db: Session, ctx: Ctx, case_id: uuid.UUID, *, lock: bool = False) -> ReturnCase:
    q = select(ReturnCase).where(ReturnCase.id == case_id, ReturnCase.workspace_id == ctx.workspace_id)
    if lock:
        q = q.with_for_update()
    c = db.scalar(q.execution_options(populate_existing=True))
    if c is None:
        raise HTTPException(404, "Không tìm thấy hồ sơ hoàn.")
    return c


def check_version(db: Session, ctx: Ctx, c: ReturnCase, version: int | None) -> None:
    if version is None:
        raise HTTPException(422, {"message": "Thiếu số phiên bản (version) của hồ sơ.", "errors": ["version là bắt buộc."]})
    if version != c.version:
        raise HTTPException(409, {"message": "Hồ sơ vừa được người khác cập nhật. Hãy tải lại rồi thao tác tiếp.",
                                  "current": case_full(db, ctx, c)})


def log(db: Session, ctx: Ctx, c: ReturnCase | None, action: str, message: str, data: dict | None = None, *, audit_it: bool = True,
        receipt_id: uuid.UUID | None = None, parcel_id: uuid.UUID | None = None, request_id: str = "", code: str = "") -> ReturnEvent:
    e = ReturnEvent(workspace_id=ctx.workspace_id, case_id=c.id if c else None, receipt_id=receipt_id, parcel_id=parcel_id,
                    request_id=request_id, user_id=ctx.user.id, action=action, code=code[:120], message=message, data=data or {})
    db.add(e)
    if audit_it:
        audit(db, ctx, f"returns.{action}", "return_case" if c else "return_receipt", str(c.id if c else receipt_id or ""),
              {**({"number": c.number} if c else {}), **{k: v for k, v in (data or {}).items() if k in ("reason", "qty", "status", "amount")}})
    return e


def bump(c: ReturnCase) -> None:
    c.version += 1
    c.updated_at = now()


# ----------------------------------------------------------------------------- derived state

def matched_receipts(db: Session, c: ReturnCase) -> list[ReturnReceipt]:
    return list(db.scalars(select(ReturnReceipt).where(ReturnReceipt.case_id == c.id, ReturnReceipt.active,
                                                       ReturnReceipt.match_state == "matched").order_by(ReturnReceipt.received_at)))


def refresh(db: Session, c: ReturnCase) -> None:
    """Recompute the derived columns of one case from its items, parcels, receipts and internal status."""
    db.flush()
    items = [i for i in c.items if i.active]
    parcels = [p for p in c.parcels if p.active]
    receipts = matched_receipts(db, c)
    received_parcels = [p for p in parcels if p.received_at is not None]
    no_return = c.no_physical_return or c.obligation == "not_required"
    has_receipt = bool(received_parcels or receipts)
    names = {p.carrier_name or "Chưa xác định" for p in parcels}
    codes = [p.tracking_code for p in parcels]
    shared = bool(codes) and db.scalar(
        select(ReturnParcel.id).join(ReturnCase, ReturnCase.id == ReturnParcel.case_id)
        .where(ReturnParcel.workspace_id == c.workspace_id, ReturnParcel.tracking_code.in_(codes), ReturnParcel.case_id != c.id,
               ReturnParcel.active, ~ReturnCase.source_inactive).limit(1)) is not None
    c.data_conflict = bool(c.financial_conflict or c.obligation_conflict or c.obligation == "verify" or shared or len(names) > 1
                           or c.verification_status in ("source_rebuild_pending", "source_conflict")
                           or any(p.carrier_conflict and p.carrier_origin != "manual" for p in parcels))
    counted = bool(items) and all(i.qty_received is not None for i in items)
    parcel_ids = {p.id for p in parcels}
    parcel_proofs = [r for r in receipts if r.parcel_id in parcel_ids and r.sku_evidence]
    order_receipts = [r for r in receipts if r.parcel_id is None]
    evidence_complete = (len(received_parcels) == len(parcels) and len(parcel_proofs) == len(parcels)
                         and all(r.sku_evidence for r in order_receipts))
    c.quantity_known = counted and not c.inspection_partial and (c.inspection_status != "pending" or evidence_complete)
    c.expected_qty = sum(i.qty_expected for i in items)
    c.received_qty = sum(i.qty_received or 0 for i in items)
    c.parcel_count, c.received_parcels = len(parcels), len(received_parcels)
    c.has_receipt = has_receipt
    times = [p.received_at for p in received_parcels] + [r.received_at for r in receipts]
    c.received_at = min(times) if times else None
    c.received_full = bool(has_receipt and c.quantity_known and c.received_qty == c.expected_qty and len(received_parcels) == len(parcels)
                           and not c.inspection_stale and not c.data_conflict)
    c.goods_problem = bool(has_receipt and (c.inspection_status not in ("pending", "full")
                                            or (c.quantity_known and c.received_qty < c.expected_qty)))
    c.carrier = "" if not parcels else ("Nhiều hãng / cần xác minh" if len(names) > 1 else next((p.carrier_name for p in parcels if p.carrier_name), ""))
    c.primary_state = facts.primary_state(processing_status=c.processing_status, no_return_required=no_return, has_receipt=has_receipt,
                                          data_conflict=c.data_conflict, shipping_state=c.shipping_state, obligation=c.obligation)
    db.flush()


def refresh_sharing(db: Session, ws: uuid.UUID, codes: Iterable[str], extra: Iterable[uuid.UUID] = ()) -> None:
    """Refresh every case that carries one of ``codes`` (sharing a code is itself a conflict) plus ``extra`` ids."""
    ids = set(extra)
    code_list = sorted({c for c in codes if c})
    for i in range(0, len(code_list), 2000):
        ids |= set(db.scalars(select(ReturnParcel.case_id).where(ReturnParcel.workspace_id == ws,
                                                                 ReturnParcel.tracking_code.in_(code_list[i:i + 2000]))))
    db.flush()
    for c in db.scalars(select(ReturnCase).where(ReturnCase.id.in_(ids)).order_by(ReturnCase.id).execution_options(populate_existing=True)):
        refresh(db, c)


def is_overdue(c: ReturnCase, today: date | None = None) -> bool:
    """Reference rule: only against the expected arrival date a manager entered."""
    return bool(not c.has_receipt and not (c.no_physical_return or c.obligation == "not_required")
                and c.expected_at and c.expected_at < (today or today_local()))


def overdue_condition(today: date):
    return and_(~ReturnCase.has_receipt, ~ReturnCase.no_physical_return, ReturnCase.obligation != "not_required",
                ReturnCase.expected_at.is_not(None), ReturnCase.expected_at < today)


# ----------------------------------------------------------------------------- serialisation

def user_names(db: Session, ids: Iterable) -> dict:
    ids = {x for x in ids if x}
    return {u.id: (u.full_name or u.email) for u in db.scalars(select(m.User).where(m.User.id.in_(ids)))} if ids else {}


def item_dict(i: ReturnItem, conds: dict[str, dict]) -> dict:
    cond = conds.get(i.condition_code)
    d = {"id": i.id, "item_key": i.item_key, "sku_id": i.sku_id, "seller_sku": i.seller_sku, "product_code": i.product_code,
         "name": i.name, "variation": i.variation, "color": i.color, "size": i.size, "unit_amount": i.unit_amount,
         "qty_expected": i.qty_expected, "qty_received": i.qty_received, "qty_good": i.qty_good, "qty_damaged": i.qty_damaged,
         "qty_missing": i.qty_missing, "condition_code": i.condition_code,
         "condition_label": cond["label"] if cond else None, "restockable": bool(cond and cond["restockable"]),
         "disposition": i.disposition, "restocked_qty": i.restocked_qty, "active": i.active, "note": i.note}
    d["restock_remaining"] = eng.restock_remaining(d) if d["restockable"] and i.disposition in ("restock", "pending") else 0
    return d


def parcel_dict(p: ReturnParcel, names: dict) -> dict:
    return {"id": str(p.id), "tracking_code": p.tracking_code, "carrier_id": str(p.carrier_id) if p.carrier_id else None,
            "carrier_name": p.carrier_name, "source_carrier": p.source_carrier, "carrier_origin": p.carrier_origin,
            "carrier_conflict": p.carrier_conflict and p.carrier_origin != "manual", "active": p.active, "received_at": iso(p.received_at),
            "received_by_name": names.get(p.received_by, "")}


def case_brief(c: ReturnCase, reasons: dict[int, dict], names: dict, claims: dict | None = None) -> dict:
    r = reasons.get(c.reason_id) if c.reason_id else None
    money = (claims or {}).get(c.id) or {"open": 0, "total": 0, "requested": 0, "approved": 0, "received": 0}
    return {
        "id": str(c.id), "number": c.number, "order_channel": c.order_channel, "shop": c.shop, "external_id": c.external_id,
        "workflow": c.workflow, "workflow_label": WORKFLOW_LABEL.get(c.workflow, c.workflow), "order_number": c.order_number,
        "warehouse_id": c.warehouse_id, "source": c.source, "carrier": c.carrier,
        "tracking_codes": [p.tracking_code for p in c.parcels if p.active],
        "platform_status": c.platform_status, "platform_substatus": c.platform_substatus, "return_type": c.return_type,
        "reason_id": c.reason_id, "reason_label": r["label"] if r else (c.reason_text or None), "reason_side": r["side"] if r else None,
        "reason_text": c.reason_text, "reason_group": c.reason_group, "reason_group_label": facts.REASON_GROUPS.get(c.reason_group),
        "return_date": iso(c.return_date), "ordered_at": iso(c.ordered_at), "cancelled_at": iso(c.cancelled_at),
        "obligation": c.obligation, "obligation_label": facts.OBLIGATION_LABEL.get(c.obligation), "obligation_verified": c.obligation_verified,
        "shipping_state": c.shipping_state, "shipping_label": facts.SHIPPING_LABEL.get(c.shipping_state),
        "order_amount": c.order_amount, "refund_amount": c.refund_amount, "goods_value": c.goods_value, "refund_paid": c.refund_paid,
        "refund_only": c.refund_only, "financial_conflict": c.financial_conflict,
        "primary_state": c.primary_state, "state_label": facts.PRIMARY_STATE_LABEL.get(c.primary_state, c.primary_state),
        "has_receipt": c.has_receipt, "data_conflict": c.data_conflict, "quantity_known": c.quantity_known,
        "received_full": c.received_full, "goods_problem": c.goods_problem, "expected_qty": c.expected_qty,
        "received_qty": c.received_qty, "parcel_count": c.parcel_count, "received_parcels": c.received_parcels,
        "received_at": iso(c.received_at), "inspection_status": c.inspection_status,
        "inspection_label": eng.CONDITION_LABEL.get(c.inspection_status, c.inspection_status),
        "inspection_partial": c.inspection_partial, "inspection_stale": c.inspection_stale, "inspected_at": iso(c.inspected_at),
        "processing_status": c.processing_status, "processing_label": eng.PROCESSING.get(c.processing_status, c.processing_status),
        "assigned_to": str(c.assigned_to) if c.assigned_to else None, "assigned_name": names.get(c.assigned_to, ""),
        "expected_at": iso(c.expected_at), "overdue": is_overdue(c), "no_physical_return": c.no_physical_return,
        "verification_status": c.verification_status, "verification_result": c.verification_result, "location": c.location,
        "source_inactive": c.source_inactive, "note": c.note, "version": c.version, "created_at": iso(c.created_at),
        "updated_at": iso(c.updated_at), "claims": money,
    }


def claim_totals(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    out: dict[uuid.UUID, dict] = {}
    if not ids:
        return out
    for cl in db.scalars(select(ReturnClaim).where(ReturnClaim.case_id.in_(ids))):
        t = out.setdefault(cl.case_id, {"open": 0, "total": 0, "requested": 0, "approved": 0, "received": 0})
        t["total"] += 1
        t["open"] += cl.status in eng.OPEN_CLAIMS
        t["requested"] += cl.requested or 0
        t["approved"] += cl.approved or 0
        t["received"] += (cl.received or 0) if cl.received_on else 0
    return out


def briefs(db: Session, ws: uuid.UUID, rows: list[ReturnCase]) -> list[dict]:
    reasons = reasons_map(db, ws)
    names = user_names(db, [c.assigned_to for c in rows])
    claims = claim_totals(db, [c.id for c in rows])
    conds = conditions_by_code(db, ws)
    return [{**case_brief(c, reasons, names, claims), "items": [item_dict(i, conds) for i in c.items if i.active]} for c in rows]


def claim_dict(cl: ReturnClaim, names: dict) -> dict:
    return {"id": str(cl.id), "parcel_id": str(cl.parcel_id) if cl.parcel_id else None, "claim_type": cl.claim_type,
            "responsible_party": cl.responsible_party, "carrier_name": cl.carrier_name,
            "assigned_to": str(cl.assigned_to) if cl.assigned_to else None, "assigned_name": names.get(cl.assigned_to, ""),
            "status": cl.status, "status_label": eng.CLAIM_STATUS.get(cl.status, cl.status), "reason": cl.reason,
            "deadline": iso(cl.deadline), "requested": cl.requested, "approved": cl.approved, "received": cl.received,
            "received_on": iso(cl.received_on), "opened_at": iso(cl.opened_at), "closed_at": iso(cl.closed_at), "version": cl.version}


def event_dict(e: ReturnEvent, names: dict) -> dict:
    return {"id": e.id, "at": iso(e.at), "by": names.get(e.user_id, ""), "action": e.action, "code": e.code, "message": e.message,
            "data": {k: v for k, v in (e.data or {}).items() if k not in ("payload", "response")}}


def case_full(db: Session, ctx: Ctx, c: ReturnCase) -> dict:
    ws = c.workspace_id
    conds = conditions_by_code(db, ws)
    events = list(db.scalars(select(ReturnEvent).where(ReturnEvent.case_id == c.id).order_by(ReturnEvent.id.desc()).limit(200)))
    claims = list(db.scalars(select(ReturnClaim).where(ReturnClaim.case_id == c.id).order_by(ReturnClaim.opened_at.desc())))
    inspections = list(db.scalars(select(ReturnInspection).where(ReturnInspection.case_id == c.id).order_by(ReturnInspection.id.desc()).limit(50)))
    media = list(db.scalars(select(ReturnMedia).where(ReturnMedia.case_id == c.id).order_by(ReturnMedia.created_at)))
    receipts = list(db.scalars(select(ReturnReceipt).where(ReturnReceipt.case_id == c.id).order_by(ReturnReceipt.received_at)))
    names = user_names(db, [c.assigned_to, *(p.received_by for p in c.parcels), *(e.user_id for e in events),
                            *(x.assigned_to for x in claims), *(x.user_id for x in inspections), *(r.recorded_by for r in receipts)])
    d = case_brief(c, reasons_map(db, ws), names, claim_totals(db, [c.id]))
    d["items"] = [item_dict(i, conds) for i in c.items]
    d["parcels"] = [parcel_dict(p, names) for p in c.parcels]
    d["claim_list"] = [claim_dict(x, names) for x in claims]
    d["events"] = [event_dict(e, names) for e in events]
    d["inspections"] = [{"id": x.id, "at": iso(x.at), "by": names.get(x.user_id, ""), "condition": x.condition,
                         "condition_label": eng.CONDITION_LABEL.get(x.condition, x.condition), "parcel_id": str(x.parcel_id) if x.parcel_id else None,
                         "note": x.note, "location": x.location, "items": x.items} for x in inspections]
    d["media"] = [{"id": str(x.id), "filename": x.filename, "mime": x.mime, "size": x.size, "created_at": iso(x.created_at)} for x in media]
    d["receipts"] = [{"id": str(r.id), "received_at": iso(r.received_at), "by": r.employee_source or names.get(r.recorded_by, ""),
                      "tracking_code": r.tracking_code, "source": r.source, "courier_name": r.courier_name, "active": r.active,
                      "match_state": r.match_state, "sku_evidence": r.sku_evidence} for r in receipts]
    return d


# ----------------------------------------------------------------------------- listing

STATE_FILTERS = ("unreceived", "received", "required", "needs_check", "goods_problem", "received_full", "received_short", "refund_only",
                 "refund_missing", "overdue", "claims", "cancelled", "not_required", "compensation", "waiting_inspection", "inspected")
DATE_TYPES = ("requested", "ordered", "cancelled", "received", "imported")


def _has_claim(*cond):
    return exists().where(ReturnClaim.case_id == ReturnCase.id, *cond)


def _redelivered():
    """Cancelled / failed orders confirmed as delivered to the customer again (V25 "phát lại hàng thành công")."""
    from ..models_returns_v25 import ReturnCaseExtras
    return exists().where(ReturnCaseExtras.case_id == ReturnCase.id, ReturnCaseExtras.redelivery_confirmed.is_(True))


def state_condition(state: str):
    no_return = or_(ReturnCase.no_physical_return, ReturnCase.obligation == "not_required")
    if state.startswith("primary:"):
        return ReturnCase.primary_state == state[8:]
    table = {
        "unreceived": lambda: and_(~ReturnCase.has_receipt, ~no_return),
        "received": lambda: ReturnCase.has_receipt,
        "required": lambda: and_(ReturnCase.obligation == "required", ~no_return),
        "needs_check": lambda: ReturnCase.primary_state.in_(facts.NEEDS_CHECK_STATES),
        "goods_problem": lambda: ReturnCase.goods_problem,
        "received_full": lambda: ReturnCase.received_full,
        "received_short": lambda: and_(ReturnCase.has_receipt, ReturnCase.quantity_known, ReturnCase.received_qty < ReturnCase.expected_qty),
        "refund_only": lambda: ReturnCase.refund_only,
        "refund_missing": lambda: and_(ReturnCase.refund_paid, ReturnCase.refund_amount > 0, ~ReturnCase.has_receipt, ~no_return),
        "overdue": lambda: overdue_condition(today_local()),
        "claims": lambda: _has_claim(ReturnClaim.status.in_(eng.OPEN_CLAIMS)),
        "cancelled": lambda: ReturnCase.source_cancelled,
        "not_required": lambda: no_return,
        "compensation": lambda: _has_claim(ReturnClaim.received > 0, ReturnClaim.received_on.is_not(None)),
        "waiting_inspection": lambda: and_(ReturnCase.has_receipt, or_(ReturnCase.inspection_status == "pending",
                                                                       ReturnCase.inspection_partial, ReturnCase.inspection_stale)),
        "inspected": lambda: and_(ReturnCase.inspection_status != "pending", ~ReturnCase.inspection_partial, ~ReturnCase.inspection_stale),
        "redelivered": _redelivered,
    }
    if state in table:
        return table[state]()
    if state in facts.PRIMARY_STATE_LABEL:
        return ReturnCase.primary_state == state
    fail("Bộ lọc trạng thái không hợp lệ.")


def case_conditions(ctx: Ctx, f: dict[str, Any]) -> list:
    where = [ReturnCase.workspace_id == ctx.workspace_id]
    if not f.get("include_inactive"):
        where.append(~ReturnCase.source_inactive)
    if is_staff(ctx):
        where.append(own_case_condition(ctx.user.id))
    for key, col in (("workflow", ReturnCase.workflow), ("channel", ReturnCase.order_channel), ("shop", ReturnCase.shop),
                     ("warehouse_id", ReturnCase.warehouse_id), ("assigned_to", ReturnCase.assigned_to),
                     ("processing_status", ReturnCase.processing_status), ("reason_group", ReturnCase.reason_group),
                     ("source", ReturnCase.source), ("carrier", ReturnCase.carrier)):
        if f.get(key) not in (None, ""):
            where.append(col == f[key])
    if f.get("state"):
        where.append(state_condition(f["state"]))
    if f.get("claim") == "open":
        where.append(_has_claim(ReturnClaim.status.in_(eng.OPEN_CLAIMS)))
    elif f.get("claim") == "resolved":
        where.append(_has_claim(ReturnClaim.status.in_(eng.ENDED_CLAIMS)))
    d_from, d_to = f.get("date_from"), f.get("date_to")
    if d_from or d_to:
        kind = f.get("date_type") or "requested"
        if kind not in DATE_TYPES:
            fail("Loại ngày không hợp lệ.")
        a = date.fromisoformat(d_from) if d_from else date(2000, 1, 1)
        b = date.fromisoformat(d_to) if d_to else date(2100, 1, 1)
        if a > b:
            fail("Ngày bắt đầu phải trước ngày kết thúc.")
        if kind == "requested":
            where += [ReturnCase.return_date >= a, ReturnCase.return_date <= b]
        else:
            start, end = day_bounds(a, b)
            col = {"ordered": ReturnCase.ordered_at, "cancelled": ReturnCase.cancelled_at, "received": ReturnCase.received_at,
                   "imported": ReturnCase.created_at}[kind]
            where += [col >= start, col < end]
    q = (f.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        where.append(or_(ReturnCase.external_id.ilike(like), ReturnCase.order_number.ilike(like), ReturnCase.number.ilike(like),
                         exists().where(ReturnParcel.case_id == ReturnCase.id, ReturnParcel.tracking_code.ilike(like)),
                         exists().where(ReturnItem.case_id == ReturnCase.id,
                                        or_(ReturnItem.product_code.ilike(like), ReturnItem.seller_sku.ilike(like)))))
    return where


ORDERING = {
    "recent": lambda: (ReturnCase.created_at.desc(), ReturnCase.number.desc()),
    "date": lambda: (ReturnCase.return_date.desc(), ReturnCase.number),
    "oldest": lambda: (ReturnCase.return_date.asc(), ReturnCase.created_at.asc()),
    "oldest_received": lambda: (ReturnCase.received_at.asc().nulls_last(), ReturnCase.created_at.asc()),
    "carrier": lambda: (ReturnCase.carrier.asc(), ReturnCase.return_date.asc()),
    "value": lambda: (ReturnCase.goods_value.desc().nulls_last(), ReturnCase.return_date.asc()),
    "overdue": lambda: (ReturnCase.expected_at.asc().nulls_last(), ReturnCase.return_date.asc()),
}


def list_cases(db: Session, ctx: Ctx, filters: dict[str, Any], *, limit: int = 100, offset: int = 0, order: str = "recent") -> tuple[int, list[ReturnCase]]:
    where = case_conditions(ctx, filters)
    total = db.scalar(select(func.count()).select_from(ReturnCase).where(*where)) or 0
    rows = list(db.scalars(select(ReturnCase).where(*where).order_by(*ORDERING[order]()).limit(limit).offset(offset)))
    return total, rows


def state_counts(db: Session, ctx: Ctx) -> dict[str, int]:
    out = {s: 0 for s in facts.PRIMARY_STATE_LABEL}
    for state, n in db.execute(select(ReturnCase.primary_state, func.count()).where(*case_conditions(ctx, {})).group_by(ReturnCase.primary_state)):
        out[state] = n
    return out


# ----------------------------------------------------------------------------- creation

def next_numbers(db: Session, ws: uuid.UUID, count: int) -> list[str]:
    """Case numbers RT-YYYYMMDD-### (callers hold lock_returns)."""
    prefix = f"RT-{today_local():%Y%m%d}-"
    n = db.scalar(select(func.count()).select_from(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.number.like(prefix + "%"))) or 0
    return [f"{prefix}{n + 1 + i:03d}" for i in range(count)]


def blank_case(ctx: Ctx, **kw: Any) -> ReturnCase:
    base = dict(id=uuid.uuid4(), workspace_id=ctx.workspace_id, order_channel="", shop="", workflow="customer_return", order_number="",
                carrier="", warehouse_id=None, source="manual", platform_status="", platform_substatus="", return_type="",
                reason_id=None, reason_text="", reason_group="other", return_date=today_local(), obligation="verify",
                obligation_verified=False, obligation_conflict=False, shipping_state="unknown", refund_paid=False, refund_only=False,
                source_cancelled=False, financial_conflict=False, source_rows=[], source_hash="", source_inactive=False,
                processing_status="pending", no_physical_return=False, location="", verification_status="pending", verification_result="",
                inspection_status="pending", inspection_partial=False, inspection_stale=False, primary_state="verify", has_receipt=False,
                data_conflict=False, quantity_known=False, received_full=False, goods_problem=False, expected_qty=0, received_qty=0,
                parcel_count=0, received_parcels=0, note="", version=1, created_by=ctx.user.id)
    base.update(kw)
    return ReturnCase(**base)


def new_item(ctx: Ctx, position: int, *, item_key: str, product_code: str, qty_expected: int, **kw: Any) -> ReturnItem:
    base = dict(workspace_id=ctx.workspace_id, position=position, item_key=item_key, product_code=product_code[:100].strip().upper() or "KHONG-RO-MA",
                sku_id="", seller_sku="", name="", variation="", color="", size="", unit_amount=None, qty_expected=qty_expected,
                qty_received=None, qty_good=0, qty_damaged=0, qty_missing=0, condition_code="", disposition="pending", restocked_qty=0,
                active=True, note="")
    base.update(kw)
    return ReturnItem(**base)


def sku_family_map(db: Session, ws: uuid.UUID) -> dict[str, str]:
    """SKU / product code -> product family used by cost structures and sales counts (MIU25-SET -> MIU25)."""
    out: dict[str, str] = {}
    for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws)):
        fam = (p.cost_parent_code or p.code).upper()
        out[p.code.upper()] = fam
        for sk in p.skus:
            out[sk.sku_code.upper()] = fam
    return out


def unit_cost(db: Session, ws: uuid.UUID, code: str, variation: str, fam_map: dict[str, str] | None = None) -> int | None:
    """Cost of one sale unit (same resolution as Retail); falls back to the product family when a SKU code has no cost of its own."""
    from ..routers.retail import resolve_line
    tried = []
    for c in (code, eng.code_family(code, fam_map if fam_map is not None else sku_family_map(db, ws))):
        if c in tried:
            continue
        tried.append(c)
        try:
            r = resolve_line(db, ws, c, variation, 1)
        except Exception:  # noqa: BLE001 - a cost lookup problem must never block a warehouse operation
            continue
        if r.get("status") == "ok" and r.get("unit_cost") is not None:
            return int(r["unit_cost"])
    return None


def carriers_catalog(db: Session, ws: uuid.UUID) -> list[dict]:
    from .wms import carriers_for_inference
    return carriers_for_inference(db, ws)

