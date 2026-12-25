"""Orders module: unified multi-channel list, sync summary, wholesale & internal orders."""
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
from ..core.deps import Ctx, audit, orders_read, orders_write
from ..engines import sales_orders as engine
from ..services import finance, orders as svc
from .pnl import _period
from .retail import LineIn, resolve_line

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("/summary")
def summary(date_from: str, date_to: str, ctx: Ctx = Depends(orders_read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return svc.summary(db, ctx.workspace_id, a, b)


@router.get("")
def list_orders(date_from: str, date_to: str, channel: str | None = None, status: str | None = None, q: str | None = None,
                limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), ctx: Ctx = Depends(orders_read),
                db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    rows = svc.collect(db, ctx.workspace_id, a, b, [c for c in (channel or "").split(",") if c] or None)
    wanted = {x for x in (status or "").split(",") if x}  # one status or a comma-separated list
    if wanted:
        rows = [r for r in rows if r["status"] in wanted]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r["number"].lower() or needle in (r["customer"] or "").lower()
                or any(needle in str(c).lower() for c in r["codes"])]
    rows.sort(key=lambda r: (r["date"], r["number"]), reverse=True)
    items = [{**r, "codes": sorted(r["codes"]), "status_label": svc.STATUS_LABEL.get(r["status"], r["status"])} for r in rows[offset:offset + limit]]
    return {"total": len(rows), "total_revenue": sum(r["revenue"] for r in rows if r["status"] not in ("cancelled", "draft", "returned")),
            "items": items}


@router.get("/detail/{channel}/{ref}")
def detail(channel: str, ref: str, ctx: Ctx = Depends(orders_read), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    if channel in ("tiktok", "shopee"):
        kind = "tiktokRows" if channel == "tiktok" else "shopeeRows"
        rows = list(db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ws, m.FactRow.kind == kind,
                                                       m.FactRow.key.like(f"{ref}|%")).order_by(m.FactRow.id)))
        if not rows:
            raise HTTPException(404, "Không tìm thấy đơn trong dữ liệu đã nhập.")
        return {"channel": channel, "ref": ref, "source": "imported", "date": rows[0].row_date.isoformat() if rows[0].row_date else None,
                "rows": [r.payload for r in rows], "import_upload_id": str(rows[0].upload_id) if rows[0].upload_id else None}
    try:
        oid = uuid.UUID(ref)
    except ValueError:
        raise HTTPException(422, "Mã đơn không hợp lệ.")
    if channel == "retail":
        o = db.get(m.RetailOrder, oid)
        if not o or o.workspace_id != ws:
            raise HTTPException(404, "Không tìm thấy đơn.")
        order = finance.order_dict(o)
        if ctx.role not in m.FINANCE_ROLES:
            order = finance.without_finance(order)
        return {"channel": "retail", "ref": ref, "source": "native", "order": order}
    if channel in ("wholesale", "internal"):
        o = db.get(m.SalesOrder, oid)
        if not o or o.workspace_id != ws or o.order_type != channel:
            raise HTTPException(404, "Không tìm thấy đơn.")
        return {"channel": channel, "ref": ref, "source": "native", "order": _enrich(db, svc.sales_dict(o))}
    raise HTTPException(422, "Kênh không hợp lệ.")


# ---------------------------------------------------------------- wholesale / internal orders

class SalesOrderIn(BaseModel):
    order_type: Literal["wholesale", "internal"]
    number: str | None = None
    date: date_cls
    partner_id: uuid.UUID | None = None
    warehouse_id: int | None = None
    customer_name: str = Field(default="", max_length=150)
    phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=400)
    purpose: str = Field(default="", max_length=100)
    note: str = ""
    discount_type: Literal["amount", "percent"] | None = None
    discount_value: float = 0
    shipping_charged: int = 0
    shipping_cost: int = 0
    other_cost: int = 0
    paid_amount: int = 0
    lines: list[LineIn] = Field(default_factory=list)
    version: int | None = None


def _as_engine(b: SalesOrderIn, status: str) -> dict:
    d = b.model_dump()
    d["date"] = b.date.isoformat()
    d["status"] = status
    d["partner_id"] = str(b.partner_id) if b.partner_id else None
    return d


