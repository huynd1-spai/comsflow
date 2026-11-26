"""HTTP API of the production module, mounted under /api/production. This file: overview, planning catalogue, forecast,
incoming reconciliation, orders and receipts. Imports/reports and incoming goods live in the two sub-routers."""
from __future__ import annotations

import uuid
from datetime import date as date_cls, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx
from ..engines import production as eng
from ..services import production as svc
from ..services import production_orders as ords
from ..services import production_reports as rep
from . import production_data, production_receiving
from .production_deps import admin_only, can_archive, can_order, can_plan, can_receive, read

router = APIRouter(prefix="/production", tags=["production"])
router.include_router(production_data.router)
router.include_router(production_receiving.router)


# ---------------------------------------------------------------- lookups & overview

@router.get("/lookups")
def lookups(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"permissions": eng.permissions_of(ctx.role), "role": ctx.role,
            "suppliers": [{"id": str(p.id), "code": p.code, "name": p.name} for p in svc.suppliers(db, ctx.workspace_id)
                          if p.status == "active"],
            "statuses": list(eng.STATUSES), "stages": list(eng.STAGES), "priorities": list(eng.PRIORITIES),
            "goods_types": list(eng.GOODS_TYPES), "sizes": list(eng.SIZES), "today": eng.vn_today().isoformat(),
            "user_name": svc.user_name(ctx),
            # used by the shared-ledger page ("Sổ kho ERP")
            "warehouses": [{"id": w.id, "code": w.code, "name": w.name} for w in db.scalars(select(m.Warehouse).where(
                m.Warehouse.workspace_id == ctx.workspace_id, m.Warehouse.status == "active").order_by(m.Warehouse.name))],
            "products": [{"code": p.code, "name": p.name} for p in db.scalars(select(m.Product).where(
                m.Product.workspace_id == ctx.workspace_id).order_by(m.Product.code))]}


@router.get("/dashboard")
def dashboard(sku: str = "", supplier: str = "", date_from: str = "", date_to: str = "", ctx: Ctx = Depends(read),
              db: Session = Depends(get_db)):
    return rep.dashboard(db, ctx.workspace_id, sku, supplier, date_from, date_to)


# ---------------------------------------------------------------- policy, forecast, catalogue

class PolicyIn(BaseModel):
    target_days: StrictInt
    lead_days: StrictInt
    safe_days: StrictInt
    include_lead: bool
    round_to: StrictInt
    version: int


