"""HTTP API of the wms module (owned by the wms agent). Mounted under /api/wms."""
from __future__ import annotations

import re
import uuid
from datetime import date as date_cls
from datetime import time as time_cls
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx, role_ctx
from ..engines import wms as eng
from ..models_wms import ScanLog, ShiftAssignment, Shipment, WmsShift, WmsStaff
from ..services import wms as svc
from ..services import wms_import, wms_reconcile, wms_stats, wms_tasks
from .pnl import _period

router = APIRouter(prefix="/wms", tags=["wms"])
read = module_ctx("wms")
write = module_ctx("wms", write=True)
manage = role_ctx(*m.MASTER_WRITE_ROLES)  # staff / shifts / schedule / bulk tasks: owner, admin, manager
MAX_UPLOAD = 40 * 1024 * 1024


# ================================================================== reference data for pickers

@router.get("/warehouses")
def warehouses(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ctx.workspace_id, m.Warehouse.status == "active").order_by(m.Warehouse.code))
    return [{"id": w.id, "code": w.code, "name": w.name} for w in rows]


def _carrier(p: m.Partner) -> dict:
    return {"id": str(p.id), "code": p.code, "name": p.name, "status": p.status, "tracking_prefixes": eng.parse_prefixes(p.extra)}


@router.get("/carriers")
def carriers(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.Partner).where(m.Partner.workspace_id == ctx.workspace_id, m.Partner.type == "carrier").order_by(m.Partner.name))
    return [_carrier(p) for p in rows]


class PrefixesIn(BaseModel):
    tracking_prefixes: list[str] = Field(default_factory=list, max_length=50)


