"""Sample shipments to KOCs (reference "đơn hàng mẫu"): 10 fulfilment statuses with free changes, tracking and costs, optional booking.

A sample may carry a linked internal SalesOrder (Orders module) so the goods leave stock through the ONE existing path (confirmed /
completed internal orders). Marketing never writes stock movements itself. The order status follows the fulfilment status through the
Orders state machine; when Orders does not allow a change the sample is still saved and a warning says what to check.
"""
from __future__ import annotations

import secrets
import uuid
from collections import deque
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing_costs as eng
from ..engines import sales_orders as order_engine
from . import marketing as svc
from . import orders as orders_svc
from .marketing_data import booking_infos, get_directory_entry, lock, sample_rows
from .marketing_products import CostBook, sku_index, variation_text

MAX_ITEMS = 100
MAX_QTY = 10_000
LINE_KEYS = ("product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "cost_mode", "unit_cost",
             "cost_key", "cost_origin", "cost_note", "shirts_per_unit", "pants_per_unit", "other_per_unit")
TEXT_FIELDS = {"carrier": 120, "tracking": 80, "phone": 40, "address": 400}


# ------------------------------------------------------------------ views
def order_summary(o: m.SalesOrder) -> dict:
    d = orders_svc.sales_dict(o)
    return {"id": d["id"], "number": d["number"], "date": d["date"], "status": d["status"], "status_label": orders_svc.STATUS_LABEL.get(d["status"], d["status"]),
            "purpose": d["purpose"], "customer_name": d["customer_name"], "qty": sum(ln["quantity"] for ln in d["lines"]), "cogs": d["amounts"]["cogs"],
            "missing_cost": d["amounts"]["missing_cost"], "codes": [ln["product_code"] for ln in d["lines"]]}


def decorate(db: Session, ws: uuid.UUID, rows: list[dict]) -> list[dict]:
    """Add computed cost, the booking label and the linked order to sample rows."""
    ids = [uuid.UUID(r["order_id"]) for r in rows if r["order_id"]]
    orders = {str(o.id): o for o in db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.id.in_(ids)))} if ids else {}
    labels = svc.booking_labels(db, ws)
    for r in rows:
        o = orders.get(r["order_id"] or "")
        r.update(units=eng.units_of(r), goods_cost=eng.goods_cost(r), total_cost=eng.sample_cost(r),
                 missing_cost=any(i["unit_cost"] is None for i in r["items"]),
                 booking_label=labels.get(r["booking_id"] or ""), order=order_summary(o) if o else None)
    return rows


def get_view(db: Session, ws: uuid.UUID, sample_id: uuid.UUID, warnings: list[str] | None = None) -> dict:
    svc.own(db, mk.Sample, sample_id, ws, "đơn mẫu")
    rows = [r for r in sample_rows(db, ws) if r["id"] == str(sample_id)]
    if not rows:
        raise HTTPException(404, "Đơn mẫu đã được lưu trữ.")
    return {**decorate(db, ws, rows)[0], "warnings": warnings or []}


def legacy_pending(db: Session, ws: uuid.UUID) -> list[mk.SampleLink]:
    """Links created by the previous version that are not yet sample records."""
    used = select(mk.Sample.order_id).where(mk.Sample.workspace_id == ws, mk.Sample.order_id.is_not(None))
    return list(db.scalars(select(mk.SampleLink).where(mk.SampleLink.workspace_id == ws, mk.SampleLink.order_id.not_in(used))))


