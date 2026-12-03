"""HTTP API of the returns module (Hàng hoàn). Mounted under /api/returns.

Roles follow the reference app (its "staff" = our warehouse role), enforced here without touching the role matrix:
* warehouse  - receive parcels (no shift needed), see / inspect / note ONLY cases assigned to them or received by them,
               upload evidence, own hand-over sessions, undo their own receipt within 10 minutes;
* manager+   - everything else: source files, case management, claims, parcels, matching, assignment, exports;
* accountant - read only (dashboards, lists, reconcile);  viewer - no access.
Every case change carries the case ``version`` (409 on conflict) and writes a history event.
"""
from __future__ import annotations

import json
import uuid
from datetime import date as date_cls
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx, role_ctx
from ..engines import returns as eng
from ..engines import returns_facts as facts
from ..engines import returns_intake as intake
from ..models_returns import REASON_SIDES, ReturnCase, ReturnCondition, ReturnEvent, ReturnReason
from ..services import returns as svc
from ..services import returns_orders, returns_reports, wms_shifts
from ..services import returns_receipts as receipts_svc
from ..services import returns_sources as sources
from ..services import returns_work as work
from .pnl import _period

router = APIRouter(prefix="/returns", tags=["returns"])

read_ctx = module_ctx("returns")
write_ctx = module_ctx("returns", write=True)
office_ctx = role_ctx("owner", "admin", "manager", "accountant")
manage_ctx = role_ctx(*m.MASTER_WRITE_ROLES)


# ============================================================ configuration

class ConditionPatch(BaseModel):
    version: int
    label: str = Field(min_length=1, max_length=120)
    restockable: bool = False
    default_disposition: str = "pending"


class ReasonIn(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_]{2,40}$")
    label: str = Field(min_length=1, max_length=160)
    side: str = "customer"
    active: bool = True
    sort_order: int = 0
    version: int | None = None


def _vocabulary() -> dict:
    pairs = lambda d: [{"value": k, "label": v} for k, v in d.items()]  # noqa: E731
    return {"dispositions": pairs(eng.DISPOSITION_LABEL), "processing": pairs(eng.PROCESSING), "verification": pairs(eng.VERIFICATION),
            "claim_statuses": pairs(eng.CLAIM_STATUS), "parties": pairs(eng.PARTIES), "states": pairs(facts.PRIMARY_STATE_LABEL),
            "reason_groups": pairs(facts.REASON_GROUPS), "kinds": pairs(intake.KINDS), "channels": list(sources.CHANNELS),
            "sides": list(REASON_SIDES)}


