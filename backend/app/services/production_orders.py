"""Production orders and goods receipts (DB glue).

Receipts never change declared stock or the shared stock ledger, may exceed the ordered quantity, and are immutable;
an administrator can reverse one with a separate void record.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..models_production import (InspectionImage, Order, OrderCode, OrderLine, OrderRevision, Receipt, ReceiptLine, ReceiptVoid,
                                 Variant)
from ..models_production_quality import OrderMeta, QcBatch, QcDisposition, QcSource, ReceiptMeta
from . import production as svc
from . import production_base as base
from . import production_ledger as ledgers
from . import production_standards as standards
from .production import bad, conflict, user_name

KEY_RE = re.compile(r"[A-Za-z0-9_-]{8,120}")


# ---------------------------------------------------------------- serializers

def line_state(ln: OrderLine) -> dict[str, Any]:
    return {"id": ln.id, "variant_id": ln.variant_id, "sku": ln.product_code, "color": ln.color, "size": ln.size, "qty": ln.qty,
            "received": ln.received, "priority": ln.priority, "goods_type": ln.goods_type, "unit_cost": ln.unit_cost}


def order_state(o: Order) -> dict[str, Any]:
    """Complete JSON-able state, stored as the before/after of a revision."""
    return {"code": o.code, "ordered_at": o.ordered_at.astimezone(eng.VN_TZ).isoformat(), "supplier": o.supplier_name,
            "delivery": o.delivery.isoformat() if o.delivery else None, "requested_by": o.requested_by, "notes": o.notes,
            "status": o.status, "cancelled": o.cancelled, "deleted_at": o.deleted_at.isoformat() if o.deleted_at else None,
            "deleted_reason": o.deleted_reason, "version": o.version,
            "lines": [line_state(x) for x in sorted(o.lines, key=lambda x: x.id or 0)]}


def order_dict(o: Order, today: date | None = None) -> dict[str, Any]:
    today = today or eng.vn_today()
    state = order_state(o)
    t = eng.totals(state["lines"], o.cancelled, o.status)
    return {**state, "id": str(o.id), "supplier_partner_id": str(o.supplier_partner_id) if o.supplier_partner_id else None,
            "date": eng.vn_day(o.ordered_at).isoformat(), "totals": t,
            "priority": eng.highest_priority(x.priority for x in o.lines),
            "overdue": bool(o.delivery and o.delivery < today and t["pending"] > 0 and not o.deleted_at),
            "deleted_by": o.deleted_by_name, "pending_at_deletion": o.pending_at_deletion,
            "created_at": o.created_at.isoformat() if o.created_at else None}


def receipt_dict(r: Receipt) -> dict[str, Any]:
    v = r.void
    lines = [{"order_line_id": x.order_line_id, "variant_id": x.variant_id, "sku": x.product_code, "color": x.color, "size": x.size,
              "qty": x.qty, "unit_cost": x.unit_cost} for x in r.lines]
    return {"id": str(r.id), "number": r.number, "order_id": str(r.order_id), "order_code": r.order_code, "supplier": r.supplier_name,
            "date": r.received_date.isoformat(), "note": r.note, "actor": r.user_name,
            "draft_id": str(r.draft_id) if r.draft_id else None, "created_at": r.created_at.isoformat() if r.created_at else None,
            "total": sum(x["qty"] for x in lines), "lines": lines,
            "void": None if v is None else {"reason": v.reason, "by": v.user_name, "at": v.at.isoformat()}}


def revision_dict(r: OrderRevision) -> dict[str, Any]:
    return {"id": r.id, "order_id": str(r.order_id), "at": r.at.isoformat(), "actor": r.user_name, "action": r.action,
            "reason": r.reason, "before": r.before, "after": r.after, "batch_id": r.batch_id}


def all_orders(db: Session, ws: uuid.UUID, populate: bool = False) -> list[Order]:
    q = select(Order).where(Order.workspace_id == ws).order_by(Order.ordered_at.desc(), Order.created_at.desc(), Order.code.desc())
    return list(db.scalars(q.execution_options(populate_existing=True) if populate else q))


def order_rows(db: Session, ws: uuid.UUID, populate: bool = False) -> list[dict[str, Any]]:
    """Orders in the plain shape used by the report and allocation engines. A closed order owes nothing any more, so it
    counts like a cancelled remainder. ``standard`` is the approved sample version a received unit would be inspected
    against (empty: none)."""
    closed, confirmed, rows = ledgers.closures(db, ws), ledgers.confirmations(db, ws), ledgers.binding_rows(db, ws)
    names = {vid: v["label"] for vid, v in standards.samples.labels(db, ws).items()}

    def item(o: Order, ln: OrderLine) -> dict[str, Any]:
        b = ledgers.valid_binding(rows, o.id, ln.id, ln.variant_id) if o.id in confirmed else None
        vid = b.sample_version_id if b is not None and b.approval_ref else None
        return {"id": ln.id, "variant_id": ln.variant_id, "sku": ln.product_code, "color": ln.color, "size": ln.size,
                "qty": ln.qty, "received": ln.received, "standard": str(vid) if vid else "", "standard_label": names.get(vid, "")}

    return [{"id": str(o.id), "code": o.code, "supplier": o.supplier_name, "time": o.ordered_at.astimezone(timezone.utc).isoformat(),
             "created_at": o.created_at.astimezone(timezone.utc).isoformat() if o.created_at else "",
             "date": eng.vn_day(o.ordered_at).isoformat(), "delivery": o.delivery.isoformat() if o.delivery else None,
             "status": o.status, "cancelled": o.cancelled or o.id in closed, "closed": o.id in closed,
             "confirmed": o.id in confirmed, "deleted": o.deleted_at is not None, "version": o.version,
             "items": [item(o, ln) for ln in o.lines]} for o in all_orders(db, ws, populate)]


def get_order(db: Session, ws: uuid.UUID, oid: uuid.UUID, for_update: bool = False) -> Order:
    q = select(Order).where(Order.id == oid, Order.workspace_id == ws)
    o = db.scalar(q.with_for_update().execution_options(populate_existing=True) if for_update else q)
    if o is None:
        raise HTTPException(404, "Không tìm thấy lệnh sản xuất.")
    return o


def order_detail(db: Session, o: Order) -> dict[str, Any]:
    d = order_dict(o)
    receipts = list(db.scalars(select(Receipt).where(Receipt.order_id == o.id).order_by(Receipt.created_at, Receipt.number)
                               .execution_options(populate_existing=True)))
    d["receipts"] = [receipt_dict(r) for r in receipts]
    d["revisions"] = [revision_dict(r) for r in db.scalars(select(OrderRevision).where(OrderRevision.order_id == o.id)
                                                           .order_by(OrderRevision.id.desc()))]
    photos = svc.photo_rows(db, o.workspace_id)
    for ln in d["lines"]:
        ln["photo_url"], ln["photo_source"] = svc.photo_for(photos, ln["sku"], ln["color"])
    ids = [r.id for r in receipts]
    drafts = [r.draft_id for r in receipts if r.draft_id]
    images = db.execute(select(InspectionImage.id, InspectionImage.name, InspectionImage.receipt_id, InspectionImage.draft_id)
                        .where(InspectionImage.receipt_id.in_(ids) | InspectionImage.draft_id.in_(drafts))
                        .order_by(InspectionImage.name)).all() if ids else []
    d["images"] = [{"id": str(i.id), "name": i.name, "receipt_id": str(i.receipt_id) if i.receipt_id else None,
                    "draft_id": str(i.draft_id) if i.draft_id else None} for i in images]
    standards.decorate(db, o.workspace_id, [d])
    kinds = {m.receipt_id: m for m in db.scalars(select(ReceiptMeta).where(ReceiptMeta.receipt_id.in_(ids)))} if ids else {}
    for r in d["receipts"]:
        info = kinds.get(uuid.UUID(r["id"]))
        r["kind"] = info.kind if info else "new"
        r["received_at"] = info.received_at.astimezone(eng.VN_TZ).isoformat() if info else None
        r["backdated"] = bool(info and info.backdated)
        r["legacy"] = info is None
    d["schedule"] = [standards.batch_json(b) for b in standards.batch_progress(db, o.workspace_id, o.id)]
    # on-time delivery is judged against the first promise; ``schedule`` above is the promise now in force
    d["schedule_baseline"] = [standards.batch_json(b) for b in standards.batch_progress(db, o.workspace_id, o.id, "baseline")]
    d["schedule_history"] = standards.schedule_history(db, o.workspace_id, o.id, d["lines"])
    d["events"] = base.events_of(db, o.workspace_id, "order", o.id)
    return d


def add_revision(db: Session, ctx: Ctx, o: Order, action: str, reason: str = "", before: dict | None = None,
                 after: dict | None = None, batch_id: str = "") -> None:
    db.add(OrderRevision(workspace_id=ctx.workspace_id, order_id=o.id, user_id=ctx.user.id, user_name=user_name(ctx), action=action,
                         reason=reason[:1000], before=before, after=after, batch_id=batch_id))
    audit(db, ctx, f"production_order.{action}", "production_order", o.id,
          {"code": o.code, **({"reason": reason} if reason else {}), **({"batch_id": batch_id} if batch_id else {})})


def _check_version(o: Order, version: int) -> None:
    if o.version != version:
        conflict("Lệnh đã được người khác cập nhật. Hãy tải lại trước khi sửa.", order_dict(o))


def _check_active(o: Order) -> None:
    if o.deleted_at:
        conflict("Lệnh đã xóa; hãy khôi phục trước khi thao tác.")


# ---------------------------------------------------------------- create / edit

def reserve_code(db: Session, ctx: Ctx, code: str, order_id: uuid.UUID) -> None:
    held = db.get(OrderCode, (ctx.workspace_id, code.lower()))
    if held is None:
        db.add(OrderCode(workspace_id=ctx.workspace_id, code_key=code.lower(), order_id=order_id))
        db.flush()
    elif held.order_id != order_id:
        conflict("Mã lệnh đã được sử dụng, kể cả trong lịch sử đã xóa hoặc đã đổi mã.")


def new_code(db: Session, ctx: Ctx) -> str:
    prefix = f"LSX-{eng.vn_today():%Y%m%d}-"
    used = db.scalars(select(OrderCode.code_key).where(OrderCode.workspace_id == ctx.workspace_id,
                                                       OrderCode.code_key.like(prefix.lower() + "%")))
    return eng.next_code(prefix, used)


def resolve_lines(db: Session, ctx: Ctx, raw: list[dict]) -> list[dict]:
    """Turn input lines into {id, variant, qty, priority, goods_type, unit_cost}. A line may name a SKU that does not
    exist yet (code + colour + size): it is created in this same transaction."""
    if not raw:
        bad("Lệnh cần ít nhất một mã–màu–size có số lượng lớn hơn 0.")
    if len(raw) > eng.MAX_ORDER_LINES:
        bad("Lệnh tối đa 2.000 dòng.")
    svc.lock(db, f"prd-catalog:{ctx.workspace_id}")
    photos = svc.photo_rows(db, ctx.workspace_id)
    by_key = svc.variant_map(db, ctx.workspace_id)
    out, errors = [], []
    for n, ln in enumerate(raw, 1):
        qty, priority = ln.get("qty"), ln.get("priority") or "THƯỜNG"
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= eng.MAX_QTY:
            errors.append(f"Dòng {n}: số lượng phải là số nguyên từ 1 đến 1.000.000.")
        if priority not in eng.PRIORITIES:
            errors.append(f"Dòng {n}: mức ưu tiên không hợp lệ.")
        if ln.get("goods_type") not in (None, *eng.GOODS_TYPES):
            errors.append(f"Dòng {n}: loại hàng không hợp lệ.")
        cost = ln.get("unit_cost") or 0
        if not 0 <= cost <= eng.MAX_AMOUNT:
            errors.append(f"Dòng {n}: đơn giá không hợp lệ.")
        if ln.get("variant_id") is not None:
            v = db.scalar(select(Variant).where(Variant.id == ln["variant_id"], Variant.workspace_id == ctx.workspace_id))
            if v is None:
                errors.append(f"Dòng {n}: SKU không tồn tại.")
                continue
        else:
            code, color, size = svc.clean_identity(ln.get("sku") or "", ln.get("color") or "", ln.get("size") or "")
            v = by_key.get((code, eng.color_key(color), size))
            if v is None:
                v = by_key[(code, eng.color_key(color), size)] = svc.create_variant(db, ctx, code, color, size)
        goods = ln.get("goods_type") if ln.get("goods_type_set", True) else None
        out.append({"id": ln.get("id"), "variant": v, "qty": qty, "priority": priority, "goods_type": goods,
                    "goods_type_set": ln.get("goods_type_set", True), "unit_cost": cost, "unit_cost_set": ln.get("unit_cost") is not None,
                    "default_goods_type": svc.default_goods_type(photos, v.product_code)})
    if errors:
        bad("Lệnh sản xuất không hợp lệ.", errors)
    if len({x["variant"].id for x in out}) != len(out):
        bad("Không được trùng mã–màu–size trong cùng lệnh.")
    ids = [x["id"] for x in out if x["id"] is not None]
    if len(set(ids)) != len(ids):
        bad("Trùng định danh dòng hàng.")
    return out


def _new_line(x: dict, line_id: int | None, goods_type: str | None, unit_cost: int, received: int = 0) -> OrderLine:
    v: Variant = x["variant"]
    line = OrderLine(variant_id=v.id, product_code=v.product_code, color=v.color, size=v.size, qty=x["qty"], received=received,
                     priority=x["priority"], goods_type=goods_type, unit_cost=unit_cost)
    if line_id is not None:
        line.id = line_id
    return line


def _header(d: dict) -> dict:
    errs = eng.order_header_errors(d)
    if errs:
        bad("Lệnh sản xuất không hợp lệ.", errs)
    return d


def create_order(db: Session, ctx: Ctx, d: dict) -> Order:
    _header(d)
    if d["status"] != "Nháp":
        bad("Lệnh mới được lưu ở trạng thái Nháp. Muốn đưa vào sản xuất, dùng 'Xác nhận sản xuất' (mỗi dòng cần mẫu chốt).")
    if any(x.get("id") is not None for x in d.get("lines") or []):
        bad("Dòng của lệnh mới không được có ID cũ.")
    lines = resolve_lines(db, ctx, d.get("lines") or [])
    svc.lock(db, f"prd-order-code:{ctx.workspace_id}")
    code = (d.get("code") or "").strip() or new_code(db, ctx)
    if db.get(m.User, ctx.user.id) is None:
        raise HTTPException(401, "Phiên không còn hiệu lực.")
    if db.get(OrderCode, (ctx.workspace_id, code.lower())) is not None:
        conflict("Mã lệnh đã được sử dụng, kể cả trong lịch sử đã xóa hoặc đã đổi mã.")
    supplier = svc.resolve_supplier(db, ctx, d["supplier"])
    o = Order(id=uuid.uuid4(), workspace_id=ctx.workspace_id, code=code, ordered_at=d.get("ordered_at") or datetime.now(timezone.utc),
              supplier_partner_id=supplier.id, supplier_name=supplier.name, delivery=d.get("delivery"),
              requested_by=d["requested_by"].strip(), notes=d.get("notes") or "", status=d["status"], cancelled=False,
              deleted_by_name="", deleted_reason="", version=1, created_by=ctx.user.id)
    for x in lines:
        goods = x["goods_type"] if x["goods_type_set"] else x["default_goods_type"]
        o.lines.append(_new_line(x, None, goods, x["unit_cost"]))
    db.add(o)
    db.flush()
    reserve_code(db, ctx, code, o.id)
    db.add(OrderMeta(order_id=o.id, workspace_id=ctx.workspace_id, basis=d.get("basis") or {}, actor_id=ctx.user.id))
    db.flush()
    db.refresh(o)
    add_revision(db, ctx, o, "create", after=order_state(o))
    return o


def _line_signature(items: list[tuple]) -> list[tuple]:
    return sorted(items, key=lambda t: (t[1], t[0] or 0))


def edit_order(db: Session, ctx: Ctx, oid: uuid.UUID, version: int, reason: str, reopen: bool, d: dict) -> Order:
    if not eng.valid_reason(reason):
        bad("Nhập lý do chỉnh sửa từ 3 đến 450 ký tự.")
    o = get_order(db, ctx.workspace_id, oid, for_update=True)
    _check_active(o)
    standards.check_not_closed(db, o)
    _check_version(o, version)
    _header(d)
    standards.guard_status(db, o, d["status"])
    confirmed = standards.confirmation_of(db, o.id) is not None
    lines = resolve_lines(db, ctx, d.get("lines") or [])
    commitment = sorted((x["id"] or 0, x["variant"].id, x["qty"]) for x in lines)
    changes_commitment = commitment != sorted((ln.id, ln.variant_id, ln.qty) for ln in o.lines)
    if confirmed and changes_commitment:
        base.require(db, ctx, "order_approve", "Đổi mã–màu–size hoặc số đặt của lệnh đã xác nhận cần quyền duyệt lệnh.")
    for batch in standards.current_batches(db, ctx.workspace_id, o.id):
        planned = sum(b.qty for b in standards.current_batches(db, ctx.workspace_id, o.id) if b.line_id == batch.line_id and b.kind == "original")
        now = next((x for x in lines if x["id"] == batch.line_id), None)
        if now is not None and now["qty"] < planned:
            conflict(f"Số đặt mới ({now['qty']}) thấp hơn tổng lịch giao ({planned}). Đổi lịch giao trước.")
    before = order_state(o)
    old = {ln.id: ln for ln in o.lines}
    for x in lines:
        if x["id"] is not None and x["id"] not in old:
            bad("Dòng không thuộc lệnh này.")
        prev = old.get(x["id"])
        if prev and prev.received > 0 and (x["variant"].id != prev.variant_id or x["qty"] < min(prev.qty, prev.received)):
            conflict("Dòng đã nhận hàng bị khóa mã–màu–size; không giảm số đặt dưới mức đã nhận (hoặc mức đặt gốc nếu đã giao dư).")
    kept = {x["id"] for x in lines if x["id"] is not None}
    if any(ln.received > 0 and ln.id not in kept for ln in o.lines):
        conflict("Không thể xóa dòng đã nhận hàng.")

    def goods_of(x: dict) -> str | None:
        if x["goods_type_set"]:
            return x["goods_type"]
        prev = old.get(x["id"])
        return prev.goods_type if prev else x["default_goods_type"]

    def cost_of(x: dict) -> int:
        prev = old.get(x["id"])
        return x["unit_cost"] if x["unit_cost_set"] or prev is None else prev.unit_cost

    if o.cancelled and not reopen:
        nxt = _line_signature([(x["id"], x["variant"].id, x["qty"], x["priority"], goods_of(x)) for x in lines])
        cur = _line_signature([(ln.id, ln.variant_id, ln.qty, ln.priority, ln.goods_type) for ln in o.lines])
        if nxt != cur:
            conflict("Hãy khôi phục phần chưa nhận trước khi sửa các dòng hàng.")
    plan = [(x, goods_of(x), cost_of(x)) for x in lines]

    code = (d.get("code") or "").strip() or o.code
    svc.lock(db, f"prd-order-code:{ctx.workspace_id}")
    reserve_code(db, ctx, code, o.id)
    supplier = svc.resolve_supplier(db, ctx, d["supplier"])
    # Lines without any receipt are rebuilt (keeping their ids, so swapping two SKUs cannot collide); received lines are updated.
    locked_ids = {ln.id for ln in o.lines if ln.received > 0}
    for ln in [ln for ln in o.lines if ln.id not in locked_ids]:
        o.lines.remove(ln)
    db.flush()
    for x, goods, cost in plan:
        if x["id"] in locked_ids:
            ln = old[x["id"]]
            ln.qty, ln.priority, ln.goods_type, ln.unit_cost = x["qty"], x["priority"], goods, cost
        else:
            o.lines.append(_new_line(x, x["id"], goods, cost))
    o.code, o.supplier_partner_id, o.supplier_name = code, supplier.id, supplier.name
    o.ordered_at = d.get("ordered_at") or o.ordered_at
    o.delivery, o.requested_by, o.notes, o.status = d.get("delivery"), d["requested_by"].strip(), d.get("notes") or "", d["status"]
    o.cancelled = o.cancelled and not reopen
    o.version += 1
    db.flush()
    db.expire(o, ["lines"])
    standards.bind_new_lines(db, ctx, o)
    add_revision(db, ctx, o, "edit", reason.strip(), before, order_state(o))
    return o


# ---------------------------------------------------------------- cancel / reopen / soft delete / restore / bulk status

ACTIONS = {"cancel": "order", "reopen": "order", "delete": "archive", "restore": "archive"}


def order_action(db: Session, ctx: Ctx, oid: uuid.UUID, action: str, version: int, reason: str) -> Order:
    if not eng.valid_reason(reason):
        bad("Nhập lý do thao tác từ 3 đến 450 ký tự.")
    o = get_order(db, ctx.workspace_id, oid, for_update=True)
    _check_version(o, version)
    if action != "restore":
        _check_active(o)
    elif not o.deleted_at:
        conflict("Lệnh chưa bị xóa.")
    standards.check_not_closed(db, o)
    if action in ("cancel", "reopen") and standards.confirmation_of(db, o.id) is not None:
        base.require(db, ctx, "order_approve", "Hủy / khôi phục phần còn chờ của lệnh đã xác nhận cần quyền duyệt lệnh.")
    before = order_state(o)
    pending = order_dict(o)["totals"]["pending"]
    if action == "delete":
        o.deleted_at, o.deleted_by_name, o.deleted_reason = datetime.now(timezone.utc), user_name(ctx), reason.strip()
        o.pending_at_deletion = pending
    elif action == "restore":
        o.deleted_at, o.deleted_by_name, o.deleted_reason, o.pending_at_deletion = None, "", "", None
    elif action == "cancel":
        if not pending:
            conflict("Lệnh không còn phần chưa nhận.")
        o.cancelled = True
    elif action == "reopen":
        if not o.cancelled:
            conflict("Lệnh chưa hủy phần còn lại.")
        o.cancelled = False
    else:
        raise HTTPException(404, "Hành động không hợp lệ.")
    o.version += 1
    db.flush()
    add_revision(db, ctx, o, action, reason.strip(), before, order_state(o))
    return o


def bulk_status(db: Session, ctx: Ctx, targets: list[dict], status: str, reason: str) -> dict:
    """All or nothing: every chosen order is locked and checked before anything is written."""
    if not 1 <= len(targets) <= eng.MAX_BULK or len({t["id"] for t in targets}) != len(targets):
        bad("Chọn từ 1 đến 200 lệnh, không trùng.")
    if status not in eng.STATUSES:
        bad("Trạng thái nội bộ không hợp lệ.")
    if not eng.valid_reason(reason):
        bad("Nhập lý do từ 3 đến 450 ký tự.")
    orders = []
    for t in sorted(targets, key=lambda t: str(t["id"])):
        o = get_order(db, ctx.workspace_id, t["id"], for_update=True)
        if o.version != t["version"]:
            conflict(f"{o.code} đã thay đổi; tải lại trước khi đổi hàng loạt.")
        if o.deleted_at or o.cancelled or order_dict(o)["totals"]["pending"] == 0:
            conflict(f"{o.code} đã xóa, hủy hoặc giao đủ; không thể đổi trạng thái nội bộ hàng loạt.")
        standards.check_not_closed(db, o)
        standards.guard_status(db, o, status)
        orders.append(o)
    batch = uuid.uuid4().hex
    changed = 0
    for o in orders:
        if o.status == status:
            continue
        before = order_state(o)
        o.status, o.version = status, o.version + 1
        db.flush()
        add_revision(db, ctx, o, "bulk_status", reason.strip(), before, order_state(o), batch)
        changed += 1
    return {"batch_id": batch, "changed": changed, "unchanged": len(orders) - changed, "status": status}


# ---------------------------------------------------------------- receipts

def _receipt_number(db: Session, ctx: Ctx, on: date) -> str:
    svc.lock(db, f"prd-receipt-no:{ctx.workspace_id}")
    prefix = f"GR-{on:%Y%m%d}-"
    used = db.scalars(select(Receipt.number).where(Receipt.workspace_id == ctx.workspace_id, Receipt.number.like(prefix + "%")))
    return eng.next_code(prefix, used, 3)


def receive(db: Session, ctx: Ctx, oid: uuid.UUID, key: str, version: int, day: date, note: str, lines: list[dict],
            draft_id: uuid.UUID | None = None, received_at: datetime | None = None, kind: str = "new",
            case_id: uuid.UUID | None = None, standard: dict | None = None) -> tuple[dict, bool]:
    """Book one physical delivery of new goods on an order. Returns (result, created). The same key with the same content
    replays the result. ``kind`` "replacement" is a new piece sent instead of a defective one (never a repaired piece)."""
    if not KEY_RE.fullmatch(key or ""):
        bad("Cần Idempotency-Key hợp lệ (8–120 ký tự chữ, số, gạch).")
    request = {"version": version, "date": day.isoformat(), "note": note, "actor": str(ctx.user.id),
               "lines": sorted([[x["line_id"], x["qty"]] for x in lines])}
    if received_at is not None:
        request["received_at"] = received_at.isoformat()
    if kind != "new":
        request.update(kind=kind, case_id=str(case_id))
    request_hash = svc.digest(request)
    o = get_order(db, ctx.workspace_id, oid, for_update=True)
    prior = db.scalar(select(Receipt).where(Receipt.order_id == o.id, Receipt.idempotency_key == key))
    if prior is not None:
        if prior.request_hash != request_hash:
            conflict("Khóa gửi lặp đã dùng với nội dung khác. Tải lại lệnh rồi ghi nhận lại.")
        return prior.response, False
    _check_active(o)
    _check_version(o, version)
    if o.cancelled:
        conflict("Lệnh đã hủy phần còn chờ nên không nhận thêm hàng.")
    standards.check_not_closed(db, o)
    arrived_at, backdated = standards.receiving_time(db, ctx, day, received_at)
    if len(note) > 1000:
        bad("Ghi chú đợt giao tối đa 1.000 ký tự.")
    if not lines or len(lines) > eng.MAX_ORDER_LINES:
        bad("Cần nhập số lượng nhận cho ít nhất một SKU.")
    if len({x["line_id"] for x in lines}) != len(lines):
        bad("Trùng dòng nhận hàng.")
    by_id = {ln.id: ln for ln in o.lines}
    for x in lines:
        if x["line_id"] not in by_id:
            conflict("Dòng nhận hàng không thuộc lệnh.")
        if isinstance(x["qty"], bool) or not 1 <= x["qty"] <= eng.MAX_QTY:
            bad("Số nhận mỗi SKU trong một đợt phải là số nguyên từ 1 đến 1.000.000.")
    receipt_id = uuid.uuid4()
    number = _receipt_number(db, ctx, day)
    result = {"receipt_id": str(receipt_id), "number": number, "order_id": str(o.id), "code": o.code,
              "received": sum(x["qty"] for x in lines), "version": o.version + 1}
    r = Receipt(id=receipt_id, workspace_id=ctx.workspace_id, number=number, order_id=o.id, order_code=o.code,
                supplier_name=o.supplier_name, received_date=day, note=note, idempotency_key=key, request_hash=request_hash,
                response=result, draft_id=draft_id, user_id=ctx.user.id, user_name=user_name(ctx))
    for x in lines:
        ln = by_id[x["line_id"]]
        r.lines.append(ReceiptLine(order_line_id=ln.id, variant_id=ln.variant_id, product_code=ln.product_code, color=ln.color,
                                   size=ln.size, qty=x["qty"], unit_cost=ln.unit_cost))
        ln.received += x["qty"]  # over-receipt is allowed: real cutting output differs from the ordered quantity
    db.add(r)
    o.version += 1
    db.flush()
    standards.on_receipt(db, ctx, o, r, arrived_at, backdated, kind, case_id, standard)
    add_revision(db, ctx, o, "receipt", note, after={"receipt": number, "date": day.isoformat(), "received": result["received"],
                                                     "kind": kind, "backdated": backdated})
    return result, True


def void_receipt(db: Session, ctx: Ctx, receipt_id: uuid.UUID, reason: str) -> dict:
    """Reverse a wrongly entered receipt: a void record is added, the receipt itself stays unchanged."""
    if not eng.valid_reason(reason):
        bad("Nhập lý do đảo phiếu từ 3 đến 450 ký tự.")
    r = db.scalar(select(Receipt).where(Receipt.id == receipt_id, Receipt.workspace_id == ctx.workspace_id))
    if r is None:
        raise HTTPException(404, "Không tìm thấy phiếu nhận.")
    o = get_order(db, ctx.workspace_id, r.order_id, for_update=True)
    if db.get(ReceiptVoid, r.id) is not None:
        conflict("Phiếu này đã được đảo trước đó.")
    _check_active(o)
    standards.check_not_closed(db, o)
    info = db.get(ReceiptMeta, r.id)
    if info is not None and info.kind == "replacement":
        conflict("Phiếu giao bù gắn với case hàng lỗi nên không đảo được.")
    source_ids = set(db.scalars(select(QcSource.id).where(QcSource.receipt_id == r.id)))
    if source_ids:
        if db.scalar(select(QcDisposition.id).where(QcDisposition.source_id.in_(source_ids)).limit(1)):
            conflict("Phiếu đã có kết quả QC được duyệt nên không đảo được.")
        for b in db.scalars(select(QcBatch).where(QcBatch.workspace_id == ctx.workspace_id, QcBatch.state.in_(("draft", "submitted")))):
            if {uuid.UUID(x) for x in b.content.get("source_ids", [])} & source_ids:
                conflict(f"Phiếu đang nằm trong lô QC {b.code}; gỡ khỏi lô trước.")
    by_id = {ln.id: ln for ln in o.lines}
    for x in r.lines:
        ln = by_id.get(x.order_line_id)
        if ln is None or ln.received < x.qty:
            conflict("Số đã nhận trên lệnh không khớp phiếu; không thể đảo.")
        ln.received -= x.qty
    db.add(ReceiptVoid(receipt_id=r.id, workspace_id=ctx.workspace_id, reason=reason.strip(), user_id=ctx.user.id,
                       user_name=user_name(ctx)))
    o.version += 1
    db.flush()
    add_revision(db, ctx, o, "receipt_void", reason.strip(), after={"receipt": r.number, "reversed": sum(x.qty for x in r.lines)})
    db.expire(r, ["void"])
    return receipt_dict(r)


def list_receipts(db: Session, ws: uuid.UUID, date_from: date | None = None, date_to: date | None = None,
                  order_id: uuid.UUID | None = None, limit: int = 500) -> list[dict]:
    q = select(Receipt).where(Receipt.workspace_id == ws)
    if date_from:
        q = q.where(Receipt.received_date >= date_from)
    if date_to:
        q = q.where(Receipt.received_date <= date_to)
    if order_id:
        q = q.where(Receipt.order_id == order_id)
    rows = db.scalars(q.order_by(Receipt.received_date.desc(), Receipt.created_at.desc(), Receipt.number.desc()).limit(limit)
                      .execution_options(populate_existing=True))
    return [receipt_dict(r) for r in rows]


def activity(db: Session, ws: uuid.UUID, date_from: date, date_to: date, limit: int = 300) -> list[dict]:
    lo = datetime.combine(date_from, datetime.min.time(), eng.VN_TZ)
    hi = datetime.combine(date_to, datetime.max.time(), eng.VN_TZ)
    rows = db.execute(select(OrderRevision, Order.code).join(Order, Order.id == OrderRevision.order_id)
                      .where(OrderRevision.workspace_id == ws, OrderRevision.at >= lo, OrderRevision.at <= hi)
                      .order_by(OrderRevision.id.desc()).limit(limit))
    return [{"id": r.id, "order_id": str(r.order_id), "code": code, "at": r.at.isoformat(), "actor": r.user_name, "action": r.action,
             "reason": r.reason} for r, code in rows]


# ---------------------------------------------------------------- optional prices (hidden from the main flow)

def cost_suggestions(db: Session, ctx: Ctx) -> dict:
    """Weighted average of the optional unit prices on non-void receipts, next to the Finance unit cost (Owner/Admin only).
    Nothing is ever written to Finance."""
    ws = ctx.workspace_id
    per: dict[str, list[tuple[int, int]]] = {}
    voided = set(db.scalars(select(ReceiptVoid.receipt_id).where(ReceiptVoid.workspace_id == ws)))
    for ln, rid in db.execute(select(ReceiptLine, Receipt.id).join(Receipt, Receipt.id == ReceiptLine.receipt_id)
                              .where(Receipt.workspace_id == ws, ReceiptLine.unit_cost > 0)):
        if rid not in voided:
            per.setdefault(ln.product_code, []).append((ln.qty, ln.unit_cost))
    visible = ctx.role in m.FINANCE_ROLES
    units = {c.key.upper(): c.cost for c in db.scalars(select(m.UnitCost).where(m.UnitCost.workspace_id == ws))} if visible else {}
    items = []
    for code in sorted(per):
        qty = sum(q for q, _ in per[code])
        average = int(sum(q * c for q, c in per[code]) / qty + 0.5)
        finance = units.get(code)
        items.append({"product_code": code, "qty": qty, "avg_cost": average, "finance_cost": finance,
                      "diff": average - finance if finance else None})
    return {"finance_visible": visible, "items": items,
            "note": "Chỉ là gợi ý từ đơn giá nhập tùy chọn; ERP không ghi vào bảng giá vốn của Tài chính."}


def jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
