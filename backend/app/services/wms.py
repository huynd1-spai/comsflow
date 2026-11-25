"""WMS DB glue: serializers, outbound scan, shipment and handover operations (rules live in engines/wms*.py)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import Date, cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import wms as eng
from ..models_wms import Handover, ScanLog, ShiftAssignment, Shipment, WmsShift, WmsStaff
from .orders import CHANNELS


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today_local() -> date:
    return datetime.now(eng.VN_TZ).date()


def iso(dt: datetime | None) -> str | None:
    """ISO-8601 in UTC (the session time zone must not leak into API output)."""
    if not dt:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def local_day_expr(col):
    """SQL expression: the Vietnam-local calendar date of a timestamptz column."""
    return cast(func.timezone(eng.TZ_NAME, col), Date)


def conflict(message: str, current: dict | None = None):
    return HTTPException(409, {"message": message, "current": current} if current is not None else message)


# ---------------------------------------------------------------- reference checks

def get_warehouse(db: Session, ws: uuid.UUID, wid: int | None) -> m.Warehouse | None:
    if wid is None:
        return None
    w = db.get(m.Warehouse, wid)
    if not w or w.workspace_id != ws:
        raise HTTPException(422, "Kho không tồn tại trong workspace.")
    return w


def get_carrier(db: Session, ws: uuid.UUID, cid: uuid.UUID | None) -> m.Partner | None:
    if cid is None:
        return None
    p = db.get(m.Partner, cid)
    if not p or p.workspace_id != ws or p.type != "carrier":
        raise HTTPException(422, "Đơn vị vận chuyển không tồn tại trong workspace (cần đối tác loại DVVC).")
    return p


def carriers_for_inference(db: Session, ws: uuid.UUID) -> list[dict]:
    rows = db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "carrier", m.Partner.status == "active"))
    return [{"id": p.id, "name": p.name, "prefixes": eng.parse_prefixes(p.extra)} for p in rows]


def carrier_by_name(db: Session, ws: uuid.UUID, name: str) -> m.Partner | None:
    """Carrier partner whose name or code matches ``name`` (accent/case-insensitive)."""
    key = eng.norm(name)
    if not key:
        return None
    for p in db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "carrier")):
        if eng.norm(p.name) == key or eng.norm(p.code) == key:
            return p
    return None


def validate_channel(channel: str) -> str:
    channel = (channel or "").strip().lower()
    if channel and channel not in CHANNELS:
        raise HTTPException(422, f"Kênh đơn hàng không hợp lệ ({', '.join(CHANNELS)}).")
    return channel


def link_fields(order_ref: str | None, order_number: str | None) -> tuple[str, str]:
    """If only one of the two order identifiers is given, use it for both (reconcile matches on either)."""
    ref, num = (order_ref or "").strip(), (order_number or "").strip()
    return (ref or num), (num or ref)


# ---------------------------------------------------------------- staff / shift attribution

def staff_of_user(db: Session, ws: uuid.UUID, user_id: uuid.UUID) -> WmsStaff | None:
    return db.scalar(select(WmsStaff).where(WmsStaff.workspace_id == ws, WmsStaff.user_id == user_id, WmsStaff.status == "active"))


def shift_of_staff(db: Session, ws: uuid.UUID, staff: WmsStaff | None, warehouse_id: int | None, now: datetime) -> WmsShift | None:
    if staff is None:
        return None
    local_now = now.astimezone(eng.VN_TZ)
    rows = db.execute(select(ShiftAssignment, WmsShift).join(WmsShift, WmsShift.id == ShiftAssignment.shift_id)
                      .where(ShiftAssignment.workspace_id == ws, ShiftAssignment.staff_id == staff.id,
                             ShiftAssignment.date == local_now.date())).all()
    by_id = {sh.id: sh for _, sh in rows}
    pick = eng.pick_shift([{"shift_id": sh.id, "start": sh.start_time, "end": sh.end_time, "warehouse_id": a.warehouse_id}
                           for a, sh in rows], local_now, warehouse_id)
    return by_id[pick["shift_id"]] if pick else None


# ---------------------------------------------------------------- serializers

class Names:
    """Batch-resolved display names for ids found on shipments / logs / handovers."""

    def __init__(self, db: Session, ws: uuid.UUID, *, users: Iterable = (), staff: Iterable = (), shifts: Iterable = (),
                 warehouses: Iterable = (), handovers: Iterable = ()):
        def ids(it):
            return {x for x in it if x}
        u, st, sh, wh, ho = ids(users), ids(staff), ids(shifts), ids(warehouses), ids(handovers)
        self.user = {x.id: (x.full_name or x.email) for x in db.scalars(select(m.User).where(m.User.id.in_(u)))} if u else {}
        self.staff = {x.id: x.name for x in db.scalars(select(WmsStaff).where(WmsStaff.workspace_id == ws, WmsStaff.id.in_(st)))} if st else {}
        self.shift = {x.id: x.name for x in db.scalars(select(WmsShift).where(WmsShift.workspace_id == ws, WmsShift.id.in_(sh)))} if sh else {}
        self.wh = {x.id: x.name for x in db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws, m.Warehouse.id.in_(wh)))} if wh else {}
        self.handover = {x.id: x.number for x in db.scalars(select(Handover).where(Handover.workspace_id == ws, Handover.id.in_(ho)))} if ho else {}

    def person(self, staff_id, user_id) -> str:
        return self.staff.get(staff_id) or self.user.get(user_id) or ""


def shipment_names(db: Session, ws: uuid.UUID, rows: list[Shipment]) -> Names:
    return Names(db, ws, users=(s.scanned_by for s in rows), staff=(s.scanned_staff_id for s in rows),
                 shifts=(s.scanned_shift_id for s in rows), warehouses=(s.warehouse_id for s in rows), handovers=(s.handover_id for s in rows))


def shipment_dict(s: Shipment, n: Names) -> dict:
    return {"id": str(s.id), "tracking_code": s.tracking_code, "carrier_id": str(s.carrier_id) if s.carrier_id else None,
            "carrier_name": s.carrier_name, "order_channel": s.order_channel, "order_ref": s.order_ref, "order_number": s.order_number,
            "warehouse_id": s.warehouse_id, "warehouse_name": n.wh.get(s.warehouse_id), "status": s.status,
            "status_label": eng.STATUS_LABEL.get(s.status, s.status), "source": s.source, "unmatched": s.unmatched,
            "ship_date": s.ship_date.isoformat() if s.ship_date else None, "scanned_at": iso(s.scanned_at),
            "scanned_by_name": n.person(s.scanned_staff_id, s.scanned_by), "staff_id": str(s.scanned_staff_id) if s.scanned_staff_id else None,
            "shift_name": n.shift.get(s.scanned_shift_id), "handover_id": str(s.handover_id) if s.handover_id else None,
            "handover_number": n.handover.get(s.handover_id), "handed_over_at": iso(s.handed_over_at), "note": s.note,
            "version": s.version, "created_at": iso(s.created_at), "updated_at": iso(s.updated_at)}


def one_shipment(db: Session, ws: uuid.UUID, s: Shipment) -> dict:
    return shipment_dict(s, shipment_names(db, ws, [s]))


def handover_dict(h: Handover, n: Names) -> dict:
    return {"id": str(h.id), "number": h.number, "carrier_id": str(h.carrier_id) if h.carrier_id else None, "carrier_name": h.carrier_name,
            "warehouse_id": h.warehouse_id, "warehouse_name": n.wh.get(h.warehouse_id), "status": h.status,
            "expected_count": h.expected_count, "carrier_count": h.carrier_count, "discrepancy": h.discrepancy, "note": h.note, "confirm_note": h.confirm_note,
            "confirmed_by_name": n.user.get(h.confirmed_by, ""), "confirmed_at": iso(h.confirmed_at), "created_by_name": n.user.get(h.created_by, ""),
            "created_at": iso(h.created_at), "version": h.version}


def handover_names(db: Session, ws: uuid.UUID, rows: list[Handover]) -> Names:
    return Names(db, ws, users=[x for h in rows for x in (h.confirmed_by, h.created_by)], warehouses=(h.warehouse_id for h in rows))


def one_handover(db: Session, ws: uuid.UUID, h: Handover, with_shipments: bool = False) -> dict:
    d = handover_dict(h, handover_names(db, ws, [h]))
    if with_shipments:
        d["shipments"] = handover_shipments(db, ws, h.id)
    return d


def handover_shipments(db: Session, ws: uuid.UUID, hid: uuid.UUID) -> list[dict]:
    rows = list(db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.handover_id == hid)
                           .order_by(Shipment.scanned_at, Shipment.tracking_code)))
    n = shipment_names(db, ws, rows)
    return [shipment_dict(s, n) for s in rows]


# ---------------------------------------------------------------- outbound scan

def _result_counts(db: Session, ws: uuid.UUID, user_id: uuid.UUID | None = None) -> dict:
    start, end = eng.day_bounds(today_local(), today_local())
    stmt = select(ScanLog.result, func.count()).where(ScanLog.workspace_id == ws, ScanLog.at >= start, ScanLog.at < end)
    if user_id:
        stmt = stmt.where(ScanLog.user_id == user_id)
    c = {r: 0 for r in ("ok", "ok_new", "duplicate", "rejected", "not_found")}
    for res, n in db.execute(stmt.group_by(ScanLog.result)):
        c[res] = n
    c["accepted"] = c["ok"] + c["ok_new"]
    c["total"] = sum(c[r] for r in ("ok", "ok_new", "duplicate", "rejected", "not_found"))
    return c


def counters(db: Session, ws: uuid.UUID, user_id: uuid.UUID) -> dict:
    return {"date": today_local().isoformat(), "today": _result_counts(db, ws), "mine": _result_counts(db, ws, user_id)}


def _first_scan(s: Shipment, n: Names) -> dict:
    return {"scanned_at": iso(s.scanned_at), "by": n.person(s.scanned_staff_id, s.scanned_by), "shift": n.shift.get(s.scanned_shift_id),
            "status": s.status, "handover_number": n.handover.get(s.handover_id)}


def scan(db: Session, ctx: Ctx, code_raw: str, warehouse_id: int | None = None, order_ref: str | None = None,
         order_channel: str | None = None, create_if_missing: bool = True) -> dict:
    ws = ctx.workspace_id
    code = eng.normalize_code(code_raw)
    err = eng.valid_code(code)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    get_warehouse(db, ws, warehouse_id)
    channel = validate_channel(order_channel or "")
    ref, number = link_fields(order_ref, None)
    now = now_utc()
    staff = staff_of_user(db, ws, ctx.user.id)
    shift = shift_of_staff(db, ws, staff, warehouse_id, now)
    attribution = dict(scanned_at=now, scanned_by=ctx.user.id, scanned_staff_id=staff.id if staff else None,
                       scanned_shift_id=shift.id if shift else None)

    s = db.scalar(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code == code).with_for_update())
    created_new = False
    if s is None and create_if_missing:
        car = eng.infer_carrier(code, carriers_for_inference(db, ws))
        new = Shipment(workspace_id=ws, tracking_code=code, status="scanned", source="scan", unmatched=not ref, order_ref=ref,
                       order_number=number, order_channel=channel if ref else "", warehouse_id=warehouse_id, created_by=ctx.user.id,
                       carrier_id=car["id"] if car else None, carrier_name=car["name"] if car else "", version=1, **attribution)
        try:
            with db.begin_nested():
                db.add(new)
                db.flush()
            s, created_new = new, True
        except IntegrityError:  # another scanner created it a moment ago
            s = db.scalar(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code == code).with_for_update())

    warning = None
    result = "ok_new" if created_new else eng.decide_scan(s.status if s else None, create_if_missing)
    first = None
    if result == "ok" and s is not None:
        s.status, s.version = "scanned", s.version + 1
        for k, v in attribution.items():
            setattr(s, k, v)
        if warehouse_id and not s.warehouse_id:
            s.warehouse_id = warehouse_id
        if not s.carrier_id and not s.carrier_name:
            car = eng.infer_carrier(code, carriers_for_inference(db, ws))
            if car:
                s.carrier_id, s.carrier_name = car["id"], car["name"]
        if ref:
            if not (s.order_ref or s.order_number):
                s.order_ref, s.order_number, s.order_channel = ref, number, channel
            elif eng.normalize_code(s.order_ref) != eng.normalize_code(ref) and eng.normalize_code(s.order_number) != eng.normalize_code(ref):
                warning = f"Vận đơn đã gắn với đơn {s.order_number or s.order_ref}, khác mã đơn bạn nhập ({ref}); giữ nguyên liên kết cũ."
    n = shipment_names(db, ws, [s] if s else [])
    if result == "duplicate" and s is not None:
        first = _first_scan(s, n)
    message = eng.SCAN_MESSAGES[result]
    if result == "duplicate" and first:
        when = eng.to_local(s.scanned_at)
        message = f"Đã quét lúc {when:%H:%M %d/%m}" + (f" bởi {first['by']}" if first["by"] else "") + (
            f"; đã bàn giao ({first['handover_number']})" if s.status == "handed_over" else "") + "."
    db.add(ScanLog(workspace_id=ws, code=code, result=result, shipment_id=s.id if s else None, user_id=ctx.user.id,
                   staff_id=staff.id if staff else None, shift_id=shift.id if shift else None, warehouse_id=warehouse_id,
                   message=message[:300], at=now))
    db.commit()
    return {"result": result, "message": message, "code": code, "warning": warning, "first_scan": first,
            "shipment": shipment_dict(s, shipment_names(db, ws, [s])) if s else None, "counters": counters(db, ws, ctx.user.id)}


def recent_scans(db: Session, ws: uuid.UUID, user_id: uuid.UUID | None, limit: int = 20) -> list[dict]:
    stmt = select(ScanLog).where(ScanLog.workspace_id == ws)
    if user_id:
        stmt = stmt.where(ScanLog.user_id == user_id)
    rows = list(db.scalars(stmt.order_by(ScanLog.id.desc()).limit(limit)))
    n = Names(db, ws, users=(r.user_id for r in rows), staff=(r.staff_id for r in rows))
    ships = {s.id: s for s in db.scalars(select(Shipment).where(Shipment.id.in_({r.shipment_id for r in rows if r.shipment_id})))} if rows else {}
    return [{"id": r.id, "code": r.code, "result": r.result, "message": r.message, "at": iso(r.at), "by": n.person(r.staff_id, r.user_id),
             "shipment_id": str(r.shipment_id) if r.shipment_id else None,
             "carrier_name": ships[r.shipment_id].carrier_name if r.shipment_id in ships else "",
             "order_number": (ships[r.shipment_id].order_number or ships[r.shipment_id].order_ref) if r.shipment_id in ships else "",
             "unmatched": ships[r.shipment_id].unmatched if r.shipment_id in ships else False} for r in rows]


# ---------------------------------------------------------------- shipments

def get_shipment(db: Session, ws: uuid.UUID, sid: uuid.UUID, lock: bool = False) -> Shipment:
    stmt = select(Shipment).where(Shipment.id == sid, Shipment.workspace_id == ws)
    s = db.scalar(stmt.with_for_update() if lock else stmt)
    if not s:
        raise HTTPException(404, "Không tìm thấy vận đơn.")
    return s


def create_shipment(db: Session, ctx: Ctx, body: dict) -> Shipment:
    ws = ctx.workspace_id
    code = eng.normalize_code(body["tracking_code"])
    err = eng.valid_code(code)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    get_warehouse(db, ws, body.get("warehouse_id"))
    car = get_carrier(db, ws, body.get("carrier_id"))
    cid, cname = (car.id, car.name) if car else (None, (body.get("carrier_name") or "").strip())
    if not cid and not cname:
        inferred = eng.infer_carrier(code, carriers_for_inference(db, ws))
        if inferred:
            cid, cname = inferred["id"], inferred["name"]
    ref, num = link_fields(body.get("order_ref"), body.get("order_number"))
    if db.scalar(select(Shipment.id).where(Shipment.workspace_id == ws, Shipment.tracking_code == code)):
        raise HTTPException(409, f"Mã vận đơn {code} đã tồn tại.")
    s = Shipment(workspace_id=ws, tracking_code=code, carrier_id=cid, carrier_name=cname,
                 order_channel=validate_channel(body.get("order_channel") or "") if ref else "", order_ref=ref, order_number=num,
                 warehouse_id=body.get("warehouse_id"), status="created", source="manual", ship_date=body.get("ship_date"),
                 note=(body.get("note") or "").strip(), created_by=ctx.user.id, version=1)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"Mã vận đơn {code} đã tồn tại.")
    audit(db, ctx, "wms.shipment.create", "wms_shipment", s.id, {"code": code})
    db.commit()
    return s


def check_version(s, version: int | None, current: dict) -> None:
    if version is None or version != s.version:
        raise conflict("Vận đơn đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", current)


def update_shipment(db: Session, ctx: Ctx, sid: uuid.UUID, body: dict, fields: set[str]) -> Shipment:
    ws = ctx.workspace_id
    s = get_shipment(db, ws, sid, lock=True)
    check_version(s, body.get("version"), one_shipment(db, ws, s))
    if s.status == "cancelled":
        raise conflict("Vận đơn đã hủy không thể sửa.")
    carrier_touch = fields & {"carrier_id", "carrier_name"}
    if carrier_touch and s.handover_id:
        raise conflict("Vận đơn đang/đã nằm trong phiếu bàn giao: không đổi được đơn vị vận chuyển.")
    if "note" in fields:
        s.note = (body.get("note") or "").strip()
    if carrier_touch:
        if "carrier_id" in fields and body.get("carrier_id"):
            car = get_carrier(db, ws, body["carrier_id"])
            s.carrier_id, s.carrier_name = car.id, car.name
        elif "carrier_id" in fields:
            s.carrier_id = None
            s.carrier_name = (body.get("carrier_name") or "").strip() if "carrier_name" in fields else ""
        else:
            s.carrier_id, s.carrier_name = None, (body.get("carrier_name") or "").strip()
    if fields & {"order_ref", "order_number", "order_channel"}:
        ref = body.get("order_ref") if "order_ref" in fields else s.order_ref
        num = body.get("order_number") if "order_number" in fields else s.order_number
        s.order_ref, s.order_number = link_fields(ref, num)
        s.order_channel = validate_channel(body.get("order_channel") if "order_channel" in fields else s.order_channel) if s.order_ref else ""
        s.unmatched = s.source == "scan" and not s.order_ref
    s.version += 1
    audit(db, ctx, "wms.shipment.update", "wms_shipment", s.id, {"fields": sorted(fields - {"version"})})
    db.commit()
    return s


def cancel_shipment(db: Session, ctx: Ctx, sid: uuid.UUID, version: int | None, reason: str = "") -> Shipment:
    ws = ctx.workspace_id
    s = get_shipment(db, ws, sid, lock=True)
    check_version(s, version, one_shipment(db, ws, s))
    err = eng.can_cancel(s.status, bool(s.handover_id))
    if err:
        raise conflict(err)
    prev = s.status
    s.status, s.version = "cancelled", s.version + 1
    if reason.strip():
        s.note = (s.note + "\n" if s.note else "") + f"Hủy: {reason.strip()}"
    audit(db, ctx, "wms.shipment.cancel", "wms_shipment", s.id, {"from": prev, "code": s.tracking_code})
    db.commit()
    return s


def delete_shipment(db: Session, ctx: Ctx, sid: uuid.UUID) -> None:
    s = get_shipment(db, ctx.workspace_id, sid, lock=True)
    err = eng.can_delete(s.status, s.scanned_at)
    if err:
        raise conflict(err)
    audit(db, ctx, "wms.shipment.delete", "wms_shipment", s.id, {"code": s.tracking_code})
    db.delete(s)
    db.commit()


def list_shipments(db: Session, ws: uuid.UUID, *, status: str | None, carrier_id: uuid.UUID | None, warehouse_id: int | None,
                   q: str | None, date_from: date | None, date_to: date | None, unlinked: bool, handover_id: uuid.UUID | None,
                   limit: int, offset: int) -> dict:
    conds = [Shipment.workspace_id == ws]
    if status:
        conds.append(Shipment.status.in_([x for x in status.split(",") if x]))
    if carrier_id:
        conds.append(Shipment.carrier_id == carrier_id)
    if warehouse_id:
        conds.append(Shipment.warehouse_id == warehouse_id)
    if handover_id:
        conds.append(Shipment.handover_id == handover_id)
    if date_from:
        conds.append(local_day_expr(func.coalesce(Shipment.scanned_at, Shipment.created_at)) >= date_from)
    if date_to:
        conds.append(local_day_expr(func.coalesce(Shipment.scanned_at, Shipment.created_at)) <= date_to)
    if unlinked:
        conds.append((Shipment.order_ref == "") & (Shipment.order_number == ""))
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(Shipment.tracking_code.ilike(f"%{eng.normalize_code(q)}%") | Shipment.order_ref.ilike(like)
                     | Shipment.order_number.ilike(like) | Shipment.carrier_name.ilike(like))
    total = db.scalar(select(func.count()).select_from(Shipment).where(*conds)) or 0
    rows = list(db.scalars(select(Shipment).where(*conds).order_by(func.coalesce(Shipment.scanned_at, Shipment.created_at).desc(),
                                                                   Shipment.tracking_code).limit(limit).offset(offset)))
    n = shipment_names(db, ws, rows)
    by_status = dict(db.execute(select(Shipment.status, func.count()).where(*conds).group_by(Shipment.status)).all())
    return {"total": total, "by_status": by_status, "items": [shipment_dict(s, n) for s in rows]}


def shipment_detail(db: Session, ws: uuid.UUID, s: Shipment) -> dict:
    d = one_shipment(db, ws, s)
    logs = list(db.scalars(select(ScanLog).where(ScanLog.workspace_id == ws, ScanLog.shipment_id == s.id).order_by(ScanLog.id.desc()).limit(50)))
    n = Names(db, ws, users=(x.user_id for x in logs), staff=(x.staff_id for x in logs), shifts=(x.shift_id for x in logs))
    d["scan_logs"] = [{"id": x.id, "result": x.result, "message": x.message, "at": iso(x.at), "by": n.person(x.staff_id, x.user_id),
                       "shift": n.shift.get(x.shift_id)} for x in logs]
    return d


# ---------------------------------------------------------------- handovers

def get_handover(db: Session, ws: uuid.UUID, hid: uuid.UUID, lock: bool = False) -> Handover:
    stmt = select(Handover).where(Handover.id == hid, Handover.workspace_id == ws)
    h = db.scalar(stmt.with_for_update() if lock else stmt)
    if not h:
        raise HTTPException(404, "Không tìm thấy phiếu bàn giao.")
    return h


def _require_open(h: Handover) -> None:
    if h.status != "open":
        raise conflict(f"Phiếu bàn giao {h.number} đã {'xác nhận' if h.status == 'confirmed' else 'hủy'}: không thể thay đổi.")


def create_handover(db: Session, ctx: Ctx, carrier_id: uuid.UUID | None, carrier_name: str, warehouse_id: int | None, note: str) -> Handover:
    ws = ctx.workspace_id
    car = get_carrier(db, ws, carrier_id)
    cname = car.name if car else (carrier_name or "").strip()
    if not cname:
        raise HTTPException(422, {"message": "Cần chọn đơn vị vận chuyển cho phiếu bàn giao.", "errors": ["Thiếu đơn vị vận chuyển."]})
    get_warehouse(db, ws, warehouse_id)
    today = today_local()
    prefix = f"BG-{today:%Y%m%d}-"
    for _ in range(5):
        seq = (db.scalar(select(func.count()).select_from(Handover).where(Handover.workspace_id == ws, Handover.number.like(prefix + "%"))) or 0) + 1
        h = Handover(workspace_id=ws, number=eng.format_handover_number(today, seq), carrier_id=car.id if car else None, carrier_name=cname,
                     warehouse_id=warehouse_id, status="open", note=(note or "").strip(), created_by=ctx.user.id, version=1)
        try:
            with db.begin_nested():
                db.add(h)
                db.flush()
            break
        except IntegrityError:
            continue
    else:
        raise HTTPException(409, "Không cấp được số phiếu bàn giao, hãy thử lại.")
    audit(db, ctx, "wms.handover.create", "wms_handover", h.id, {"number": h.number})
    db.commit()
    return h


def update_handover(db: Session, ctx: Ctx, hid: uuid.UUID, version: int | None, note: str | None, warehouse_id: int | None, set_wh: bool) -> Handover:
    h = get_handover(db, ctx.workspace_id, hid, lock=True)
    if version is None or version != h.version:
        raise conflict("Phiếu bàn giao đã được thay đổi ở nơi khác. Hãy tải lại.", one_handover(db, ctx.workspace_id, h))
    _require_open(h)
    if note is not None:
        h.note = note.strip()
    if set_wh:
        get_warehouse(db, ctx.workspace_id, warehouse_id)
        h.warehouse_id = warehouse_id
    h.version += 1
    audit(db, ctx, "wms.handover.update", "wms_handover", h.id)
    db.commit()
    return h


def _recount(db: Session, h: Handover) -> None:
    h.expected_count = db.scalar(select(func.count()).select_from(Shipment).where(Shipment.workspace_id == h.workspace_id, Shipment.handover_id == h.id)) or 0
    h.version += 1


def handover_scan(db: Session, ctx: Ctx, hid: uuid.UUID, code_raw: str) -> dict:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    _require_open(h)
    code = eng.normalize_code(code_raw)
    err = eng.valid_code(code)
    if err:
        raise HTTPException(422, {"message": err, "errors": [err]})
    s = db.scalar(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code == code).with_for_update())
    if s is None:
        return {"result": "not_found", "message": f"Không tìm thấy vận đơn {code}: hãy quét xuất kho trước.", "code": code,
                "shipment": None, "handover": one_handover(db, ws, h)}
    if s.handover_id == h.id:
        return {"result": "duplicate", "message": f"Vận đơn {code} đã có trong phiếu này.", "code": code,
                "shipment": one_shipment(db, ws, s), "handover": one_handover(db, ws, h)}
    other = db.get(Handover, s.handover_id) if s.handover_id else None
    err = eng.handover_add_error(
        {"id": h.id, "number": h.number, "carrier_id": h.carrier_id, "carrier_name": h.carrier_name, "warehouse_id": h.warehouse_id},
        {"status": s.status, "handover_id": s.handover_id, "handover_number": other.number if other else None, "carrier_id": s.carrier_id,
         "carrier_name": s.carrier_name, "warehouse_id": s.warehouse_id, "tracking_code": s.tracking_code})
    if err:
        return {"result": "rejected", "message": err, "code": code, "shipment": one_shipment(db, ws, s), "handover": one_handover(db, ws, h)}
    s.handover_id = h.id
    if not s.carrier_id and not s.carrier_name:
        s.carrier_id, s.carrier_name = h.carrier_id, h.carrier_name
    s.version += 1
    db.flush()
    _recount(db, h)
    db.commit()
    return {"result": "ok", "message": f"Đã thêm {code} vào phiếu {h.number}.", "code": code, "shipment": one_shipment(db, ws, s),
            "handover": one_handover(db, ws, h)}


def handover_remove(db: Session, ctx: Ctx, hid: uuid.UUID, sid: uuid.UUID) -> Handover:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    _require_open(h)
    s = get_shipment(db, ws, sid, lock=True)
    if s.handover_id != h.id:
        raise HTTPException(404, "Vận đơn không nằm trong phiếu bàn giao này.")
    s.handover_id = None
    s.version += 1
    db.flush()
    _recount(db, h)
    db.commit()
    return h


def confirm_handover(db: Session, ctx: Ctx, hid: uuid.UUID, version: int | None, carrier_count: Any, note: str | None) -> Handover:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    if version is None or version != h.version:
        raise conflict("Phiếu bàn giao đã được thay đổi ở nơi khác (có thể vừa thêm/gỡ vận đơn). Hãy tải lại.", one_handover(db, ws, h))
    _require_open(h)
    ships = list(db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.handover_id == h.id).with_for_update()))
    errs = eng.confirm_errors(len(ships), carrier_count, note or "")
    if errs:
        raise HTTPException(422, {"message": "Chưa thể xác nhận bàn giao.", "errors": errs})
    bad = [s.tracking_code for s in ships if s.status != "scanned"]
    if bad:
        raise conflict(f"Có vận đơn không còn ở trạng thái đã quét: {', '.join(bad[:5])}.")
    now = now_utc()
    for s in ships:
        s.status, s.handed_over_at, s.version = "handed_over", now, s.version + 1
    h.expected_count, h.carrier_count = len(ships), carrier_count
    h.discrepancy = eng.handover_discrepancy(len(ships), carrier_count)
    h.status, h.confirmed_by, h.confirmed_at = "confirmed", ctx.user.id, now
    h.confirm_note = (note or "").strip()
    h.version += 1
    audit(db, ctx, "wms.handover.confirm", "wms_handover", h.id,
          {"number": h.number, "expected": h.expected_count, "carrier_count": carrier_count, "discrepancy": h.discrepancy})
    db.commit()
    return h


def cancel_handover(db: Session, ctx: Ctx, hid: uuid.UUID, version: int | None, reason: str = "") -> Handover:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    if version is None or version != h.version:
        raise conflict("Phiếu bàn giao đã được thay đổi ở nơi khác. Hãy tải lại.", one_handover(db, ws, h))
    _require_open(h)
    released = 0
    for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.handover_id == h.id).with_for_update()):
        s.handover_id, s.version = None, s.version + 1
        released += 1
    h.status, h.version = "cancelled", h.version + 1
    if reason.strip():
        h.note = (h.note + "\n" if h.note else "") + f"Hủy: {reason.strip()}"
    audit(db, ctx, "wms.handover.cancel", "wms_handover", h.id, {"number": h.number, "released": released})
    db.commit()
    return h


def list_handovers(db: Session, ws: uuid.UUID, *, status: str | None, carrier_id: uuid.UUID | None, date_from: date | None,
                   date_to: date | None, limit: int, offset: int) -> dict:
    conds = [Handover.workspace_id == ws]
    if status:
        conds.append(Handover.status.in_([x for x in status.split(",") if x]))
    if carrier_id:
        conds.append(Handover.carrier_id == carrier_id)
    if date_from:
        conds.append(local_day_expr(Handover.created_at) >= date_from)
    if date_to:
        conds.append(local_day_expr(Handover.created_at) <= date_to)
    total = db.scalar(select(func.count()).select_from(Handover).where(*conds)) or 0
    rows = list(db.scalars(select(Handover).where(*conds).order_by(Handover.created_at.desc(), Handover.number.desc()).limit(limit).offset(offset)))
    n = handover_names(db, ws, rows)
    return {"total": total, "items": [handover_dict(h, n) for h in rows]}