def list_samples(db: Session, ws: uuid.UUID, *, campaign_id: uuid.UUID | None = None, booking_id: uuid.UUID | None = None,
                 koc_id: uuid.UUID | None = None) -> dict:
    rows = sample_rows(db, ws, koc_id=koc_id, booking_id=booking_id)
    if campaign_id:
        ids = {str(i) for i in db.scalars(select(mk.Booking.id).where(mk.Booking.workspace_id == ws, mk.Booking.campaign_id == campaign_id))}
        rows = [r for r in rows if r["booking_id"] in ids]
    decorate(db, ws, rows)
    live = [r for r in rows if r["status"] != eng.SAMPLE_CANCELLED]
    return {"items": rows[:1000],
            "totals": {"samples": len(live), "qty": sum(r["units"] for r in live), "goods_cost": sum(r["goods_cost"] for r in live),
                       "total_cost": sum(r["total_cost"] for r in live), "missing_cost": sum(1 for r in live if r["missing_cost"]),
                       "cancelled": len(rows) - len(live)},
            "legacy_pending": len(legacy_pending(db, ws)), "statuses": list(eng.SAMPLE_STATUSES)}


# ------------------------------------------------------------------ validation
def _items(db: Session, ws: uuid.UUID, raw: list[dict], old: list[mk.SampleItem]) -> list[dict]:
    if not 1 <= len(raw) <= MAX_ITEMS:
        raise svc.fail([f"Đơn mẫu cần từ 1 đến {MAX_ITEMS} dòng sản phẩm."], "Đơn mẫu không hợp lệ.")
    index, book = sku_index(db, ws), CostBook(db, ws)
    previous = {(i.sku_code, i.product_code, i.unit_cost): i.cost_origin for i in old}
    errs, out = [], []
    for n, line in enumerate(raw, 1):
        sku = str(line.get("sku_code") or "").strip().upper()[:100]
        code = str(line.get("product_code") or "").strip().upper()[:60]
        color, size = str(line.get("color") or "").strip()[:80], str(line.get("size") or "").strip().upper()[:30]
        cost_code, variation = "", variation_text(color, size)
        if sku in index:
            row, product = index[sku]
            code, cost_code = product.code, product.cost_parent_code
            attr = book.attrs.get(sku)
            color, size = color or (attr.color if attr else ""), size or (attr.size if attr else "")
            variation = row.variation or variation_text(color, size)
        if not sku and not code:
            errs.append(f"Dòng {n}: chọn SKU hoặc nhập mã sản phẩm.")
        qty = line.get("qty")
        if not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            errs.append(f"Dòng {n}: số lượng phải là số nguyên 1..{MAX_QTY}.")
        cost = line.get("unit_cost")
        if cost is not None and not 0 <= cost <= 10**12:
            errs.append(f"Dòng {n}: giá vốn không được âm.")
        suggested, origin = book.prefill(sku, code or sku, cost_code, variation)
        if cost is None:
            cost = suggested
        elif (sku, code, cost) in previous:
            origin = previous[(sku, code, cost)]
        elif cost != suggested:
            origin = "manual"
        out.append({"position": n - 1, "sku_code": sku, "product_code": code, "color": color, "size": size, "qty": qty, "unit_cost": cost,
                    "cost_origin": origin if cost is not None else "", "_variation": variation,
                    "_product_name": index[sku][1].name if sku in index else ""})
    if errs:
        raise svc.fail(errs[:30], "Đơn mẫu không hợp lệ.")
    return out


