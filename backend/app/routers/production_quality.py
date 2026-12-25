"""Production sub-router: the standard gate of orders (bindings, confirmation, delivery schedule, closing), approved
baseline exceptions, 03 quality (sources and inspection lots) and 04 defect cases."""
from __future__ import annotations

import json
import uuid
from datetime import date as date_cls, datetime

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx
from ..models_production import IncomingDraft, InspectionImage, JsonSource
from ..services import production as svc
from ..services import production_base as base
from ..services import production_defects as defects
from ..services import production_incoming as incoming
from ..services import production_handover as handovers
from ..services import production_ledger as ledgers
from ..services import production_orders as ords
from ..services import production_qc as qc
from ..services import production_samples as samples
from ..services import production_settings as prd_settings
from ..services import production_standards as standards
from .production_deps import file_bytes, need, read

router = APIRouter()
can_order_or_approve = need("order_edit", "order_approve")
can_approve_order = need("order_approve")


def _locked(db: Session, ctx: Ctx, oid: uuid.UUID, version: int):
    o = ords.get_order(db, ctx.workspace_id, oid, for_update=True)
    ords._check_version(o, version)
    return o


def _detail(db: Session, ctx: Ctx, oid: uuid.UUID) -> dict:
    db.commit()
    return ords.order_detail(db, ords.get_order(db, ctx.workspace_id, oid, for_update=True))


class ConfirmOrderIn(BaseModel):
    version: int
    reason: str = ""
    status: str = "Đã xác nhận"
    allow_missing: StrictBool = False


class SkuIn(BaseModel):
    sku: str = Field(max_length=100)
    color: str = Field(max_length=200)
    size: str = Field(max_length=10)


class CheckLinesIn(BaseModel):
    lines: list[SkuIn] = Field(min_length=1, max_length=2000)


class BindingIn(BaseModel):
    line_id: int
    sample_version_id: uuid.UUID | None = None


class BindingsIn(BaseModel):
    version: int
    bindings: list[BindingIn] = Field(min_length=1, max_length=2000)
    reason: str = ""


class BatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    qty: StrictInt
    due: str
    owner: str = ""


class LinePlanIn(BaseModel):
    line_id: int
    batches: list[BatchIn] = Field(max_length=50)


class ScheduleIn(BaseModel):
    version: int
    lines: list[LinePlanIn] = Field(min_length=1, max_length=2000)
    reason: str = ""


class CloseIn(BaseModel):
    version: int
    reason: str
    accept_shortage: StrictBool = False
    accept_excess: StrictBool = False
    accept_unassessed: StrictBool = False


class ReopenIn(BaseModel):
    version: int
    reason: str


