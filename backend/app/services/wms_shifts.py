"""Working shifts, as in the reference app: a shift is an absolute time window, at one warehouse, assigned to an account.
Scanning out and receiving returns require an active one.

The existing schedule already says exactly that: an assignment (date + shift template + warehouse) of a staff profile linked
to an account is the window [date start, date end] (next day when end <= start). "Mở ca cho tôi" adds an assignment that
runs from now to the end of the Vietnam day, using a hidden template (status "quick")."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import wms as eng
from ..models_wms import ShiftAssignment, WmsShift, WmsStaff

NO_SHIFT_MESSAGE = ("Chưa có ca đang hoạt động, đúng kho và được phân công cho bạn. "
                    "Quản lý bấm “Mở ca cho tôi” hoặc phân ca ở mục Nhân viên & ca làm việc.")


def staff_of_user(db: Session, ws: uuid.UUID, user_id: uuid.UUID) -> WmsStaff | None:
    return db.scalar(select(WmsStaff).where(WmsStaff.workspace_id == ws, WmsStaff.user_id == user_id, WmsStaff.status == "active"))


def active_shifts(db: Session, ws: uuid.UUID, user_id: uuid.UUID, now: datetime | None = None) -> list[dict]:
    """The caller's shifts that are running right now (yesterday's overnight shifts included), newest first."""
    now = now or datetime.now(timezone.utc)
    staff = staff_of_user(db, ws, user_id)
    if staff is None:
        return []
    today = now.astimezone(eng.VN_TZ).date()
    rows = db.execute(select(ShiftAssignment, WmsShift).join(WmsShift, WmsShift.id == ShiftAssignment.shift_id)
                      .where(ShiftAssignment.workspace_id == ws, ShiftAssignment.staff_id == staff.id,
                             ShiftAssignment.date.in_((today, today - timedelta(days=1))))).all()
    out = []
    for a, sh in rows:
        starts, ends = eng.shift_window(a.date, sh.start_time, sh.end_time)
        if sh.status != "inactive" and starts <= now < ends:
            out.append({"id": str(a.id), "shift_id": sh.id, "staff_id": staff.id, "name": sh.name, "warehouse_id": a.warehouse_id,
                        "starts_at": starts, "ends_at": ends})
    return sorted(out, key=lambda r: r["starts_at"], reverse=True)


def require_shift(db: Session, ctx: Ctx, warehouse_id: int | None, assignment_id: str | None = None) -> dict:
    if warehouse_id is None:
        raise HTTPException(422, {"message": "Chọn kho trước khi quét.", "errors": ["Thiếu kho."]})
    for s in active_shifts(db, ctx.workspace_id, ctx.user.id):
        if s["warehouse_id"] == warehouse_id and (not assignment_id or s["id"] == str(assignment_id)):
            return s
    raise HTTPException(409, {"message": NO_SHIFT_MESSAGE, "errors": [NO_SHIFT_MESSAGE]})


def shift_view(s: dict) -> dict:
    return {"id": s["id"], "name": s["name"], "warehouse_id": s["warehouse_id"],
            "starts_at": s["starts_at"].astimezone(timezone.utc).isoformat(), "ends_at": s["ends_at"].astimezone(timezone.utc).isoformat()}


def start_own_shift(db: Session, ctx: Ctx, warehouse_id: int, now: datetime | None = None) -> dict:
    """Open a shift for yourself at one warehouse until the end of the Vietnam day. Repeating it returns the open one."""
    ws = ctx.workspace_id
    now = now or datetime.now(timezone.utc)
    wh = db.get(m.Warehouse, warehouse_id)
    if not wh or wh.workspace_id != ws:
        raise HTTPException(404, "Không tìm thấy kho.")
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"shift:{ws}:{ctx.user.id}:{warehouse_id}"})
    for s in active_shifts(db, ws, ctx.user.id, now):
        if s["warehouse_id"] == warehouse_id:
            db.commit()
            return shift_view(s)
    staff = db.scalar(select(WmsStaff).where(WmsStaff.workspace_id == ws, WmsStaff.user_id == ctx.user.id))
    if staff is None:
        staff = WmsStaff(workspace_id=ws, code=f"TK-{ctx.user.id.hex[:8].upper()}", name=(ctx.user.full_name or ctx.user.email)[:150],
                         phone="", user_id=ctx.user.id, status="active", version=1)
        db.add(staff)
        db.flush()
    elif staff.status != "active":
        raise HTTPException(409, "Hồ sơ nhân viên của bạn đang ở trạng thái Ngừng.")
    local = now.astimezone(eng.VN_TZ)
    start = time(local.hour, local.minute)
    name = f"Ca nhanh {start:%H:%M} · {wh.code}"[:80]
    template = db.scalar(select(WmsShift).where(WmsShift.workspace_id == ws, WmsShift.name == name))
    if template is None:
        template = WmsShift(workspace_id=ws, name=name, start_time=start, end_time=time(0, 0), status="quick", version=1)
        db.add(template)
        db.flush()
    day: date = local.date()
    a = db.scalar(select(ShiftAssignment).where(ShiftAssignment.workspace_id == ws, ShiftAssignment.date == day,
                                                ShiftAssignment.staff_id == staff.id, ShiftAssignment.shift_id == template.id))
    if a is None:
        a = ShiftAssignment(workspace_id=ws, date=day, staff_id=staff.id, shift_id=template.id, warehouse_id=warehouse_id)
        db.add(a)
        db.flush()
    audit(db, ctx, "wms.shift.start_self", "wms_assignment", a.id, {"warehouse_id": warehouse_id, "date": day.isoformat()})
    db.commit()
    starts, ends = eng.shift_window(day, template.start_time, template.end_time)
    return shift_view({"id": str(a.id), "name": template.name, "warehouse_id": warehouse_id, "starts_at": starts, "ends_at": ends})
