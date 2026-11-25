"""Production orders, goods receipts, auto reorder, delivery history and cost suggestions (DB glue)."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..models_production import (GoodsReceipt, GoodsReceiptLine, ProductionOrder, ProductionOrderEvent, ProductionOrderLine, ReorderRun)
from . import inventory as inv
from . import production as svc


def bad(msg: str, errors: list[str] | None = None, code: int = 422):
    raise HTTPException(code, {"message": msg, "errors": errors or []})


def _day(dt: datetime | date | None) -> str | None:
    if dt is None:
        return None
    return (svc.local_day(dt) if isinstance(dt, datetime) else dt).isoformat()


# ---------------------------------------------------------------- serializers

def line_dict(ln: ProductionOrderLine) -> dict[str, Any]:
    return {"id": ln.id, "product_code": ln.product_code, "variation": ln.variation, "qty_ordered": ln.qty_ordered, "qty_received": ln.qty_received,
            "qty_rejected": ln.qty_rejected, "qty_remaining": max(0, ln.qty_ordered - ln.qty_received), "unit_cost": ln.unit_cost,
            "amount": ln.qty_ordered * ln.unit_cost, "note": ln.note}


def order_dict(db: Session, o: ProductionOrder, detail: bool = False, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    lines = [line_dict(x) for x in o.lines]
    sup = db.get(m.Partner, o.supplier_partner_id) if o.supplier_partner_id else None
    wh = db.get(m.Warehouse, o.warehouse_id) if o.warehouse_id else None
    open_ = o.status in eng.OPEN_STATUSES
    overdue = bool(open_ and o.due_date and o.due_date < today)
    d: dict[str, Any] = {
        "id": str(o.id), "number": o.number, "status": o.status, "status_label": eng.STATUS_LABEL[o.status], "source": o.source,
        "supplier_partner_id": str(o.supplier_partner_id) if o.supplier_partner_id else None, "supplier_name": sup.name if sup else None,
        "supplier_code": sup.code if sup else None, "warehouse_id": o.warehouse_id, "warehouse_name": wh.name if wh else None,
        "planned_start": _day(o.planned_start), "due_date": _day(o.due_date), "issued_on": _day(o.issued_on), "completed_on": _day(o.completed_on),
        "note": o.note, "version": o.version, "created_at": o.created_at, "updated_at": o.updated_at,
        "qty_ordered": sum(x["qty_ordered"] for x in lines), "qty_received": sum(x["qty_received"] for x in lines),
        "totals": eng.order_value(lines), "overdue": overdue, "days_overdue": (today - o.due_date).days if overdue else 0,
        "editable": o.status == "draft", "can_amend": o.status in eng.OPEN_STATUSES, "can_receive": o.status in eng.RECEIVABLE,
        "next_statuses": sorted(eng.MANUAL_TRANSITIONS.get(o.status, set())), "lines": lines,
    }
    if detail:
        d["events"] = [{"id": e.id, "at": e.at, "action": e.action, "data": e.data, "user_id": str(e.user_id) if e.user_id else None} for e in o.events]
        rs = db.scalars(select(GoodsReceipt).where(GoodsReceipt.production_order_id == o.id).order_by(GoodsReceipt.received_at, GoodsReceipt.number))
        d["receipts"] = [receipt_dict(db, r) for r in rs]
    return d


def receipt_dict(db: Session, r: GoodsReceipt) -> dict[str, Any]:
    o = db.get(ProductionOrder, r.production_order_id) if r.production_order_id else None
    wh = db.get(m.Warehouse, r.warehouse_id) if r.warehouse_id else None
    u = db.get(m.User, r.received_by) if r.received_by else None
    lines = [{"id": x.id, "order_line_id": x.order_line_id, "product_code": x.product_code, "variation": x.variation, "qty_received": x.qty_received,
              "qty_rejected": x.qty_rejected, "unit_cost": x.unit_cost, "amount": x.qty_received * x.unit_cost, "over_receipt": x.over_receipt, "note": x.note}
             for x in r.lines]
    return {"id": str(r.id), "number": r.number, "status": r.status, "production_order_id": str(r.production_order_id) if r.production_order_id else None,
            "order_number": o.number if o else None, "warehouse_id": r.warehouse_id, "warehouse_name": wh.name if wh else None, "received_at": r.received_at,
            "received_by": u.full_name or u.email if u else None, "note": r.note, "voided_at": r.voided_at, "void_reason": r.void_reason,
            "qty_received": sum(x["qty_received"] for x in lines), "qty_rejected": sum(x["qty_rejected"] for x in lines),
            "value": sum(x["amount"] for x in lines), "has_over_receipt": any(x["over_receipt"] for x in lines), "lines": lines}


def add_event(o: ProductionOrder, user_id: uuid.UUID | None, action: str, data: dict[str, Any] | None = None) -> None:
    o.events.append(ProductionOrderEvent(user_id=user_id, action=action, data=data or {}))


def get_order(db: Session, ws: uuid.UUID, oid: uuid.UUID, lock: bool = False) -> ProductionOrder:
    q = select(ProductionOrder).where(ProductionOrder.id == oid, ProductionOrder.workspace_id == ws)
    o = db.scalar(q.with_for_update() if lock else q)
    if not o:
        raise HTTPException(404, "Không tìm thấy lệnh sản xuất.")
    return o


def conflict(db: Session, o: ProductionOrder, msg: str = "Lệnh đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu."):
    db.refresh(o)
    raise HTTPException(409, {"message": msg, "current": jsonable(order_dict(db, o, True))})


def jsonable(d: dict[str, Any]) -> dict[str, Any]:
    import json
    return json.loads(json.dumps(d, default=str))


def check_refs(db: Session, ws: uuid.UUID, supplier_id: uuid.UUID | None, warehouse_id: int | None) -> None:
    if supplier_id:
        p = db.get(m.Partner, supplier_id)
        if not p or p.workspace_id != ws:
            bad("Nhà cung cấp không tồn tại trong workspace.")
        if p.type != "supplier":
            bad("Đối tác được chọn không phải nhà cung cấp (NCC) trong Dữ liệu gốc.")
    if warehouse_id:
        w = db.get(m.Warehouse, warehouse_id)
        if not w or w.workspace_id != ws:
            bad("Kho không tồn tại trong workspace.")


# ---------------------------------------------------------------- create / edit

def _new_number(db: Session, ws: uuid.UUID, prefix_letters: str, model, on: date) -> str:
    prefix = f"{prefix_letters}-{on:%Y%m%d}-"
    nums = db.scalars(select(model.number).where(model.workspace_id == ws, model.number.like(prefix + "%")))
    return eng.next_number(prefix, nums)


def _fill_lines(o: ProductionOrder, lines: list[dict[str, Any]]) -> None:
    o.lines.clear()
    for i, ln in enumerate(lines):
        o.lines.append(ProductionOrderLine(position=i, product_code=svc.code_of(ln["product_code"]), variation=(ln.get("variation") or "").strip(),
                                           qty_ordered=ln["qty_ordered"], unit_cost=ln.get("unit_cost") or 0, note=(ln.get("note") or "").strip()))


def create_order(db: Session, ctx: Ctx, d: dict[str, Any], source: str = "manual") -> ProductionOrder:
    errs = eng.validate_order(d)
    if errs:
        bad("Lệnh sản xuất không hợp lệ.", errs)
    check_refs(db, ctx.workspace_id, d.get("supplier_partner_id"), d.get("warehouse_id"))
    today = date.today()
    for attempt in range(4):
        o = ProductionOrder(workspace_id=ctx.workspace_id, number=_new_number(db, ctx.workspace_id, "PO", ProductionOrder, today), status="draft", version=1,
                            source=source, supplier_partner_id=d.get("supplier_partner_id"), warehouse_id=d.get("warehouse_id"),
                            planned_start=d.get("planned_start"), due_date=d.get("due_date"), note=d.get("note") or "", created_by=ctx.user.id,
                            updated_by=ctx.user.id)
        _fill_lines(o, d["lines"])
        add_event(o, ctx.user.id, "create", {"source": source, "lines": len(o.lines)})
        try:
            with db.begin_nested():
                db.add(o)
                db.flush()
            break
        except IntegrityError:  # concurrent request took the same number
            if attempt == 3:
                raise HTTPException(409, "Không cấp được số lệnh, hãy thử lại.")
    audit(db, ctx, "production_order.create", "production_order", o.id, {"number": o.number, "source": source})
    return o


def update_draft(db: Session, ctx: Ctx, o: ProductionOrder, d: dict[str, Any]) -> ProductionOrder:
    if d.get("version") is None or d["version"] != o.version:
        conflict(db, o)
    if o.status != "draft":
        raise HTTPException(409, "Chỉ lệnh Nháp mới sửa được nội dung. Lệnh đã phát hành chỉ sửa hạn giao và ghi chú (mục 'Điều chỉnh').")
    errs = eng.validate_order(d)
    if errs:
        bad("Lệnh sản xuất không hợp lệ.", errs)
    check_refs(db, ctx.workspace_id, d.get("supplier_partner_id"), d.get("warehouse_id"))
    o.supplier_partner_id, o.warehouse_id = d.get("supplier_partner_id"), d.get("warehouse_id")
    o.planned_start, o.due_date, o.note = d.get("planned_start"), d.get("due_date"), d.get("note") or ""
    _fill_lines(o, d["lines"])
    o.version += 1
    o.updated_by = ctx.user.id
    add_event(o, ctx.user.id, "edit", {"lines": len(o.lines)})
    audit(db, ctx, "production_order.update", "production_order", o.id)
    return o


def amend_order(db: Session, ctx: Ctx, o: ProductionOrder, due_date: date | None, note: str | None, version: int | None, reason: str) -> ProductionOrder:
    if version is None or version != o.version:
        conflict(db, o)
    if o.status not in eng.OPEN_STATUSES:
        raise HTTPException(409, "Chỉ điều chỉnh được lệnh đang mở (đã phát hành, đang sản xuất, nhận một phần).")
    change: dict[str, Any] = {}
    if due_date is not None and due_date != o.due_date:
        if o.planned_start and due_date < o.planned_start:
            bad("Hạn giao phải sau hoặc bằng ngày bắt đầu dự kiến.")
        change["due_date"] = {"from": _day(o.due_date), "to": due_date.isoformat()}
        o.due_date = due_date
    if note is not None and note != o.note:
        change["note"] = {"from": o.note, "to": note}
        o.note = note
    if not change:
        bad("Không có thay đổi nào để lưu.")
    if reason.strip():
        change["reason"] = reason.strip()
    o.version += 1
    o.updated_by = ctx.user.id
    add_event(o, ctx.user.id, "amend", change)
    audit(db, ctx, "production_order.amend", "production_order", o.id, change)
    return o


def change_status(db: Session, ctx: Ctx, o: ProductionOrder, new: str, version: int, reason: str = "") -> ProductionOrder:
    if version != o.version:
        conflict(db, o)
    if new in ("partially_received", "received"):
        raise HTTPException(409, "Trạng thái này do hệ thống tự cập nhật khi ghi nhận phiếu nhập hàng, không đổi tay được.")
    if not eng.can_transition(o.status, new):
        raise HTTPException(409, f"Không thể chuyển từ '{eng.STATUS_LABEL[o.status]}' sang '{eng.STATUS_LABEL.get(new, new)}'.")
    if new == "issued":
        errs = eng.validate_order({"lines": [{"product_code": x.product_code, "variation": x.variation, "qty_ordered": x.qty_ordered, "unit_cost": x.unit_cost}
                                             for x in o.lines], "planned_start": o.planned_start, "due_date": o.due_date,
                                  "supplier_partner_id": o.supplier_partner_id}, for_issue=True)
        if errs:
            bad("Chưa đủ điều kiện phát hành lệnh.", errs)
        o.issued_on = date.today()
    if new == "cancelled" and any(x.qty_received or x.qty_rejected for x in o.lines):
        raise HTTPException(409, "Lệnh đã có hàng nhập về, không hủy được; hãy Đóng lệnh.")
    if new == "closed":
        o.completed_on = o.completed_on or date.today()
    prev = o.status
    o.status, o.version, o.updated_by = new, o.version + 1, ctx.user.id
    add_event(o, ctx.user.id, "status", {"from": prev, "to": new, **({"reason": reason} if reason else {})})
    audit(db, ctx, "production_order.status", "production_order", o.id, {"from": prev, "to": new})
    return o


def delete_draft(db: Session, ctx: Ctx, o: ProductionOrder) -> None:
    if o.status != "draft":
        raise HTTPException(409, "Chỉ lệnh Nháp mới được xóa; lệnh khác hãy Hủy hoặc Đóng để giữ lịch sử.")
    audit(db, ctx, "production_order.delete", "production_order", o.id, {"number": o.number})
    db.delete(o)


# ---------------------------------------------------------------- forecast -> drafts

def drafts_from_items(db: Session, ctx: Ctx, items: list[dict[str, Any]], qty_override: dict[str, int] | None, source: str, skip_covered: bool,
                      min_qty: bool = True) -> dict[str, Any]:
    """One draft order per default supplier (products without supplier go to one 'no supplier' draft)."""
    qty_override = qty_override or {}
    skipped: list[dict[str, str]] = []
    groups: dict[str | None, list[tuple[dict[str, Any], int]]] = defaultdict(list)
    for it in items:
        code = it["product_code"]
        if code in qty_override:
            qty = qty_override[code]
        else:
            qty = it["suggested_after_drafts"] if skip_covered else it["suggested_qty"]
        if qty <= 0:
            if it["suggested_qty"] > 0 and skip_covered:
                skipped.append({"product_code": code, "reason": "Đã có lệnh nháp/đang chạy bao phủ nhu cầu này."})
            else:
                skipped.append({"product_code": code, "reason": "Không có nhu cầu sản xuất (tốc độ bán bằng 0 hoặc tồn đủ)."})
            continue
        groups[it["supplier_id"]].append((it, qty))
    wh = list(db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ctx.workspace_id, m.Warehouse.status == "active")))
    default_wh = wh[0].id if len(wh) == 1 else None
    today = date.today()
    created = []
    for sup, rows in groups.items():
        lead = max(r[0]["settings"]["lead_time_days"] for r in rows)
        d = {"supplier_partner_id": uuid.UUID(sup) if sup else None, "warehouse_id": default_wh, "planned_start": today,
             "due_date": today + timedelta(days=lead), "note": {"forecast": "Tạo từ gợi ý Dự kiến sản xuất.", "auto": "Tạo từ kiểm tra Nhập hàng tự động."}.get(source, ""),
             "lines": [{"product_code": it["product_code"], "variation": "", "qty_ordered": q, "unit_cost": it["planned_unit_cost"] or 0,
                        "note": f"Tồn {it['on_hand']}, đang về {it['incoming']}"} for it, q in rows]}
        o = create_order(db, ctx, d, source)
        created.append(o)
    return {"created": created, "skipped": skipped}


# ---------------------------------------------------------------- receipts

def _recompute_order(o: ProductionOrder, received_on: date) -> None:
    had_prod = any(e.action == "status" and e.data.get("to") == "in_production" for e in o.events)
    new = eng.status_after_receipt([(x.qty_ordered, x.qty_received) for x in o.lines], had_prod)
    if new == "received":
        o.completed_on = received_on
    elif o.status != "closed":
        o.completed_on = None
    o.status = new


def post_receipt(db: Session, ctx: Ctx, d: dict[str, Any]) -> tuple[GoodsReceipt, bool]:
    ws = ctx.workspace_id
    key = d.get("client_key")
    if key:
        prev = db.scalar(select(GoodsReceipt).where(GoodsReceipt.workspace_id == ws, GoodsReceipt.client_key == key))
        if prev:
            return prev, False
    now = datetime.now(timezone.utc)
    at = d.get("received_at") or now
    if at.tzinfo is None:
        at = at.astimezone()  # a naive value from the UI is local time
    if at > now + timedelta(days=1):
        bad("Ngày nhận hàng không được ở tương lai.")
    params = svc.get_params(db, ws)
    tol = float(params["receipt_tolerance_pct"])
    order: ProductionOrder | None = None
    if d.get("production_order_id"):
        order = get_order(db, ws, d["production_order_id"], lock=True)
        if order.status not in eng.RECEIVABLE:
            raise HTTPException(409, f"Lệnh {order.number} đang ở trạng thái '{eng.STATUS_LABEL[order.status]}', không nhận hàng được "
                                     "(chỉ nhận cho lệnh đã phát hành / đang sản xuất / nhận một phần).")
    warehouse_id = d.get("warehouse_id") or (order.warehouse_id if order else None)
    check_refs(db, ws, None, warehouse_id)
    raw = d.get("lines") or []
    if not raw:
        bad("Phiếu nhập cần ít nhất một dòng.")
    errs: list[str] = []
    by_line: dict[int, ProductionOrderLine] = {x.id: x for x in order.lines} if order else {}
    prepared: list[dict[str, Any]] = []
    for i, ln in enumerate(raw, 1):
        qr, qj = ln.get("qty_received", 0), ln.get("qty_rejected", 0)
        if qr < 0 or qj < 0 or qr > 1_000_000 or qj > 1_000_000 or (qr == 0 and qj == 0):
            errs.append(f"Dòng {i}: nhập số lượng nhận hoặc số lượng lỗi (số nguyên không âm, ít nhất một số > 0).")
            continue
        ol: ProductionOrderLine | None = None
        if order:
            if ln.get("order_line_id") is not None:
                ol = by_line.get(ln["order_line_id"])
            else:
                cands = [x for x in order.lines if x.product_code == svc.code_of(ln.get("product_code", ""))]
                ol = cands[0] if len(cands) == 1 else None
            if ol is None:
                errs.append(f"Dòng {i}: sản phẩm không thuộc lệnh {order.number}.")
                continue
        code = ol.product_code if ol else svc.code_of(ln.get("product_code", ""))
        if not code:
            errs.append(f"Dòng {i}: thiếu mã sản phẩm.")
            continue
        cost = ln.get("unit_cost")
        if cost is None:
            cost = ol.unit_cost if ol else 0
        if cost < 0 or cost > 1_000_000_000:
            errs.append(f"Dòng {i}: đơn giá không hợp lệ.")
            continue
        prepared.append({"ol": ol, "code": code, "variation": (ln.get("variation") or (ol.variation if ol else "")).strip(), "qr": qr, "qj": qj,
                         "cost": cost, "note": (ln.get("note") or "").strip()})
    if errs:
        bad("Phiếu nhập không hợp lệ.", errs)
    over_lines: set[int] = set()
    if order:  # tolerance is checked per order line over everything received so far plus this receipt
        totals: dict[int, int] = defaultdict(int)
        notes: dict[int, bool] = defaultdict(bool)
        for p in prepared:
            totals[p["ol"].id] += p["qr"]
            notes[p["ol"].id] = notes[p["ol"].id] or bool(p["note"])
        for lid, qty in totals.items():
            ol = by_line[lid]
            chk = eng.check_receipt_line(ol.qty_ordered, ol.qty_received, qty, tol)
            if chk["exceeds_tolerance"]:
                errs.append(f"{ol.product_code}: nhận thêm {qty} sẽ thành {chk['total_after']}, vượt đặt {ol.qty_ordered} + dung sai {tol:g}% "
                            f"(tối đa {chk['limit']}).")
            elif chk["over_ordered"]:
                over_lines.add(lid)
                if not notes[lid]:
                    errs.append(f"{ol.product_code}: nhận vượt số lượng đặt ({chk['total_after']} > {ol.qty_ordered}), cần ghi chú lý do ở dòng này.")
        if errs:
            bad("Phiếu nhập vượt dung sai hoặc thiếu ghi chú.", errs)

    def build() -> GoodsReceipt:
        rc = GoodsReceipt(workspace_id=ws, number=_new_number(db, ws, "GR", GoodsReceipt, svc.local_day(at)), production_order_id=order.id if order else None,
                          warehouse_id=warehouse_id, received_at=at, received_by=ctx.user.id, note=d.get("note") or "", status="posted",
                          client_key=key or None)
        for i, p in enumerate(prepared):
            rc.lines.append(GoodsReceiptLine(position=i, order_line_id=p["ol"].id if p["ol"] else None, product_code=p["code"], variation=p["variation"],
                                             qty_received=p["qr"], qty_rejected=p["qj"], unit_cost=p["cost"],
                                             over_receipt=bool(p["ol"] and p["ol"].id in over_lines), note=p["note"]))
        return rc

    for attempt in range(4):
        r = build()
        try:
            with db.begin_nested():
                db.add(r)
                db.flush()
            break
        except IntegrityError:  # concurrent request: same client_key (double submit) or same number
            if key:
                prev = db.scalar(select(GoodsReceipt).where(GoodsReceipt.workspace_id == ws, GoodsReceipt.client_key == key))
                if prev:
                    return prev, False
            if attempt == 3:
                raise HTTPException(409, "Không cấp được số phiếu, hãy thử lại.")
    for ln in r.lines:  # ledger: one idempotent movement per receipt line
        inv.add_movement(db, ws, ln.product_code, ln.qty_received, "production_in", warehouse_id=warehouse_id, variation=ln.variation,
                         ref_type="production_receipt", ref_id=r.number, ref_key=f"gr:{r.id}:{ln.id}", unit_cost=ln.unit_cost or None,
                         note=f"Nhập hàng {r.number}" + (f" từ lệnh {order.number}" if order else ""), user_id=ctx.user.id, at=at)
    if order:
        for p in prepared:
            p["ol"].qty_received += p["qr"]
            p["ol"].qty_rejected += p["qj"]
        prev_status = order.status
        _recompute_order(order, svc.local_day(at))
        order.version += 1
        order.updated_by = ctx.user.id
        add_event(order, ctx.user.id, "receipt", {"receipt": r.number, "received": sum(p["qr"] for p in prepared), "rejected": sum(p["qj"] for p in prepared),
                                                  "from": prev_status, "to": order.status})
    audit(db, ctx, "production_receipt.post", "goods_receipt", r.id, {"number": r.number, "order": order.number if order else None,
                                                                      "received": sum(p["qr"] for p in prepared), "over": bool(over_lines)})
    return r, True


def void_receipt(db: Session, ctx: Ctx, rid: uuid.UUID, reason: str) -> GoodsReceipt:
    ws = ctx.workspace_id
    r = db.scalar(select(GoodsReceipt).where(GoodsReceipt.id == rid, GoodsReceipt.workspace_id == ws).with_for_update())
    if not r:
        raise HTTPException(404, "Không tìm thấy phiếu nhập.")
    if r.status != "posted":
        raise HTTPException(409, "Phiếu nhập này đã được hủy trước đó.")
    if not reason or len(reason.strip()) < 3:
        bad("Cần nhập lý do hủy phiếu.")
    order = get_order(db, ws, r.production_order_id, lock=True) if r.production_order_id else None
    if order and order.status in ("closed", "cancelled"):
        raise HTTPException(409, f"Lệnh {order.number} đã đóng/hủy, không hủy được phiếu nhập; hãy điều chỉnh tồn kho thủ công ở trang Tồn kho.")
    now = datetime.now(timezone.utc)
    for ln in r.lines:  # reversing ledger rows, original rows stay as history
        inv.add_movement(db, ws, ln.product_code, -ln.qty_received, "adjust", warehouse_id=r.warehouse_id, variation=ln.variation,
                         ref_type="production_receipt_void", ref_id=r.number, ref_key=f"gr-void:{r.id}:{ln.id}", unit_cost=ln.unit_cost or None,
                         note=f"Hủy phiếu nhập {r.number}: {reason.strip()}", user_id=ctx.user.id, at=now)
    r.status, r.voided_at, r.voided_by, r.void_reason = "void", now, ctx.user.id, reason.strip()
    if order:
        by = {x.id: x for x in order.lines}
        for ln in r.lines:
            ol = by.get(ln.order_line_id)
            if ol:
                ol.qty_received = max(0, ol.qty_received - ln.qty_received)
                ol.qty_rejected = max(0, ol.qty_rejected - ln.qty_rejected)
        prev = order.status
        _recompute_order(order, svc.local_day(now))
        order.version += 1
        order.updated_by = ctx.user.id
        add_event(order, ctx.user.id, "receipt_void", {"receipt": r.number, "reason": reason.strip(), "from": prev, "to": order.status})
    audit(db, ctx, "production_receipt.void", "goods_receipt", r.id, {"number": r.number, "reason": reason.strip()})
    return r


# ---------------------------------------------------------------- cost suggestion (never written to Finance)

def cost_suggestions(db: Session, ctx: Ctx, d_from: str | None, d_to: str | None) -> dict[str, Any]:
    ws = ctx.workspace_id
    q = select(GoodsReceiptLine, GoodsReceipt).join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id).where(
        GoodsReceipt.workspace_id == ws, GoodsReceipt.status == "posted")
    if d_from:
        q = q.where(GoodsReceipt.received_at >= svc.local_start(d_from))
    if d_to:
        q = q.where(GoodsReceipt.received_at < svc.local_start(d_to) + timedelta(days=1))
    per: dict[str, list[tuple[int, int | None]]] = defaultdict(list)
    last: dict[str, tuple[datetime, int]] = {}
    for ln, rc in db.execute(q):
        per[ln.product_code].append((ln.qty_received, ln.unit_cost))
        if ln.unit_cost and (ln.product_code not in last or rc.received_at > last[ln.product_code][0]):
            last[ln.product_code] = (rc.received_at, ln.unit_cost)
    can_finance = ctx.role in m.FINANCE_ROLES  # Finance cost tables are Owner/Admin only; do not leak them to other roles
    units = {c.key.upper(): c.cost for c in db.scalars(select(m.UnitCost).where(m.UnitCost.workspace_id == ws))} if can_finance else {}
    structs = {c.parent_code.upper(): c for c in db.scalars(select(m.CostStructure).where(m.CostStructure.workspace_id == ws))} if can_finance else {}
    smap = svc.settings_map(db, ws)
    names = {p.code.upper(): p.name for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
    rows = []
    for code in sorted(per):
        avg, qty = eng.weighted_avg_cost(per[code])
        row: dict[str, Any] = {"product_code": code, "name": names.get(code, ""), "received_qty": sum(q_ for q_, _ in per[code]), "costed_qty": qty,
                               "avg_received_cost": avg, "last_received_cost": last[code][1] if code in last else None,
                               "planned_unit_cost": smap[code].planned_unit_cost if code in smap else None,
                               "finance_cost": None, "finance_kind": None, "finance_variants": [], "diff": None, "diff_pct": None}
        if code in units:
            row["finance_cost"], row["finance_kind"] = units[code], "unit"
        elif code in structs:
            row["finance_kind"] = "structure"
            row["finance_variants"] = [{"name": v.get("name") or v.get("key"), "amount": v.get("amount")} for v in (structs[code].structure or {}).get("variants", [])]
        if avg is not None and row["finance_cost"]:
            row["diff"] = avg - row["finance_cost"]
            row["diff_pct"] = row["diff"] / row["finance_cost"]
        rows.append(row)
    return {"finance_visible": can_finance, "link": "/finance/costs",
            "note": "Đây chỉ là GỢI Ý: giá nhập bình quân gia quyền từ các phiếu nhập đã ghi nhận. ERP không tự ghi vào bảng giá vốn của Tài chính; "
                    "đổi giá vốn cần chủ sở hữu/quản trị duyệt tại Tài chính > Giá vốn.",
            "items": rows}


# ---------------------------------------------------------------- auto reorder

def auto_candidates(db: Session, ws: uuid.UUID, window: str = "blend") -> dict[str, Any]:
    fc = svc.forecast(db, ws, window=window)
    cands = [r for r in fc["items"] if r["status"] in ("low", "stockout-risk") and r["suggested_qty"] > 0]
    for r in cands:
        r["covered"] = r["suggested_after_drafts"] <= 0
    return {**{k: fc[k] for k in ("as_of", "window", "last_sale_date")}, "items": cands, "notes": fc["notes"]}


def run_auto_reorder(db: Session, ctx: Ctx, codes: list[str] | None, window: str = "blend") -> dict[str, Any]:
    """Create draft orders for the chosen products (default: those flagged auto_enabled). Idempotent: products already covered by
    an open draft/issued order are skipped, so running twice never duplicates orders."""
    c = auto_candidates(db, ctx.workspace_id, window)
    by_code = {r["product_code"]: r for r in c["items"]}
    wanted = [svc.code_of(x) for x in codes] if codes is not None else [r["product_code"] for r in c["items"] if r["auto_enabled"]]
    skipped: list[dict[str, str]] = []
    items = []
    for code in dict.fromkeys(wanted):
        r = by_code.get(code)
        if r is None:
            skipped.append({"product_code": code, "reason": "Không nằm trong danh sách dưới điểm đặt hàng (đủ tồn hoặc chưa có doanh số)."})
        else:
            items.append(r)
    res = drafts_from_items(db, ctx, items, None, "auto", skip_covered=True)
    skipped += res["skipped"]
    orders = res["created"]
    run = ReorderRun(workspace_id=ctx.workspace_id, run_by=ctx.user.id, params={"window": window, "mode": "chọn tay" if codes is not None else "tự động theo cờ auto"},
                     candidates=len(c["items"]), skipped=skipped,
                     created_orders=[{"id": str(o.id), "number": o.number, "supplier": o.supplier_partner_id and str(o.supplier_partner_id),
                                      "lines": [{"product_code": x.product_code, "qty": x.qty_ordered} for x in o.lines]} for o in orders])
    db.add(run)
    db.flush()
    audit(db, ctx, "production.auto_reorder", "reorder_run", run.id, {"created": [o.number for o in orders], "skipped": len(skipped)})
    return {"run": run_dict(run), "orders": [order_dict(db, o) for o in orders]}


def run_dict(r: ReorderRun) -> dict[str, Any]:
    return {"id": r.id, "at": r.at, "run_by": str(r.run_by) if r.run_by else None, "params": r.params, "candidates": r.candidates,
            "created_orders": r.created_orders, "skipped": r.skipped}


# ---------------------------------------------------------------- history & delivery performance

def _perf_row(o: ProductionOrder) -> dict[str, Any]:
    return {"status": o.status, "due_date": o.due_date, "completed_on": o.completed_on, "lines": [(x.qty_ordered, x.qty_received) for x in o.lines]}


def delivery_orders(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[ProductionOrder]:
    """Orders relevant to delivery performance in a period: completed (received/closed) with completed_on in range, plus every open order."""
    f, t = date.fromisoformat(d_from), date.fromisoformat(d_to)
    out = []
    for o in db.scalars(select(ProductionOrder).where(ProductionOrder.workspace_id == ws, ProductionOrder.status.in_(("received", "closed", *eng.OPEN_STATUSES)))):
        if o.status in ("received", "closed"):
            if o.completed_on and f <= o.completed_on <= t:
                out.append(o)
        else:
            out.append(o)
    return out


def history(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict[str, Any]:
    today = date.today()
    orders = delivery_orders(db, ws, d_from, d_to)
    names = svc.supplier_names(db, ws)
    by_sup: dict[Any, list[ProductionOrder]] = defaultdict(list)
    for o in orders:
        by_sup[o.supplier_partner_id].append(o)
    score = []
    for sup, os_ in by_sup.items():
        st = eng.delivery_stats([_perf_row(o) for o in os_], today)
        score.append({"supplier_id": str(sup) if sup else None, "supplier_name": names.get(sup, "Chưa có NCC") if sup else "Chưa có NCC",
                      "orders_open": sum(1 for o in os_ if o.status in eng.OPEN_STATUSES), **st})
    score.sort(key=lambda r: (-(r["orders_completed"] + r["overdue_open"]), r["supplier_name"]))
    overall = eng.delivery_stats([_perf_row(o) for o in orders], today)
    overdue = sorted((o for o in orders if o.status in eng.OPEN_STATUSES and o.due_date and o.due_date < today), key=lambda o: o.due_date)
    overdue_rows = [{"id": str(o.id), "number": o.number, "supplier_name": names.get(o.supplier_partner_id) if o.supplier_partner_id else None,
                     "due_date": o.due_date.isoformat(), "days_overdue": (today - o.due_date).days, "status": o.status, "status_label": eng.STATUS_LABEL[o.status],
                     "qty_remaining": sum(max(0, x.qty_ordered - x.qty_received) for x in o.lines),
                     "value_remaining": eng.order_value([line_dict(x) for x in o.lines])["expected"]} for o in overdue]
    # timeline of order events and receipts inside the period
    lo = svc.local_start(d_from)
    hi = svc.local_start(d_to) + timedelta(days=1)
    timeline: list[dict[str, Any]] = []
    onum = {o.id: o for o in db.scalars(select(ProductionOrder).where(ProductionOrder.workspace_id == ws))}
    for o in onum.values():
        for e in o.events:
            if lo <= e.at < hi and e.action not in ("receipt", "receipt_void"):  # receipts are listed from the receipt table itself
                timeline.append({"at": e.at, "type": "order", "action": e.action, "number": o.number, "ref_id": str(o.id),
                                 "supplier_name": names.get(o.supplier_partner_id) if o.supplier_partner_id else None, "data": e.data})
    for r in db.scalars(select(GoodsReceipt).where(GoodsReceipt.workspace_id == ws, GoodsReceipt.received_at >= lo, GoodsReceipt.received_at < hi)):
        o = onum.get(r.production_order_id) if r.production_order_id else None
        timeline.append({"at": r.received_at, "type": "receipt", "action": "receipt" if r.status == "posted" else "receipt_void", "number": r.number,
                         "ref_id": str(r.id), "supplier_name": names.get(o.supplier_partner_id) if o and o.supplier_partner_id else None,
                         "data": {"order": o.number if o else None, "received": sum(x.qty_received for x in r.lines),
                                  "rejected": sum(x.qty_rejected for x in r.lines)}})
    timeline.sort(key=lambda x: x["at"], reverse=True)
    return {"from": d_from, "to": d_to, "overall": overall, "suppliers": score, "overdue": overdue_rows, "timeline": timeline[:300],
            "note": "Đúng hạn = ngày nhận đủ ≤ hạn giao (lệnh đã nhận đủ/đóng trong kỳ). Tỷ lệ đáp ứng = tổng hàng nhận (tối đa bằng số đặt) ÷ tổng số đặt."}