def _header(db: Session, ws: uuid.UUID, d: dict, current: mk.Sample | None) -> dict:
    """Validate everything except the lines and resolve the source / agency snapshot."""
    errs = []
    koc_id = d["koc_partner_id"]
    koc = svc.get_partner(db, ws, koc_id, "koc", "KOC")
    entry = get_directory_entry(db, ws, koc.id)
    booking = None
    if d.get("booking_id"):
        b = svc.own(db, mk.Booking, d["booking_id"], ws, "booking")
        if b.koc_partner_id != koc.id:
            errs.append("Booking đính kèm không thuộc KOC nhận mẫu.")
        if b.status == "cancelled" and (current is None or current.booking_id != b.id):
            errs.append("Booking đã hủy: không gắn thêm đơn mẫu.")
        booking = booking_infos(db, ws)[str(b.id)]
    source = d.get("source_type") or (booking["booking_type"] if booking else entry.source_type)
    if source not in ("SHOP", "AGENCY", "ORGANIC"):
        errs.append("Nguồn booking không hợp lệ.")
    if booking and source != booking["booking_type"]:
        errs.append("Nguồn booking của đơn mẫu phải khớp với booking liên quan.")
    agency = None
    if source == "AGENCY":
        raw = d.get("agency_partner_id") or (booking["agency_id"] if booking else None) or entry.agency_id
        if raw:
            agency = svc.get_partner(db, ws, uuid.UUID(str(raw)), "agency", "Agency").id
    status = d.get("status") or "Chờ duyệt"
    if status not in eng.SAMPLE_STATUSES:
        errs.append("Trạng thái đơn mẫu không hợp lệ.")
    if d.get("warehouse_id"):
        w = db.get(m.Warehouse, d["warehouse_id"])
        if w is None or w.workspace_id != ws:
            errs.append("Kho không tồn tại trong workspace.")
    for key, label in (("ship_cost", "Phí ship"), ("packing_cost", "Phí đóng gói"), ("other_cost", "Chi phí khác")):
        if not 0 <= int(d.get(key) or 0) <= 10**12:
            errs.append(f"{label} phải là số nguyên không âm.")
    created = d.get("created_date") or (current.created_date if current else eng.vn_today())
    for key, label in (("ship_date", "Ngày xuất"), ("delivered_date", "Ngày giao")):
        if d.get(key) and d[key] < created:
            errs.append(f"{label} không được trước ngày tạo đơn.")
    code = str(d.get("code") or "").strip().upper()[:60]
    if code:
        clash = db.scalar(select(mk.Sample.id).where(mk.Sample.workspace_id == ws, mk.Sample.code == code))
        if clash and (current is None or clash != current.id):
            errs.append(f"Mã đơn mẫu {code} đã tồn tại.")
    if errs:
        raise svc.fail(errs, "Đơn mẫu không hợp lệ.")
    out = {"koc_partner_id": koc.id, "booking_id": d.get("booking_id"), "source_type": source, "agency_partner_id": agency, "status": status,
           "warehouse_id": d.get("warehouse_id"), "created_date": created, "ship_date": d.get("ship_date"), "delivered_date": d.get("delivered_date"),
           "notes": d.get("notes") or "", **{k: int(d.get(k) or 0) for k in ("ship_cost", "packing_cost", "other_cost")},
           **{k: str(d.get(k) or "").strip()[:limit] for k, limit in TEXT_FIELDS.items()}}
    if code:
        out["code"] = code
    return out


def _new_code(db: Session, ws: uuid.UUID, d: date) -> str:
    while True:
        code = f"SM-{d:%Y%m%d}-{secrets.token_hex(3)[:5].upper()}"
        if not db.scalar(select(mk.Sample.id).where(mk.Sample.workspace_id == ws, mk.Sample.code == code)):
            return code


# ------------------------------------------------------------------ the linked internal order
def _order_lines(sample: mk.Sample, items: list[dict]) -> list[dict]:
    lines = []
    for i in items:
        manual = i["unit_cost"] is not None
        lines.append({"product_code": (i["product_code"] or i["sku_code"])[:60], "product_name": i.get("_product_name", "")[:300],
                      "variation": (i.get("_variation") or variation_text(i["color"], i["size"]))[:300], "quantity": i["qty"], "unit_price": 0,
                      "discount_type": None, "discount_value": 0, "cost_mode": "manual" if manual else "auto", "unit_cost": i["unit_cost"],
                      "cost_key": "", "cost_origin": "manual" if manual else "", "cost_note": f"Giá vốn đơn mẫu KOC {sample.code}" if manual else "",
                      "shirts_per_unit": 0, "pants_per_unit": 0, "other_per_unit": 0})
    return lines


def _next_order_number(db: Session, ws: uuid.UUID, d: date) -> str:
    prefix = f"NB-{d:%Y%m%d}-"
    n = (db.scalar(select(func.count()).select_from(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number.like(prefix + "%"))) or 0) + 1
    while db.scalar(select(m.SalesOrder.id).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number == f"{prefix}{n:03d}")):
        n += 1
    return f"{prefix}{n:03d}"


