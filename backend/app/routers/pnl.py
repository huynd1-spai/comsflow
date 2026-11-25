"""Live P&L per channel and the cross-channel overview (FR-RPT-01)."""
from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx, finance_ctx
from ..services import finance

router = APIRouter(prefix="/pnl", tags=["pnl"])


def _period(date_from: str, date_to: str) -> tuple[str, str]:
    try:
        a, b = date_cls.fromisoformat(date_from), date_cls.fromisoformat(date_to)
    except ValueError:
        raise HTTPException(422, "Ngày không hợp lệ (định dạng YYYY-MM-DD).")
    if a > b:
        raise HTTPException(422, "Ngày bắt đầu phải trước ngày kết thúc.")
    if (b - a).days > 400:
        raise HTTPException(422, "Kỳ báo cáo tối đa 400 ngày.")
    return a.isoformat(), b.isoformat()


def slim(report: dict, max_rows: int = 300) -> dict:
    """Keep payloads small for the UI: cap long detail lists but keep totals untouched."""
    out = dict(report)
    for k in ("orders", "detail"):
        if isinstance(out.get(k), list) and len(out[k]) > max_rows:
            out[k + "_truncated"] = len(out[k])
            out[k] = out[k][:max_rows]
    if "quality" in out and isinstance(out["quality"], dict):
        q = dict(out["quality"])
        for k in ("missingCostDetails", "comboReviewDetails"):
            if isinstance(q.get(k), list):
                q[k] = q[k][:100]
        out["quality"] = q
    return out


@router.get("/overview")
def overview(date_from: str, date_to: str, channels: str | None = None, detail: bool = False,
             ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    ch = [c for c in (channels or "").split(",") if c] or None
    res = finance.overview(db, ctx.workspace_id, a, b, ch)
    res["reports"] = {k: (slim(v) if detail else {"daily": v.get("daily", []), "warnings": v.get("warnings", [])})
                      for k, v in res["reports"].items()}
    return res


@router.get("/tiktok")
def tiktok(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    rep = finance.tiktok_report(db, ctx.workspace_id, a, b)
    return slim(rep)


@router.get("/shopee")
def shopee(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return slim(finance.shopee_report(db, ctx.workspace_id, a, b))


@router.get("/retail")
def retail(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return finance.retail_report(db, ctx.workspace_id, a, b)