def _check_refs(db: Session, ctx: Ctx, b: SalesOrderIn) -> None:
    if b.partner_id:
        p = db.get(m.Partner, b.partner_id)
        if not p or p.workspace_id != ctx.workspace_id:
            raise HTTPException(422, "Đối tác không tồn tại trong workspace.")
    if b.warehouse_id:
        w = db.get(m.Warehouse, b.warehouse_id)
        if not w or w.workspace_id != ctx.workspace_id:
            raise HTTPException(422, "Kho không tồn tại trong workspace.")


def _fill_costs(db: Session, ws: uuid.UUID, d: dict) -> None:
    for ln in d["lines"]:
        if ln["cost_mode"] == "auto" and ln.get("unit_cost") is None:
            r = resolve_line(db, ws, ln["product_code"], ln["variation"])
            if r["status"] == "ok":
                ln.update({k: r[k] for k in ("unit_cost", "cost_key", "cost_origin", "shirts_per_unit", "pants_per_unit", "other_per_unit")})
        elif ln["cost_mode"] == "manual":
            ln["cost_origin"] = "manual"


def _apply(o: m.SalesOrder, d: dict, user_id: uuid.UUID) -> None:
    for k in ("order_type", "date", "partner_id", "warehouse_id", "customer_name", "phone", "address", "purpose", "note",
              "discount_type", "discount_value", "shipping_charged", "shipping_cost", "other_cost", "paid_amount"):
        v = d[k]
        if k == "date":
            v = date_cls.fromisoformat(v)
        elif k == "partner_id" and v:
            v = uuid.UUID(v)
        setattr(o, k, v)
    o.updated_by = user_id
    o.lines.clear()
    for i, ln in enumerate(d["lines"]):
        o.lines.append(m.SalesOrderLine(position=i, **{k: ln[k] for k in (
            "product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "cost_mode",
            "unit_cost", "cost_key", "cost_origin", "cost_note", "shirts_per_unit", "pants_per_unit", "other_per_unit")}))


def _number(db: Session, ws: uuid.UUID, typ: str, d: date_cls) -> str:
    prefix = f"{'SI' if typ == 'wholesale' else 'NB'}-{d:%Y%m%d}-"
    n = db.scalar(select(func.count()).select_from(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number.like(prefix + "%")))
    return f"{prefix}{(n or 0) + 1:03d}"


def _get(db: Session, ctx: Ctx, oid: uuid.UUID) -> m.SalesOrder:
    o = db.get(m.SalesOrder, oid)
    if not o or o.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy đơn.")
    return o


def _enrich(db: Session, d: dict) -> dict:
    if d.get("partner_id"):
        p = db.get(m.Partner, uuid.UUID(d["partner_id"]))
        d["partner_name"] = p.name if p else None
    return d


@router.get("/sales")
def list_sales(order_type: str | None = None, status: str | None = None, q: str | None = None, date_from: str | None = None,
               date_to: str | None = None, ctx: Ctx = Depends(orders_read), db: Session = Depends(get_db)):
    stmt = select(m.SalesOrder).where(m.SalesOrder.workspace_id == ctx.workspace_id)
    if order_type:
        stmt = stmt.where(m.SalesOrder.order_type == order_type)
    if status:
        stmt = stmt.where(m.SalesOrder.status == status)
    if date_from:
        stmt = stmt.where(m.SalesOrder.date >= date_cls.fromisoformat(date_from))
    if date_to:
        stmt = stmt.where(m.SalesOrder.date <= date_cls.fromisoformat(date_to))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(m.SalesOrder.number.ilike(like) | m.SalesOrder.customer_name.ilike(like) | m.SalesOrder.purpose.ilike(like))
    return [_enrich(db, svc.sales_dict(o)) for o in db.scalars(stmt.order_by(m.SalesOrder.date.desc(), m.SalesOrder.number.desc()).limit(500))]


@router.get("/sales/{oid}")
def get_sales(oid: uuid.UUID, ctx: Ctx = Depends(orders_read), db: Session = Depends(get_db)):
    return _enrich(db, svc.sales_dict(_get(db, ctx, oid)))


