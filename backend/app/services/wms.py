"""WMS DB glue: serializers, outbound scan, shipments, exceptions and hand-over sheets (rules live in engines/wms*.py)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import Date, cast, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import wms as eng
from ..engines import wms_carriers
from ..models_wms import (Handover, HandoverItem, ManifestItem, OrderItem, ScanException, ScanLog, ScanReconciliation,
                          Shipment, WmsShift, WmsStaff)
from . import wms_shifts
from .orders import CHANNELS
from .wms_prescan import effective_result, lock_codes, reconcile_prescans, with_effective
from .wms_shifts import staff_of_user

ORDER_CHANNELS = (*CHANNELS, "lazada", "other")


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


def due_expr():
    """"Ngày cần xuất" of a parcel; parcels without one count on the day they were created."""
    return func.coalesce(Shipment.ship_date, local_day_expr(Shipment.created_at))


def conflict(message: str, current: dict | None = None):
    return HTTPException(409, {"message": message, "current": current} if current is not None else message)


def invalid(message: str, errors: list[str] | None = None):
    return HTTPException(422, {"message": message, "errors": errors or [message]})


def reason_required(reason: str) -> str:
    s = (reason or "").strip()
    if len(s) < 8:
        raise invalid("Nhập lý do ít nhất 8 ký tự.")
    return s[:1000]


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
    return [{"id": p.id, "name": p.name, "code": p.code, "prefixes": eng.parse_prefixes(p.extra),
             "aliases": [str(a) for a in ((p.extra or {}).get("aliases") or [])]} for p in rows]


def validate_channel(channel: str) -> str:
    channel = (channel or "").strip().lower()
    if channel and channel not in ORDER_CHANNELS:
        raise HTTPException(422, f"Kênh đơn hàng không hợp lệ ({', '.join(ORDER_CHANNELS)}).")
    return channel


def link_fields(order_ref: str | None, order_number: str | None) -> tuple[str, str]:
    """If only one of the two order identifiers is given, use it for both (reconcile matches on either)."""
    ref, num = (order_ref or "").strip(), (order_number or "").strip()
    return (ref or num), (num or ref)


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
        self.handover = {x.id: (x.number, x.status) for x in db.scalars(select(Handover).where(Handover.workspace_id == ws, Handover.id.in_(ho)))} if ho else {}

    def person(self, staff_id, user_id) -> str:
        return self.staff.get(staff_id) or self.user.get(user_id) or ""

    def handover_number(self, hid) -> str | None:
        return self.handover[hid][0] if hid in self.handover else None


def shipment_names(db: Session, ws: uuid.UUID, rows: list[Shipment]) -> Names:
    return Names(db, ws, users=[x for s in rows for x in (s.scanned_by, s.handed_over_by)], staff=(s.scanned_staff_id for s in rows),
                 shifts=(s.scanned_shift_id for s in rows), warehouses=(s.warehouse_id for s in rows), handovers=(s.handover_id for s in rows))


def state_of(s: Shipment) -> tuple[str, str]:
    """The state shown to people: cancelled / held first, then "waiting for hand-over", else the status."""
    if s.status == "cancelled":
        return "cancelled", eng.STATUS_LABEL["cancelled"]
    if s.hold:
        return s.hold, eng.HOLD_LABEL[s.hold]
    if s.status == "scanned" and s.handover_id:
        return "awaiting_handover", "Chờ bàn giao"
    return s.status, eng.STATUS_LABEL.get(s.status, s.status)


def shipment_dict(s: Shipment, n: Names) -> dict:
    state, label = state_of(s)
    return {"id": str(s.id), "tracking_code": s.tracking_code, "carrier_id": str(s.carrier_id) if s.carrier_id else None,
            "carrier_name": s.carrier_name, "order_channel": s.order_channel, "shop": s.shop, "order_ref": s.order_ref,
            "order_number": s.order_number, "warehouse_id": s.warehouse_id, "warehouse_name": n.wh.get(s.warehouse_id), "status": s.status,
            "status_label": eng.STATUS_LABEL.get(s.status, s.status), "state": state, "state_label": label, "hold": s.hold,
            "hold_reason": s.hold_reason, "source": s.source, "ship_date": s.ship_date.isoformat() if s.ship_date else None,
            "scanned_at": iso(s.scanned_at), "scanned_by_name": n.person(s.scanned_staff_id, s.scanned_by),
            "staff_id": str(s.scanned_staff_id) if s.scanned_staff_id else None, "shift_name": n.shift.get(s.scanned_shift_id),
            "handover_id": str(s.handover_id) if s.handover_id else None, "handover_number": n.handover_number(s.handover_id),
            "handed_over_at": iso(s.handed_over_at), "handed_over_by_name": n.user.get(s.handed_over_by, ""), "note": s.note,
            "unlinked": not (s.order_ref or s.order_number), "version": s.version, "created_at": iso(s.created_at), "updated_at": iso(s.updated_at)}


def order_items(db: Session, s: Shipment) -> list[dict]:
    """Products of the parcel's order (all parcels of the order share them)."""
    if not s.order_ref:
        return []
    rows = db.scalars(select(OrderItem).where(OrderItem.workspace_id == s.workspace_id, OrderItem.order_channel == s.order_channel,
                                              OrderItem.shop == s.shop, OrderItem.order_ref == s.order_ref).order_by(OrderItem.id))
    return [{"sku": i.sku, "name": i.name, "color": i.color, "size": i.size, "quantity": i.quantity} for i in rows]