@router.put("/carriers/{cid}/prefixes")
def set_prefixes(cid: uuid.UUID, body: PrefixesIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    """Stores Partner.extra['tracking_prefixes'] (used to infer the carrier from a scanned code). Master Data stays the owner of the partner."""
    p = svc.get_carrier(db, ctx.workspace_id, cid)
    prefixes = []
    for x in body.tracking_prefixes:
        n = eng.normalize_code(x)
        if n and n not in prefixes:
            if len(n) > 20:
                raise HTTPException(422, "Tiền tố mã vận đơn tối đa 20 ký tự.")
            prefixes.append(n)
    p.extra = {**(p.extra or {}), "tracking_prefixes": prefixes}
    audit(db, ctx, "wms.carrier.prefixes", "partner", p.id, {"prefixes": prefixes})
    db.commit()
    return _carrier(p)


# ================================================================== scan

class ScanIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    warehouse_id: int | None = None
    order_ref: str | None = Field(default=None, max_length=120)
    order_channel: str | None = None
    create_if_missing: bool = True


@router.post("/scan")
def scan(body: ScanIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Always 200 for a processed scan (result: ok | ok_new | duplicate | rejected | not_found); 422 only for an unusable code."""
    return svc.scan(db, ctx, body.code, body.warehouse_id, body.order_ref, body.order_channel, body.create_if_missing)


@router.get("/scan/context")
def scan_context(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    staff = svc.staff_of_user(db, ws, ctx.user.id)
    shift = svc.shift_of_staff(db, ws, staff, None, svc.now_utc())
    return {"staff": {"id": str(staff.id), "code": staff.code, "name": staff.name} if staff else None,
            "shift": {"id": str(shift.id), "name": shift.name, "start": shift.start_time.strftime("%H:%M"), "end": shift.end_time.strftime("%H:%M")} if shift else None,
            "user": {"id": str(ctx.user.id), "name": ctx.user.full_name or ctx.user.email}, **svc.counters(db, ws, ctx.user.id)}


@router.get("/scan/recent")
def scan_recent(limit: int = Query(20, ge=1, le=100), mine: bool = False, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.recent_scans(db, ctx.workspace_id, ctx.user.id if mine else None, limit)


# ================================================================== shipments

class ShipmentIn(BaseModel):
    tracking_code: str = Field(min_length=1, max_length=200)
    carrier_id: uuid.UUID | None = None
    carrier_name: str = Field(default="", max_length=150)
    order_channel: str = ""
    order_ref: str = Field(default="", max_length=120)
    order_number: str = Field(default="", max_length=120)
    warehouse_id: int | None = None
    ship_date: date_cls | None = None
    note: str = Field(default="", max_length=2000)


class ShipmentPatch(BaseModel):
    version: int
    note: str | None = Field(default=None, max_length=2000)
    carrier_id: uuid.UUID | None = None
    carrier_name: str | None = Field(default=None, max_length=150)
    order_channel: str | None = None
    order_ref: str | None = Field(default=None, max_length=120)
    order_number: str | None = Field(default=None, max_length=120)


class CancelIn(BaseModel):
    version: int
    reason: str = Field(default="", max_length=300)


@router.get("/shipments")
def list_shipments(status: str | None = None, carrier_id: uuid.UUID | None = None, warehouse_id: int | None = None, q: str | None = None,
                   date_from: date_cls | None = None, date_to: date_cls | None = None, unlinked: bool = False,
                   handover_id: uuid.UUID | None = None, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                   ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    bad = [x for x in (status or "").split(",") if x and x not in ("created", "scanned", "handed_over", "cancelled")]
    if bad:
        raise HTTPException(422, "Trạng thái vận đơn không hợp lệ.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Ngày bắt đầu phải trước ngày kết thúc.")
    return svc.list_shipments(db, ctx.workspace_id, status=status, carrier_id=carrier_id, warehouse_id=warehouse_id, q=q, date_from=date_from,
                              date_to=date_to, unlinked=unlinked, handover_id=handover_id, limit=limit, offset=offset)


@router.post("/shipments", status_code=201)
def create_shipment(body: ShipmentIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    s = svc.create_shipment(db, ctx, body.model_dump())
    return svc.one_shipment(db, ctx.workspace_id, s)


@router.post("/shipments/import")
async def import_shipments(file: UploadFile = File(...), dry_run: bool = Form(True), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File vượt giới hạn 40 MiB.")
    rows = wms_import.parse(data, file.filename or "")
    p = wms_import.plan(db, ctx.workspace_id, rows)
    if dry_run:
        return wms_import.summarize(p, True, file.filename or "")
    return wms_import.commit(db, ctx, p, file.filename or "")


@router.get("/shipments/{sid}")
def get_shipment(sid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.shipment_detail(db, ctx.workspace_id, svc.get_shipment(db, ctx.workspace_id, sid))


@router.put("/shipments/{sid}")
def update_shipment(sid: uuid.UUID, body: ShipmentPatch, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    fields = body.model_fields_set - {"version"}
    s = svc.update_shipment(db, ctx, sid, body.model_dump(), fields | {"version"})
    return svc.one_shipment(db, ctx.workspace_id, s)


@router.post("/shipments/{sid}/cancel")
def cancel_shipment(sid: uuid.UUID, body: CancelIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return svc.one_shipment(db, ctx.workspace_id, svc.cancel_shipment(db, ctx, sid, body.version, body.reason))


@router.delete("/shipments/{sid}", status_code=204)
def delete_shipment(sid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    svc.delete_shipment(db, ctx, sid)


# ================================================================== handovers

class HandoverIn(BaseModel):
    carrier_id: uuid.UUID | None = None
    carrier_name: str = Field(default="", max_length=150)
    warehouse_id: int | None = None
    note: str = Field(default="", max_length=2000)


class HandoverPatch(BaseModel):
    version: int
    note: str | None = Field(default=None, max_length=2000)
    warehouse_id: int | None = None


class HandoverScanIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)


class ConfirmIn(BaseModel):
    version: int
    carrier_count: int
    note: str | None = Field(default=None, max_length=2000)


class HandoverCancelIn(BaseModel):
    version: int
    reason: str = Field(default="", max_length=300)


@router.get("/handovers")
def list_handovers(status: str | None = None, carrier_id: uuid.UUID | None = None, date_from: date_cls | None = None,
                   date_to: date_cls | None = None, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                   ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.list_handovers(db, ctx.workspace_id, status=status, carrier_id=carrier_id, date_from=date_from, date_to=date_to, limit=limit, offset=offset)


@router.post("/handovers", status_code=201)
def create_handover(body: HandoverIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    h = svc.create_handover(db, ctx, body.carrier_id, body.carrier_name, body.warehouse_id, body.note)
    return svc.one_handover(db, ctx.workspace_id, h, True)


@router.get("/handovers/{hid}")
def get_handover(hid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.one_handover(db, ctx.workspace_id, svc.get_handover(db, ctx.workspace_id, hid), True)


@router.put("/handovers/{hid}")
def update_handover(hid: uuid.UUID, body: HandoverPatch, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    h = svc.update_handover(db, ctx, hid, body.version, body.note, body.warehouse_id, "warehouse_id" in body.model_fields_set)
    return svc.one_handover(db, ctx.workspace_id, h, True)


@router.post("/handovers/{hid}/scan")
def handover_scan(hid: uuid.UUID, body: HandoverScanIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Add a scanned parcel to an open handover. Always 200 for a processed code (ok | duplicate | rejected | not_found)."""
    return svc.handover_scan(db, ctx, hid, body.code)


@router.delete("/handovers/{hid}/shipments/{sid}")
def handover_remove(hid: uuid.UUID, sid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    h = svc.handover_remove(db, ctx, hid, sid)
    return svc.one_handover(db, ctx.workspace_id, h, True)


@router.post("/handovers/{hid}/confirm")
def confirm_handover(hid: uuid.UUID, body: ConfirmIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    h = svc.confirm_handover(db, ctx, hid, body.version, body.carrier_count, body.note)
    return svc.one_handover(db, ctx.workspace_id, h, True)


@router.post("/handovers/{hid}/cancel")
def cancel_handover(hid: uuid.UUID, body: HandoverCancelIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    h = svc.cancel_handover(db, ctx, hid, body.version, body.reason)
    return svc.one_handover(db, ctx.workspace_id, h, True)


# ================================================================== reconcile & stats

@router.get("/reconcile")
def reconcile(date_from: str, date_to: str, stale_hours: int = Query(24, ge=1, le=2160), channels: str | None = None,
              ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return wms_reconcile.reconcile(db, ctx.workspace_id, a, b, stale_hours, [c for c in (channels or "").split(",") if c] or None)


@router.get("/stats")
def stats(date_from: str, date_to: str, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return wms_stats.stats(db, ctx.workspace_id, a, b)


# ================================================================== staff, shifts, schedule

_CODE = re.compile(r"^[A-Za-z0-9._\-/]{1,40}$")
Status = Literal["active", "inactive"]


def _hhmm(v: str) -> time_cls:
    try:
        h, mi = v.split(":")[:2]
        return time_cls(int(h), int(mi))
    except (ValueError, AttributeError):
        raise ValueError("Giờ phải có dạng HH:MM.")


class StaffIn(BaseModel):
    code: str
    name: str = Field(min_length=1, max_length=150)
    phone: str = Field(default="", max_length=40)
    user_id: uuid.UUID | None = None
    status: Status = "active"
    version: int | None = None

    @field_validator("code")
    @classmethod
    def _code_ok(cls, v: str) -> str:
        v = (v or "").strip().upper()
        if not _CODE.match(v):
            raise ValueError("Mã nhân viên chỉ gồm chữ, số và . _ - / (tối đa 40 ký tự).")
        return v


class ShiftIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    start_time: str
    end_time: str
    status: Status = "active"
    version: int | None = None

    @field_validator("start_time", "end_time")
    @classmethod
    def _t(cls, v: str) -> str:
        _hhmm(v)
        return v


class AssignIn(BaseModel):
    date: date_cls
    staff_id: uuid.UUID
    shift_id: uuid.UUID
    warehouse_id: int | None = None


def _staff_dict(s: WmsStaff, users: dict) -> dict:
    return {"id": str(s.id), "code": s.code, "name": s.name, "phone": s.phone, "user_id": str(s.user_id) if s.user_id else None,
            "user_email": users.get(s.user_id), "status": s.status, "version": s.version}


def _shift_dict(s: WmsShift) -> dict:
    return {"id": str(s.id), "name": s.name, "start_time": s.start_time.strftime("%H:%M"), "end_time": s.end_time.strftime("%H:%M"),
            "overnight": s.end_time <= s.start_time, "status": s.status, "version": s.version}


def _check_user(db: Session, ctx: Ctx, user_id: uuid.UUID | None, own_id: uuid.UUID | None = None) -> None:
    if user_id is None:
        return
    if not db.get(m.Member, (ctx.workspace_id, user_id)):
        raise HTTPException(422, "Tài khoản chưa là thành viên của workspace.")
    other = db.scalar(select(WmsStaff.id).where(WmsStaff.workspace_id == ctx.workspace_id, WmsStaff.user_id == user_id, WmsStaff.id != own_id))
    if other:
        raise HTTPException(409, "Tài khoản này đã gắn với nhân viên khác.")


def _users(db: Session, ids: set) -> dict:
    return {u.id: u.email for u in db.scalars(select(m.User).where(m.User.id.in_(ids)))} if ids else {}


@router.get("/staff")
def list_staff(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(WmsStaff).where(WmsStaff.workspace_id == ctx.workspace_id).order_by(WmsStaff.code)))
    users = _users(db, {s.user_id for s in rows if s.user_id})
    return [_staff_dict(s, users) for s in rows]


@router.get("/members")
def members(ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    """Workspace accounts that can be linked to a staff record."""
    rows = db.execute(select(m.User, m.Member.role).join(m.Member, m.Member.user_id == m.User.id).where(m.Member.workspace_id == ctx.workspace_id)
                      .order_by(m.User.email)).all()
    return [{"id": str(u.id), "email": u.email, "name": u.full_name, "role": r} for u, r in rows]


@router.post("/staff", status_code=201)
def create_staff(body: StaffIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    _check_user(db, ctx, body.user_id)
    s = WmsStaff(workspace_id=ctx.workspace_id, code=body.code, name=body.name.strip(), phone=body.phone.strip(), user_id=body.user_id, status=body.status)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Mã nhân viên đã tồn tại.")
    audit(db, ctx, "wms.staff.create", "wms_staff", s.id, {"code": s.code})
    db.commit()
    return _staff_dict(s, _users(db, {s.user_id} if s.user_id else set()))


def _own_staff(db: Session, ctx: Ctx, sid: uuid.UUID) -> WmsStaff:
    s = db.get(WmsStaff, sid)
    if not s or s.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy nhân viên.")
    return s


@router.put("/staff/{sid}")
def update_staff(sid: uuid.UUID, body: StaffIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    s = _own_staff(db, ctx, sid)
    if body.version is None or body.version != s.version:
        raise HTTPException(409, {"message": "Nhân viên đã được thay đổi ở nơi khác. Hãy tải lại.", "current": _staff_dict(s, {})})
    _check_user(db, ctx, body.user_id, s.id)
    s.code, s.name, s.phone, s.user_id, s.status = body.code, body.name.strip(), body.phone.strip(), body.user_id, body.status
    s.version += 1
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Mã nhân viên đã tồn tại.")
    audit(db, ctx, "wms.staff.update", "wms_staff", s.id)
    db.commit()
    return _staff_dict(s, _users(db, {s.user_id} if s.user_id else set()))


@router.delete("/staff/{sid}", status_code=204)
def delete_staff(sid: uuid.UUID, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    s = _own_staff(db, ctx, sid)
    used = (db.scalar(select(func.count()).select_from(ScanLog).where(ScanLog.staff_id == s.id)) or 0) + \
           (db.scalar(select(func.count()).select_from(ShiftAssignment).where(ShiftAssignment.staff_id == s.id)) or 0)
    if used:
        raise HTTPException(409, "Nhân viên đã có lịch ca hoặc lịch sử quét: hãy chuyển sang 'Ngừng' để giữ lịch sử thay vì xóa.")
    audit(db, ctx, "wms.staff.delete", "wms_staff", s.id, {"code": s.code})
    db.delete(s)
    db.commit()


@router.get("/shifts")
def list_shifts(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return [_shift_dict(s) for s in db.scalars(select(WmsShift).where(WmsShift.workspace_id == ctx.workspace_id).order_by(WmsShift.start_time, WmsShift.name))]


def _own_shift(db: Session, ctx: Ctx, sid: uuid.UUID) -> WmsShift:
    s = db.get(WmsShift, sid)
    if not s or s.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy ca làm việc.")
    return s


def _check_shift_times(body: ShiftIn) -> None:
    if _hhmm(body.start_time) == _hhmm(body.end_time):
        raise HTTPException(422, {"message": "Giờ bắt đầu và kết thúc ca không được trùng nhau.", "errors": ["Giờ bắt đầu = giờ kết thúc."]})


@router.post("/shifts", status_code=201)
def create_shift(body: ShiftIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    _check_shift_times(body)
    s = WmsShift(workspace_id=ctx.workspace_id, name=body.name.strip(), start_time=_hhmm(body.start_time), end_time=_hhmm(body.end_time), status=body.status)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Tên ca đã tồn tại.")
    audit(db, ctx, "wms.shift.create", "wms_shift", s.id, {"name": s.name})
    db.commit()
    return _shift_dict(s)


@router.put("/shifts/{sid}")
def update_shift(sid: uuid.UUID, body: ShiftIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    s = _own_shift(db, ctx, sid)
    if body.version is None or body.version != s.version:
        raise HTTPException(409, {"message": "Ca làm việc đã được thay đổi ở nơi khác. Hãy tải lại.", "current": _shift_dict(s)})
    _check_shift_times(body)
    s.name, s.start_time, s.end_time, s.status = body.name.strip(), _hhmm(body.start_time), _hhmm(body.end_time), body.status
    s.version += 1
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Tên ca đã tồn tại.")
    audit(db, ctx, "wms.shift.update", "wms_shift", s.id)
    db.commit()
    return _shift_dict(s)


@router.delete("/shifts/{sid}", status_code=204)
def delete_shift(sid: uuid.UUID, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    s = _own_shift(db, ctx, sid)
    used = (db.scalar(select(func.count()).select_from(ScanLog).where(ScanLog.shift_id == s.id)) or 0) + \
           (db.scalar(select(func.count()).select_from(ShiftAssignment).where(ShiftAssignment.shift_id == s.id)) or 0)
    if used:
        raise HTTPException(409, "Ca đã có lịch phân công hoặc lịch sử quét: hãy chuyển sang 'Ngừng' thay vì xóa.")
    audit(db, ctx, "wms.shift.delete", "wms_shift", s.id, {"name": s.name})
    db.delete(s)
    db.commit()


def _assignment(a: ShiftAssignment, staff: dict, shifts: dict) -> dict:
    return {"id": str(a.id), "date": a.date.isoformat(), "staff_id": str(a.staff_id), "staff_name": staff.get(a.staff_id, ""),
            "shift_id": str(a.shift_id), "shift_name": shifts.get(a.shift_id, ""), "warehouse_id": a.warehouse_id}


@router.get("/schedule")
def schedule(date_from: date_cls, date_to: date_cls, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    if date_from > date_to or (date_to - date_from).days > 62:
        raise HTTPException(422, "Khoảng lịch ca phải hợp lệ và tối đa 63 ngày.")
    ws = ctx.workspace_id
    rows = list(db.scalars(select(ShiftAssignment).where(ShiftAssignment.workspace_id == ws, ShiftAssignment.date >= date_from,
                                                         ShiftAssignment.date <= date_to).order_by(ShiftAssignment.date)))
    staff = {s.id: s.name for s in db.scalars(select(WmsStaff).where(WmsStaff.workspace_id == ws))}
    shifts = {s.id: s.name for s in db.scalars(select(WmsShift).where(WmsShift.workspace_id == ws))}
    return [_assignment(a, staff, shifts) for a in rows]


@router.post("/schedule", status_code=201)
def assign(body: AssignIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    st, sh = _own_staff(db, ctx, body.staff_id), _own_shift(db, ctx, body.shift_id)
    if st.status != "active" or sh.status != "active":
        raise HTTPException(409, "Nhân viên hoặc ca đang ở trạng thái Ngừng.")
    svc.get_warehouse(db, ws, body.warehouse_id)
    a = ShiftAssignment(workspace_id=ws, date=body.date, staff_id=st.id, shift_id=sh.id, warehouse_id=body.warehouse_id)
    db.add(a)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Nhân viên đã được phân vào ca này trong ngày đó.")
    audit(db, ctx, "wms.schedule.assign", "wms_assignment", a.id, {"date": body.date.isoformat(), "staff": st.code, "shift": sh.name})
    db.commit()
    return _assignment(a, {st.id: st.name}, {sh.id: sh.name})


@router.delete("/schedule/{aid}", status_code=204)
def unassign(aid: uuid.UUID, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    a = db.get(ShiftAssignment, aid)
    if not a or a.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy phân ca.")
    audit(db, ctx, "wms.schedule.unassign", "wms_assignment", a.id, {"date": a.date.isoformat()})
    db.delete(a)
    db.commit()


# ================================================================== data tasks

class StaleIn(BaseModel):
    days: int
    dry_run: bool = True
    expected_count: int | None = None


@router.get("/import/template")
def import_template(ctx: Ctx = Depends(read)):
    return {"headers": wms_import.TEMPLATE_HEAD, "rows": wms_import.TEMPLATE_ROWS,
            "notes": ["Chỉ cột 'Mã vận đơn' là bắt buộc.", "Ngày dạng YYYY-MM-DD hoặc DD/MM/YYYY.",
                      "Nhập lại cùng mã vận đơn sẽ cập nhật liên kết đơn / DVVC, không bao giờ hạ trạng thái đã quét hoặc đã bàn giao."]}


@router.post("/tasks/cancel-stale-imports")
def cancel_stale_imports(body: StaleIn, ctx: Ctx = Depends(manage), db: Session = Depends(get_db)):
    """Preview (dry_run=true) the count of imported, never-scanned shipments older than N days; confirm with expected_count."""
    wms_tasks.validate_days(body.days)
    if body.dry_run:
        return wms_tasks.stale_imports_preview(db, ctx.workspace_id, body.days)
    if body.expected_count is None:
        raise HTTPException(422, "Cần xem trước rồi xác nhận kèm số lượng đã xem (expected_count).")
    return wms_tasks.cancel_stale_imports(db, ctx, body.days, body.expected_count)