def _create_order(db: Session, ctx: Ctx, sample: mk.Sample, items: list[dict]) -> m.SalesOrder:
    ws = ctx.workspace_id
    koc = db.get(m.Partner, sample.koc_partner_id)
    lines = _order_lines(sample, items)
    purpose = f"Gửi mẫu KOC {koc.code} - {sample.code}"[:100]
    errs = order_engine.validate({"order_type": "internal", "date": sample.created_date.isoformat(), "status": "draft", "partner_id": str(koc.id),
                                  "purpose": purpose, "lines": lines, "shipping_charged": 0, "shipping_cost": 0, "other_cost": 0, "paid_amount": 0}, "draft")
    if errs:
        raise svc.fail(errs, "Không tạo được đơn nội bộ cho đơn mẫu.")
    o = m.SalesOrder(workspace_id=ws, number=_next_order_number(db, ws, sample.created_date), order_type="internal", date=sample.created_date,
                     status="draft", version=1, partner_id=koc.id, warehouse_id=sample.warehouse_id, customer_name=koc.name[:150],
                     phone=(sample.phone or koc.phone or "")[:40], address=(sample.address or koc.address or "")[:400], purpose=purpose,
                     note="Tạo từ đơn mẫu KOC; phí ship / đóng gói được ghi ở đơn mẫu.", created_by=ctx.user.id, updated_by=ctx.user.id)
    for n, line in enumerate(lines):
        o.lines.append(m.SalesOrderLine(position=n, **{k: line[k] for k in LINE_KEYS}))
    db.add(o)
    db.flush()
    audit(db, ctx, "sales_order.create", "sales_order", o.id, {"number": o.number, "sample": sample.code})
    return o


def _path(src: str, dst: str) -> list[str] | None:
    """Shortest allowed sequence of order statuses from src to dst, never passing through 'cancelled'."""
    queue, seen = deque([(src, [])]), {src}
    while queue:
        node, trail = queue.popleft()
        if node == dst:
            return trail
        for nxt in order_engine.TRANSITIONS.get(node, ()):
            if nxt not in seen and (nxt != "cancelled" or dst == "cancelled"):
                seen.add(nxt)
                queue.append((nxt, trail + [nxt]))
    return None


def sync_order(db: Session, ctx: Ctx, sample: mk.Sample) -> list[str]:
    if not sample.order_id:
        return []
    o = db.get(m.SalesOrder, sample.order_id)
    if o is None or o.workspace_id != ctx.workspace_id:
        return []
    label = orders_svc.STATUS_LABEL.get(o.status, o.status)
    target = eng.ORDER_TARGET.get(sample.status)
    if target is None:
        return [f"Đơn nội bộ {o.number} giữ nguyên trạng thái '{label}': hàng giao thất bại / hoàn cần được kiểm và nhập lại kho."]
    path = _path(o.status, target)
    if path is None:
        hint = " Có thể tạo đơn nội bộ mới khi sửa đơn mẫu." if o.status == "cancelled" else " Hãy kiểm tra ở Đơn hàng."
        return [f"Đơn nội bộ {o.number} đang '{label}' nên không tự chuyển sang '{orders_svc.STATUS_LABEL.get(target, target)}'.{hint}"]
    for step in path:
        if step != "cancelled":
            d = orders_svc.sales_dict(o)
            errs = order_engine.validate({**d, "partner_id": d["partner_id"]}, step)
            if errs:
                return [f"Đơn nội bộ {o.number} chưa chuyển được sang '{orders_svc.STATUS_LABEL.get(step, step)}': {' '.join(errs)}"]
        previous, o.status = o.status, step
        o.version, o.updated_by = o.version + 1, ctx.user.id
        audit(db, ctx, "sales_order.status", "sales_order", o.id, {"from": previous, "to": step, "by": "marketing.sample"})
    return []