def one_shipment(db: Session, ws: uuid.UUID, s: Shipment) -> dict:
    return shipment_dict(s, shipment_names(db, ws, [s]))


def handover_dict(h: Handover, n: Names) -> dict:
    return {"id": str(h.id), "number": h.number, "carrier_id": str(h.carrier_id) if h.carrier_id else None, "carrier_name": h.carrier_name,
            "warehouse_id": h.warehouse_id, "warehouse_name": n.wh.get(h.warehouse_id), "status": h.status,
            "expected_count": h.expected_count, "carrier_count": h.carrier_count, "discrepancy": h.discrepancy, "note": h.note,
            "confirm_note": h.confirm_note, "cancel_reason": h.cancel_reason, "confirmed_by_name": n.user.get(h.confirmed_by, ""),
            "confirmed_at": iso(h.confirmed_at), "created_by_name": n.user.get(h.created_by, ""), "created_at": iso(h.created_at),
            "version": h.version}


def handover_names(db: Session, ws: uuid.UUID, rows: list[Handover]) -> Names:
    return Names(db, ws, users=[x for h in rows for x in (h.confirmed_by, h.created_by)], warehouses=(h.warehouse_id for h in rows))


def one_handover(db: Session, ws: uuid.UUID, h: Handover, with_shipments: bool = False) -> dict:
    d = handover_dict(h, handover_names(db, ws, [h]))
    if with_shipments:
        d["shipments"] = handover_shipments(db, ws, h)
    return d


def handover_shipments(db: Session, ws: uuid.UUID, h: Handover) -> list[dict]:
    q = select(Shipment).where(Shipment.workspace_id == ws)
    if h.status == "cancelled":  # members were released: show who was on the sheet
        q = q.where(Shipment.id.in_(select(HandoverItem.shipment_id).where(HandoverItem.handover_id == h.id)))
    else:
        q = q.where(Shipment.handover_id == h.id)
    rows = list(db.scalars(q.order_by(Shipment.scanned_at, Shipment.tracking_code)))
    n = shipment_names(db, ws, rows)
    return [shipment_dict(s, n) for s in rows]


# ---------------------------------------------------------------- outbound scan

def _bucketed(counts: dict[str, int]) -> dict:
    out = {"ok": counts.get("ok", 0) + counts.get("ok_new", 0), "duplicate": counts.get("duplicate", 0), "pending": counts.get("pending", 0)}
    out["total"] = sum(counts.values())
    out["rejected"] = out["total"] - out["ok"] - out["duplicate"] - out["pending"]
    out["accepted"] = out["ok"]
    return out


def _result_counts(db: Session, ws: uuid.UUID, user_id: uuid.UUID | None = None) -> dict:
    start, end = eng.day_bounds(today_local(), today_local())
    stmt = with_effective(select(effective_result, func.count()).select_from(ScanLog)).where(
        ScanLog.workspace_id == ws, ScanLog.at >= start, ScanLog.at < end)
    if user_id:
        stmt = stmt.where(ScanLog.user_id == user_id)
    return _bucketed(dict(db.execute(stmt.group_by(effective_result)).all()))