@router.get("/standards")
def standard_versions(sku: str = "", color: str = "", size: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    """Locked sample versions, optionally those covering one SKU."""
    labels = samples.labels(db, ctx.workspace_id)
    found = standards.eligible(labels, sku, color, size) if sku else sorted(labels.items(), key=lambda x: (x[1]["sample_code"], -x[1]["seq"]))
    return [{"version_id": str(vid), "label": v["label"], "effective": v["effective"], "hash": v["hash"],
             "product_code": v["snapshot"]["product_code"], "scope": v["snapshot"]["scope"]} for vid, v in found]


@router.post("/orders/standards-check")
def standards_check(body: CheckLinesIn, ctx: Ctx = Depends(can_approve_order), db: Session = Depends(get_db)):
    """Which lines of an order being typed have no single locked sample. Reads only."""
    return {"lines": standards.check_lines(db, ctx.workspace_id, [x.model_dump() for x in body.lines])}


@router.get("/orders/{oid}/standards")
def order_standards(oid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    o = ords.get_order(db, ctx.workspace_id, oid)
    labels = samples.labels(db, ctx.workspace_id)
    rows = ledgers.binding_rows(db, ctx.workspace_id, o.id)
    lines = []
    for ln in o.lines:
        vid, how, problem = standards.resolve(labels, rows, o.id, ln)
        chosen = ledgers.valid_binding(rows, o.id, ln.id, ln.variant_id)
        lines.append({"line_id": ln.id, "sku": ln.product_code, "color": ln.color, "size": ln.size, "qty": ln.qty,
                      "chosen": str(chosen.sample_version_id) if chosen else None, "resolved": str(vid) if vid else None,
                      "resolved_label": labels[vid]["label"] if vid else "", "how": how, "problem": problem,
                      "options": [{"version_id": str(i), "label": v["label"], "effective": v["effective"]}
                                  for i, v in standards.eligible(labels, ln.product_code, ln.color, ln.size)]})
    return {"order_id": str(o.id), "version": o.version, "lines": lines,
            "ready": all(not x["problem"] for x in lines)}


@router.post("/orders/{oid}/confirm")
def confirm_order(oid: uuid.UUID, body: ConfirmOrderIn, ctx: Ctx = Depends(can_approve_order), db: Session = Depends(get_db)):
    o = _locked(db, ctx, oid, body.version)
    before = ords.order_state(o)
    standards.confirm(db, ctx, o, body.reason, body.status, body.allow_missing)
    o.status, o.version = body.status, o.version + 1
    db.flush()
    ords.add_revision(db, ctx, o, "confirm", body.reason.strip(), before, ords.order_state(o))
    return _detail(db, ctx, oid)


@router.put("/orders/{oid}/bindings")
def put_bindings(oid: uuid.UUID, body: BindingsIn, ctx: Ctx = Depends(can_order_or_approve), db: Session = Depends(get_db)):
    o = _locked(db, ctx, oid, body.version)
    ords._check_active(o)
    standards.check_not_closed(db, o)
    standards.set_bindings(db, ctx, o, [b.model_dump() for b in body.bindings], body.reason)
    return _detail(db, ctx, oid)


@router.put("/orders/{oid}/schedule")
def put_schedule(oid: uuid.UUID, body: ScheduleIn, ctx: Ctx = Depends(can_order_or_approve), db: Session = Depends(get_db)):
    o = _locked(db, ctx, oid, body.version)
    standards.set_schedule(db, ctx, o, [x.model_dump() for x in body.lines], body.reason)
    return _detail(db, ctx, oid)


@router.get("/orders/{oid}/closing-check")
def closing_check(oid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return standards.closing_check(db, ords.get_order(db, ctx.workspace_id, oid))


@router.post("/orders/{oid}/close")
def close_order(oid: uuid.UUID, body: CloseIn, ctx: Ctx = Depends(can_approve_order), db: Session = Depends(get_db)):
    o = _locked(db, ctx, oid, body.version)
    before = ords.order_state(o)
    standards.close(db, ctx, o, body.reason, body.model_dump())
    o.version += 1
    db.flush()
    ords.add_revision(db, ctx, o, "close", body.reason.strip(), before, ords.order_state(o))
    return _detail(db, ctx, oid)


@router.post("/orders/{oid}/reopen-closure")
def reopen_closure(oid: uuid.UUID, body: ReopenIn, ctx: Ctx = Depends(can_approve_order), db: Session = Depends(get_db)):
    o = _locked(db, ctx, oid, body.version)
    standards.reopen_closure(db, ctx, o, body.reason)
    o.version += 1
    db.flush()
    ords.add_revision(db, ctx, o, "reopen_closure", body.reason.strip())
    return _detail(db, ctx, oid)


# ---------------------------------------------------------------- approved baseline for goods without a standard

class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: uuid.UUID | None = None
    receipt_line_id: int | None = None
    unmatched_id: uuid.UUID | None = None


class MappedIn(BaseModel):
    sku: str
    color: str


class CriterionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=40)
    text: str = Field(max_length=1000)
    category: str = ""
    required: StrictBool = True


class BaselineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    reason: str
    sources: list[SourceRef] = Field(min_length=1, max_length=500)
    sample_version_id: uuid.UUID | None = None
    mapped: MappedIn | None = None
    checklist: list[CriterionIn] = Field(default_factory=list, max_length=100)


@router.post("/baselines", status_code=201)
async def approve_baseline(data: str = Form(...), files: list[UploadFile] | None = File(None),
                           ctx: Ctx = Depends(need("qc_approve")), db: Session = Depends(get_db)):
    try:
        body = BaselineIn.model_validate(json.loads(data))
    except (json.JSONDecodeError, ValidationError) as e:
        svc.bad("Dữ liệu duyệt chuẩn không hợp lệ.", [str(e)[:500]])
    payload = [(f.filename or "tep", await file_bytes(f)) for f in (files or [])[:5]]
    result = standards.approve_baseline(db, ctx, body.model_dump(), payload)
    db.commit()
    return result


# ---------------------------------------------------------------- 03 quality: physical sources and inspection lots

class CriterionCodeIn(BaseModel):
    code: str
    name: str
    active: StrictBool = True


class CriteriaIn(BaseModel):
    version: int
    severities: list[str]
    defect_codes: list[CriterionCodeIn] = Field(max_length=200)


class DispositionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: str
    qty: StrictInt
    defect_codes: list[str] = Field(default_factory=list, max_length=20)
    severity: str = ""
    note: str = Field(default="", max_length=1000)


class QcLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    checked_qty: StrictInt
    dispositions: list[DispositionIn] = Field(default_factory=list, max_length=50)


class OverrideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = ""
    evidence_id: str = ""


class MeasureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sample_no: StrictInt
    code: str
    size: str
    value: str
    unit: str
    override: OverrideIn | None = None


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    result: str
    note: str = Field(default="", max_length=1000)
    override: OverrideIn | None = None


class QcContentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[QcLineIn] = Field(default_factory=list, max_length=200)
    measurements: list[MeasureIn] = Field(default_factory=list, max_length=2000)
    checklist: list[AnswerIn] = Field(default_factory=list, max_length=100)
    note: str = Field(default="", max_length=3000)


class NewBatchIn(BaseModel):
    source_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    round: str = "first"
    case_id: uuid.UUID | None = None
    standard_hash: str | None = None


class SaveBatchIn(BaseModel):
    version: int
    standard_hash: str | None = None
    content: QcContentIn


class BatchActionIn(BaseModel):
    version: int
    reason: str = ""
    note: str = ""


class LotTotalIn(BaseModel):
    disposition: str
    qty: StrictInt
    defect_codes: list[str] = Field(default_factory=list)


class AllocatePreviewIn(BaseModel):
    source_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    totals: list[LotTotalIn] = Field(min_length=1, max_length=50)


@router.get("/qc-criteria")
def criteria(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return qc.get_criteria(db, ctx.workspace_id)


@router.put("/qc-criteria")
def put_criteria(body: CriteriaIn, ctx: Ctx = Depends(need("settings", "qc_approve")), db: Session = Depends(get_db)):
    res = qc.set_criteria(db, ctx, body.version, body.severities, [c.model_dump() for c in body.defect_codes])
    db.commit()
    return res


@router.get("/sources")
def sources(state: str = "pending", supplier: str = "", sku: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return qc.list_sources(db, ctx.workspace_id, state, supplier, sku)


@router.post("/qc-batches/allocate-preview")
def allocate_preview(body: AllocatePreviewIn, ctx: Ctx = Depends(need("qc_record", "qc_approve")), db: Session = Depends(get_db)):
    return qc.allocate_preview(db, ctx.workspace_id, body.source_ids, [t.model_dump() for t in body.totals])


@router.get("/qc-batches")
def batches(state: str = "", supplier: str = "", sku: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return qc.list_batches(db, ctx.workspace_id, state, supplier, sku)


def _batch(db: Session, ctx: Ctx, batch_id: uuid.UUID) -> dict:
    db.commit()
    return qc.batch_detail(db, ctx.workspace_id, batch_id)


@router.post("/qc-batches", status_code=201)
def new_batch(body: NewBatchIn, ctx: Ctx = Depends(need("qc_record")), db: Session = Depends(get_db)):
    b = qc.create_batch(db, ctx, body.source_ids, body.round, body.case_id, body.standard_hash)
    return _batch(db, ctx, b.id)


@router.get("/qc-batches/{batch_id}")
def batch(batch_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return qc.batch_detail(db, ctx.workspace_id, batch_id)


@router.put("/qc-batches/{batch_id}")
def save_batch(batch_id: uuid.UUID, body: SaveBatchIn, ctx: Ctx = Depends(need("qc_record")), db: Session = Depends(get_db)):
    qc.save_batch(db, ctx, batch_id, body.version, body.content.model_dump(), body.standard_hash)
    return _batch(db, ctx, batch_id)


@router.post("/qc-batches/{batch_id}/files", status_code=201)
async def batch_files(batch_id: uuid.UUID, files: list[UploadFile] = File(...), version: int = Form(...), kind: str = Form(...),
                      note: str = Form(""), ctx: Ctx = Depends(need("qc_record")), db: Session = Depends(get_db)):
    payload = [(f.filename or "tep", await file_bytes(f)) for f in files[:5]]
    qc.add_files(db, ctx, batch_id, version, payload, kind, note)
    return _batch(db, ctx, batch_id)


@router.post("/qc-batches/{batch_id}/submit")
def submit_batch(batch_id: uuid.UUID, body: BatchActionIn, idempotency_key: str = Header(default=""),
                 ctx: Ctx = Depends(need("qc_record")), db: Session = Depends(get_db)):
    result, replayed = base.idempotent(db, ctx, f"qc-submit:{batch_id}", idempotency_key, body.model_dump(),
                                       lambda: qc.submit(db, ctx, batch_id, body.version))
    db.commit()
    return {**result, "replayed": replayed}


@router.post("/qc-batches/{batch_id}/approve")
def approve_batch(batch_id: uuid.UUID, body: BatchActionIn, idempotency_key: str = Header(default=""),
                  ctx: Ctx = Depends(need("qc_approve")), db: Session = Depends(get_db)):
    result, replayed = base.idempotent(db, ctx, f"qc-approve:{batch_id}", idempotency_key, body.model_dump(),
                                       lambda: qc.approve(db, ctx, batch_id, body.version, body.note))
    db.commit()
    return {**result, "replayed": replayed}


@router.post("/qc-batches/{batch_id}/send-back")
def send_back(batch_id: uuid.UUID, body: BatchActionIn, ctx: Ctx = Depends(need("qc_approve")), db: Session = Depends(get_db)):
    qc.send_back(db, ctx, batch_id, body.version, body.reason)
    return _batch(db, ctx, batch_id)


@router.post("/qc-batches/{batch_id}/discard")
def discard_batch(batch_id: uuid.UUID, body: BatchActionIn, ctx: Ctx = Depends(need("qc_record", "qc_approve")),
                  db: Session = Depends(get_db)):
    qc.discard(db, ctx, batch_id, body.version, body.reason)
    db.commit()
    return {"discarded": True}


# ---------------------------------------------------------------- 04 defect cases

class CaseActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    version: int
    qty: StrictInt = 0
    reason: str = ""
    plan: str = ""
    bucket: str = ""
    location: str = Field(default="", max_length=200)
    assignee: str = Field(default="", max_length=200)
    document_ref: str = Field(default="", max_length=200)
    date: date_cls | None = None
    due_date: date_cls | None = None
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=40)
    executor_id: uuid.UUID | None = None  # send_repair / return_goods / scrap: the supplier partner who carries it out


class ReplacementPreviewIn(BaseModel):
    qty: StrictInt
    date: date_cls
    note: str = Field(default="", max_length=900)
    received_at: datetime | None = None


class ReplacementConfirmIn(BaseModel):
    preview_id: uuid.UUID


@router.get("/defect-cases")
def case_list(request: Request, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    f = dict(request.query_params)
    if f.get("min_age") and not f["min_age"].isdigit():
        svc.bad("Tuổi nợ phải là số ngày.")
    rows = defects.case_list(db, ctx.workspace_id, f)
    everything = rows if not f else defects.case_list(db, ctx.workspace_id, {})
    return {"items": rows, "open_units": sum(r["open"] for r in rows),
            "options": {k: sorted({r[k] for r in everything if r[k]}) for k in ("supplier", "sku", "color", "size", "standard", "assignee", "severity")}}


# ---------------------------------------------------------------- test data for QC

@router.post("/qc-demo", status_code=201)
def qc_demo(request: Request, ctx: Ctx = Depends(need("settings")), db: Session = Depends(get_db)):
    """Adds a small labelled scenario (goods with a standard, goods without) by calling this API again as the same person."""
    from fastapi.testclient import TestClient

    from ..services.production_qc_demo import run

    headers = {k: v for k, v in request.headers.items() if k.lower() in ("authorization", "x-workspace-id")}
    client = TestClient(request.app, base_url="http://internal")  # no lifespan: the app is already running

    def call(method: str, url: str, extra_headers: dict | None = None, **kw):
        res = client.request(method, "/api/production" + url, headers={**headers, **(extra_headers or {})}, **kw)
        if res.status_code >= 400:
            raise RuntimeError(f"{method} {url}: {res.status_code} {res.text[:300]}")
        return res.json() if res.content else None
    try:
        return run(call)
    except RuntimeError as e:
        raise HTTPException(409, f"Không tạo được dữ liệu thử: {e}")


# ---------------------------------------------------------------- production settings

class StockInIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    warehouse_id: StrictInt | None = None
    version: StrictInt


@router.get("/settings")
def production_settings(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"stock_in": prd_settings.get_stock_in(db, ctx.workspace_id), "can_edit": "settings" in ctx.caps}


@router.put("/settings/stock-in")
def put_stock_in(body: StockInIn, ctx: Ctx = Depends(need("settings")), db: Session = Depends(get_db)):
    res = prd_settings.set_stock_in(db, ctx, body.enabled, body.warehouse_id, body.version)
    db.commit()
    return res


# ---------------------------------------------------------------- defect hand-over records (declared before /defect-cases/{id})

class HandoverLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: uuid.UUID
    qty: StrictInt


class HandoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplier: str = ""
    handed_date: date_cls
    handed_by: str = ""
    received_by: str = ""
    note: str = ""
    lines: list[HandoverLineIn] = Field(default_factory=list, max_length=500)


@router.get("/defect-cases/handover-candidates")
def handover_candidates(supplier: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"items": handovers.candidates(db, ctx.workspace_id, supplier)}


@router.get("/defect-handovers")
def handover_list(request: Request, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return handovers.listing(db, ctx.workspace_id, dict(request.query_params))


@router.post("/defect-handovers", status_code=201)
def handover_create(body: HandoverIn, ctx: Ctx = Depends(need("defect_handle")), db: Session = Depends(get_db)):
    res = handovers.create(db, ctx, body.model_dump())
    db.commit()
    return res


@router.get("/defect-handovers/{handover_id}")
def handover(handover_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return handovers.detail(db, ctx.workspace_id, handover_id)


@router.get("/defect-cases/{case_id}")
def case(case_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return defects.case_detail(db, ctx.workspace_id, case_id)


@router.post("/defect-cases/{case_id}/actions")
def case_action(case_id: uuid.UUID, body: CaseActionIn, idempotency_key: str = Header(default=""), ctx: Ctx = Depends(read),
                db: Session = Depends(get_db)):
    # a request without executor hashes exactly as before this field existed (replays across a deploy stay valid)
    payload = body.model_dump(exclude=set() if body.executor_id else {"executor_id"})
    result, replayed = base.idempotent(db, ctx, f"case-action:{case_id}", idempotency_key, payload,
                                       lambda: defects.act(db, ctx, case_id, body.model_dump()))
    db.commit()
    return {**result, "replayed": replayed}


@router.post("/defect-cases/{case_id}/files", status_code=201)
async def case_files(case_id: uuid.UUID, files: list[UploadFile] = File(...), kind: str = Form(...), note: str = Form(""),
                     business_date: date_cls | None = Form(None),
                     ctx: Ctx = Depends(need("defect_handle", "defect_approve", "qc_record")), db: Session = Depends(get_db)):
    payload = [(f.filename or "tep", await file_bytes(f)) for f in files[:5]]
    defects.add_files(db, ctx, case_id, payload, kind, note, business_date)
    db.commit()
    return defects.case_detail(db, ctx.workspace_id, case_id)


@router.post("/defect-cases/{case_id}/replacement/preview")
def replacement_preview(case_id: uuid.UUID, body: ReplacementPreviewIn, ctx: Ctx = Depends(need("receive")),
                        db: Session = Depends(get_db)):
    res = defects.preview_replacement(db, ctx, case_id, body.qty, body.date, body.note, body.received_at)
    db.commit()
    return res


@router.post("/defect-cases/{case_id}/replacement/confirm", status_code=201)
def replacement_confirm(case_id: uuid.UUID, body: ReplacementConfirmIn, idempotency_key: str = Header(default=""),
                        ctx: Ctx = Depends(need("receive")), db: Session = Depends(get_db)):
    result, replayed = base.idempotent(db, ctx, f"replacement:{case_id}", idempotency_key, body.model_dump(),
                                       lambda: defects.confirm_replacement(db, ctx, case_id, body.preview_id, idempotency_key))
    db.commit()
    return {**result, "replayed": replayed}


# ---------------------------------------------------------------- read-only lookup of the earlier incoming-goods tools

@router.get("/legacy-lookup")
def legacy_lookup(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    """Slips typed per bag, JSON slips and receipts from before the QC layer. Confirmed slips are records everyone who may
    read production can open; unfinished ones stay with their author and administrators."""
    ledger = ledgers.load(db, ctx.workspace_id)
    new_receipts = set(ledger["meta"])
    documents = {j.draft_id: j.document_id for j in db.scalars(select(JsonSource).where(JsonSource.workspace_id == ctx.workspace_id))}
    photos: dict = {}
    for i in db.execute(select(InspectionImage.id, InspectionImage.name, InspectionImage.draft_id, InspectionImage.receipt_id)
                        .where(InspectionImage.workspace_id == ctx.workspace_id)):
        photos.setdefault(i.draft_id or i.receipt_id, []).append({"id": str(i.id), "name": i.name})
    slips = []
    for d in db.scalars(select(IncomingDraft).where(IncomingDraft.workspace_id == ctx.workspace_id)
                        .order_by(IncomingDraft.updated_at.desc()).limit(500)):
        if d.state != "confirmed" and d.user_id != ctx.user.id and "admin" not in ctx.caps:
            continue
        rows = d.form.get("rows") or []
        bagged = any(r.get("bag") for r in rows)
        if d.id not in documents and not bagged:
            continue  # slips of the simple receiving flow are ordinary receipts, not legacy material
        slips.append({**incoming.draft_summary(d), "kind": "json" if d.id in documents else "bag",
                      "document_id": documents.get(d.id, ""), "images": photos.get(d.id, [])})
    old = [{**r, "images": photos.get(uuid.UUID(r["id"]), [])} for r in ords.list_receipts(db, ctx.workspace_id, limit=1000)
           if uuid.UUID(r["id"]) not in new_receipts]
    return {"slips": slips, "receipts": old,
            "note": "Chỉ để tra cứu. Công cụ nhập JSON và ma trận bao đã được đưa ra khỏi giao diện mới; dữ liệu, biên nhận và ảnh được giữ nguyên."}


@router.get("/legacy-lookup/slips/{draft_id}")
def legacy_slip(draft_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    d = db.scalar(select(IncomingDraft).where(IncomingDraft.id == draft_id, IncomingDraft.workspace_id == ctx.workspace_id))
    if d is None or (d.state != "confirmed" and d.user_id != ctx.user.id and "admin" not in ctx.caps):
        raise HTTPException(404, "Không tìm thấy phiếu được phép truy cập.")
    detail = incoming.draft_detail(db, d)
    source = db.scalar(select(JsonSource).where(JsonSource.draft_id == d.id))
    return {**detail, "json": source.source if source else None}
