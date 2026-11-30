"""Unified order view: marketplace orders synced from imported files + retail + wholesale/internal."""
from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import retail as retail_engine
from ..engines.common import as_num, norm, parse_num
from ..engines.shopee import revenue_line, value as sp_value
from ..engines.variant_cost import family_from_title
from . import finance

CHANNELS = ("tiktok", "shopee", "retail", "wholesale", "internal")
STATUS_LABEL = {"draft": "Nháp", "confirmed": "Đã xác nhận", "processing": "Đang xử lý", "completed": "Hoàn thành",
                "cancelled": "Đã hủy", "returned": "Hoàn/trả"}
# Work states used by the overview dashboard. Every status belongs to exactly one.
STATUS_GROUP = {"completed": "done", "draft": "pending", "confirmed": "pending", "processing": "pending",
                "cancelled": "closed", "returned": "closed"}
_RETURN_NO = re.compile(r"KHONG|NONE|CHUA|NO RETURN")


def _facts(db: Session, ws: uuid.UUID, kind: str, d_from: str, d_to: str) -> list[m.FactRow]:
    return list(db.scalars(select(m.FactRow).where(
        m.FactRow.workspace_id == ws, m.FactRow.kind == kind,
        m.FactRow.row_date >= date.fromisoformat(d_from), m.FactRow.row_date <= date.fromisoformat(d_to))))