def counters(db: Session, ws: uuid.UUID, user_id: uuid.UUID, include_all: bool = True) -> dict:
    mine = _result_counts(db, ws, user_id)
    return {"date": today_local().isoformat(), "today": _result_counts(db, ws) if include_all else mine, "mine": mine}


def _first_scan(s: Shipment, n: Names) -> dict:
    return {"scanned_at": iso(s.scanned_at), "by": n.person(s.scanned_staff_id, s.scanned_by), "shift": n.shift.get(s.scanned_shift_id),
            "status": s.status, "handover_number": n.handover_number(s.handover_id)}


def _scan_view(db: Session, ws: uuid.UUID, s: Shipment | None) -> dict | None:
    if s is None:
        return None
    return {**one_shipment(db, ws, s), "items": order_items(db, s)}


def scan(db: Session, ctx: Ctx, code_raw: str, *, warehouse_id: int | None, shift_id: uuid.UUID | None = None,
         carrier_id: uuid.UUID | None = None, request_id: str = "", method: str = "manual") -> dict:
    ws = ctx.workspace_id
    code = eng.normalize_code(code_raw)
    payload = {"code": code_raw, "warehouse_id": warehouse_id, "shift_id": str(shift_id) if shift_id else None,
               "carrier_id": str(carrier_id) if carrier_id else None, "method": method}
    include_all = ctx.role != "warehouse"
    if request_id:  # a retry after a lost answer returns the first answer, even for an unknown code
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"wms-request:{ws}:{request_id}"})
        prior = db.scalar(select(ScanLog).where(ScanLog.workspace_id == ws, ScanLog.request_id == request_id))
        if prior:
            if prior.user_id != ctx.user.id or prior.request_payload != payload:
                raise conflict("Mã yêu cầu đã gắn với dữ liệu khác.")
            response = dict(prior.response)
            rec = db.get(ScanReconciliation, prior.id)
            if rec is not None:
                s = db.get(Shipment, rec.shipment_id)
                response.update(result=rec.result, pending=False, reconciled=True, message=eng.SCAN_MESSAGES[rec.result],
                                shipment=_scan_view(db, ws, s), hint=None)
            out = {**response, "replayed": True, "counters": counters(db, ws, ctx.user.id, include_all)}
            db.rollback()
            return out
    shift = wms_shifts.require_shift(db, ctx, warehouse_id, str(shift_id) if shift_id else None)
    get_warehouse(db, ws, warehouse_id)
    get_carrier(db, ws, carrier_id)
    usable = eng.valid_code(code) is None
    s = None
    if usable:
        lock_codes(db, ws, [code])
        s = db.scalar(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code == code)
                      .with_for_update().execution_options(populate_existing=True))
    view = None if s is None else {"status": s.status, "hold": s.hold, "scanned_at": s.scanned_at, "warehouse_id": s.warehouse_id,
                                   "carrier_id": s.carrier_id}
    result = eng.classify_scan(code, view, warehouse_id, carrier_id)
    now = now_utc()
    if result == "ok":
        s.status, s.version = "scanned", s.version + 1
        s.scanned_at, s.scanned_by, s.scanned_staff_id, s.scanned_shift_id = now, ctx.user.id, shift["staff_id"], shift["shift_id"]
        if s.warehouse_id is None:
            s.warehouse_id = warehouse_id
        db.flush()
    message = eng.SCAN_MESSAGES[result]
    first = None
    if result == "duplicate":
        n = shipment_names(db, ws, [s])
        first = _first_scan(s, n)
        when = eng.to_local(s.scanned_at)
        message = f"Đơn này đã được quét lúc {when:%H:%M %d/%m}" + (f" bởi {first['by']}" if first["by"] else "") + (
            f"; đã bàn giao ({first['handover_number']})" if s.status == "handed_over" else "") + "."
    hint = None
    if result == "pending":
        hint = wms_carriers.identify(code, carriers_for_inference(db, ws))["hint"]
    log = ScanLog(workspace_id=ws, request_id=request_id, request_payload=payload, code=(code if usable else code_raw.strip())[:120],
                  result=result, method=method, shipment_id=s.id if s else None, user_id=ctx.user.id, staff_id=shift["staff_id"],
                  shift_id=shift["shift_id"], warehouse_id=warehouse_id, message=message[:300], at=now)
    db.add(log)
    db.flush()
    response = {"result": result, "message": message, "code": log.code, "pending": result == "pending", "first_scan": first, "hint": hint,
                "shipment": _scan_view(db, ws, s), "log_id": log.id, "at": iso(now), "shift": shift["name"],
                "employee": Names(db, ws, users=[ctx.user.id], staff=[shift["staff_id"]]).person(shift["staff_id"], ctx.user.id)}
    log.response = response
    if result in eng.EXCEPTION_RESULTS:
        db.add(ScanException(workspace_id=ws, scan_id=log.id, shipment_id=s.id if s else None, kind=result))
    db.commit()
    return {**response, "replayed": False, "counters": counters(db, ws, ctx.user.id, include_all)}