def _rewrite_order(db: Session, ctx: Ctx, sample: mk.Sample, items: list[dict]) -> list[str]:
    """Keep an order that THIS module created in step with the sample lines; other orders are never rewritten."""
    o = db.get(m.SalesOrder, sample.order_id) if sample.order_id else None
    if o is None:
        return []
    wanted = _order_lines(sample, items)
    key = lambda x: (x["product_code"], x["variation"], x["quantity"], x["unit_cost"])  # noqa: E731
    now = [key({"product_code": ln.product_code, "variation": ln.variation, "quantity": ln.quantity, "unit_cost": ln.unit_cost}) for ln in o.lines]
    lines_changed = now != [key(x) for x in wanted]
    if sample.origin != "created":
        return [f"Dòng sản phẩm của đơn nội bộ {o.number} (gắn từ Đơn hàng) không được tự sửa; hãy kiểm tra ở Đơn hàng."] if lines_changed else []
    if o.status not in order_engine.EDITABLE:
        return [f"Đơn nội bộ {o.number} đã {orders_svc.STATUS_LABEL.get(o.status, o.status).lower()}: dòng sản phẩm không được cập nhật theo."] if lines_changed else []
    koc = db.get(m.Partner, sample.koc_partner_id)
    if lines_changed:
        o.lines.clear()
        db.flush()
        for n, line in enumerate(wanted):
            o.lines.append(m.SalesOrderLine(position=n, **{k: line[k] for k in LINE_KEYS}))
    header = (sample.created_date, sample.warehouse_id, koc.id)
    if lines_changed or header != (o.date, o.warehouse_id, o.partner_id):
        o.date, o.warehouse_id, o.partner_id, o.customer_name = *header, koc.name[:150]
        o.version, o.updated_by = o.version + 1, ctx.user.id
        audit(db, ctx, "sales_order.update", "sales_order", o.id, {"by": "marketing.sample"})
    return []


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Mã đơn mẫu hoặc đơn nội bộ bị trùng. Hãy tải lại và thử lại.")


def _set_items(sample: mk.Sample, items: list[dict]) -> None:
    sample.items = [mk.SampleItem(**{k: v for k, v in i.items() if not k.startswith("_")}) for i in items]


def _log(db: Session, ctx: Ctx, action: str, sample: mk.Sample, extra: dict | None = None) -> None:
    audit(db, ctx, f"marketing.sample.{action}", "sample", sample.id, {"koc_id": str(sample.koc_partner_id), "code": sample.code, **(extra or {})})


# ------------------------------------------------------------------ writes
def create(db: Session, ctx: Ctx, d: dict) -> dict:
    ws = ctx.workspace_id
    lock(db, ws, "sample")
    header = _header(db, ws, d, None)
    items = _items(db, ws, d.get("items") or [], [])
    header.setdefault("code", _new_code(db, ws, header["created_date"]))
    sample = mk.Sample(workspace_id=ws, created_by=ctx.user.id, origin="manual", **header)
    _set_items(sample, items)
    db.add(sample)
    db.flush()
    warnings: list[str] = []
    if d.get("create_order") and sample.status != eng.SAMPLE_CANCELLED:
        order = _create_order(db, ctx, sample, items)
        sample.order_id, sample.origin = order.id, "created"
        db.flush()
        if eng.ORDER_TARGET.get(sample.status) not in (None, "draft"):
            warnings = sync_order(db, ctx, sample)
    _log(db, ctx, "create", sample, {"status": sample.status, "booking_id": str(sample.booking_id) if sample.booking_id else None})
    _commit(db)
    return get_view(db, ws, sample.id, warnings)


def _get_live(db: Session, ws: uuid.UUID, sample_id: uuid.UUID, version: int | None) -> mk.Sample:
    s = svc.own(db, mk.Sample, sample_id, ws, "đơn mẫu")
    if s.archived_at is not None:
        raise HTTPException(409, "Đơn mẫu đã lưu trữ.")
    if version != s.version:
        raise HTTPException(409, {"message": "Đơn mẫu đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", "current": get_view(db, ws, s.id)})
    return s