def tiktok_orders(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in _facts(db, ws, "tiktokRows", d_from, d_to):
        p = r.payload
        oid = str(p.get("ID đơn hàng/điều chỉnh") or p.get("ID đơn hàng liên quan") or "").strip()
        if not oid:
            continue
        g = groups.setdefault(oid, {"channel": "tiktok", "ref": oid, "number": oid, "date": r.row_date.isoformat(), "customer": "",
                                    "qty": 0, "revenue": 0.0, "settle": 0.0, "counted": False, "refund": False, "codes": set(),
                                    "source": "imported"})
        gmv = as_num(p.get("Tổng doanh thu"))
        g["qty"] += max(0, int(as_num(p.get("Số lượng"))))
        g["revenue"] += gmv
        g["settle"] += as_num(p.get("Số tiền quyết toán ước tính"))
        if gmv > 0:
            g["counted"] = True
        elif as_num(p.get("Tổng phụ của khoản hoàn tiền sau giảm giá của người bán")) < 0:
            g["refund"] = True
        code = family_from_title(str(p.get("Tên sản phẩm") or ""))
        if code:
            g["codes"].add(code)
    out = []
    for g in groups.values():
        g["status"] = "completed" if g["counted"] else ("returned" if g["refund"] else "cancelled")
        g["status_text"] = "Chờ quyết toán" if g["counted"] else ("Hoàn tiền" if g["refund"] else "Không tính doanh thu")
        out.append(g)
    return out


def shopee_orders(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in _facts(db, ws, "shopeeRows", d_from, d_to):
        f = r.payload
        oid = str(sp_value(f, "Mã đơn hàng", "Order ID") or "").strip()
        if not oid:
            continue
        status = str(sp_value(f, "Trạng Thái Đơn Hàng", "Trạng thái đơn hàng") or "")
        ret = str(sp_value(f, "Trạng thái Trả hàng/Hoàn tiền", "Trạng thái trả hàng/hoàn tiền") or "")
        g = groups.setdefault(oid, {"channel": "shopee", "ref": oid, "number": oid, "date": r.row_date.isoformat(), "customer": "",
                                    "qty": 0, "revenue": 0.0, "settle": None, "status_text": status, "canceled": False,
                                    "returned": False, "codes": set(), "source": "imported"})
        canceled = bool(re.search(r"DA HUY|CANCEL", norm(status)))
        g["canceled"] = g["canceled"] or canceled
        g["returned"] = g["returned"] or (bool(ret) and not _RETURN_NO.search(norm(ret)))
        g["qty"] += max(0, int(parse_num(sp_value(f, "Số lượng"))))
        if not canceled:
            g["revenue"] += revenue_line(f)
        title = str(sp_value(f, "Tên sản phẩm") or "")
        code = family_from_title(title) or (re.findall(r"(?:MIU|MAN)\d{2,6}", str(sp_value(f, "SKU phân loại hàng") or "").upper()) or [""])[-1]
        if code:
            g["codes"].add(code)
    for g in groups.values():
        n = norm(g["status_text"])
        g["status"] = "cancelled" if g["canceled"] else "returned" if g["returned"] else \
            "completed" if ("HOAN THANH" in n or "COMPLETED" in n) else "processing"
    return list(groups.values())


def retail_orders(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    rows = db.scalars(select(m.RetailOrder).where(m.RetailOrder.workspace_id == ws, m.RetailOrder.date >= date.fromisoformat(d_from),
                                                  m.RetailOrder.date <= date.fromisoformat(d_to)))
    out = []
    for o in rows:
        d = finance.order_dict(o)
        a = d["amounts"]
        out.append({"channel": "retail", "ref": d["id"], "number": o.number, "date": d["date"], "customer": o.customer_name,
                    "qty": sum(ln["quantity"] for ln in d["lines"]), "revenue": a["revenue"], "settle": None, "status": o.status,
                    "status_text": STATUS_LABEL.get(o.status, o.status), "codes": {ln["product_code"].upper() for ln in d["lines"]},
                    "source": "native"})
    return out


def sales_orders(db: Session, ws: uuid.UUID, d_from: str, d_to: str, types: tuple[str, ...] = ("wholesale", "internal")) -> list[dict]:
    rows = db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.order_type.in_(types),
                                                 m.SalesOrder.date >= date.fromisoformat(d_from), m.SalesOrder.date <= date.fromisoformat(d_to)))
    out = []
    for o in rows:
        d = sales_dict(o)
        out.append({"channel": o.order_type, "ref": d["id"], "number": o.number, "date": d["date"],
                    "customer": o.customer_name or d.get("partner_name") or "", "qty": sum(ln["quantity"] for ln in d["lines"]),
                    "revenue": d["amounts"]["revenue"], "settle": None, "status": o.status, "status_text": STATUS_LABEL.get(o.status, o.status),
                    "codes": {ln["product_code"].upper() for ln in d["lines"]}, "source": "native"})
    return out


def sales_dict(o: m.SalesOrder) -> dict:
    d = {"id": str(o.id), "number": o.number, "order_type": o.order_type, "date": o.date.isoformat(), "status": o.status,
         "partner_id": str(o.partner_id) if o.partner_id else None, "warehouse_id": o.warehouse_id, "customer_name": o.customer_name,
         "phone": o.phone, "address": o.address, "purpose": o.purpose, "note": o.note, "discount_type": o.discount_type,
         "discount_value": float(o.discount_value or 0), "shipping_charged": o.shipping_charged, "shipping_cost": o.shipping_cost,
         "other_cost": o.other_cost, "paid_amount": o.paid_amount, "version": o.version,
         "created_at": o.created_at.isoformat() if o.created_at else None, "updated_at": o.updated_at.isoformat() if o.updated_at else None,
         "lines": [{"id": ln.id, "product_code": ln.product_code, "product_name": ln.product_name, "variation": ln.variation,
                    "quantity": ln.quantity, "unit_price": ln.unit_price, "discount_type": ln.discount_type,
                    "discount_value": float(ln.discount_value or 0), "cost_mode": ln.cost_mode, "unit_cost": ln.unit_cost,
                    "cost_key": ln.cost_key, "cost_origin": ln.cost_origin, "cost_note": ln.cost_note,
                    "shirts_per_unit": ln.shirts_per_unit, "pants_per_unit": ln.pants_per_unit, "other_per_unit": ln.other_per_unit}
                   for ln in o.lines]}
    d["amounts"] = retail_engine.order_amounts(d)
    return d


def collect(db: Session, ws: uuid.UUID, d_from: str, d_to: str, channels: list[str] | None = None) -> list[dict]:
    want = [c for c in (channels or CHANNELS) if c in CHANNELS]
    rows: list[dict] = []
    if "tiktok" in want:
        rows += tiktok_orders(db, ws, d_from, d_to)
    if "shopee" in want:
        rows += shopee_orders(db, ws, d_from, d_to)
    if "retail" in want:
        rows += retail_orders(db, ws, d_from, d_to)
    native = tuple(c for c in want if c in ("wholesale", "internal"))
    if native:
        rows += sales_orders(db, ws, d_from, d_to, native)
    return rows


def known_codes(db: Session, ws: uuid.UUID) -> set[str]:
    codes = {c.upper() for c in db.scalars(select(m.Product.code).where(m.Product.workspace_id == ws))}
    codes |= {c.upper() for c in db.scalars(select(m.ProductSku.sku_code).where(m.ProductSku.workspace_id == ws))}
    codes |= {c.upper() for c in db.scalars(select(m.Product.cost_parent_code).where(m.Product.workspace_id == ws)) if c}
    return codes


def summary(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict:
    rows = collect(db, ws, d_from, d_to)
    known = known_codes(db, ws)
    chans: dict[str, dict[str, Any]] = {c: {"channel": c, "orders": 0, "qty": 0, "revenue": 0.0, "by_status": defaultdict(int),
                                           "first_date": None, "last_date": None} for c in CHANNELS}
    unmapped: dict[str, dict] = {}
    daily: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        day = daily.setdefault((r["date"], r["channel"]), {"date": r["date"], "channel": r["channel"], "done": 0, "pending": 0,
                                                          "closed": 0, "revenue": 0.0})
        day[STATUS_GROUP.get(r["status"], "pending")] += 1
        c = chans[r["channel"]]
        c["orders"] += 1
        c["qty"] += r["qty"]
        if r["status"] not in ("cancelled", "draft", "returned"):
            c["revenue"] += r["revenue"]
            day["revenue"] += r["revenue"]
        c["by_status"][r["status"]] += 1
        c["first_date"] = min(filter(None, [c["first_date"], r["date"]]))
        c["last_date"] = max(filter(None, [c["last_date"], r["date"]]))
        for code in r["codes"]:
            if code and code.upper() not in known and r["channel"] in ("tiktok", "shopee"):
                u = unmapped.setdefault(code.upper(), {"code": code.upper(), "orders": 0, "channels": set()})
                u["orders"] += 1
                u["channels"].add(r["channel"])
    last_import = {ch: ts for ch, ts in db.execute(select(m.ImportRecord.channel, func.max(m.ImportRecord.created_at))
                                                   .where(m.ImportRecord.workspace_id == ws).group_by(m.ImportRecord.channel))}
    out = []
    for c in chans.values():
        c["by_status"] = dict(c["by_status"])
        c["synced_by"] = "import" if c["channel"] in ("tiktok", "shopee") else "native"
        c["last_import_at"] = last_import.get(c["channel"]).isoformat() if last_import.get(c["channel"]) else None
        out.append(c)
    return {"from": d_from, "to": d_to, "channels": out, "daily": [daily[k] for k in sorted(daily)], "total_orders": sum(c["orders"] for c in out),
            "total_revenue": sum(c["revenue"] for c in out),
            "unmapped_codes": sorted(({**u, "channels": sorted(u["channels"])} for u in unmapped.values()), key=lambda u: -u["orders"])[:50],
            "notes": ["Doanh thu không gồm đơn Nháp, Đã hủy, Hoàn/trả.",
                      "Đơn TikTok/Shopee được đồng bộ từ file đã nhập ở Tài chính > Trung tâm dữ liệu (chưa có kết nối API sàn).",
                      "Đơn sỉ và đơn nội bộ chưa được tính vào P&L Tài chính trong V1."]}
