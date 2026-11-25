"""Retail orders (FR-RET-01..05)."""
from __future__ import annotations

import uuid
from datetime import date as date_cls
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx, role_ctx
from ..engines import retail as engine
from ..engines.variant_cost import bundle_qty_info, make_cost_map, resolve
from ..services import finance

router = APIRouter(prefix="/retail", tags=["retail"])


class LineIn(BaseModel):
    product_code: str = Field(default="", max_length=60)
    product_name: str = Field(default="", max_length=300)
    variation: str = Field(default="", max_length=300)
    quantity: int
    unit_price: int
    discount_type: Literal["amount", "percent"] | None = None
    discount_value: float = 0
    cost_mode: Literal["auto", "manual"] = "auto"
    unit_cost: int | None = None
    cost_key: str = ""
    cost_origin: str = ""
    cost_note: str = ""
    shirts_per_unit: int = 0
    pants_per_unit: int = 0
    other_per_unit: int = 0


class OrderIn(BaseModel):
    number: str | None = None
    date: date_cls
    status: Literal["draft", "completed", "cancelled"] = "draft"
    customer_name: str = ""
    phone: str = ""
    address: str = ""
    source: str = ""
    payment_method: str = ""
    note: str = ""
    discount_type: Literal["amount", "percent"] | None = None
    discount_value: float = 0
    shipping_charged: int = 0
    shipping_cost: int = 0
    other_cost: int = 0
    paid_amount: int = 0
    lines: list[LineIn] = Field(default_factory=list)
    version: int | None = None  # required on update (compare-and-swap)


def _as_engine(body: OrderIn) -> dict:
    d = body.model_dump()
    d["date"] = body.date.isoformat()
    return d


def resolve_line(db: Session, ws: uuid.UUID, product_code: str, variation: str, quantity: int = 1) -> dict:
    """Current price of one sale unit from the cost structure (or the flat per-shirt table)."""
    code = product_code.strip().upper()
    st = db.scalar(select(m.CostStructure).where(m.CostStructure.workspace_id == ws, m.CostStructure.parent_code == code))
    if st:
        r = resolve(st.structure, variation, quantity, parent_code=code)
        if r["status"] == "ok":
            return {"status": "ok", "unit_cost": r["unit_cost"], "cost_key": r["variant_key"] or code, "cost_origin": "structure",
                    "shirts_per_unit": r["shirts_per_unit"], "pants_per_unit": r["pants_per_unit"],
                    "other_per_unit": r["other_per_unit"], "reason": ""}
        return {"status": "review", "reason": r["reason"], "unit_cost": None}
    unit = db.scalar(select(m.UnitCost).where(m.UnitCost.workspace_id == ws, func.upper(m.UnitCost.key) == code))
    if unit:
        n = bundle_qty_info(variation)["qty"]
        return {"status": "ok", "unit_cost": unit.cost * n, "cost_key": unit.key, "cost_origin": "unit-cost",
                "shirts_per_unit": n, "pants_per_unit": 0, "other_per_unit": 0, "reason": ""}
    return {"status": "missing", "reason": f"Chưa có giá vốn cho {code or 'mã trống'}", "unit_cost": None}


class ResolveLineIn(BaseModel):
    product_code: str
    variation: str = ""
    quantity: int = 1


@router.post("/resolve-cost")
def resolve_cost(body: ResolveLineIn, ctx: Ctx = Depends(role_ctx(*m.ORDERS_WRITE_ROLES)), db: Session = Depends(get_db)):
    return resolve_line(db, ctx.workspace_id, body.product_code, body.variation, max(1, body.quantity))


def _fill_missing_costs(db: Session, ws: uuid.UUID, order: dict) -> None:
    """Auto lines with no stored cost get today's price once; stored prices are never silently refreshed (AC-10)."""
    for ln in order["lines"]:
        if ln["cost_mode"] == "auto" and ln.get("unit_cost") is None:
            r = resolve_line(db, ws, ln["product_code"], ln["variation"])
            if r["status"] == "ok":
                ln.update({k: r[k] for k in ("unit_cost", "cost_key", "cost_origin", "shirts_per_unit", "pants_per_unit", "other_per_unit")})
        elif ln["cost_mode"] == "manual":
            ln["cost_origin"] = "manual"


def _next_number(db: Session, ws: uuid.UUID, d: date_cls) -> str:
    prefix = f"BL-{d:%Y%m%d}-"
    n = db.scalar(select(func.count()).select_from(m.RetailOrder).where(m.RetailOrder.workspace_id == ws, m.RetailOrder.number.like(prefix + "%")))
    return f"{prefix}{(n or 0) + 1:03d}"