def _log_rows(db: Session, ws: uuid.UUID, where: list, limit: int) -> list[dict]:
    stmt = with_effective(select(ScanLog, effective_result, ScanReconciliation.shipment_id)).where(ScanLog.workspace_id == ws, *where)
    rows = db.execute(stmt.order_by(ScanLog.id.desc()).limit(limit)).all()
    logs = [r[0] for r in rows]
    n = Names(db, ws, users=(r.user_id for r in logs), staff=(r.staff_id for r in logs), shifts=(r.shift_id for r in logs),
              warehouses=(r.warehouse_id for r in logs))
    ids = {r.shipment_id or sid for r, _, sid in rows if r.shipment_id or sid}
    ships = {s.id: s for s in db.scalars(select(Shipment).where(Shipment.id.in_(ids)))} if ids else {}
    out = []
    for r, result, reconciled_to in rows:
        sid = r.shipment_id or reconciled_to
        s = ships.get(sid)
        out.append({"id": r.id, "code": r.code, "result": result, "original_result": r.result, "reconciled": reconciled_to is not None,
                    "message": r.message, "method": r.method, "at": iso(r.at), "by": n.person(r.staff_id, r.user_id),
                    "shift": n.shift.get(r.shift_id), "warehouse_name": n.wh.get(r.warehouse_id), "shipment_id": str(sid) if sid else None,
                    "carrier_name": s.carrier_name if s else "", "order_channel": s.order_channel if s else "",
                    "order_number": (s.order_number or s.order_ref) if s else ""})
    return out


def recent_scans(db: Session, ws: uuid.UUID, user_id: uuid.UUID | None, limit: int = 20) -> list[dict]:
    return _log_rows(db, ws, [ScanLog.user_id == user_id] if user_id else [], limit)


def scan_history(db: Session, ws: uuid.UUID, result: str = "", code: str = "", limit: int = 500) -> list[dict]:
    where = []
    if result:
        where.append(effective_result == result)
    if code.strip():
        where.append(ScanLog.code.ilike(f"%{eng.normalize_code(code)}%"))
    return _log_rows(db, ws, where, limit)


# ---------------------------------------------------------------- exceptions

def list_exceptions(db: Session, ws: uuid.UUID, status: str = "open", limit: int = 500) -> dict:
    where = [ScanException.workspace_id == ws]
    if status:
        where.append(ScanException.status == status)
    total = db.scalar(select(func.count()).select_from(ScanException).where(*where)) or 0
    rows = db.execute(select(ScanException, ScanLog).join(ScanLog, ScanLog.id == ScanException.scan_id).where(*where)
                      .order_by(ScanException.id.desc()).limit(limit)).all()
    n = Names(db, ws, users=[u for x, log in rows for u in (log.user_id, x.resolved_by)], staff=(log.staff_id for _, log in rows),
              warehouses=(log.warehouse_id for _, log in rows))
    return {"total": total, "items": [{
        "id": x.id, "kind": x.kind, "status": x.status, "code": log.code, "message": log.message, "at": iso(log.at),
        "by": n.person(log.staff_id, log.user_id), "warehouse_name": n.wh.get(log.warehouse_id),
        "shipment_id": str(x.shipment_id) if x.shipment_id else None, "reason": x.reason,
        "resolved_by": n.user.get(x.resolved_by, ""), "resolved_at": iso(x.resolved_at)} for x, log in rows]}


def resolve_exception(db: Session, ctx: Ctx, exception_id: int, reason: str) -> dict:
    note = reason_required(reason)
    x = db.get(ScanException, exception_id, with_for_update=True)
    if not x or x.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy ngoại lệ.")
    if x.status != "open":
        raise conflict("Ngoại lệ đã được đóng.")
    x.status, x.reason, x.resolved_by, x.resolved_at = "resolved", note, ctx.user.id, now_utc()
    audit(db, ctx, "wms.exception.resolve", "wms_exception", x.id, {"kind": x.kind, "reason": note})
    db.commit()
    return {"id": x.id, "status": x.status}