def update(db: Session, ctx: Ctx, sample_id: uuid.UUID, d: dict) -> dict:
    ws = ctx.workspace_id
    lock(db, ws, "sample")
    s = _get_live(db, ws, sample_id, d.get("version"))
    header = _header(db, ws, d, s)
    items = _items(db, ws, d.get("items") or [], list(s.items))
    before_status, before_order = s.status, s.order_id
    for key, value in header.items():
        setattr(s, key, value)
    _set_items(s, items)
    s.version += 1
    db.flush()
    warnings = _rewrite_order(db, ctx, s, items)
    old = db.get(m.SalesOrder, s.order_id) if s.order_id else None
    if d.get("create_order") and s.status != eng.SAMPLE_CANCELLED and (old is None or old.status == "cancelled"):
        order = _create_order(db, ctx, s, items)
        s.order_id, s.origin = order.id, "created"
        db.flush()
    if s.status != before_status or s.order_id != before_order:
        warnings += sync_order(db, ctx, s)
    _log(db, ctx, "update", s, {"from": before_status, "to": s.status})
    _commit(db)
    return get_view(db, ws, s.id, warnings)


def set_status(db: Session, ctx: Ctx, sample_id: uuid.UUID, status: str, version: int, ship_date: date | None = None,
               delivered_date: date | None = None, tracking: str | None = None) -> dict:
    """Any status may follow any other (reference behaviour)."""
    ws = ctx.workspace_id
    s = _get_live(db, ws, sample_id, version)
    if status not in eng.SAMPLE_STATUSES:
        raise svc.fail(["Trạng thái đơn mẫu không hợp lệ."])
    for value, label in ((ship_date, "Ngày xuất"), (delivered_date, "Ngày giao")):
        if value and value < s.created_date:
            raise svc.fail([f"{label} không được trước ngày tạo đơn."])
    previous, s.status = s.status, status
    s.ship_date = ship_date or s.ship_date
    s.delivered_date = delivered_date or s.delivered_date
    if tracking is not None:
        s.tracking = tracking.strip()[:80]
    s.version += 1
    db.flush()
    warnings = sync_order(db, ctx, s) if previous != status else []
    _log(db, ctx, "status", s, {"from": previous, "to": status})
    _commit(db)
    return get_view(db, ws, s.id, warnings)


def archive(db: Session, ctx: Ctx, sample_id: uuid.UUID) -> None:
    """Soft delete. An order created here must be draft / cancelled (a draft one is cancelled); linked orders are only released."""
    ws = ctx.workspace_id
    s = svc.own(db, mk.Sample, sample_id, ws, "đơn mẫu")
    if s.archived_at is not None:
        return
    o = db.get(m.SalesOrder, s.order_id) if s.order_id else None
    if o is not None and s.origin == "created":
        if o.status not in ("draft", "cancelled"):
            raise HTTPException(409, f"Đơn nội bộ {o.number} đã xuất hàng: hãy chuyển đơn mẫu sang 'Đã hủy' trước khi lưu trữ.")
        if o.status == "draft":
            o.status, o.version, o.updated_by = "cancelled", o.version + 1, ctx.user.id
            audit(db, ctx, "sales_order.status", "sales_order", o.id, {"from": "draft", "to": "cancelled", "by": "marketing.sample"})
    elif o is not None:
        for link in db.scalars(select(mk.SampleLink).where(mk.SampleLink.workspace_id == ws, mk.SampleLink.order_id == o.id)):
            db.delete(link)
        s.order_id = None
    s.archived_at, s.version = datetime.now(timezone.utc), s.version + 1
    _log(db, ctx, "archive", s)
    db.commit()


# ------------------------------------------------------------------ existing internal orders
def is_koc_order(o: m.SalesOrder) -> bool:
    return o.order_type == "internal" and "koc" in (o.purpose or "").lower()