def _apply(o: m.RetailOrder, d: dict, user_id: uuid.UUID) -> None:
    for k in ("date", "status", "customer_name", "phone", "address", "source", "payment_method", "note", "discount_type",
              "discount_value", "shipping_charged", "shipping_cost", "other_cost", "paid_amount"):
        setattr(o, k, date_cls.fromisoformat(d[k]) if k == "date" else d[k])
    o.updated_by = user_id
    o.lines.clear()
    for i, ln in enumerate(d["lines"]):
        o.lines.append(m.RetailOrderLine(position=i, **{k: ln[k] for k in (
            "product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "cost_mode",
            "unit_cost", "cost_key", "cost_origin", "cost_note", "shirts_per_unit", "pants_per_unit", "other_per_unit")}))


def _get(db: Session, ctx: Ctx, oid: uuid.UUID) -> m.RetailOrder:
    o = db.get(m.RetailOrder, oid)
    if not o or o.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy đơn.")
    return o


@router.get("/orders")
def list_orders(date_from: str | None = None, date_to: str | None = None, status: str | None = None, q: str | None = None,
                limit: int = Query(200, le=1000), ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    stmt = select(m.RetailOrder).where(m.RetailOrder.workspace_id == ctx.workspace_id)
    if date_from:
        stmt = stmt.where(m.RetailOrder.date >= date_cls.fromisoformat(date_from))
    if date_to:
        stmt = stmt.where(m.RetailOrder.date <= date_cls.fromisoformat(date_to))
    if status:
        stmt = stmt.where(m.RetailOrder.status == status)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(m.RetailOrder.customer_name.ilike(like) | m.RetailOrder.number.ilike(like) | m.RetailOrder.phone.ilike(like))
    rows = db.scalars(stmt.order_by(m.RetailOrder.date.desc(), m.RetailOrder.number.desc()).limit(limit))
    return [finance.order_dict(o) for o in rows]


@router.get("/summary")
def summary(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """KPI follow the selected period only, never the search box (PRD section 6)."""
    return finance.retail_report(db, ctx.workspace_id, date_from, date_to)


@router.get("/orders/{oid}")
def get_order(oid: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    return finance.order_dict(_get(db, ctx, oid))


@router.post("/orders", status_code=201)
def create_order(body: OrderIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    d = _as_engine(body)
    _fill_missing_costs(db, ctx.workspace_id, d)
    errs = engine.validate_order(d)
    if errs:
        raise HTTPException(422, {"message": "Đơn không hợp lệ.", "errors": errs})
    o = m.RetailOrder(workspace_id=ctx.workspace_id, number=(body.number or _next_number(db, ctx.workspace_id, body.date)),
                      created_by=ctx.user.id, calculation_version="retail-1", version=1,
                      date=body.date, customer_name=body.customer_name)
    if db.scalar(select(m.RetailOrder.id).where(m.RetailOrder.workspace_id == ctx.workspace_id, m.RetailOrder.number == o.number)):
        raise HTTPException(409, "Số đơn đã tồn tại.")
    _apply(o, d, ctx.user.id)
    db.add(o)
    db.flush()
    audit(db, ctx, "retail.create", "retail_order", o.id, {"number": o.number, "status": o.status})
    db.commit()
    db.refresh(o)
    return finance.order_dict(o)


@router.put("/orders/{oid}")
def update_order(oid: uuid.UUID, body: OrderIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    o = _get(db, ctx, oid)
    if body.version is None or body.version != o.version:
        raise HTTPException(409, {"message": "Đơn đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", "current": finance.order_dict(o)})
    d = _as_engine(body)
    _fill_missing_costs(db, ctx.workspace_id, d)
    errs = engine.validate_order(d)
    if errs:
        raise HTTPException(422, {"message": "Đơn không hợp lệ.", "errors": errs})
    _apply(o, d, ctx.user.id)
    o.version += 1
    audit(db, ctx, "retail.update", "retail_order", o.id, {"status": o.status})
    db.commit()
    db.refresh(o)
    return finance.order_dict(o)


class VersionIn(BaseModel):
    version: int


@router.post("/orders/{oid}/cancel")
def cancel_order(oid: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """Cancelling keeps the order for history and drops it from P&L; it creates no refund."""
    o = _get(db, ctx, oid)
    if body.version != o.version:
        raise HTTPException(409, "Đơn đã được thay đổi ở nơi khác. Hãy tải lại.")
    o.status, o.version, o.updated_by = "cancelled", o.version + 1, ctx.user.id
    audit(db, ctx, "retail.cancel", "retail_order", o.id)
    db.commit()
    db.refresh(o)
    return finance.order_dict(o)


@router.delete("/orders/{oid}", status_code=204)
def delete_order(oid: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    o = _get(db, ctx, oid)
    if o.status != "draft":
        raise HTTPException(409, "Chỉ đơn Nháp mới được xóa. Đơn đã hoàn thành hoặc hủy được giữ để đối chiếu.")
    audit(db, ctx, "retail.delete", "retail_order", o.id, {"number": o.number})
    db.delete(o)
    db.commit()