# ---------------------------------------------------------------- shipments

def get_shipment(db: Session, ws: uuid.UUID, sid: uuid.UUID, lock: bool = False) -> Shipment:
    stmt = select(Shipment).where(Shipment.id == sid, Shipment.workspace_id == ws)
    s = db.scalar((stmt.with_for_update() if lock else stmt).execution_options(populate_existing=True))
    if not s:
        raise HTTPException(404, "Không tìm thấy vận đơn.")
    return s


def create_shipment(db: Session, ctx: Ctx, body: dict) -> Shipment:
    ws = ctx.workspace_id
    code = eng.normalize_code(body["tracking_code"])
    err = eng.valid_code(code)
    if err:
        raise invalid(err)
    get_warehouse(db, ws, body.get("warehouse_id"))
    car = get_carrier(db, ws, body.get("carrier_id"))
    cid, cname = (car.id, car.name) if car else (None, (body.get("carrier_name") or "").strip())
    if not cid and not cname:
        identity = wms_carriers.identify(code, carriers_for_inference(db, ws))
        cid, cname = identity["carrier_id"], identity["carrier_name"]
    ref, num = link_fields(body.get("order_ref"), body.get("order_number"))
    lock_codes(db, ws, [code])
    if db.scalar(select(Shipment.id).where(Shipment.workspace_id == ws, Shipment.tracking_code == code)):
        raise HTTPException(409, f"Mã vận đơn {code} đã tồn tại.")
    s = Shipment(workspace_id=ws, tracking_code=code, carrier_id=cid, carrier_name=cname, shop=(body.get("shop") or "").strip(),
                 order_channel=validate_channel(body.get("order_channel") or "") if ref else "", order_ref=ref, order_number=num,
                 warehouse_id=body.get("warehouse_id"), status="created", hold="", hold_reason="", source="manual",
                 ship_date=body.get("ship_date"), note=(body.get("note") or "").strip(), created_by=ctx.user.id, version=1)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"Mã vận đơn {code} đã tồn tại.")
    audit(db, ctx, "wms.shipment.create", "wms_shipment", s.id, {"code": code})
    reconcile_prescans(db, ctx, [code])  # a parcel scanned before it was entered is matched like an imported one
    db.commit()
    return get_shipment(db, ws, s.id)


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
    if carrier_touch:
        new_id, new_name = s.carrier_id, s.carrier_name
        if "carrier_id" in fields and body.get("carrier_id"):
            car = get_carrier(db, ws, body["carrier_id"])
            new_id, new_name = car.id, car.name
        elif "carrier_id" in fields:
            new_id = None
            new_name = (body.get("carrier_name") or "").strip() if "carrier_name" in fields else (s.carrier_name if not s.carrier_id else "")
        else:
            new_id, new_name = None, (body.get("carrier_name") or "").strip()
        if (new_id, new_name) != (s.carrier_id, s.carrier_name):
            if s.handover_id:
                raise conflict("Vận đơn đang/đã nằm trong phiếu bàn giao: không đổi được đơn vị vận chuyển.")
            s.carrier_id, s.carrier_name = new_id, new_name
    if "note" in fields:
        s.note = (body.get("note") or "").strip()
    if fields & {"order_ref", "order_number", "order_channel"}:
        ref = body.get("order_ref") if "order_ref" in fields else s.order_ref
        num = body.get("order_number") if "order_number" in fields else s.order_number
        s.order_ref, s.order_number = link_fields(ref, num)
        s.order_channel = validate_channel(body.get("order_channel") if "order_channel" in fields else s.order_channel) if s.order_ref else ""
    if "ship_date" in fields:
        s.ship_date = body.get("ship_date")
    s.version += 1
    audit(db, ctx, "wms.shipment.update", "wms_shipment", s.id, {"fields": sorted(fields - {"version"})})
    db.commit()
    return s


