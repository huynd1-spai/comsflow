"""Shared stock ledger API (used by the Production stock page and any module that needs on-hand numbers)."""
from __future__ import annotations

from datetime import date as date_cls, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx
from ..models_inventory import StockMovement
from ..services import inventory as inv
from .pnl import _period

router = APIRouter(prefix="/inventory", tags=["inventory"])


def _mv(x: StockMovement) -> dict:
    return {"id": x.id, "product_code": x.product_code, "variation": x.variation, "warehouse_id": x.warehouse_id, "qty": x.qty,
            "reason": x.reason, "ref_type": x.ref_type, "ref_id": x.ref_id, "unit_cost": x.unit_cost, "note": x.note, "at": x.at}


@router.get("/levels")
def levels(warehouse_id: int | None = None, ctx: Ctx = Depends(module_ctx("production")), db: Session = Depends(get_db)):
    """On-hand per product code (sum of movements) joined with Master Data names."""
    lv = inv.stock_levels(db, ctx.workspace_id, warehouse_id)
    names = {p.code.upper(): p.name for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ctx.workspace_id))}
    codes = sorted(set(lv) | set(names))
    return [{"product_code": c, "name": names.get(c, ""), "on_hand": lv.get(c, 0), "in_master": c in names} for c in codes]


@router.get("/movements")
def movements(product_code: str | None = None, reason: str | None = None, date_from: str | None = None, date_to: str | None = None,
              limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(module_ctx("production")), db: Session = Depends(get_db)):
    for d in (date_from, date_to):
        if d:
            try:
                date_cls.fromisoformat(d)
            except ValueError:
                raise HTTPException(422, "Ngày không hợp lệ (định dạng YYYY-MM-DD).")
    q = select(StockMovement).where(StockMovement.workspace_id == ctx.workspace_id)
    if product_code:
        q = q.where(StockMovement.product_code == product_code.strip().upper())
    if reason:
        q = q.where(StockMovement.reason == reason)
    if date_from:
        q = q.where(StockMovement.at >= date_cls.fromisoformat(date_from))
    if date_to:
        q = q.where(StockMovement.at < date_cls.fromisoformat(date_to) + timedelta(days=1))
    return [_mv(x) for x in db.scalars(q.order_by(StockMovement.at.desc(), StockMovement.id.desc()).limit(limit))]


class AdjustIn(BaseModel):
    product_code: str = Field(min_length=1, max_length=60)
    qty: int = Field(description="signed: + adds stock, - removes")
    warehouse_id: int | None = None
    reason: Literal["adjust", "scrap", "receipt"] = "adjust"
    note: str = Field(min_length=3, description="required: why is the stock changed?")


@router.post("/adjust", status_code=201)
def adjust(body: AdjustIn, ctx: Ctx = Depends(module_ctx("production", write=True)), db: Session = Depends(get_db)):
    if body.qty == 0:
        raise HTTPException(422, "Số lượng điều chỉnh phải khác 0.")
    mv = inv.add_movement(db, ctx.workspace_id, body.product_code, body.qty, body.reason, warehouse_id=body.warehouse_id,
                          ref_type="manual", note=body.note, user_id=ctx.user.id)
    audit(db, ctx, "inventory.adjust", "stock", body.product_code, {"qty": body.qty, "reason": body.reason})
    db.commit()
    db.refresh(mv)
    return _mv(mv)


class SyncIn(BaseModel):
    date_from: str
    date_to: str


@router.post("/sync-sales")
def sync_sales(body: SyncIn, ctx: Ctx = Depends(module_ctx("production", write=True)), db: Session = Depends(get_db)):
    """Record sale-unit outflow from orders as ledger rows (idempotent per day and product)."""
    a, b = _period(body.date_from, body.date_to)
    res = inv.sync_sales(db, ctx.workspace_id, a, b, ctx.user.id)
    audit(db, ctx, "inventory.sync_sales", "stock", "", {"from": a, "to": b, **res})
    db.commit()
    return res


@router.get("/units-sold")
def units_sold(date_from: str, date_to: str, ctx: Ctx = Depends(module_ctx("production")), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return [{"product_code": c, "units": q} for c, q in sorted(inv.units_sold(db, ctx.workspace_id, a, b).items(), key=lambda t: -t[1])]
