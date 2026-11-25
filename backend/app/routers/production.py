"""HTTP API of the production module. Mounted under /api/production. Business rules live in engines/production.py and services/production*.py."""
from __future__ import annotations

import uuid
from datetime import date as date_cls, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx
from ..engines import production as eng
from ..engines.common import norm
from ..models_production import GoodsReceipt, ProductionOrder, ProductionSetting, ReorderRun
from ..services import production as svc, production_orders as ords, sheets
from .pnl import _period

router = APIRouter(prefix="/production", tags=["production"])
read = module_ctx("production")
write = module_ctx("production", write=True)
WINDOWS = ("blend", "7", "14", "30")


def _window(w: str) -> str:
    if w not in WINDOWS:
        ords.bad("Cửa sổ tốc độ bán phải là blend, 7, 14 hoặc 30.")
    return w


def _as_of(v: str | None) -> date_cls:
    try:
        return date_cls.fromisoformat(v) if v else date_cls.today()
    except ValueError:
        ords.bad("Ngày không hợp lệ (YYYY-MM-DD).")


# ---------------------------------------------------------------- lookups & params

@router.get("/lookups")
def lookups(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    return {
        "suppliers": [{"id": str(p.id), "code": p.code, "name": p.name} for p in db.scalars(select(m.Partner).where(
            m.Partner.workspace_id == ws, m.Partner.type == "supplier", m.Partner.status == "active").order_by(m.Partner.name))],
        "warehouses": [{"id": w.id, "code": w.code, "name": w.name} for w in db.scalars(select(m.Warehouse).where(
            m.Warehouse.workspace_id == ws, m.Warehouse.status == "active").order_by(m.Warehouse.name))],
        "products": [{"code": p.code, "name": p.name} for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws).order_by(m.Product.code))],
        "params": svc.get_params(db, ws), "statuses": eng.STATUS_LABEL,
    }


class ParamsIn(BaseModel):
    receipt_tolerance_pct: float = Field(ge=0, le=50)
    forecast_window: Literal["blend", "7", "14", "30"] = "blend"