def adjust_shipment(db: Session, ctx: Ctx, sid: uuid.UUID, version: int | None, target: str, reason: str) -> Shipment:
    """Controlled manual status change (block / needs checking / release / cancel) with a reason; history is kept."""
    ws = ctx.workspace_id
    note = reason_required(reason)
    s = get_shipment(db, ws, sid, lock=True)
    check_version(s, version, one_shipment(db, ws, s))
    error = eng.adjust_error(target, scanned=s.scanned_at is not None, handed_over=s.handed_over_at is not None or s.status == "handed_over",
                             in_handover=s.handover_id is not None)
    if error:
        raise conflict(error)
    before = state_of(s)[0]
    if target in ("blocked", "review"):
        s.status = "scanned" if s.scanned_at else "created"
        s.hold, s.hold_reason = target, note
    else:
        s.status = "created" if target == "awaiting_scan" else target
        s.hold, s.hold_reason = "", ""
    s.version += 1
    s.note = (s.note + "\n" if s.note else "") + f"Điều chỉnh: {note}"
    audit(db, ctx, "wms.shipment.adjust", "wms_shipment", s.id, {"from": before, "to": target, "reason": note})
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
    s.status, s.hold, s.hold_reason, s.version = "cancelled", "", "", s.version + 1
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
    if db.scalar(select(ManifestItem.id).where(ManifestItem.shipment_id == s.id).limit(1)) or \
            db.scalar(select(HandoverItem.id).where(HandoverItem.shipment_id == s.id).limit(1)):
        raise conflict("Vận đơn thuộc file nguồn hoặc lịch sử bàn giao: hãy Hủy thay vì xóa.")
    audit(db, ctx, "wms.shipment.delete", "wms_shipment", s.id, {"code": s.tracking_code})
    db.delete(s)
    db.commit()


STATUS_FILTERS = ("created", "scanned", "handed_over", "cancelled", "blocked", "review", "unscanned", "waiting", "awaiting_handover",
                  "exceptions", "eligible")


def status_condition(value: str):
    live = Shipment.status != "cancelled"
    if value in ("created", "scanned", "handed_over", "cancelled"):
        return Shipment.status == value
    return {
        "blocked": live & (Shipment.hold == "blocked"), "review": live & (Shipment.hold == "review"),
        "unscanned": (Shipment.status == "created") & (Shipment.hold == ""),
        "waiting": (Shipment.status == "scanned") & (Shipment.hold == ""),
        "awaiting_handover": (Shipment.status == "scanned") & Shipment.handover_id.is_not(None),
        "exceptions": (Shipment.status == "cancelled") | (Shipment.hold != ""),
        "eligible": live & (Shipment.hold == ""),
    }[value]


def list_shipments(db: Session, ws: uuid.UUID, *, status: str | None, carrier_id: uuid.UUID | None, warehouse_id: int | None,
                   q: str | None, date_from: date | None, date_to: date | None, unlinked: bool, handover_id: uuid.UUID | None,
                   limit: int, offset: int, channel: str = "", date_basis: str = "activity", carrier_name: str | None = None) -> dict:
    conds = [Shipment.workspace_id == ws]
    if status:
        wanted = [status_condition(x) for x in status.split(",") if x]
        clause = wanted[0]
        for w in wanted[1:]:
            clause = clause | w
        conds.append(clause)
    if carrier_id:
        conds.append(Shipment.carrier_id == carrier_id)
    if carrier_name is not None:
        conds.append(Shipment.carrier_name == carrier_name)
    if channel:
        conds.append(Shipment.order_channel == channel)
    if warehouse_id:
        conds.append(Shipment.warehouse_id == warehouse_id)
    if handover_id:
        conds.append(Shipment.handover_id == handover_id)
    day = due_expr() if date_basis == "due" else local_day_expr(func.coalesce(Shipment.scanned_at, Shipment.created_at))
    if date_from:
        conds.append(day >= date_from)
    if date_to:
        conds.append(day <= date_to)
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
    d["items"] = order_items(db, s)
    reconciled = select(ScanReconciliation.scan_id).where(ScanReconciliation.shipment_id == s.id)
    d["scan_logs"] = _log_rows(db, ws, [(ScanLog.shipment_id == s.id) | ScanLog.id.in_(reconciled)], 50)
    return d


# ---------------------------------------------------------------- handovers

def get_handover(db: Session, ws: uuid.UUID, hid: uuid.UUID, lock: bool = False) -> Handover:
    stmt = select(Handover).where(Handover.id == hid, Handover.workspace_id == ws)
    h = db.scalar((stmt.with_for_update() if lock else stmt).execution_options(populate_existing=True))
    if not h:
        raise HTTPException(404, "Không tìm thấy phiếu bàn giao.")
    return h


