"""HTTP API of the returns module (Hàng hoàn / Reverse Operations). Mounted under /api/returns.

Roles: owner / admin / manager / warehouse operate; accountant reads; viewer has no access. Configuration (conditions, reasons) is
manager+ only. Every case mutation carries the case ``version`` (409 on conflict) and writes a ReturnEvent + audit row.
"""
from __future__ import annotations

import re
import uuid
from datetime import date as date_cls

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx, role_ctx
from ..engines import returns as eng
from ..engines import returns_import as imp
from ..engines.returns_import import clean_code
from ..models_returns import DISPOSITIONS, REASON_SIDES, ReturnCase, ReturnCondition, ReturnEvent, ReturnReason
from ..services import returns as svc
from ..services import returns_orders, returns_reports, sheets
from .pnl import _period

router = APIRouter(prefix="/returns", tags=["returns"])

read_ctx = module_ctx("returns")
write_ctx = module_ctx("returns", write=True)
config_ctx = role_ctx(*m.MASTER_WRITE_ROLES)
_CODE = re.compile(r"^[a-z0-9_]{2,40}$")


def _out(db: Session, c: ReturnCase) -> dict:
    return svc.full_case(db, c)


def _op(db: Session, ctx: Ctx, case_id: uuid.UUID, version: int | None, fn) -> dict:
    """Lock the case, check the version, run ``fn(case)``, commit and return the refreshed case."""
    c = svc.get_case(db, ctx, case_id, lock=True)
    svc.check_version(db, c, version)
    fn(c)
    db.commit()
    return _out(db, c)


# ============================================================ configuration (Cấu hình tình trạng)

class ConditionIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    label: str = Field(min_length=1, max_length=120)
    restockable: bool = False
    default_disposition: str = "pending"
    active: bool = True
    sort_order: int = 0
    version: int | None = None


class ReasonIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    label: str = Field(min_length=1, max_length=160)
    side: str = "customer"
    active: bool = True
    sort_order: int = 0
    version: int | None = None


def _validate_condition(b: ConditionIn) -> str:
    code = b.code.strip().lower()
    errs = []
    if not _CODE.match(code):
        errs.append("Mã chỉ gồm chữ thường không dấu, số và dấu gạch dưới (2–40 ký tự).")
    if not b.label.strip():
        errs.append("Tên tình trạng không được để trống.")
    if b.default_disposition not in DISPOSITIONS:
        errs.append(f"Hướng xử lý mặc định phải là một trong: {', '.join(DISPOSITIONS)}.")
    if b.default_disposition == "restock" and not b.restockable:
        errs.append("Tình trạng không được nhập lại kho thì không thể có hướng xử lý mặc định là “Nhập lại kho”.")
    if errs:
        svc.fail("Cấu hình tình trạng không hợp lệ.", errs)
    return code


def _validate_reason(b: ReasonIn) -> str:
    code = b.code.strip().lower()
    errs = []
    if not _CODE.match(code):
        errs.append("Mã chỉ gồm chữ thường không dấu, số và dấu gạch dưới (2–40 ký tự).")
    if b.side not in REASON_SIDES:
        errs.append(f"Bên chịu trách nhiệm phải là một trong: {', '.join(REASON_SIDES)}.")
    if not b.label.strip():
        errs.append("Tên lý do không được để trống.")
    if errs:
        svc.fail("Cấu hình lý do không hợp lệ.", errs)
    return code