@router.get("/forecast")
def forecast(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.forecast_table(db, ctx.workspace_id)


@router.put("/policy")
def put_policy(body: PolicyIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = svc.save_policy(db, ctx, body.model_dump(exclude={"version"}), body.version)
    db.commit()
    return res


class CatalogueIn(BaseModel):
    mode: Literal["new", "append"]
    product_code: str = Field(min_length=1, max_length=90)
    name: str = Field(default="", max_length=300)
    colors: list[str] = Field(min_length=1, max_length=100)
    sizes: list[str] = Field(min_length=1, max_length=4)
    goods_type: str | None = None


@router.post("/catalogue", status_code=201)
def add_catalogue(body: CatalogueIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = svc.add_catalogue(db, ctx, body.product_code, body.name.strip(), body.colors, body.sizes, body.goods_type, body.mode)
    db.commit()
    return res


class VariantPatch(BaseModel):
    """Only the fields that are sent are changed (``stock: null`` means "not entered")."""
    model_config = ConfigDict(extra="forbid")
    version: int
    product_code: str | None = None
    color: str | None = None
    size: str | None = None
    name: str | None = None
    health: str | None = None
    day1: float | None = None
    day2: float | None = None
    abnormal: bool | None = None
    manual_rate: float | None = None
    pilot_qty: StrictInt | None = None
    stock: StrictInt | None = None
    inbound: StrictInt | None = None
    inventory_source: str | None = None


@router.put("/variants/{vid}")
def put_variant(vid: int, body: VariantPatch, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    patch = {k: v for k, v in body.model_dump(exclude={"version"}).items() if k in body.model_fields_set}
    missing = [k for k, v in patch.items() if v is None and k != "stock"]
    if missing:
        svc.bad("Không được để trống: " + ", ".join(missing))
    v = svc.update_variant(db, ctx, vid, body.version, patch)
    db.commit()
    db.refresh(v)
    return svc.variant_dict(v)


@router.delete("/variants/{vid}", status_code=204)
def remove_variant(vid: int, version: int, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    svc.delete_variant(db, ctx, vid, version)
    db.commit()


class StageIn(BaseModel):
    product_code: str
    health: str


@router.post("/variants/bulk-stage")
def bulk_stage(body: StageIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    changed = svc.bulk_stage(db, ctx, body.product_code, body.health)
    db.commit()
    return {"changed": changed}


class InboundIn(BaseModel):
    ids: list[int]
    include_drafts: bool = False
    include_paused: bool = False


@router.post("/inbound/preview")
def inbound_preview(body: InboundIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = svc.preview_inbound(db, ctx, body.ids, body.include_drafts, body.include_paused)
    db.commit()
    return res


@router.post("/inbound/{preview_id}/confirm")
def inbound_confirm(preview_id: uuid.UUID, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = svc.confirm_inbound(db, ctx, preview_id)
    db.commit()
    return res


# ---------------------------------------------------------------- orders

class OrderLineIn(BaseModel):
    id: int | None = None
    variant_id: int | None = None
    sku: str = ""
    color: str = ""
    size: str = ""
    qty: StrictInt
    priority: str = "THƯỜNG"
    goods_type: str | None = None  # omitted: keep / take the product default; null: explicitly none
    unit_cost: StrictInt | None = None


class OrderBody(BaseModel):
    code: str | None = None
    ordered_at: datetime | None = None
    supplier: str
    delivery: date_cls | None = None
    requested_by: str
    notes: str = ""
    status: str = "Nháp"
    lines: list[OrderLineIn]


def _order_data(body: OrderBody) -> dict:
    data = body.model_dump()
    for raw, model in zip(data["lines"], body.lines):
        raw["goods_type_set"] = "goods_type" in model.model_fields_set
    if data["ordered_at"] is not None and data["ordered_at"].tzinfo is None:
        data["ordered_at"] = data["ordered_at"].replace(tzinfo=eng.VN_TZ)  # a naive value from the form is Vietnam time
    data["code"] = (data["code"] or "").strip() or None
    return data


@router.get("/orders")
def list_orders(deleted: bool = False, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return [d for d in (ords.order_dict(o) for o in ords.all_orders(db, ctx.workspace_id)) if bool(d["deleted_at"]) == deleted]


@router.post("/orders", status_code=201)
def create_order(body: OrderBody, ctx: Ctx = Depends(can_order), db: Session = Depends(get_db)):
    o = ords.create_order(db, ctx, _order_data(body))
    db.commit()
    return ords.order_detail(db, ords.get_order(db, ctx.workspace_id, o.id, for_update=True))


class EditIn(BaseModel):
    version: int
    reason: str
    reopen: bool = False
    order: OrderBody


@router.put("/orders/{oid}")
def edit_order(oid: uuid.UUID, body: EditIn, ctx: Ctx = Depends(can_order), db: Session = Depends(get_db)):
    ords.edit_order(db, ctx, oid, body.version, body.reason, body.reopen, _order_data(body.order))
    db.commit()
    return ords.order_detail(db, ords.get_order(db, ctx.workspace_id, oid, for_update=True))


class BulkTarget(BaseModel):
    id: uuid.UUID
    version: int


class BulkIn(BaseModel):
    orders: list[BulkTarget]
    status: str
    reason: str


@router.post("/orders/bulk-status")
def bulk_status(body: BulkIn, ctx: Ctx = Depends(can_order), db: Session = Depends(get_db)):
    res = ords.bulk_status(db, ctx, [t.model_dump() for t in body.orders], body.status, body.reason)
    db.commit()
    return res


@router.get("/orders/{oid}")
def get_order(oid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return ords.order_detail(db, ords.get_order(db, ctx.workspace_id, oid))


class ActionIn(BaseModel):
    version: int
    reason: str


def _action(action: str, guard):
    def endpoint(oid: uuid.UUID, body: ActionIn, ctx: Ctx = Depends(guard), db: Session = Depends(get_db)):
        ords.order_action(db, ctx, oid, action, body.version, body.reason)
        db.commit()
        return ords.order_detail(db, ords.get_order(db, ctx.workspace_id, oid, for_update=True))

    router.add_api_route(f"/orders/{{oid}}/{action}", endpoint, methods=["POST"], name=f"order_{action}")


for _name, _permission in ords.ACTIONS.items():
    _action(_name, can_archive if _permission == "archive" else can_order)


# ---------------------------------------------------------------- receipts

class ReceiveLine(BaseModel):
    line_id: int
    qty: StrictInt


class ReceiveIn(BaseModel):
    version: int
    date: date_cls
    note: str = ""
    lines: list[ReceiveLine]


@router.post("/orders/{oid}/receipts")
def receive(oid: uuid.UUID, body: ReceiveIn, response: Response, idempotency_key: str = Header(default=""),
            ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    result, created = ords.receive(db, ctx, oid, idempotency_key, body.version, body.date, body.note,
                                   [x.model_dump() for x in body.lines])
    db.commit()
    response.status_code = 201 if created else 200
    return result


class VoidIn(BaseModel):
    reason: str


@router.post("/receipts/{rid}/void")
def void_receipt(rid: uuid.UUID, body: VoidIn, ctx: Ctx = Depends(admin_only), db: Session = Depends(get_db)):
    res = ords.void_receipt(db, ctx, rid, body.reason)
    db.commit()
    return res


@router.get("/receipts")
def receipts(date_from: str | None = None, date_to: str | None = None, order_id: uuid.UUID | None = None,
             limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return ords.list_receipts(db, ctx.workspace_id, svc.parse_day(date_from), svc.parse_day(date_to), order_id, limit)


@router.get("/activity")
def activity(date_from: str | None = None, date_to: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    to = svc.parse_day(date_to) or eng.vn_today()
    return ords.activity(db, ctx.workspace_id, svc.parse_day(date_from) or to - timedelta(days=30), to)


@router.get("/cost-suggestions")
def cost_suggestions(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return ords.cost_suggestions(db, ctx)
