"""Saved report versions: snapshot, provisional flag, lock (FR-RPT-02/03)."""
from __future__ import annotations

import json
import uuid
from datetime import date as date_cls, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx
from ..services import finance
from .pnl import _period, slim

router = APIRouter(prefix="/reports", tags=["reports"])


class SnapshotIn(BaseModel):
    channel: Literal["tiktok", "shopee", "retail", "all"]
    date_from: str
    date_to: str
    title: str = Field(default="", max_length=200)


def _row(s: m.Snapshot, with_data: bool = False) -> dict:
    d = {"id": str(s.id), "channel": s.channel, "period_start": s.period_start, "period_end": s.period_end, "revision": s.revision,
         "status": s.status, "title": s.title, "created_at": s.created_at, "closed_at": s.closed_at}
    if with_data:
        d["data"] = s.data
    else:
        t = (s.data or {}).get("total") or {}
        d["summary"] = {k: t.get(k) for k in ("gmv", "profit", "additional_expense", "profit_base")}
    return d


@router.post("", status_code=201)
def create_snapshot(body: SnapshotIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    a, b = _period(body.date_from, body.date_to)
    chans = None if body.channel == "all" else [body.channel]
    ov = finance.overview(db, ctx.workspace_id, a, b, chans)
    reports = {k: slim(v, 200) for k, v in ov["reports"].items()}
    provisional = not ov["all_ready"]
    data = {"channels": ov["channels"], "total": ov["total"], "expense_allocation": ov["expense_allocation"], "reports": reports,
            "settings": finance.get_settings(db, ctx.workspace_id), "calculation": "pnl-v7/retail-1",
            "taken_at": datetime.now(timezone.utc).isoformat()}
    data = json.loads(json.dumps(data, default=str))  # freeze: later source changes never alter this version
    rev = (db.scalar(select(func.max(m.Snapshot.revision)).where(
        m.Snapshot.workspace_id == ctx.workspace_id, m.Snapshot.channel == body.channel,
        m.Snapshot.period_start == date_cls.fromisoformat(a), m.Snapshot.period_end == date_cls.fromisoformat(b))) or 0) + 1
    s = m.Snapshot(workspace_id=ctx.workspace_id, channel=body.channel, period_start=date_cls.fromisoformat(a),
                   period_end=date_cls.fromisoformat(b), revision=rev, status="provisional" if provisional else "saved",
                   title=body.title or f"Báo cáo {body.channel} {a} → {b}", data=data, created_by=ctx.user.id)
    db.add(s)
    db.flush()
    audit(db, ctx, "report.create", "snapshot", s.id, {"channel": body.channel, "revision": rev, "status": s.status})
    db.commit()
    return _row(s)


@router.get("")
def list_snapshots(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.Snapshot).where(m.Snapshot.workspace_id == ctx.workspace_id).order_by(m.Snapshot.created_at.desc()).limit(200))
    return [_row(s) for s in rows]


def _get(db: Session, ctx: Ctx, sid: uuid.UUID) -> m.Snapshot:
    s = db.get(m.Snapshot, sid)
    if not s or s.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy báo cáo.")
    return s


@router.get("/{sid}")
def get_snapshot(sid: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    return _row(_get(db, ctx, sid), with_data=True)


class CloseIn(BaseModel):
    acknowledge_provisional: bool = False


@router.post("/{sid}/close")
def close_snapshot(sid: uuid.UUID, body: CloseIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    s = _get(db, ctx, sid)
    if s.status == "closed":
        return _row(s)
    if s.status == "provisional":
        if s.channel in ("shopee", "retail"):
            raise HTTPException(409, "Báo cáo tạm tính của Shopee/Bán lẻ chưa đủ nguồn nên không thể khóa. Bổ sung dữ liệu rồi lưu bản mới.")
        if not body.acknowledge_provisional:
            raise HTTPException(409, "Báo cáo thiếu điều kiện nguồn. Xác nhận rõ nếu vẫn muốn khóa.")
    s.status, s.closed_at, s.closed_by = "closed", datetime.now(timezone.utc), ctx.user.id
    audit(db, ctx, "report.close", "snapshot", s.id)
    db.commit()
    return _row(s)


@router.delete("/{sid}", status_code=204)
def delete_snapshot(sid: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    s = _get(db, ctx, sid)
    if s.status in ("closed", "verified"):
        raise HTTPException(409, "Báo cáo đã khóa hoặc đã đối soát không thể xóa.")
    audit(db, ctx, "report.delete", "snapshot", s.id)
    try:
        db.delete(s)
        db.commit()
    except DBAPIError as e:  # trigger guard (defence in depth)
        db.rollback()
        raise HTTPException(409, "Cơ sở dữ liệu từ chối xóa báo cáo đã khóa.") from e