@router.post("/sales", status_code=201)
def create_sales(body: SalesOrderIn, ctx: Ctx = Depends(orders_write), db: Session = Depends(get_db)):
    _check_refs(db, ctx, body)
    d = _as_engine(body, "draft")
    _fill_costs(db, ctx.workspace_id, d)
    errs = engine.validate(d, "draft")
    if errs:
        raise HTTPException(422, {"message": "Đơn không hợp lệ.", "errors": errs})
    o = m.SalesOrder(workspace_id=ctx.workspace_id, number=body.number or _number(db, ctx.workspace_id, body.order_type, body.date),
                     status="draft", version=1, created_by=ctx.user.id, date=body.date, order_type=body.order_type)
    if db.scalar(select(m.SalesOrder.id).where(m.SalesOrder.workspace_id == ctx.workspace_id, m.SalesOrder.number == o.number)):
        raise HTTPException(409, "Số đơn đã tồn tại.")
    _apply(o, d, ctx.user.id)
    db.add(o)
    db.flush()
    audit(db, ctx, "sales_order.create", "sales_order", o.id, {"number": o.number})
    db.commit()
    db.refresh(o)
    return _enrich(db, svc.sales_dict(o))


@router.put("/sales/{oid}")
def update_sales(oid: uuid.UUID, body: SalesOrderIn, ctx: Ctx = Depends(orders_write), db: Session = Depends(get_db)):
    o = _get(db, ctx, oid)
    if body.version is None or body.version != o.version:
        raise HTTPException(409, {"message": "Đơn đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", "current": svc.sales_dict(o)})
    if o.status not in engine.EDITABLE:
        raise HTTPException(409, "Đơn đã hoàn thành hoặc đã hủy không thể sửa. Hủy đơn nếu cần làm lại.")
    if body.order_type != o.order_type:
        raise HTTPException(422, "Không thể đổi loại đơn sau khi tạo.")
    _check_refs(db, ctx, body)
    d = _as_engine(body, o.status)
    _fill_costs(db, ctx.workspace_id, d)
    errs = engine.validate(d, o.status)
    if errs:
        raise HTTPException(422, {"message": "Đơn không hợp lệ.", "errors": errs})
    _apply(o, d, ctx.user.id)
    o.version += 1
    audit(db, ctx, "sales_order.update", "sales_order", o.id)
    db.commit()
    db.refresh(o)
    return _enrich(db, svc.sales_dict(o))


class StatusIn(BaseModel):
    status: Literal["draft", "confirmed", "completed", "cancelled"]
    version: int


@router.post("/sales/{oid}/status")
def change_status(oid: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(orders_write), db: Session = Depends(get_db)):
    o = _get(db, ctx, oid)
    if body.version != o.version:
        raise HTTPException(409, {"message": "Đơn đã được thay đổi ở nơi khác. Hãy tải lại.", "current": _enrich(db, svc.sales_dict(o))})
    if not engine.can_transition(o.status, body.status):
        raise HTTPException(409, f"Không thể chuyển từ '{o.status}' sang '{body.status}'.")
    d = svc.sales_dict(o)
    errs = engine.validate({**d, "partner_id": d["partner_id"]}, body.status)
    if errs and body.status != "cancelled":
        raise HTTPException(422, {"message": "Chưa đủ điều kiện chuyển trạng thái.", "errors": errs})
    prev = o.status
    o.status, o.version, o.updated_by = body.status, o.version + 1, ctx.user.id
    audit(db, ctx, "sales_order.status", "sales_order", o.id, {"from": prev, "to": body.status})
    db.commit()
    db.refresh(o)
    return _enrich(db, svc.sales_dict(o))


@router.delete("/sales/{oid}", status_code=204)
def delete_sales(oid: uuid.UUID, ctx: Ctx = Depends(orders_write), db: Session = Depends(get_db)):
    o = _get(db, ctx, oid)
    if o.status != "draft":
        raise HTTPException(409, "Chỉ đơn Nháp mới được xóa; đơn khác hãy Hủy để giữ lịch sử.")
    audit(db, ctx, "sales_order.delete", "sales_order", o.id, {"number": o.number})
    db.delete(o)
    db.commit()
