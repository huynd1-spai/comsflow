"""Sample shipments to KOCs: internal SalesOrders (Orders module) linked to bookings.

An order is created through the same rules as Orders > Đơn nội bộ (``engines/sales_orders``, cost lookup from cost structures); Marketing only
adds the link. Deleting the order removes the link, never the booking.
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing as eng
from ..engines import sales_orders as order_engine
from ..routers.retail import resolve_line
from . import marketing as svc
from . import orders as orders_svc

LINE_KEYS = ("product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "cost_mode", "unit_cost",
             "cost_key", "cost_origin", "cost_note", "shirts_per_unit", "pants_per_unit", "other_per_unit")


def is_koc_order(o: m.SalesOrder) -> bool:
    return o.order_type == "internal" and "koc" in (o.purpose or "").lower()


def order_summary(o: m.SalesOrder) -> dict:
    d = orders_svc.sales_dict(o)
    return {"id": d["id"], "number": d["number"], "date": d["date"], "status": d["status"], "status_label": orders_svc.STATUS_LABEL.get(d["status"], d["status"]),
            "purpose": d["purpose"], "customer_name": d["customer_name"], "qty": sum(ln["quantity"] for ln in d["lines"]), "cogs": d["amounts"]["cogs"],
            "missing_cost": d["amounts"]["missing_cost"], "codes": [ln["product_code"] for ln in d["lines"]],
            "lines": [{"product_code": ln["product_code"], "variation": ln["variation"], "quantity": ln["quantity"], "unit_cost": ln["unit_cost"]} for ln in d["lines"]]}


def link_dict(db: Session, link: mk.SampleLink, booking_row: dict | None, order: m.SalesOrder | None) -> dict:
    return {"id": str(link.id), "booking_id": str(link.booking_id), "order_id": str(link.order_id), "created_at": link.created_at.isoformat() if link.created_at else None,
            "koc_name": (booking_row or {}).get("koc_name"), "campaign_code": (booking_row or {}).get("campaign_code"),
            "booking_status": (booking_row or {}).get("status"), "order": order_summary(order) if order else None}


def list_links(db: Session, ws: uuid.UUID, *, campaign_id: uuid.UUID | None = None, booking_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None) -> dict:
    S, B = mk.SampleLink, mk.Booking
    stmt = select(S, m.SalesOrder, B).join(m.SalesOrder, m.SalesOrder.id == S.order_id).join(B, B.id == S.booking_id).where(S.workspace_id == ws)
    if campaign_id:
        stmt = stmt.where(B.campaign_id == campaign_id)
    if booking_id:
        stmt = stmt.where(S.booking_id == booking_id)
    if koc_id:
        stmt = stmt.where(B.koc_partner_id == koc_id)
    partners = svc.partner_names(db, ws)
    camps = {c.id: c for c in db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws))}
    items = []
    for link, o, b in db.execute(stmt.order_by(m.SalesOrder.date.desc(), S.created_at.desc()).limit(500)):
        k, c = partners.get(b.koc_partner_id), camps.get(b.campaign_id)
        items.append(link_dict(db, link, {"koc_name": k.name if k else None, "campaign_code": c.code if c else None, "status": b.status}, o))
    live = [i for i in items if i["order"] and i["order"]["status"] != "cancelled"]
    return {"items": items, "totals": {"links": len(items), "qty": sum(i["order"]["qty"] for i in live), "cogs": sum(i["order"]["cogs"] for i in live),
                                      "missing_cost": sum(1 for i in live if i["order"]["missing_cost"])},
            "note": "Giá vốn mẫu lấy từ đơn nội bộ (Đơn hàng > Đơn sỉ & nội bộ); không tính vào ngân sách tiền mặt."}


def available_orders(db: Session, ws: uuid.UUID) -> list[dict]:
    linked = select(mk.SampleLink.order_id).where(mk.SampleLink.workspace_id == ws)
    rows = db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.order_type == "internal", m.SalesOrder.status != "cancelled",
                                                 m.SalesOrder.purpose.ilike("%koc%"), m.SalesOrder.id.not_in(linked)).order_by(m.SalesOrder.date.desc()).limit(200))
    return [order_summary(o) for o in rows]


def _live_booking(db: Session, ws: uuid.UUID, bid: uuid.UUID) -> mk.Booking:
    b = svc.own(db, mk.Booking, bid, ws, "booking")
    if b.status not in eng.BOOKING_LIVE:
        raise HTTPException(409, f"Booking đang '{eng.BOOKING_LABEL.get(b.status)}': chỉ gửi/gắn mẫu khi Đã chốt, Đang thực hiện hoặc Đã giao.")
    return b


def _next_number(db: Session, ws: uuid.UUID, d: date) -> str:
    prefix = f"NB-{d:%Y%m%d}-"
    n = (db.scalar(select(func.count()).select_from(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number.like(prefix + "%"))) or 0) + 1
    while db.scalar(select(m.SalesOrder.id).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number == f"{prefix}{n:03d}")):
        n += 1
    return f"{prefix}{n:03d}"


def create_order_for_booking(db: Session, ctx: Ctx, bid: uuid.UUID, body: dict) -> dict:
    """body: date, warehouse_id?, phone?, address?, note?, lines [{product_code, variation, quantity, unit_price, product_name, cost_mode, unit_cost, cost_note}]."""
    ws = ctx.workspace_id
    b = _live_booking(db, ws, bid)
    koc = db.get(m.Partner, b.koc_partner_id)
    camp = db.get(mk.Campaign, b.campaign_id)
    if body.get("warehouse_id"):
        w = db.get(m.Warehouse, body["warehouse_id"])
        if not w or w.workspace_id != ws:
            raise svc.fail(["Kho không tồn tại trong workspace."])
    lines = []
    for ln in body.get("lines") or []:
        d = {k: ln.get(k) for k in LINE_KEYS}
        d.update({"product_code": str(ln.get("product_code") or "").strip().upper(), "variation": ln.get("variation") or "", "product_name": ln.get("product_name") or "",
                  "unit_price": int(ln.get("unit_price") or 0), "discount_type": None, "discount_value": 0, "cost_mode": ln.get("cost_mode") or "auto",
                  "cost_key": "", "cost_origin": "", "cost_note": ln.get("cost_note") or "", "shirts_per_unit": 0, "pants_per_unit": 0, "other_per_unit": 0})
        if d["cost_mode"] == "auto" and d["unit_cost"] is None and d["product_code"]:
            r = resolve_line(db, ws, d["product_code"], d["variation"])
            if r["status"] == "ok":
                d.update({k: r[k] for k in ("unit_cost", "cost_key", "cost_origin", "shirts_per_unit", "pants_per_unit", "other_per_unit")})
        elif d["cost_mode"] == "manual":
            d["cost_origin"] = "manual"
        lines.append(d)
    purpose = f"Gửi mẫu KOC {koc.code} - {camp.code}"[:100]
    order = {"order_type": "internal", "date": body["date"].isoformat(), "status": "draft", "partner_id": str(koc.id), "purpose": purpose, "lines": lines,
             "discount_type": None, "discount_value": 0, "shipping_charged": 0, "shipping_cost": int(body.get("shipping_cost") or 0), "other_cost": 0, "paid_amount": 0}
    errs = order_engine.validate(order, "draft")
    if errs:
        raise svc.fail(errs, "Đơn mẫu không hợp lệ.")
    o = m.SalesOrder(workspace_id=ws, number=_next_number(db, ws, body["date"]), order_type="internal", date=body["date"], status="draft", version=1,
                     partner_id=koc.id, warehouse_id=body.get("warehouse_id"), customer_name=koc.name[:150], phone=(body.get("phone") or koc.phone or "")[:40],
                     address=(body.get("address") or koc.address or "")[:400], purpose=purpose, note=body.get("note") or "", shipping_cost=order["shipping_cost"],
                     created_by=ctx.user.id, updated_by=ctx.user.id)
    for i, ln in enumerate(lines):
        o.lines.append(m.SalesOrderLine(position=i, **{k: ln[k] for k in LINE_KEYS}))
    db.add(o)
    db.flush()
    link = mk.SampleLink(workspace_id=ws, booking_id=b.id, order_id=o.id, created_by=ctx.user.id)
    db.add(link)
    audit(db, ctx, "marketing.sample.create_order", "booking", b.id, {"order": o.number})
    db.commit()
    db.refresh(o)
    db.refresh(link)
    return link_dict(db, link, {"koc_name": koc.name, "campaign_code": camp.code, "status": b.status}, o)


def link_order(db: Session, ctx: Ctx, bid: uuid.UUID, order_id: uuid.UUID) -> dict:
    ws = ctx.workspace_id
    b = _live_booking(db, ws, bid)
    o = db.get(m.SalesOrder, order_id)
    if o is None or o.workspace_id != ws:
        raise HTTPException(404, "Không tìm thấy đơn.")
    if not is_koc_order(o):
        raise svc.fail(["Chỉ gắn được đơn nội bộ có mục đích chứa 'KOC' (VD: Gửi mẫu KOC ...)."], "Đơn không phù hợp.")
    if o.status == "cancelled":
        raise svc.fail(["Đơn đã hủy không gắn được."], "Đơn không phù hợp.")
    if db.scalar(select(mk.SampleLink.id).where(mk.SampleLink.workspace_id == ws, mk.SampleLink.order_id == o.id)):
        raise HTTPException(409, "Đơn này đã được gắn với một booking.")
    link = mk.SampleLink(workspace_id=ws, booking_id=b.id, order_id=o.id, created_by=ctx.user.id)
    db.add(link)
    audit(db, ctx, "marketing.sample.link", "booking", b.id, {"order": o.number})
    db.commit()
    db.refresh(link)
    koc, camp = db.get(m.Partner, b.koc_partner_id), db.get(mk.Campaign, b.campaign_id)
    return link_dict(db, link, {"koc_name": koc.name if koc else None, "campaign_code": camp.code if camp else None, "status": b.status}, o)


def unlink(db: Session, ctx: Ctx, link_id: uuid.UUID) -> None:
    link = svc.own(db, mk.SampleLink, link_id, ctx.workspace_id, "liên kết mẫu")
    audit(db, ctx, "marketing.sample.unlink", "booking", link.booking_id, {"order_id": str(link.order_id)})
    db.delete(link)
    db.commit()