@router.get("/config")
def get_config(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    conds = db.scalars(select(ReturnCondition).where(ReturnCondition.workspace_id == ctx.workspace_id).order_by(ReturnCondition.sort_order))
    reasons = db.scalars(select(ReturnReason).where(ReturnReason.workspace_id == ctx.workspace_id).order_by(ReturnReason.sort_order, ReturnReason.id))
    return {"conditions": [svc.condition_dict(c) for c in conds], "reasons": [svc.reason_dict(r) for r in reasons], **_vocabulary()}


@router.put("/config/conditions/{cid}")
def update_condition(cid: int, body: ConditionPatch, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    c = db.get(ReturnCondition, cid)
    if not c or c.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy tình trạng.")
    if body.version != c.version:
        raise HTTPException(409, {"message": "Tình trạng vừa được người khác cập nhật. Hãy tải lại.", "current": svc.condition_dict(c)})
    if body.default_disposition not in eng.DISPOSITION_LABEL:
        svc.fail("Hướng xử lý mặc định không hợp lệ.")
    if body.default_disposition == "restock" and not body.restockable:
        svc.fail("Tình trạng không được nhập lại kho thì không thể có hướng mặc định “Nhập lại kho”.")
    c.label, c.restockable, c.default_disposition, c.version = body.label.strip(), body.restockable, body.default_disposition, c.version + 1
    audit(db, ctx, "returns.condition_update", "return_condition", c.id, {"code": c.code, "restockable": c.restockable})
    db.commit()
    return svc.condition_dict(c)


@router.post("/config/reasons", status_code=201)
def create_reason(body: ReasonIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    if body.side not in REASON_SIDES or not body.label.strip():
        svc.fail("Cấu hình lý do không hợp lệ.")
    if db.scalar(select(ReturnReason.id).where(ReturnReason.workspace_id == ctx.workspace_id, ReturnReason.code == body.code)):
        raise HTTPException(409, f"Mã lý do “{body.code}” đã tồn tại.")
    r = ReturnReason(workspace_id=ctx.workspace_id, code=body.code, label=body.label.strip(), side=body.side, active=body.active,
                     sort_order=body.sort_order, version=1)
    db.add(r)
    db.flush()
    audit(db, ctx, "returns.reason_create", "return_reason", r.id, {"code": r.code})
    db.commit()
    return svc.reason_dict(r)


@router.put("/config/reasons/{rid}")
def update_reason(rid: int, body: ReasonIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    r = db.get(ReturnReason, rid)
    if not r or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy lý do.")
    if body.version != r.version:
        raise HTTPException(409, {"message": "Lý do vừa được người khác cập nhật. Hãy tải lại.", "current": svc.reason_dict(r)})
    if body.side not in REASON_SIDES or not body.label.strip():
        svc.fail("Cấu hình lý do không hợp lệ.")
    if body.code != r.code and db.scalar(select(ReturnReason.id).where(ReturnReason.workspace_id == ctx.workspace_id, ReturnReason.code == body.code)):
        raise HTTPException(409, f"Mã lý do “{body.code}” đã tồn tại.")
    r.code, r.label, r.side, r.active, r.sort_order, r.version = body.code, body.label.strip(), body.side, body.active, body.sort_order, r.version + 1
    audit(db, ctx, "returns.reason_update", "return_reason", r.id, {"code": r.code, "active": r.active})
    db.commit()
    return svc.reason_dict(r)


@router.get("/members")
def members(ctx: Ctx = Depends(office_ctx), db: Session = Depends(get_db)):
    """Accounts that can be put in charge of a case or claim."""
    rows = db.execute(select(m.User, m.Member.role).join(m.Member, m.Member.user_id == m.User.id)
                      .where(m.Member.workspace_id == ctx.workspace_id).order_by(m.User.email)).all()
    return [{"id": str(u.id), "name": u.full_name or u.email, "role": r} for u, r in rows]


# ============================================================ cases

def case_filters(q: str = "", state: str = "", workflow: str = "", channel: str = "", shop: str = "", carrier: str = "",
                 warehouse_id: int | None = None, assigned_to: uuid.UUID | None = None, processing_status: str = "",
                 reason_group: str = "", source: str = "", claim: str = "", date_type: str = "requested",
                 date_from: str = "", date_to: str = "", include_inactive: bool = False) -> dict:
    if date_from and date_to:
        _period(date_from, date_to)
    else:
        for value in (date_from, date_to):
            if value:
                _period(value, value)
    return {"q": q, "state": state, "workflow": workflow, "channel": channel, "shop": shop, "carrier": carrier, "warehouse_id": warehouse_id,
            "assigned_to": assigned_to, "processing_status": processing_status, "reason_group": reason_group, "source": source,
            "claim": claim, "date_type": date_type, "date_from": date_from or None, "date_to": date_to or None,
            "include_inactive": include_inactive}


@router.get("/cases")
def list_cases(order: str = Query("recent", pattern="^(recent|date|oldest|oldest_received|carrier|value|overdue)$"),
               limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), filters: dict = Depends(case_filters),
               ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    total, rows = svc.list_cases(db, ctx, filters, limit=limit, offset=offset, order=order)
    return {"total": total, "items": svc.briefs(db, ctx.workspace_id, rows), "counts": svc.state_counts(db, ctx)}


class LineIn(BaseModel):
    product_code: str = Field(min_length=1, max_length=100)
    variation: str = Field(default="", max_length=300)
    qty_expected: int = Field(default=1, ge=1, le=100000)


class CaseIn(BaseModel):
    tracking_code: str = Field(default="", max_length=200)
    order_channel: str = Field(default="", max_length=20)
    shop: str = Field(default="", max_length=120)
    order_number: str = Field(default="", max_length=100)
    carrier: str = Field(default="", max_length=150)
    warehouse_id: int | None = None
    reason_id: int | None = None
    return_date: date_cls | None = None
    note: str = Field(default="", max_length=2000)
    items: list[LineIn] = Field(default_factory=list, max_length=200)


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    c = sources.create_manual(db, ctx, body.model_dump())
    return svc.case_full(db, ctx, svc.get_case(db, ctx, c.id))


@router.get("/cases/{case_id}")
def get_case(case_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    c = svc.get_case(db, ctx, case_id)
    svc.require_case_access(db, ctx, c)
    return svc.case_full(db, ctx, c)


def _op(db: Session, ctx: Ctx, case_id: uuid.UUID, version: int | None, fn) -> dict:
    """Lock the workspace and the case, check access and version, run ``fn(case)``, commit, return the refreshed case."""
    svc.lock_returns(db, ctx.workspace_id)
    c = svc.get_case(db, ctx, case_id, lock=True)
    svc.require_case_access(db, ctx, c)
    svc.check_version(db, ctx, c, version)
    fn(c)
    db.commit()
    return svc.case_full(db, ctx, svc.get_case(db, ctx, case_id))


class ProcessingIn(BaseModel):
    version: int
    note: str = ""
    processing_status: str | None = None
    assigned_to: uuid.UUID | None = None
    expected_at: date_cls | None = None
    no_physical_return: bool | None = None
    obligation_override: str | None = None
    verification_status: str | None = None
    verification_result: str | None = None
    reason_id: int | None = None
    warehouse_id: int | None = None


@router.put("/cases/{case_id}")
def update_case(case_id: uuid.UUID, body: ProcessingIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    """A note (any operator with access); the other fields are manager only."""
    fields = body.model_fields_set - {"version", "note"}
    return _op(db, ctx, case_id, body.version, lambda c: work.update_processing(db, ctx, c, body.model_dump(), fields))


class InspectLineIn(BaseModel):
    id: int
    quantity: int
    condition: str | None = None
    qty_good: int | None = None


class InspectIn(BaseModel):
    version: int | None = None
    request_id: str = Field(default="", max_length=64)
    parcel_id: uuid.UUID | None = None
    condition: str
    location: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    items: list[InspectLineIn] = Field(max_length=2000)


@router.post("/cases/{case_id}/inspection")
def inspect(case_id: uuid.UUID, body: InspectIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return work.inspect(db, ctx, case_id, body.model_dump(mode="json"))


class ClaimIn(BaseModel):
    version: int
    status: str = "open"
    reason: str = Field(default="", max_length=2000)
    claim_type: str = Field(default="other", max_length=50)
    responsible_party: str = "carrier"
    carrier_name: str = Field(default="", max_length=150)
    parcel_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    deadline: date_cls | None = None
    requested: int | None = None
    approved: int | None = None
    received: int | None = None
    received_on: date_cls | None = None


@router.post("/cases/{case_id}/claims", status_code=201)
def create_claim(case_id: uuid.UUID, body: ClaimIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: work.save_claim(db, ctx, c, None, body.model_dump()))


@router.put("/cases/{case_id}/claims/{claim_id}")
def update_claim(case_id: uuid.UUID, claim_id: uuid.UUID, body: ClaimIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: work.save_claim(db, ctx, c, claim_id, body.model_dump()))


class ParcelIn(BaseModel):
    version: int
    reason: str = ""
    parcel_id: uuid.UUID | None = None
    tracking_code: str = Field(default="", max_length=200)
    carrier_id: uuid.UUID | None = None
    exclude: bool | None = None


@router.post("/cases/{case_id}/parcels")
def edit_parcel(case_id: uuid.UUID, body: ParcelIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    data = {**body.model_dump(), "_fields": body.model_fields_set}
    return _op(db, ctx, case_id, body.version, lambda c: work.edit_parcel(db, ctx, c, data))


class AddLineIn(LineIn):
    version: int
    reason: str = ""


@router.post("/cases/{case_id}/items", status_code=201)
def add_item(case_id: uuid.UUID, body: AddLineIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: work.add_item(db, ctx, c, body.product_code, body.variation, body.qty_expected, body.reason))


class DispositionLineIn(BaseModel):
    id: int
    disposition: str


class DispositionsIn(BaseModel):
    version: int
    items: list[DispositionLineIn]


@router.put("/cases/{case_id}/dispositions")
def set_dispositions(case_id: uuid.UUID, body: DispositionsIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: work.set_dispositions(db, ctx, c, [i.model_dump() for i in body.items]))


class RestockIn(BaseModel):
    version: int
    qty: int | None = None
    warehouse_id: int | None = None


@router.post("/cases/{case_id}/items/{item_id}/restock")
def restock(case_id: uuid.UUID, item_id: int, body: RestockIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    result: dict = {}
    case = _op(db, ctx, case_id, body.version, lambda c: result.update(work.restock(db, ctx, c, item_id, body.qty, body.warehouse_id)))
    return {"restock": result, "case": case}


class AssignItem(BaseModel):
    id: uuid.UUID
    version: int


class AssignIn(BaseModel):
    items: list[AssignItem]
    assigned_to: uuid.UUID | None = None
    reason: str = ""


@router.post("/assign")
def assign(body: AssignIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    svc.lock_returns(db, ctx.workspace_id)
    return {"updated": work.assign(db, ctx, [i.model_dump() for i in body.items], body.assigned_to, body.reason)}


# ============================================================ receiving

class ScanIn(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    warehouse_id: int | None = None
    shift_id: uuid.UUID | None = None
    request_id: str = Field(default="", max_length=64)
    method: str = Field(default="manual", pattern="^(manual|hid|camera)$")
    parcel_id: uuid.UUID | None = None
    carrier_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    courier: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    confirm_case_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)  # every case a multi-match code resolved to (V25 confirm)


@router.post("/receiving/scan")
def scan(body: ScanIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    return receipts_svc.receive(db, ctx, body.model_dump())


class UndoIn(BaseModel):
    event_id: int
    reason: str = ""


@router.post("/receiving/undo")
def undo(body: UndoIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return receipts_svc.undo(db, ctx, body.event_id, body.reason)


@router.get("/receiving/context")
def receiving_context(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return {"shifts": [wms_shifts.shift_view(s) for s in wms_shifts.active_shifts(db, ctx.workspace_id, ctx.user.id)],
            "can_start_shift": ctx.role in m.MASTER_WRITE_ROLES, "shift_required": False}


@router.get("/receiving/pending")
def receiving_pending(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    """Received but not (fully) inspected cases, oldest first."""
    svc.ensure_defaults(db, ctx.workspace_id)
    total, rows = svc.list_cases(db, ctx, {"state": "waiting_inspection"}, limit=300, order="oldest_received")
    today = svc.today_local()
    return {"total": total, "items": svc.briefs(db, ctx.workspace_id, rows),
            "ageing": eng.ageing_buckets(eng.days_between(c.received_at.astimezone(intake.VN_TZ), today) for c in rows if c.received_at)}


@router.get("/receiving/recent")
def receiving_recent(limit: int = Query(20, ge=1, le=200), ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    where = [ReturnEvent.workspace_id == ctx.workspace_id, ReturnEvent.action.in_(("received", "duplicate", "unknown", "ambiguous", "undo_receive"))]
    if svc.is_staff(ctx):
        where.append(ReturnEvent.user_id == ctx.user.id)
    rows = list(db.scalars(select(ReturnEvent).where(*where).order_by(ReturnEvent.id.desc()).limit(limit)))
    names = svc.user_names(db, [e.user_id for e in rows])
    ids = {e.case_id for e in rows if e.case_id}
    numbers = dict(db.execute(select(ReturnCase.id, ReturnCase.number).where(ReturnCase.id.in_(ids))).all()) if ids else {}
    return [{"id": e.id, "at": svc.iso(e.at), "result": e.action, "code": e.code, "message": e.message,
             "case_id": str(e.case_id) if e.case_id else None, "number": numbers.get(e.case_id, ""), "by": names.get(e.user_id, "")} for e in rows]


# ============================================================ receipt ledger & hand-over sessions

@router.get("/receipts")
def receipts(match_state: str = "", q: str = "", warehouse_id: int | None = None, limit: int = Query(50, ge=1, le=500),
             offset: int = Query(0, ge=0), ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return receipts_svc.ledger(db, ctx, match_state=match_state, q=q, warehouse_id=warehouse_id, limit=limit, offset=offset)


class VerifyIn(BaseModel):
    version: int
    case_id: uuid.UUID
    parcel_id: uuid.UUID | None = None
    reason: str = ""


@router.post("/receipts/{receipt_id}/verify")
def verify_receipt(receipt_id: uuid.UUID, body: VerifyIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    return receipts_svc.verify_receipt(db, ctx, receipt_id, body.version, body.case_id, body.parcel_id, body.reason)


@router.post("/receipts/reconcile")
def reconcile_receipts(ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    svc.lock_returns(db, ctx.workspace_id)
    result = receipts_svc.reconcile_receipts(db, ctx, limit=5000)
    audit(db, ctx, "returns.receipts_reconcile", "return_receipt", "", result)
    db.commit()
    return result


class SessionIn(BaseModel):
    warehouse_id: int
    carrier_id: uuid.UUID | None = None
    courier_name: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)


@router.get("/sessions")
def sessions(open_only: bool = False, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return receipts_svc.list_sessions(db, ctx, open_only)


@router.post("/sessions", status_code=201)
def open_session(body: SessionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    s = receipts_svc.open_session(db, ctx, body.warehouse_id, body.carrier_id, body.courier_name, body.note)
    return receipts_svc.session_detail(db, ctx, s)


@router.get("/sessions/{session_id}")
def session_detail(session_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return receipts_svc.session_detail(db, ctx, receipts_svc.get_session(db, ctx, session_id))


@router.post("/sessions/{session_id}/close")
def close_session(session_id: uuid.UUID, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    s = receipts_svc.close_session(db, ctx, receipts_svc.get_session(db, ctx, session_id))
    return receipts_svc.session_detail(db, ctx, s)


# ============================================================ evidence files

@router.post("/media", status_code=201)
async def upload_media(file: UploadFile = File(...), case_id: uuid.UUID | None = Form(None), session_id: uuid.UUID | None = Form(None),
                       ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    data = await file.read(work.MAX_MEDIA_BYTES + 1)
    media = work.save_media(db, ctx, data, file.filename or "", file.content_type or "", case_id, session_id)
    return {"id": str(media.id), "filename": media.filename, "mime": media.mime, "size": media.size}


@router.get("/media/{media_id}")
def download_media(media_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    media, path = work.get_media(db, ctx, media_id)
    return FileResponse(path, media_type=media.mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(media.filename)}", "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store"})


# ============================================================ sources

async def _upload(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    return data


def _mapping(raw: str) -> dict[str, str]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        assert isinstance(value, dict) and all(k in intake.FIELDS and isinstance(v, str) for k, v in value.items())
    except (ValueError, AssertionError):
        svc.fail("Ánh xạ cột không hợp lệ.")
    return {k: v for k, v in value.items() if v}


def _options(source_mode: str, logistics_group: str, logistics_confirmed: bool, include_excluded: bool) -> dict:
    """V25 import options (see ``engines.returns_intake.import_options``); a wrong combination is a 422."""
    from ..engines.returns_intake import import_options
    try:
        return import_options({"source_mode": source_mode or "standard", "logistics_group": logistics_group or "mixed",
                               "logistics_confirmed": logistics_confirmed, "include_excluded": include_excluded})
    except ValueError as e:
        svc.fail(str(e))


@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), kind: str = Form(...), channel: str = Form(...), shop: str = Form(...),
                         warehouse_id: int = Form(...), mapping: str = Form(""), source_mode: str = Form("standard"),
                         logistics_group: str = Form("mixed"), logistics_confirmed: bool = Form(False), include_excluded: bool = Form(False),
                         ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    data = await _upload(file)
    out = sources.preview(db, ctx.workspace_id, data, file.filename or "", kind, channel, shop, warehouse_id, _mapping(mapping),
                          _options(source_mode, logistics_group, logistics_confirmed, include_excluded))
    db.rollback()  # a preview never writes
    return out


@router.post("/import/commit")
async def import_commit(file: UploadFile = File(...), kind: str = Form(...), channel: str = Form(...), shop: str = Form(...),
                        warehouse_id: int = Form(...), mapping: str = Form(""), fingerprint: str = Form(""), source_mode: str = Form("standard"),
                        logistics_group: str = Form("mixed"), logistics_confirmed: bool = Form(False), include_excluded: bool = Form(False),
                        ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    data = await _upload(file)
    return sources.commit(db, ctx, data, file.filename or "", kind, channel, shop, warehouse_id, _mapping(mapping), fingerprint or None,
                          _options(source_mode, logistics_group, logistics_confirmed, include_excluded))


@router.get("/import/history")
def import_history(ctx: Ctx = Depends(office_ctx), db: Session = Depends(get_db)):
    return sources.history(db, ctx.workspace_id)


@router.get("/import/history/{import_id}/changes")
def import_changes(import_id: uuid.UUID, ctx: Ctx = Depends(office_ctx), db: Session = Depends(get_db)):
    return sources.import_changes(db, ctx.workspace_id, import_id)


class OrdersImportIn(BaseModel):
    date_from: str
    date_to: str
    channels: list[str] = Field(default_factory=list)
    include_cancelled: bool = False
    warehouse_id: int | None = None
    keys: list[str] | None = None  # when set, only these groups (preview "key") are created


def _derive(db: Session, ctx: Ctx, body: OrdersImportIn) -> list[dict]:
    a, b = _period(body.date_from, body.date_to)
    return returns_orders.derive_expected(db, ctx.workspace_id, a, b, channels=body.channels or None, include_cancelled=body.include_cancelled)


@router.get("/import/orders/preview")
def import_orders_preview(date_from: str, date_to: str, channels: str = "", include_cancelled: bool = False, ctx: Ctx = Depends(manage_ctx),
                          db: Session = Depends(get_db)):
    body = OrdersImportIn(date_from=date_from, date_to=date_to, channels=[c for c in channels.split(",") if c], include_cancelled=include_cancelled)
    plan = sources.plan_orders(db, ctx.workspace_id, _derive(db, ctx, body))
    return {"total_orders": len(plan), "new_cases": sum(p["outcome"] == "new" for p in plan),
            "existing_cases": sum(p["outcome"] == "exists" for p in plan), "groups": plan[:500],
            "notes": ["Nguồn phụ: hồ sơ tạo từ đơn hàng ở trạng thái “Cần xác minh” vì đơn Hoàn tiền có thể không phải trả hàng.",
                      "Khi nhập file hoàn của sàn, hồ sơ tạo từ đơn (chưa nhận, chưa kiểm) được thay bằng hồ sơ theo mã yêu cầu của sàn."]}


@router.post("/import/orders/commit")
def import_orders_commit(body: OrdersImportIn, ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    groups = _derive(db, ctx, body)
    if body.keys is not None:
        keep = set(body.keys)
        groups = [g for g in groups if g["key"] in keep]
    if not groups:
        svc.fail("Không có đơn hoàn / hủy nào để tạo hồ sơ.")
    result = sources.commit_orders(db, ctx, groups, body.warehouse_id)
    audit(db, ctx, "returns.import_orders", "return_case", "", {"from": body.date_from, "to": body.date_to, "created": result["created"]})
    db.commit()
    return result


# ============================================================ reports

@router.get("/reports/overview")
def reports_overview(date_from: str, date_to: str, ctx: Ctx = Depends(office_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return returns_reports.overview(db, ctx.workspace_id, a, b)


@router.get("/reports/operations")
def reports_operations(filters: dict = Depends(case_filters), ctx: Ctx = Depends(office_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    return returns_reports.operations(db, ctx, filters)


@router.get("/reports/needs-check.xlsx")
def export_needs_check(filters: dict = Depends(case_filters), ctx: Ctx = Depends(manage_ctx), db: Session = Depends(get_db)):
    data = returns_reports.export_needs_check(db, ctx, filters)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="don-chua-nhan-{svc.today_local().isoformat()}.xlsx"'})


@router.get("/reconcile")
def reconcile(date_from: str, date_to: str, include_cancelled_orders: bool = False, ctx: Ctx = Depends(office_ctx),
              db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return returns_reports.reconcile(db, ctx, a, b, include_cancelled_orders)


@router.get("/summary")
def summary(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    """Counters for the module screens (current state, independent of the period)."""
    counts = svc.state_counts(db, ctx)
    waiting_check, _ = svc.list_cases(db, ctx, {"state": "waiting_inspection"}, limit=1)
    waiting_receipts = receipts_svc.ledger(db, ctx, match_state="waiting", limit=1)["total"]
    return {"counts": counts, "open": sum(v for k, v in counts.items() if k not in ("closed", "not_required")),
            "waiting_inspection": waiting_check, "waiting_receipts": waiting_receipts,
            "needs_check": sum(counts[s] for s in facts.NEEDS_CHECK_STATES)}