@router.get("/config")
def get_config(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    db.commit()
    conds = db.scalars(select(ReturnCondition).where(ReturnCondition.workspace_id == ctx.workspace_id).order_by(ReturnCondition.sort_order, ReturnCondition.id))
    reasons = db.scalars(select(ReturnReason).where(ReturnReason.workspace_id == ctx.workspace_id).order_by(ReturnReason.sort_order, ReturnReason.id))
    return {"conditions": [svc.condition_dict(c) for c in conds], "reasons": [svc.reason_dict(r) for r in reasons],
            "dispositions": [{"value": k, "label": v} for k, v in eng.DISPOSITION_LABEL.items()], "sides": list(REASON_SIDES)}


@router.post("/config/conditions", status_code=201)
def create_condition(body: ConditionIn, ctx: Ctx = Depends(config_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    code = _validate_condition(body)
    if db.scalar(select(ReturnCondition.id).where(ReturnCondition.workspace_id == ctx.workspace_id, ReturnCondition.code == code)):
        raise HTTPException(409, f"Mã tình trạng “{code}” đã tồn tại.")
    c = ReturnCondition(workspace_id=ctx.workspace_id, code=code, label=body.label.strip(), restockable=body.restockable,
                        default_disposition=body.default_disposition, active=body.active, sort_order=body.sort_order, version=1)
    db.add(c)
    db.flush()
    audit(db, ctx, "returns.condition_create", "return_condition", str(c.id), {"code": code})
    db.commit()
    return svc.condition_dict(c)


@router.put("/config/conditions/{cid}")
def update_condition(cid: int, body: ConditionIn, ctx: Ctx = Depends(config_ctx), db: Session = Depends(get_db)):
    c = db.get(ReturnCondition, cid)
    if not c or c.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy tình trạng.")
    if body.version != c.version:
        raise HTTPException(409, {"message": "Tình trạng vừa được người khác cập nhật. Hãy tải lại.", "current": svc.condition_dict(c)})
    code = _validate_condition(body)
    if code != c.code and db.scalar(select(ReturnCondition.id).where(ReturnCondition.workspace_id == ctx.workspace_id, ReturnCondition.code == code)):
        raise HTTPException(409, f"Mã tình trạng “{code}” đã tồn tại.")
    c.code, c.label, c.restockable, c.default_disposition = code, body.label.strip(), body.restockable, body.default_disposition
    c.active, c.sort_order, c.version = body.active, body.sort_order, c.version + 1
    audit(db, ctx, "returns.condition_update", "return_condition", str(c.id), {"code": code, "active": c.active, "restockable": c.restockable})
    db.commit()
    return svc.condition_dict(c)


@router.post("/config/reasons", status_code=201)
def create_reason(body: ReasonIn, ctx: Ctx = Depends(config_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    code = _validate_reason(body)
    if db.scalar(select(ReturnReason.id).where(ReturnReason.workspace_id == ctx.workspace_id, ReturnReason.code == code)):
        raise HTTPException(409, f"Mã lý do “{code}” đã tồn tại.")
    r = ReturnReason(workspace_id=ctx.workspace_id, code=code, label=body.label.strip(), side=body.side, active=body.active,
                     sort_order=body.sort_order, version=1)
    db.add(r)
    db.flush()
    audit(db, ctx, "returns.reason_create", "return_reason", str(r.id), {"code": code})
    db.commit()
    return svc.reason_dict(r)


@router.put("/config/reasons/{rid}")
def update_reason(rid: int, body: ReasonIn, ctx: Ctx = Depends(config_ctx), db: Session = Depends(get_db)):
    r = db.get(ReturnReason, rid)
    if not r or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy lý do.")
    if body.version != r.version:
        raise HTTPException(409, {"message": "Lý do vừa được người khác cập nhật. Hãy tải lại.", "current": svc.reason_dict(r)})
    code = _validate_reason(body)
    if code != r.code and db.scalar(select(ReturnReason.id).where(ReturnReason.workspace_id == ctx.workspace_id, ReturnReason.code == code)):
        raise HTTPException(409, f"Mã lý do “{code}” đã tồn tại.")
    r.code, r.label, r.side, r.active, r.sort_order, r.version = code, body.label.strip(), body.side, body.active, body.sort_order, r.version + 1
    audit(db, ctx, "returns.reason_update", "return_reason", str(r.id), {"code": code, "active": r.active})
    db.commit()
    return svc.reason_dict(r)


# ============================================================ cases

class CaseItemIn(BaseModel):
    product_code: str = Field(min_length=1, max_length=100)
    variation: str = Field(default="", max_length=300)
    qty_expected: int = Field(default=1, ge=0, le=100000)


class CaseIn(BaseModel):
    tracking_code: str = Field(default="", max_length=80)
    order_channel: str = Field(default="", max_length=20)
    order_number: str = Field(default="", max_length=80)
    carrier: str = Field(default="", max_length=120)
    warehouse_id: int | None = None
    reason_id: int | None = None
    return_date: date_cls | None = None
    note: str = ""
    items: list[CaseItemIn] = Field(default_factory=list)


class CaseUpdate(BaseModel):
    version: int | None = None
    tracking_code: str | None = None
    order_channel: str | None = None
    order_number: str | None = None
    carrier: str | None = None
    warehouse_id: int | None = None
    reason_id: int | None = None
    reason_text: str | None = None
    return_date: date_cls | None = None
    note: str | None = None


class VersionIn(BaseModel):
    version: int | None = None


class NoteIn(BaseModel):
    version: int | None = None
    note: str = ""


class ReceiveIn(BaseModel):
    version: int | None = None
    warehouse_id: int | None = None


@router.get("/cases")
def list_cases(status: str | None = None, q: str | None = None, source: str | None = None, channel: str | None = None, carrier: str | None = None,
               date_from: str | None = None, date_to: str | None = None, unmatched: bool | None = None, claim_status: str | None = None,
               order: str = Query("recent", pattern="^(recent|oldest|oldest_received)$"), limit: int = Query(100, ge=1, le=500),
               offset: int = Query(0, ge=0), ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    if date_from and date_to:
        _period(date_from, date_to)
    svc.ensure_defaults(db, ctx.workspace_id)
    total, rows = svc.list_cases(db, ctx.workspace_id, status=status, q=q, source=source, channel=channel, carrier=carrier, date_from=date_from,
                                 date_to=date_to, unmatched=unmatched, claim_status=claim_status, limit=limit, offset=offset, order=order)
    conds, reasons = svc.conditions_map(db, ctx.workspace_id), svc.reasons_map(db, ctx.workspace_id)
    return {"total": total, "items": [svc.case_dict(c, conds, reasons) for c in rows], "counts": svc.status_counts(db, ctx.workspace_id)}


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    tracking, order = clean_code(body.tracking_code), clean_code(body.order_number)
    if not tracking and not order:
        svc.fail("Cần nhập mã vận đơn hoặc mã đơn hàng.")
    channel = imp.normalize_channel(body.order_channel)
    ex = svc.find_existing(db, ctx.workspace_id, tracking, order, channel)
    if ex:
        raise HTTPException(409, {"message": f"Đã có hồ sơ hoàn {ex.number} cho mã này.", "current": svc.full_case(db, ex)})
    svc.check_warehouse(db, ctx.workspace_id, body.warehouse_id)
    svc.check_reason(db, ctx.workspace_id, body.reason_id)
    seen = set()
    for it in body.items:
        k = (it.product_code.strip().upper(), it.variation.strip().upper())
        if k in seen:
            svc.fail(f"Dòng {it.product_code} bị lặp trong hồ sơ.")
        seen.add(k)
    c = svc.new_case(db, ctx, tracking=tracking, order=order, channel=channel, carrier=body.carrier.strip(), warehouse_id=body.warehouse_id,
                     reason_id=body.reason_id, return_date=body.return_date, note=body.note,
                     items=[{"product_code": i.product_code, "variation": i.variation.strip(), "qty": i.qty_expected} for i in body.items])
    db.flush()
    svc.log(db, ctx, c, "create", "Tạo hồ sơ hoàn thủ công.", {"source": "manual", "items": len(body.items)})
    db.commit()
    return _out(db, c)


@router.get("/cases/{case_id}")
def get_case(case_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return _out(db, svc.get_case(db, ctx, case_id))


@router.put("/cases/{case_id}")
def update_case(case_id: uuid.UUID, body: CaseUpdate, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    fields = body.model_dump(exclude_unset=True)
    fields.pop("version", None)
    if "return_date" in fields and fields["return_date"]:
        fields["return_date"] = fields["return_date"].isoformat()
    if "order_channel" in fields and fields["order_channel"] is not None:
        fields["order_channel"] = imp.normalize_channel(fields["order_channel"])
    if "order_number" in fields and fields["order_number"] is not None:
        fields["order_number"] = clean_code(fields["order_number"])

    def run(c):
        trk = fields.get("tracking_code")
        if trk is not None and clean_code(trk) and clean_code(trk) != c.tracking_code:
            other = svc.find_existing(db, ctx.workspace_id, clean_code(trk), "")
            if other and other.id != c.id:
                raise HTTPException(409, f"Mã vận đơn đã thuộc hồ sơ {other.number}.")
        svc.update_header(db, ctx, c, fields)
    return _op(db, ctx, case_id, body.version, run)


@router.post("/cases/{case_id}/receive")
def receive_case(case_id: uuid.UUID, body: ReceiveIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.receive_manual(db, ctx, c, body.warehouse_id))


@router.post("/cases/{case_id}/cancel")
def cancel_case(case_id: uuid.UUID, body: NoteIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.cancel_case(db, ctx, c, body.note))


@router.post("/cases/{case_id}/resolve")
def resolve_case(case_id: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.resolve_case(db, ctx, c))


@router.post("/cases/{case_id}/close")
def close_case(case_id: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.close_case(db, ctx, c))


@router.post("/cases/{case_id}/reopen")
def reopen_case(case_id: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.reopen_case(db, ctx, c))


@router.post("/cases/{case_id}/items", status_code=201)
def add_item(case_id: uuid.UUID, body: CaseItemIn, version: int | None = Query(None), ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, version, lambda c: svc.add_item(db, ctx, c, body.product_code, body.variation, body.qty_expected))


@router.delete("/cases/{case_id}/items/{item_id}")
def remove_item(case_id: uuid.UUID, item_id: int, version: int | None = Query(None), ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, version, lambda c: svc.remove_item(db, ctx, c, item_id))


# ------------------------------------------------------------ inspection (Trạm kiểm đếm)

class InspectItemIn(BaseModel):
    id: int
    qty_received: int
    qty_good: int
    qty_damaged: int
    qty_missing: int
    condition_id: int | None = None
    note: str | None = None


class InspectIn(BaseModel):
    version: int | None = None
    items: list[InspectItemIn] = Field(default_factory=list)
    note: str | None = None
    reason_id: int | None = None
    set_reason: bool = False


@router.get("/inspection/queue")
def inspection_queue(q: str | None = None, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    """Cases waiting at the bench (received / inspecting), oldest first."""
    svc.ensure_defaults(db, ctx.workspace_id)
    _, rows = svc.list_cases(db, ctx.workspace_id, status="received,inspecting", q=q, limit=200, order="oldest_received")
    conds, reasons = svc.conditions_map(db, ctx.workspace_id), svc.reasons_map(db, ctx.workspace_id)
    return {"items": [svc.case_dict(c, conds, reasons) for c in rows]}


@router.put("/cases/{case_id}/inspection")
def save_inspection(case_id: uuid.UUID, body: InspectIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.save_inspection(
        db, ctx, c, [i.model_dump() for i in body.items], note=body.note, reason_id=body.reason_id, set_reason=body.set_reason))


@router.post("/cases/{case_id}/inspection/complete")
def complete_inspection(case_id: uuid.UUID, body: InspectIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    def run(c):
        if body.items or body.note is not None or body.set_reason:
            svc.save_inspection(db, ctx, c, [i.model_dump() for i in body.items], note=body.note, reason_id=body.reason_id, set_reason=body.set_reason)
        svc.complete_inspection(db, ctx, c)
    return _op(db, ctx, case_id, body.version, run)


@router.post("/cases/{case_id}/inspection/reopen")
def reopen_inspection(case_id: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.reopen_inspection(db, ctx, c))


# ------------------------------------------------------------ aftercare (Xử lý hậu mãi)

class DispositionItemIn(BaseModel):
    id: int
    disposition: str
    note: str | None = None


class DispositionsIn(BaseModel):
    version: int | None = None
    items: list[DispositionItemIn]


class RestockIn(BaseModel):
    version: int | None = None
    qty: int | None = None
    warehouse_id: int | None = None


class ClaimIn(BaseModel):
    version: int | None = None
    amount: int = 0
    note: str = ""
    evidence: str = ""


class ClaimDecisionIn(BaseModel):
    version: int | None = None
    decision: str
    note: str = ""


class ClaimPaidIn(BaseModel):
    version: int | None = None
    paid_amount: int | None = None


@router.put("/cases/{case_id}/dispositions")
def set_dispositions(case_id: uuid.UUID, body: DispositionsIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    bad = [i.disposition for i in body.items if i.disposition not in DISPOSITIONS or i.disposition == "pending"]
    if bad:
        svc.fail("Hướng xử lý không hợp lệ.", [f"“{b}” không phải hướng xử lý hợp lệ." for b in bad])
    return _op(db, ctx, case_id, body.version, lambda c: svc.set_dispositions(db, ctx, c, [i.model_dump() for i in body.items]))


@router.post("/cases/{case_id}/items/{item_id}/restock")
def restock(case_id: uuid.UUID, item_id: int, body: RestockIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    c = svc.get_case(db, ctx, case_id, lock=True)
    if body.version is not None:
        svc.check_version(db, c, body.version)
    res = svc.restock_item(db, ctx, c, item_id, body.qty, body.warehouse_id)
    db.commit()
    return {"restock": res, "case": _out(db, c)}


@router.post("/cases/{case_id}/claim")
def file_claim(case_id: uuid.UUID, body: ClaimIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.claim_file(db, ctx, c, body.amount, body.note, body.evidence))


@router.post("/cases/{case_id}/claim/decision")
def decide_claim(case_id: uuid.UUID, body: ClaimDecisionIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.claim_decide(db, ctx, c, body.decision, body.note))


@router.post("/cases/{case_id}/claim/paid")
def pay_claim(case_id: uuid.UUID, body: ClaimPaidIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return _op(db, ctx, case_id, body.version, lambda c: svc.claim_paid(db, ctx, c, body.paid_amount))


# ============================================================ receiving (Nhận kiện chưa kiểm)

class ScanIn(BaseModel):
    code: str = Field(min_length=1, max_length=120)
    warehouse_id: int | None = None
    carrier: str = Field(default="", max_length=120)


@router.post("/receiving/scan")
def scan(body: ScanIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    return svc.scan_receive(db, ctx, body.code, body.warehouse_id, body.carrier.strip())


@router.get("/receiving/pending")
def receiving_pending(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    """Received but not inspected parcels with their age, plus the number still expected."""
    svc.ensure_defaults(db, ctx.workspace_id)
    _, rows = svc.list_cases(db, ctx.workspace_id, status="received,inspecting", limit=500, order="oldest_received")
    conds, reasons = svc.conditions_map(db, ctx.workspace_id), svc.reasons_map(db, ctx.workspace_id)
    counts = svc.status_counts(db, ctx.workspace_id)
    return {"items": [svc.case_dict(c, conds, reasons) for c in rows], "expected_waiting": counts["expected"],
            "ageing": eng.ageing_buckets(svc.case_age_days(c) for c in rows)}


@router.get("/receiving/recent")
def receiving_recent(limit: int = Query(30, ge=1, le=200), ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    evs = list(db.scalars(select(ReturnEvent).where(ReturnEvent.workspace_id == ctx.workspace_id, ReturnEvent.action == "receive")
                          .order_by(ReturnEvent.id.desc()).limit(limit)))
    cases = {c.id: c for c in db.scalars(select(ReturnCase).where(ReturnCase.id.in_([e.case_id for e in evs])))} if evs else {}
    return [{"at": svc.iso(e.at), "result": e.data.get("result", ""), "code": e.data.get("code", ""), "message": e.message,
             "case_id": str(e.case_id), "number": cases[e.case_id].number if e.case_id in cases else ""} for e in evs]


# ============================================================ import (Nhập dữ liệu hoàn / hủy)

def _read_upload(data: bytes, filename: str, default_channel: str) -> dict:
    limit = get_settings().max_upload_bytes
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    try:
        book = sheets.read_workbook(data, filename)
    except sheets.SheetError as e:
        raise HTTPException(422, str(e))
    last = None
    for s in book:
        parsed = imp.parse_rows(s["rows"], default_channel=imp.normalize_channel(default_channel))
        if parsed["header_row"] >= 0:
            parsed["sheet"] = s["name"]
            return parsed
        last = parsed
    raise HTTPException(422, (last or {}).get("fatal") or "Không tìm thấy dòng tiêu đề hợp lệ.")


def _plan_summary(plan: list[dict]) -> dict:
    return {"new_cases": sum(1 for p in plan if p["outcome"] == "new"), "add_items_cases": sum(1 for p in plan if p["outcome"] == "add_items"),
            "existing_cases": sum(1 for p in plan if p["outcome"] == "exists"),
            "new_units": sum(i["qty"] for p in plan if p["outcome"] != "exists" for i in p["new_items"]),
            "new_items": sum(len(p["new_items"]) for p in plan if p["outcome"] != "exists")}


def _plan_rows(plan: list[dict], cap: int = 500) -> list[dict]:
    return [{"key": p["key"], "tracking_code": p["tracking_code"], "order_number": p["order_number"], "order_channel": p["order_channel"],
             "carrier": p["carrier"], "return_date": p["return_date"], "reason_text": p["reason_text"], "items": p["items"], "outcome": p["outcome"],
             "case_number": p["case_number"], "order_status": p.get("order_status")} for p in plan[:cap]]


@router.post("/import/file/preview")
async def import_file_preview(file: UploadFile = File(...), default_channel: str = Form(""), ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    data = await file.read()
    parsed = _read_upload(data, file.filename or "", default_channel)
    plan = svc.plan_groups(db, ctx.workspace_id, parsed["groups"])
    cols = {k: v for k, v in parsed["columns"].items()}
    warnings = []
    if "product" not in cols:
        warnings.append("Không thấy cột sản phẩm / SKU: hồ sơ được tạo không có dòng hàng, bàn kiểm sẽ nhập tay.")
    if "qty" not in cols:
        warnings.append("Không thấy cột số lượng: mỗi dòng tính 1 sản phẩm.")
    if parsed["duplicate_rows"]:
        warnings.append(f"{parsed['duplicate_rows']} dòng trùng (cùng vận đơn/đơn + sản phẩm) trong file đã bị bỏ qua.")
    return {"filename": file.filename, "sheet": parsed["sheet"], "header_row": parsed["header_row"] + 1, "columns": cols, "rows": parsed["rows"],
            "errors": parsed["errors"][:200], "error_count": len(parsed["errors"]), "duplicate_rows": parsed["duplicate_rows"], "warnings": warnings,
            "summary": _plan_summary(plan), "groups": _plan_rows(plan), "source": "Từ file đã nhập (chưa có kết nối API sàn / ĐVVC)."}


@router.post("/import/file/commit")
async def import_file_commit(file: UploadFile = File(...), default_channel: str = Form(""), ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    data = await file.read()
    parsed = _read_upload(data, file.filename or "", default_channel)
    if not parsed["groups"]:
        svc.fail("File không có dòng hợp lệ để nhập.", [e["message"] for e in parsed["errors"][:20]] or None)
    res = svc.commit_groups(db, ctx, parsed["groups"], "import")
    audit(db, ctx, "returns.import_file", "return_case", "", {"filename": file.filename, **{k: v for k, v in res.items() if k != "case_ids"}})
    db.commit()
    return {**res, "errors": len(parsed["errors"]), "duplicate_rows": parsed["duplicate_rows"]}


class OrdersImportIn(BaseModel):
    date_from: str
    date_to: str
    channels: list[str] = Field(default_factory=list)
    include_cancelled: bool = False
    keys: list[str] | None = None  # when set, only these groups (preview "key") are created


def _derive(db: Session, ctx: Ctx, body: OrdersImportIn) -> list[dict]:
    a, b = _period(body.date_from, body.date_to)
    return returns_orders.derive_expected(db, ctx.workspace_id, a, b, channels=body.channels or None, include_cancelled=body.include_cancelled)


@router.get("/import/orders/preview")
def import_orders_preview(date_from: str, date_to: str, channels: str = "", include_cancelled: bool = False, ctx: Ctx = Depends(write_ctx),
                          db: Session = Depends(get_db)):
    body = OrdersImportIn(date_from=date_from, date_to=date_to, channels=[c for c in channels.split(",") if c], include_cancelled=include_cancelled)
    groups = _derive(db, ctx, body)
    plan = svc.plan_groups(db, ctx.workspace_id, groups)
    return {"summary": _plan_summary(plan), "groups": _plan_rows(plan), "total_orders": len(groups),
            "source": "Từ module Đơn hàng (đơn TikTok/Shopee lấy từ file đã nhập, chưa có kết nối API sàn).",
            "notes": ["Đơn có trạng thái Hoàn/trả: số lượng lấy từ cột “Số lượng sản phẩm được hoàn trả” (Shopee) nếu có, nếu không là toàn bộ số lượng dòng.",
                      "Đơn TikTok không có mã vận đơn trong file quyết toán: kiện được khớp theo mã đơn hàng khi quét.",
                      "Đơn Đã hủy chỉ nên chọn khi hàng đã được giao đi và quay về kho."]}


@router.post("/import/orders/commit")
def import_orders_commit(body: OrdersImportIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    groups = _derive(db, ctx, body)
    if body.keys is not None:
        keep = set(body.keys)
        groups = [g for g in groups if g["key"] in keep]
    if not groups:
        svc.fail("Không có đơn hoàn / hủy nào để tạo hồ sơ.")
    res = svc.commit_groups(db, ctx, groups, "orders")
    audit(db, ctx, "returns.import_orders", "return_case", "", {"from": body.date_from, "to": body.date_to,
                                                                **{k: v for k, v in res.items() if k != "case_ids"}})
    db.commit()
    return res


# ============================================================ reports & reconcile

@router.get("/reports/overview")
def reports_overview(date_from: str, date_to: str, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    out = returns_reports.overview(db, ctx.workspace_id, a, b)
    db.commit()
    return out


@router.get("/reconcile")
def reconcile(date_from: str, date_to: str, overdue_days: int = Query(7, ge=0, le=120), include_cancelled_orders: bool = False,
              ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    out = returns_reports.reconcile(db, ctx.workspace_id, a, b, overdue_days, include_cancelled_orders)
    db.commit()
    return out


@router.get("/summary")
def summary(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    """Counters for the module menu / dashboards (current state, independent of the period)."""
    counts = svc.status_counts(db, ctx.workspace_id)
    open_claims = db.scalar(select(func.coalesce(func.sum(ReturnCase.claim_amount), 0)).where(
        ReturnCase.workspace_id == ctx.workspace_id, ReturnCase.claim_status.in_(("filed", "approved")))) or 0
    return {"counts": counts, "open": sum(counts[s] for s in eng.OPEN_STATUSES), "uninspected": counts["received"] + counts["inspecting"],
            "awaiting_decision": counts["inspected"], "open_claims_value": int(open_claims)}