def _require_open(h: Handover) -> None:
    if h.status != "open":
        raise conflict(f"Phiếu bàn giao {h.number} đã {'xác nhận' if h.status == 'confirmed' else 'hủy'}: không thể thay đổi.")


def _add_check(db: Session, h: Handover, s: Shipment) -> str | None:
    other = db.get(Handover, s.handover_id) if s.handover_id else None
    return eng.handover_add_error(
        {"id": h.id, "number": h.number, "carrier_id": h.carrier_id, "carrier_name": h.carrier_name, "warehouse_id": h.warehouse_id},
        {"status": s.status, "hold": s.hold, "handover_id": s.handover_id, "handover_number": other.number if other else None,
         "carrier_id": s.carrier_id, "carrier_name": s.carrier_name, "warehouse_id": s.warehouse_id, "tracking_code": s.tracking_code})


def _attach(db: Session, h: Handover, s: Shipment) -> None:
    s.handover_id = h.id
    if not s.carrier_id and not s.carrier_name:
        s.carrier_id, s.carrier_name = h.carrier_id, h.carrier_name
    s.version += 1
    db.add(HandoverItem(workspace_id=h.workspace_id, handover_id=h.id, shipment_id=s.id))


def create_handover(db: Session, ctx: Ctx, carrier_id: uuid.UUID | None, carrier_name: str, warehouse_id: int | None, note: str,
                    shipment_ids: list[uuid.UUID] | None = None) -> Handover:
    """A draft sheet, empty (parcels are then scanned onto it) or from a selection of scanned parcels (all or nothing)."""
    ws = ctx.workspace_id
    car = get_carrier(db, ws, carrier_id)
    cname = car.name if car else (carrier_name or "").strip()
    if not cname:
        raise invalid("Cần chọn đơn vị vận chuyển cho phiếu bàn giao.", ["Thiếu đơn vị vận chuyển."])
    get_warehouse(db, ws, warehouse_id)
    today = today_local()
    prefix = f"BG-{today:%Y%m%d}-"
    for _ in range(5):
        seq = (db.scalar(select(func.count()).select_from(Handover).where(Handover.workspace_id == ws, Handover.number.like(prefix + "%"))) or 0) + 1
        h = Handover(workspace_id=ws, number=eng.format_handover_number(today, seq), carrier_id=car.id if car else None, carrier_name=cname,
                     warehouse_id=warehouse_id, status="open", expected_count=0, note=(note or "").strip(), confirm_note="",
                     cancel_reason="", created_by=ctx.user.id, version=1)
        try:
            with db.begin_nested():
                db.add(h)
                db.flush()
            break
        except IntegrityError:
            continue
    else:
        raise HTTPException(409, "Không cấp được số phiếu bàn giao, hãy thử lại.")
    ids = sorted(set(shipment_ids or []), key=str)
    if ids:
        rows = list(db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.id.in_(ids)).order_by(Shipment.id).with_for_update()))
        if len(rows) != len(ids):
            db.rollback()
            raise HTTPException(404, "Có vận đơn không tồn tại.")
        errors = []
        for s in rows:
            e = "đang nằm trong phiếu khác." if s.handover_id else _add_check(db, h, s)
            if e:
                errors.append(f"{s.tracking_code}: {e}")
        if errors:
            db.rollback()
            raise HTTPException(409, {"message": "Chỉ chọn vận đơn đã quét, chưa bàn giao, cùng hãng và kho, không bị chặn.", "errors": errors[:20]})
        for s in rows:
            _attach(db, h, s)
        db.flush()
        _recount(db, h)
    audit(db, ctx, "wms.handover.create", "wms_handover", h.id, {"number": h.number, "selected": len(ids)})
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
        if warehouse_id and db.scalar(select(Shipment.id).where(Shipment.handover_id == h.id, Shipment.warehouse_id != warehouse_id).limit(1)):
            raise conflict("Phiếu có kiện của kho khác: gỡ các kiện đó trước khi đổi kho.")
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
        raise invalid(err)
    s = db.scalar(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code == code).with_for_update())
    if s is None:
        return {"result": "not_found", "message": f"Không tìm thấy vận đơn {code}: hãy quét xuất kho trước.", "code": code,
                "shipment": None, "handover": one_handover(db, ws, h)}
    if s.handover_id == h.id:
        return {"result": "duplicate", "message": f"Vận đơn {code} đã có trong phiếu này.", "code": code,
                "shipment": one_shipment(db, ws, s), "handover": one_handover(db, ws, h)}
    err = _add_check(db, h, s)
    if err:
        return {"result": "rejected", "message": err, "code": code, "shipment": one_shipment(db, ws, s), "handover": one_handover(db, ws, h)}
    _attach(db, h, s)
    db.flush()
    _recount(db, h)
    db.commit()
    return {"result": "ok", "message": f"Đã thêm {code} vào phiếu {h.number}.", "code": code, "shipment": one_shipment(db, ws, s),
            "handover": one_handover(db, ws, h)}