@router.get("/params")
def get_params(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.get_params(db, ctx.workspace_id)


@router.put("/params")
def put_params(body: ParamsIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    res = svc.set_params(db, ctx.workspace_id, body.model_dump())
    audit(db, ctx, "production.params", "settings", "production.params", body.model_dump())
    db.commit()
    return res


# ---------------------------------------------------------------- product settings

class SettingIn(BaseModel):
    lead_time_days: int = eng.DEFAULTS["lead_time_days"]
    safety_stock_units: int = eng.DEFAULTS["safety_stock_units"]
    target_cover_days: int = eng.DEFAULTS["target_cover_days"]
    moq: int = eng.DEFAULTS["moq"]
    batch_size: int = eng.DEFAULTS["batch_size"]
    default_supplier_partner_id: uuid.UUID | None = None
    planned_unit_cost: int | None = None
    auto_enabled: bool = False
    active: bool = True
    version: int | None = None


@router.get("/settings")
def list_settings(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"defaults": eng.DEFAULTS, "limits": {k: list(v) for k, v in eng.LIMITS.items()}, "items": svc.list_settings(db, ctx.workspace_id)}


@router.put("/settings/{code}")
def put_setting(code: str, body: SettingIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws, code = ctx.workspace_id, svc.code_of(code)
    if not code or len(code) > 60:
        ords.bad("Mã sản phẩm không hợp lệ.")
    d = body.model_dump(exclude={"version"})
    errs = svc.validate_setting(d)
    if errs:
        ords.bad("Thiết lập không hợp lệ.", errs)
    ords.check_refs(db, ws, body.default_supplier_partner_id, None)
    s = db.scalar(select(ProductionSetting).where(ProductionSetting.workspace_id == ws, ProductionSetting.product_code == code))
    if s is None:
        if body.version is not None:
            raise HTTPException(409, {"message": "Thiết lập đã bị xóa ở nơi khác. Hãy tải lại.", "current": None})
        s = ProductionSetting(workspace_id=ws, product_code=code, version=1)
        db.add(s)
    else:
        if body.version != s.version:
            raise HTTPException(409, {"message": "Thiết lập đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.",
                                      "current": svc.setting_dict(code, s, svc.supplier_names(db, ws))})
        s.version += 1
    for k, v in d.items():
        setattr(s, k, v)
    s.updated_by = ctx.user.id
    audit(db, ctx, "production.setting", "production_setting", code, {**d, "default_supplier_partner_id": str(d["default_supplier_partner_id"]) if d["default_supplier_partner_id"] else None})
    db.commit()
    db.refresh(s)
    return svc.setting_dict(code, s, svc.supplier_names(db, ws))


@router.delete("/settings/{code}", status_code=204)
def reset_setting(code: str, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    s = db.scalar(select(ProductionSetting).where(ProductionSetting.workspace_id == ctx.workspace_id, ProductionSetting.product_code == svc.code_of(code)))
    if not s:
        raise HTTPException(404, "Sản phẩm này chưa có thiết lập riêng (đang dùng giá trị mặc định).")
    audit(db, ctx, "production.setting_reset", "production_setting", s.product_code)
    db.delete(s)
    db.commit()


@router.get("/settings-export")
def export_settings(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return Response(svc.export_settings_csv(db, ctx.workspace_id), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="production-settings.csv"'})


@router.post("/settings-import")
async def import_settings(file: UploadFile = File(...), commit: bool = Query(False), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Preview (default) or commit a CSV/XLSX of settings. Commit is all-or-nothing: any invalid row blocks it."""
    data = await file.read()
    limit = get_settings().max_upload_bytes
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    try:
        book = sheets.read_workbook(data, file.filename or "")
        rows = book[0]["rows"]
        hi = sheets.header_index(rows, ["product_code"], lambda x: norm(x).lower())
        if hi < 0:
            hi = sheets.header_index(rows, ["Mã sản phẩm"], lambda x: norm(x).lower())
        if hi < 0:
            ords.bad("Không tìm thấy dòng tiêu đề: cần cột 'product_code' (hoặc 'Mã sản phẩm').")
        records = sheets.to_records(rows, hi)
    except sheets.SheetError as e:
        ords.bad(str(e))
    if len(records) > 5000:
        ords.bad("File tối đa 5.000 dòng.")
    parsed = svc.parse_settings_records(db, ctx.workspace_id, records)
    errors = [x for r in parsed for x in [f"Dòng {r['row']} ({r['product_code'] or '?'}): {e}" for e in r["errors"]]]
    summary = {"rows": len(parsed), "valid": sum(1 for r in parsed if not r["errors"]), "invalid": sum(1 for r in parsed if r["errors"]),
               "create": sum(1 for r in parsed if not r["errors"] and r["action"] == "create"), "update": sum(1 for r in parsed if not r["errors"] and r["action"] == "update")}
    preview = [{k: v for k, v in r.items() if k != "_supplier_id"} for r in parsed]
    if not commit:
        return {"committed": False, "summary": summary, "rows": preview[:500], "errors": errors}
    if errors:
        ords.bad("File còn dòng lỗi, chưa lưu gì. Sửa file rồi tải lại.", errors[:50])
    smap = svc.settings_map(db, ctx.workspace_id)
    for r in parsed:
        s = smap.get(r["product_code"])
        if s is None:
            s = ProductionSetting(workspace_id=ctx.workspace_id, product_code=r["product_code"], version=1)
            db.add(s)
        else:
            s.version += 1
        for k in ("lead_time_days", "safety_stock_units", "target_cover_days", "moq", "batch_size", "planned_unit_cost", "auto_enabled", "active"):
            setattr(s, k, r["data"][k])
        s.default_supplier_partner_id = r["_supplier_id"]
        s.updated_by = ctx.user.id
    audit(db, ctx, "production.settings_import", "production_setting", "", {**summary, "file": file.filename})
    db.commit()
    return {"committed": True, "summary": summary, "rows": [], "errors": []}


# ---------------------------------------------------------------- forecast & analysis

@router.get("/forecast")
def forecast(window: str = "blend", as_of: str | None = None, status: str | None = None, q: str | None = None, include_inactive: bool = False,
             ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    res = svc.forecast(db, ctx.workspace_id, _as_of(as_of), _window(window), include_inactive)
    if status:
        res["items"] = [r for r in res["items"] if r["status"] in status.split(",")]
    if q:
        n = q.strip().lower()
        res["items"] = [r for r in res["items"] if n in r["product_code"].lower() or n in r["name"].lower()]
    return res


@router.get("/analysis")
def analysis(date_from: str, date_to: str, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return svc.analysis(db, ctx.workspace_id, a, b)


# ---------------------------------------------------------------- production orders

class LineIn(BaseModel):
    product_code: str = Field(min_length=1, max_length=60)
    variation: str = Field(default="", max_length=300)
    qty_ordered: int
    unit_cost: int = 0
    note: str = Field(default="", max_length=300)


class OrderIn(BaseModel):
    supplier_partner_id: uuid.UUID | None = None
    warehouse_id: int | None = None
    planned_start: date_cls | None = None
    due_date: date_cls | None = None
    note: str = ""
    lines: list[LineIn] = Field(default_factory=list)
    version: int | None = None


@router.get("/orders")
def list_orders(status: str | None = None, q: str | None = None, supplier_id: uuid.UUID | None = None, open_only: bool = False, overdue_only: bool = False,
                limit: int = Query(200, ge=1, le=500), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    stmt = select(ProductionOrder).where(ProductionOrder.workspace_id == ctx.workspace_id)
    if status:
        stmt = stmt.where(ProductionOrder.status.in_([s for s in status.split(",") if s]))
    if open_only:
        stmt = stmt.where(ProductionOrder.status.in_(("draft", *eng.OPEN_STATUSES)))
    if supplier_id:
        stmt = stmt.where(ProductionOrder.supplier_partner_id == supplier_id)
    rows = [ords.order_dict(db, o) for o in db.scalars(stmt.order_by(ProductionOrder.created_at.desc(), ProductionOrder.number.desc()).limit(limit))]
    if q:
        n = q.strip().lower()
        rows = [r for r in rows if n in r["number"].lower() or n in (r["supplier_name"] or "").lower() or any(n in x["product_code"].lower() for x in r["lines"])]
    if overdue_only:
        rows = [r for r in rows if r["overdue"]]
    open_value = sum(r["totals"]["expected"] for r in rows if r["status"] in eng.OPEN_STATUSES)
    return {"total": len(rows), "open_value": open_value, "items": rows}


def _body(b: OrderIn) -> dict:
    return {"supplier_partner_id": b.supplier_partner_id, "warehouse_id": b.warehouse_id, "planned_start": b.planned_start, "due_date": b.due_date,
            "note": b.note, "version": b.version, "lines": [x.model_dump() for x in b.lines]}


@router.post("/orders", status_code=201)
def create_order(body: OrderIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    o = ords.create_order(db, ctx, _body(body))
    db.commit()
    db.refresh(o)
    return ords.order_dict(db, o, True)


class FromForecastIn(BaseModel):
    product_codes: list[str] = Field(min_length=1, max_length=500)
    window: str = "blend"
    qty_overrides: dict[str, int] = Field(default_factory=dict)
    skip_covered: bool = True


@router.post("/orders/from-forecast", status_code=201)
def orders_from_forecast(body: FromForecastIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Tạo lệnh từ gợi ý: one DRAFT order per default supplier. The server recomputes the forecast; client numbers are not trusted
    (only explicit ``qty_overrides`` are applied)."""
    for c, q in body.qty_overrides.items():
        if q < 1 or q > 1_000_000:
            ords.bad(f"Số lượng ghi đè của {c} không hợp lệ.")
    fc = svc.forecast(db, ctx.workspace_id, window=_window(body.window))
    wanted = {svc.code_of(c) for c in body.product_codes}
    items = [r for r in fc["items"] if r["product_code"] in wanted]
    unknown = sorted(wanted - {r["product_code"] for r in items})
    res = ords.drafts_from_items(db, ctx, items, {svc.code_of(k): v for k, v in body.qty_overrides.items()}, "forecast", body.skip_covered)
    res["skipped"] += [{"product_code": c, "reason": "Không có trong dự báo (sản phẩm tắt hoặc không tồn tại)."} for c in unknown]
    audit(db, ctx, "production.from_forecast", "production_order", "", {"created": [o.number for o in res["created"]], "skipped": len(res["skipped"])})
    db.commit()
    return {"orders": [ords.order_dict(db, o) for o in res["created"]], "skipped": res["skipped"]}


@router.get("/orders/{oid}")
def get_order(oid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return ords.order_dict(db, ords.get_order(db, ctx.workspace_id, oid), True)


@router.put("/orders/{oid}")
def update_order(oid: uuid.UUID, body: OrderIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    o = ords.update_draft(db, ctx, ords.get_order(db, ctx.workspace_id, oid, lock=True), _body(body))
    db.commit()
    db.refresh(o)
    return ords.order_dict(db, o, True)


class AmendIn(BaseModel):
    due_date: date_cls | None = None
    note: str | None = None
    reason: str = ""
    version: int


@router.post("/orders/{oid}/amend")
def amend_order(oid: uuid.UUID, body: AmendIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    o = ords.amend_order(db, ctx, ords.get_order(db, ctx.workspace_id, oid, lock=True), body.due_date, body.note, body.version, body.reason)
    db.commit()
    db.refresh(o)
    return ords.order_dict(db, o, True)


class StatusIn(BaseModel):
    status: Literal["draft", "issued", "in_production", "partially_received", "received", "closed", "cancelled"]
    version: int
    reason: str = ""


@router.post("/orders/{oid}/status")
def order_status(oid: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    o = ords.change_status(db, ctx, ords.get_order(db, ctx.workspace_id, oid, lock=True), body.status, body.version, body.reason)
    db.commit()
    db.refresh(o)
    return ords.order_dict(db, o, True)


@router.delete("/orders/{oid}", status_code=204)
def delete_order(oid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ords.delete_draft(db, ctx, ords.get_order(db, ctx.workspace_id, oid, lock=True))
    db.commit()


# ---------------------------------------------------------------- goods receipts

class ReceiptLineIn(BaseModel):
    order_line_id: int | None = None
    product_code: str = Field(default="", max_length=60)
    variation: str = Field(default="", max_length=300)
    qty_received: int = 0
    qty_rejected: int = 0
    unit_cost: int | None = None
    note: str = Field(default="", max_length=300)


class ReceiptIn(BaseModel):
    production_order_id: uuid.UUID | None = None
    warehouse_id: int | None = None
    received_at: datetime | None = None
    note: str = ""
    client_key: str | None = Field(default=None, max_length=80)
    lines: list[ReceiptLineIn] = Field(default_factory=list)


@router.get("/receipts")
def list_receipts(order_id: uuid.UUID | None = None, status: str | None = None, product_code: str | None = None, date_from: str | None = None,
                  date_to: str | None = None, limit: int = Query(200, ge=1, le=500), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    stmt = select(GoodsReceipt).where(GoodsReceipt.workspace_id == ctx.workspace_id)
    if order_id:
        stmt = stmt.where(GoodsReceipt.production_order_id == order_id)
    if status:
        stmt = stmt.where(GoodsReceipt.status == status)
    if date_from or date_to:
        a, b = _period(date_from or date_to, date_to or date_from)
        stmt = stmt.where(GoodsReceipt.received_at >= svc.local_start(a),
                          GoodsReceipt.received_at < svc.local_start(b) + timedelta(days=1))
    rows = [ords.receipt_dict(db, r) for r in db.scalars(stmt.order_by(GoodsReceipt.received_at.desc(), GoodsReceipt.number.desc()).limit(limit))]
    if product_code:
        c = svc.code_of(product_code)
        rows = [r for r in rows if any(x["product_code"] == c for x in r["lines"])]
    return rows


@router.post("/receipts")
def post_receipt(body: ReceiptIn, response: Response, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Post a goods receipt: validates against the order (tolerance, over-receipt note), updates the order and writes ledger rows idempotently.
    Re-sending the same ``client_key`` returns the original receipt (200) instead of posting twice."""
    r, created = ords.post_receipt(db, ctx, body.model_dump())
    db.commit()
    db.refresh(r)
    response.status_code = 201 if created else 200
    return ords.receipt_dict(db, r)


@router.get("/receipts/{rid}")
def get_receipt(rid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    r = db.get(GoodsReceipt, rid)
    if not r or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy phiếu nhập.")
    return ords.receipt_dict(db, r)


class VoidIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/receipts/{rid}/void")
def void_receipt(rid: uuid.UUID, body: VoidIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    r = ords.void_receipt(db, ctx, rid, body.reason)
    db.commit()
    db.refresh(r)
    return ords.receipt_dict(db, r)


@router.get("/cost-suggestions")
def cost_suggestions(date_from: str | None = None, date_to: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    if date_from or date_to:
        a, b = _period(date_from or date_to, date_to or date_from)
        return ords.cost_suggestions(db, ctx, a, b)
    return ords.cost_suggestions(db, ctx, None, None)


# ---------------------------------------------------------------- auto reorder

class RunIn(BaseModel):
    product_codes: list[str] | None = None
    window: str = "blend"


@router.get("/auto-reorder")
def auto_reorder(window: str = "blend", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return ords.auto_candidates(db, ctx.workspace_id, _window(window))


@router.post("/auto-reorder/run", status_code=201)
def auto_reorder_run(body: RunIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    res = ords.run_auto_reorder(db, ctx, body.product_codes, _window(body.window))
    db.commit()
    return res


@router.get("/auto-reorder/runs")
def auto_reorder_runs(limit: int = Query(30, ge=1, le=200), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return [ords.run_dict(r) for r in db.scalars(select(ReorderRun).where(ReorderRun.workspace_id == ctx.workspace_id).order_by(ReorderRun.id.desc()).limit(limit))]


# ---------------------------------------------------------------- history & delivery

@router.get("/history")
def history(date_from: str, date_to: str, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return ords.history(db, ctx.workspace_id, a, b)
