"""Additional expenses + TikTok manual day backfill (FR-EXP-*, FR-TT-03/04)."""
from __future__ import annotations

import uuid
from datetime import date as date_cls
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx
from ..engines.expenses import CHANNELS, validate_shares
from ..services import finance

router = APIRouter(tags=["expenses"])


class ExpenseIn(BaseModel):
    kind: Literal["fixed", "variable"] = "fixed"
    name: str = Field(min_length=1, max_length=200)
    category: str = ""
    budget_purpose: str = ""
    channel: Literal["all", "tiktok", "shopee", "retail"] = "all"
    channels: list[Literal["tiktok", "shopee", "retail"]] | None = None
    allocation_shares: dict[str, float] | None = None
    period_start: date_cls | None = None
    period_end: date_cls | None = None
    amount: float = Field(default=0, ge=0)
    status: Literal["draft", "approved"] = "draft"
    allocation_basis: Literal["days", "once", "gmv", "orders", "shirts"] = "days"
    driver: Literal["revenue", "order"] | None = None
    rate_percent: float | None = Field(default=None, gt=0, le=100)
    unit_amount: float | None = Field(default=None, ge=0)
    vat_rate: float = Field(default=0, ge=0, le=100)
    vat_included: bool = False
    deduct_vat: bool = False
    note: str = ""
    version: int | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "fixed":
            if not self.period_start:
                raise ValueError("Định phí cần ngày bắt đầu.")
            if self.period_end and self.period_end < self.period_start:
                raise ValueError("Kỳ chi phí không hợp lệ.")
            if self.allocation_basis != "once" and not self.period_end:
                raise ValueError("Phân bổ theo ngày/GMV/đơn/áo cần ngày kết thúc kỳ chi phí.")
            if self.allocation_shares is not None:
                if set(self.allocation_shares) - set(CHANNELS):
                    raise ValueError("Kênh phân bổ không hợp lệ.")
                if not validate_shares(self.allocation_shares):
                    raise ValueError("Tỷ lệ phân bổ ba kênh phải có tổng bằng 100%.")
                if len([v for v in self.allocation_shares.values() if v > 0]) > 1 and self.allocation_basis not in ("days", "once"):
                    raise ValueError("Nhiều kênh mới chỉ cho phân bổ theo ngày hoặc một ngày.")
        else:
            if self.driver == "revenue" and not self.rate_percent:
                raise ValueError("Biến phí theo doanh thu cần ratePercent trong (0, 100].")
            if self.driver == "order" and self.unit_amount is None:
                raise ValueError("Biến phí theo đơn cần đơn giá.")
            if self.driver is None:
                raise ValueError("Biến phí cần chọn driver (revenue hoặc order).")
        return self


def _apply(e: m.Expense, b: ExpenseIn) -> None:
    for k, v in b.model_dump(exclude={"version"}).items():
        setattr(e, k, v)


@router.get("/expenses")
def list_expenses(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.Expense).where(m.Expense.workspace_id == ctx.workspace_id).order_by(m.Expense.created_at.desc()))
    return [finance.expense_dict(e) for e in rows]


@router.post("/expenses", status_code=201)
def create_expense(body: ExpenseIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    e = m.Expense(workspace_id=ctx.workspace_id)
    _apply(e, body)
    e.version = 1
    db.add(e)
    db.flush()
    audit(db, ctx, "expense.create", "expense", e.id, {"name": e.name, "status": e.status})
    db.commit()
    return finance.expense_dict(e)


@router.put("/expenses/{eid}")
def update_expense(eid: uuid.UUID, body: ExpenseIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    e = db.get(m.Expense, eid)
    if not e or e.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy khoản chi.")
    if body.version is None or body.version != e.version:
        raise HTTPException(409, {"message": "Khoản chi đã thay đổi ở nơi khác.", "current": finance.expense_dict(e)})
    _apply(e, body)
    e.version += 1
    audit(db, ctx, "expense.update", "expense", e.id, {"status": e.status})
    db.commit()
    return finance.expense_dict(e)


@router.delete("/expenses/{eid}", status_code=204)
def delete_expense(eid: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    e = db.get(m.Expense, eid)
    if not e or e.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy khoản chi.")
    audit(db, ctx, "expense.delete", "expense", e.id, {"name": e.name})
    db.delete(e)
    db.commit()


# ---- TikTok manual days -------------------------------------------------------------------------

class ManualDayIn(BaseModel):
    date: date_cls
    enabled: bool = True
    source_note: str = Field(min_length=3, description="Nguồn số liệu (bắt buộc)")
    gmv: float = Field(ge=0)
    settle: float
    cogs: float = Field(ge=0, description="TỔNG giá vốn của ngày, không phải đơn giá một áo")
    ads: float = Field(default=0, ge=0)
    shirts: int = Field(default=0, ge=0)
    orders: int = Field(default=0, ge=0)
    fee_base: float = Field(default=0, ge=0)
    ads_in_file_total: float = Field(default=0, ge=0, description="ADS nhập tay đã nằm trong tổng nguồn")
    assumptions: dict = Field(default_factory=dict)
    version: int | None = None


def _day_dict(r: m.ManualPnlDay) -> dict:
    return {"date": r.date.isoformat(), "enabled": r.enabled, "source_note": r.source_note, "gmv": float(r.gmv), "settle": float(r.settle),
            "cogs": float(r.cogs), "ads": float(r.ads), "shirts": r.shirts, "orders": r.orders, "fee_base": float(r.fee_base),
            "ads_in_file_total": float(r.ads_in_file_total), "assumptions": r.assumptions, "version": r.version}


@router.get("/pnl/manual-days")
def list_manual_days(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.ManualPnlDay).where(m.ManualPnlDay.workspace_id == ctx.workspace_id).order_by(m.ManualPnlDay.date.desc()))
    return [_day_dict(r) for r in rows]


@router.put("/pnl/manual-days")
def upsert_manual_day(body: ManualDayIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """One manual entry per TikTok day. While enabled it REPLACES that whole day's automatic data (BR-09)."""
    r = db.scalar(select(m.ManualPnlDay).where(m.ManualPnlDay.workspace_id == ctx.workspace_id, m.ManualPnlDay.channel == "tiktok",
                                               m.ManualPnlDay.date == body.date))
    if r is None:
        r = m.ManualPnlDay(workspace_id=ctx.workspace_id, channel="tiktok", date=body.date, version=1)
        db.add(r)
    else:
        if body.version is not None and body.version != r.version:
            raise HTTPException(409, "Bản nhập tay đã thay đổi ở nơi khác.")
        r.version += 1
    for k, v in body.model_dump(exclude={"date", "version"}).items():
        setattr(r, k, v)
    audit(db, ctx, "manual_day.upsert", "manual_pnl_day", body.date.isoformat(), {"enabled": body.enabled})
    db.commit()
    return _day_dict(r)


@router.delete("/pnl/manual-days/{day}", status_code=204)
def delete_manual_day(day: date_cls, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    r = db.scalar(select(m.ManualPnlDay).where(m.ManualPnlDay.workspace_id == ctx.workspace_id, m.ManualPnlDay.date == day))
    if not r:
        raise HTTPException(404, "Không có bản nhập tay cho ngày này.")
    audit(db, ctx, "manual_day.delete", "manual_pnl_day", day.isoformat())
    db.delete(r)
    db.commit()