def available_orders(db: Session, ws: uuid.UUID) -> list[dict]:
    used = select(mk.Sample.order_id).where(mk.Sample.workspace_id == ws, mk.Sample.order_id.is_not(None))
    legacy = select(mk.SampleLink.order_id).where(mk.SampleLink.workspace_id == ws)
    rows = db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.order_type == "internal", m.SalesOrder.status != "cancelled",
                                                 m.SalesOrder.purpose.ilike("%koc%"), m.SalesOrder.id.not_in(used), m.SalesOrder.id.not_in(legacy))
                      .order_by(m.SalesOrder.date.desc()).limit(200))
    return [order_summary(o) for o in rows]


def _from_order(db: Session, ctx: Ctx, o: m.SalesOrder, koc_id: uuid.UUID, booking_id: uuid.UUID | None, origin: str) -> mk.Sample:
    ws = ctx.workspace_id
    header = _header(db, ws, {"koc_partner_id": koc_id, "booking_id": booking_id, "status": eng.STATUS_FROM_ORDER.get(o.status, "Chờ duyệt"),
                              "warehouse_id": o.warehouse_id, "created_date": o.date, "ship_cost": int(o.shipping_cost or 0),
                              "other_cost": int(o.other_cost or 0), "phone": o.phone, "address": o.address}, None)
    sample = mk.Sample(workspace_id=ws, created_by=ctx.user.id, origin=origin, order_id=o.id, code=_new_code(db, ws, o.date), **header)
    sample.items = [mk.SampleItem(position=n, sku_code="", product_code=ln.product_code.upper(), color=ln.variation[:80], size="", qty=ln.quantity,
                                  unit_cost=ln.unit_cost, cost_origin="order" if ln.unit_cost is not None else "") for n, ln in enumerate(o.lines)]
    db.add(sample)
    db.flush()
    return sample


def link_order(db: Session, ctx: Ctx, order_id: uuid.UUID, koc_id: uuid.UUID | None, booking_id: uuid.UUID | None) -> dict:
    """Turn an existing internal KOC order into a sample record (its lines and costs are copied once)."""
    ws = ctx.workspace_id
    lock(db, ws, "sample")
    o = db.get(m.SalesOrder, order_id)
    if o is None or o.workspace_id != ws:
        raise HTTPException(404, "Không tìm thấy đơn.")
    if not is_koc_order(o):
        raise svc.fail(["Chỉ gắn được đơn nội bộ có mục đích chứa 'KOC' (VD: Gửi mẫu KOC ...)."], "Đơn không phù hợp.")
    if o.status == "cancelled":
        raise svc.fail(["Đơn đã hủy không gắn được."], "Đơn không phù hợp.")
    if db.scalar(select(mk.Sample.id).where(mk.Sample.workspace_id == ws, mk.Sample.order_id == o.id)) or db.scalar(
            select(mk.SampleLink.id).where(mk.SampleLink.workspace_id == ws, mk.SampleLink.order_id == o.id)):
        raise HTTPException(409, "Đơn này đã được gắn với một đơn mẫu.")
    if booking_id and not koc_id:
        koc_id = svc.own(db, mk.Booking, booking_id, ws, "booking").koc_partner_id
    koc_id = koc_id or o.partner_id
    if not koc_id:
        raise svc.fail(["Hãy chọn KOC nhận mẫu cho đơn này."])
    sample = _from_order(db, ctx, o, koc_id, booking_id, "linked")
    _log(db, ctx, "link", sample, {"order": o.number})
    _commit(db)
    return get_view(db, ws, sample.id)


def adopt_legacy(db: Session, ctx: Ctx) -> dict:
    """Convert links made by the previous version into sample records. The old rows are left untouched."""
    ws = ctx.workspace_id
    lock(db, ws, "sample")
    adopted, skipped = 0, []
    for link in legacy_pending(db, ws):
        o, b = db.get(m.SalesOrder, link.order_id), db.get(mk.Booking, link.booking_id)
        if o is None or b is None or not o.lines:
            skipped.append(str(link.order_id))
            continue
        sample = _from_order(db, ctx, o, b.koc_partner_id, None if b.status == "cancelled" else b.id, "adopted")
        _log(db, ctx, "adopt", sample, {"order": o.number})
        adopted += 1
    _commit(db)
    return {"adopted": adopted, "skipped": skipped}