def _release(db: Session, h: Handover, shipment_id: uuid.UUID) -> None:
    for item in db.scalars(select(HandoverItem).where(HandoverItem.handover_id == h.id, HandoverItem.shipment_id == shipment_id,
                                                      HandoverItem.released_at.is_(None))):
        item.released_at = now_utc()


def handover_remove(db: Session, ctx: Ctx, hid: uuid.UUID, sid: uuid.UUID) -> Handover:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    _require_open(h)
    s = get_shipment(db, ws, sid, lock=True)
    if s.handover_id != h.id:
        raise HTTPException(404, "Vận đơn không nằm trong phiếu bàn giao này.")
    s.handover_id = None
    s.version += 1
    _release(db, h, s.id)
    db.flush()
    _recount(db, h)
    audit(db, ctx, "wms.handover.remove", "wms_handover", h.id, {"code": s.tracking_code})
    db.commit()
    return h


def confirm_handover(db: Session, ctx: Ctx, hid: uuid.UUID, version: int | None, carrier_count: Any, note: str | None) -> Handover:
    ws = ctx.workspace_id
    h = get_handover(db, ws, hid, lock=True)
    if version is None or version != h.version:
        raise conflict("Phiếu bàn giao đã được thay đổi ở nơi khác (có thể vừa thêm/gỡ vận đơn). Hãy tải lại.", one_handover(db, ws, h))
    _require_open(h)
    ships = list(db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.handover_id == h.id)
                            .order_by(Shipment.id).with_for_update()))
    errs = eng.confirm_errors(len(ships), carrier_count, note or "")
    if errs:
        raise invalid("Chưa thể xác nhận bàn giao.", errs)
    bad = [s.tracking_code for s in ships if s.status != "scanned" or s.hold]
    if bad:
        raise conflict(f"Có vận đơn không đủ điều kiện (cần đối soát trước): {', '.join(bad[:5])}.")
    now = now_utc()
    for s in ships:
        s.status, s.handed_over_at, s.handed_over_by, s.version = "handed_over", now, ctx.user.id, s.version + 1
    h.expected_count, h.carrier_count = len(ships), carrier_count
    h.discrepancy = None if carrier_count is None else eng.handover_discrepancy(len(ships), carrier_count)
    h.status, h.confirmed_by, h.confirmed_at = "confirmed", ctx.user.id, now
    h.confirm_note = (note or "").strip()
    h.version += 1
    audit(db, ctx, "wms.handover.confirm", "wms_handover", h.id,
          {"number": h.number, "expected": h.expected_count, "carrier_count": carrier_count, "discrepancy": h.discrepancy})
    db.commit()
    return h


def cancel_handover(db: Session, ctx: Ctx, hid: uuid.UUID, version: int | None, reason: str = "") -> Handover:
    ws = ctx.workspace_id
    note = reason_required(reason)
    h = get_handover(db, ws, hid, lock=True)
    if version is None or version != h.version:
        raise conflict("Phiếu bàn giao đã được thay đổi ở nơi khác. Hãy tải lại.", one_handover(db, ws, h))
    _require_open(h)
    released = 0
    for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.handover_id == h.id).order_by(Shipment.id).with_for_update()):
        s.handover_id, s.version = None, s.version + 1
        _release(db, h, s.id)
        released += 1
    h.status, h.version, h.cancel_reason = "cancelled", h.version + 1, note
    audit(db, ctx, "wms.handover.cancel", "wms_handover", h.id, {"number": h.number, "released": released, "reason": note})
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

