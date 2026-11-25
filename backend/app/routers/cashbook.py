"""Cash book, budgets, goals, alerts, reconciliation (FR-FIN-01..03, FR-REC-01)."""
from __future__ import annotations

from datetime import date as date_cls, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx
from ..engines.common import norm, parse_num, to_iso_date
from ..services import finance
from .pnl import _period

router = APIRouter(tags=["cashbook"])


# ---- cash book (never auto-created from orders/expenses) -----------------------------------------

class CashIn(BaseModel):
    date: date_cls
    direction: Literal["in", "out"]
    amount: int = Field(gt=0, le=10**12)
    category: str = ""
    description: str = ""
    channel: Literal["all", "tiktok", "shopee", "retail"] = "all"


def _cash(c: m.CashEntry) -> dict:
    return {"id": str(c.id), "date": c.date, "direction": c.direction, "amount": c.amount, "category": c.category,
            "description": c.description, "channel": c.channel}


@router.get("/cashbook")
def list_cash(date_from: str | None = None, date_to: str | None = None, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    q = select(m.CashEntry).where(m.CashEntry.workspace_id == ctx.workspace_id)
    if date_from:
        q = q.where(m.CashEntry.date >= date_cls.fromisoformat(date_from))
    if date_to:
        q = q.where(m.CashEntry.date <= date_cls.fromisoformat(date_to))
    rows = list(db.scalars(q.order_by(m.CashEntry.date.desc(), m.CashEntry.created_at.desc()).limit(1000)))
    inflow = sum(r.amount for r in rows if r.direction == "in")
    outflow = sum(r.amount for r in rows if r.direction == "out")
    return {"entries": [_cash(r) for r in rows], "total_in": inflow, "total_out": outflow, "net": inflow - outflow}


@router.post("/cashbook", status_code=201)
def add_cash(body: CashIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    c = m.CashEntry(workspace_id=ctx.workspace_id, created_by=ctx.user.id, **body.model_dump())
    db.add(c)
    db.flush()
    audit(db, ctx, "cash.create", "cash_entry", c.id, {"amount": c.amount, "direction": c.direction})
    db.commit()
    return _cash(c)


@router.delete("/cashbook/{cid}", status_code=204)
def delete_cash(cid: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    import uuid
    try:
        cuid = uuid.UUID(cid)
    except ValueError:
        raise HTTPException(422, "Mã khoản thu chi không hợp lệ.")
    c = db.get(m.CashEntry, cuid)
    if not c or c.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy.")
    audit(db, ctx, "cash.delete", "cash_entry", c.id)
    db.delete(c)
    db.commit()


# ---- budgets & goals -----------------------------------------------------------------------------

class BudgetIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    category: str = Field(min_length=1, max_length=100)
    channel: Literal["all", "tiktok", "shopee", "retail"] = "all"
    amount: int = Field(ge=0, le=10**12)


@router.get("/budgets")
def list_budgets(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.Budget).where(m.Budget.workspace_id == ctx.workspace_id).order_by(m.Budget.month.desc(), m.Budget.category))
    return [{"id": r.id, "month": r.month, "category": r.category, "channel": r.channel, "amount": r.amount} for r in rows]


@router.post("/budgets", status_code=201)
def add_budget(body: BudgetIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    b = m.Budget(workspace_id=ctx.workspace_id, **body.model_dump())
    db.add(b)
    db.commit()
    return {"id": b.id, **body.model_dump()}


@router.delete("/budgets/{bid}", status_code=204)
def delete_budget(bid: int, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    b = db.get(m.Budget, bid)
    if not b or b.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy.")
    db.delete(b)
    db.commit()


class GoalIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    metric: Literal["revenue", "profit"]
    channel: Literal["all", "tiktok", "shopee", "retail"] = "all"
    target: float = Field(gt=0)
    source: Literal["live", "manual"] = "live"
    manual_value: float | None = None


def _month_range(month: str) -> tuple[str, str]:
    y, mo = int(month[:4]), int(month[5:])
    start = date_cls(y, mo, 1)
    end = (date_cls(y + (mo // 12), mo % 12 + 1, 1)) - timedelta(days=1)
    return start.isoformat(), end.isoformat()


@router.get("/goals")
def list_goals(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    out = []
    for g in db.scalars(select(m.GoalPlan).where(m.GoalPlan.workspace_id == ctx.workspace_id).order_by(m.GoalPlan.month.desc())):
        actual = None
        if g.source == "manual":
            actual = float(g.manual_value or 0)
        else:
            a, b = _month_range(g.month)
            ov = finance.overview(db, ctx.workspace_id, a, b, None if g.channel == "all" else [g.channel])
            actual = ov["total"]["gmv" if g.metric == "revenue" else "profit"]
        out.append({"id": g.id, "month": g.month, "metric": g.metric, "channel": g.channel, "target": float(g.target), "source": g.source,
                    "actual": actual, "progress": (actual / float(g.target)) if g.target else 0})
    return out


@router.post("/goals", status_code=201)
def add_goal(body: GoalIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    g = m.GoalPlan(workspace_id=ctx.workspace_id, **body.model_dump())
    db.add(g)
    db.commit()
    return {"id": g.id}


@router.delete("/goals/{gid}", status_code=204)
def delete_goal(gid: int, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    g = db.get(m.GoalPlan, gid)
    if not g or g.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy.")
    db.delete(g)
    db.commit()


# ---- alerts -------------------------------------------------------------------------------------

@router.get("/alerts")
def alerts(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    date_from, date_to = _period(date_from, date_to)
    ov = finance.overview(db, ctx.workspace_id, date_from, date_to)
    out: list[dict] = []
    for c in ov["channels"]:
        for w in c["warnings"]:
            out.append({"severity": "warning", "channel": c["channel"], "code": "data-quality", "message": w})
        if c["profit"] < 0 and c["gmv"] > 0:
            out.append({"severity": "danger", "channel": c["channel"], "code": "negative-profit",
                        "message": f"Kênh {c['channel']} đang lỗ trong kỳ."})
    for u in ov["expense_allocation"]["unmatched"]:
        out.append({"severity": "warning", "channel": u.get("channel", "all"), "code": "expense-unmatched",
                    "message": f"Chi phí '{u['name']}': {u.get('reason', 'thiếu căn cứ phân bổ')}"})
    cutoff = date_cls.today() - timedelta(days=7)
    stale = db.scalar(select(func.count()).select_from(m.RetailOrder).where(
        m.RetailOrder.workspace_id == ctx.workspace_id, m.RetailOrder.status == "draft", m.RetailOrder.date < cutoff))
    if stale:
        out.append({"severity": "info", "channel": "retail", "code": "stale-drafts", "message": f"{stale} đơn Nháp quá 7 ngày chưa xử lý."})
    # budget overruns for the months touched by the period (approved fixed + variable of the same category)
    months = {date_from[:7], date_to[:7]}
    for b in db.scalars(select(m.Budget).where(m.Budget.workspace_id == ctx.workspace_id, m.Budget.month.in_(months))):
        spent = sum(float(line["amount"]) for line in ov["expense_allocation"]["lines"]
                    if _category_of(db, ctx, line["expense_id"]) == b.category)
        if spent > b.amount > 0:
            out.append({"severity": "danger", "channel": b.channel, "code": "budget-overrun",
                        "message": f"Ngân sách '{b.category}' {b.month} vượt: {spent:,.0f} / {b.amount:,.0f}"})
    return out


def _category_of(db: Session, ctx: Ctx, expense_id: str) -> str:
    import uuid
    e = db.get(m.Expense, uuid.UUID(expense_id))
    return e.category if e else ""


# ---- reconciliation -----------------------------------------------------------------------------

def _amount_of(fields: dict) -> float | None:
    prefs = ("SO TIEN", "AMOUNT", "GHI CO", "CREDIT", "TONG")
    for p in prefs:
        for k, v in fields.items():
            if p in norm(k):
                n = parse_num(v)
                if n:
                    return abs(n)
    return None


@router.get("/reconcile")
def reconcile(date_from: str, date_to: str, source: Literal["tiktok", "shopee"] = "tiktok",
              ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """Payout vs bank matching (exact amount within 3 days). Provisional P&L is NOT proof of cash received."""
    date_from, date_to = _period(date_from, date_to)
    a, b = date_cls.fromisoformat(date_from), date_cls.fromisoformat(date_to)

    def facts(kind: str):
        return list(db.scalars(select(m.FactRow).where(
            m.FactRow.workspace_id == ctx.workspace_id, m.FactRow.kind == kind,
            (m.FactRow.row_date.is_(None)) | ((m.FactRow.row_date >= a - timedelta(days=5)) & (m.FactRow.row_date <= b + timedelta(days=5))))))

    payouts = [r for r in facts("payoutRows") if r.payload.get("source") == source]
    banks = facts("bankRows")
    matched, unmatched_p = [], []
    used: set[int] = set()
    for p in payouts:
        amt = _amount_of(p.payload.get("fields", {}))
        if amt is None:
            unmatched_p.append({"key": p.key, "reason": "Không đọc được số tiền"})
            continue
        hit = None
        for bk in banks:
            if bk.id in used:
                continue
            ba = _amount_of(bk.payload.get("fields", {}))
            if ba is not None and abs(ba - amt) < 1 and (p.row_date is None or bk.row_date is None or abs((bk.row_date - p.row_date).days) <= 3):
                hit = bk
                break
        if hit:
            used.add(hit.id)
            matched.append({"payout": p.key, "bank": hit.key, "amount": amt, "payout_date": p.row_date, "bank_date": hit.row_date})
        else:
            unmatched_p.append({"key": p.key, "amount": amt, "date": p.row_date, "reason": "Chưa thấy giao dịch ngân hàng tương ứng"})
    unmatched_b = [{"key": bk.key, "amount": _amount_of(bk.payload.get("fields", {})), "date": bk.row_date} for bk in banks if bk.id not in used]
    settle = facts("settlementRows")
    return {"source": source, "payout_rows": len(payouts), "bank_rows": len(banks), "settlement_rows": len([s for s in settle if s.payload.get("source") == source]),
            "matched": matched, "payout_unmatched": unmatched_p, "bank_unmatched": unmatched_b[:200],
            "note": "P&L tạm tính và P&L nhập tay không phải bằng chứng tiền đã về; chỉ payout/ngân hàng thực tế mới xác nhận."}
