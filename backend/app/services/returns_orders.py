"""Derive expected returns from the Orders module (orders with status returned / cancelled on TikTok & Shopee).

Marketplace rows only exist as imported files (no API): quantities/reasons come from the imported rows themselves.
"""
from __future__ import annotations

import re
import uuid
from collections import defaultdict

from sqlalchemy.orm import Session

from .. import models as m
from ..engines.common import as_num, parse_num
from ..engines.returns_intake import clean_code
from ..engines.shopee import value as sp_value
from ..engines.variant_cost import family_from_title
from . import orders as orders_svc

MARKETPLACES = ("tiktok", "shopee")


def _facts(db: Session, ws: uuid.UUID, kind: str, d_from: str, d_to: str) -> dict[str, list[m.FactRow]]:
    by: dict[str, list[m.FactRow]] = defaultdict(list)
    for r in orders_svc._facts(db, ws, kind, d_from, d_to):  # noqa: SLF001 - same period filter as the Orders module
        by_key = str(r.payload.get("ID đơn hàng/điều chỉnh") or r.payload.get("ID đơn hàng liên quan") or "").strip() if kind == "tiktokRows" else \
            str(sp_value(r.payload, "Mã đơn hàng", "Order ID") or "").strip()
        if by_key:
            by[by_key].append(r)
    return by


def derive_expected(db: Session, ws: uuid.UUID, d_from: str, d_to: str, *, channels: list[str] | None = None,
                    include_cancelled: bool = False) -> list[dict]:
    """Case groups (same shape as the file import) for returned (and optionally cancelled) marketplace orders in the period."""
    want = [c for c in (channels or MARKETPLACES) if c in MARKETPLACES]
    statuses = {"returned", "cancelled"} if include_cancelled else {"returned"}
    rows = [r for r in orders_svc.collect(db, ws, d_from, d_to, want) if r["status"] in statuses]
    groups: list[dict] = []
    tik = _facts(db, ws, "tiktokRows", d_from, d_to) if "tiktok" in want else {}
    shp = _facts(db, ws, "shopeeRows", d_from, d_to) if "shopee" in want else {}
    for o in rows:
        if o["channel"] == "shopee":
            g = _shopee_group(o, shp.get(o["ref"], []))
        else:
            g = _tiktok_group(o, tik.get(o["ref"], []))
        groups.append(g)
    groups.sort(key=lambda g: (g["return_date"], g["order_number"]))
    return groups


def _shopee_group(o: dict, rows: list[m.FactRow]) -> dict:
    items: dict[tuple[str, str], int] = defaultdict(int)
    tracking = carrier = reason = ""
    for r in rows:
        f = r.payload
        title = str(sp_value(f, "Tên sản phẩm") or "")
        sku = str(sp_value(f, "SKU phân loại hàng") or "")
        code = family_from_title(title) or (re.findall(r"(?:MIU|MAN)\d{2,6}", sku.upper()) or [""])[-1] or sku.upper() or "KHONG-RO-MA"
        qty = max(0, int(parse_num(sp_value(f, "Số lượng"))))
        ret = max(0, int(parse_num(sp_value(f, "Số lượng sản phẩm được hoàn trả"))))
        n = ret if ret > 0 else qty  # the returned quantity column wins; otherwise the whole line comes back
        if n > 0:
            items[(code, str(sp_value(f, "Tên phân loại hàng") or "").strip())] += n
        tracking = tracking or clean_code(sp_value(f, "Mã vận đơn", "Tracking number", "Mã Vận Đơn"))
        carrier = carrier or str(sp_value(f, "Đơn Vị Vận Chuyển", "Đơn vị vận chuyển") or "").strip()
        reason = reason or str(sp_value(f, "Lý do trả hàng", "Lý do hoàn trả", "Lý do hủy đơn hàng", "Lý do hủy", "Lý do") or "").strip()
    if not reason:
        reason = "Hủy đơn" if o["status"] == "cancelled" else ""
    return {"key": f"O:shopee:{o['ref']}", "tracking_code": tracking, "order_number": clean_code(o["ref"]), "order_channel": "shopee", "carrier": carrier,
            "return_date": o["date"], "reason_text": reason, "order_status": o["status"],
            "items": [{"product_code": c, "variation": v, "qty": q} for (c, v), q in sorted(items.items())]}


def _tiktok_group(o: dict, rows: list[m.FactRow]) -> dict:
    items: dict[tuple[str, str], int] = defaultdict(int)
    for r in rows:
        p = r.payload
        code = family_from_title(str(p.get("Tên sản phẩm") or "")) or "KHONG-RO-MA"
        q = max(0, int(as_num(p.get("Số lượng"))))
        items[(code, str(p.get("Tên SKU") or "").strip())] += q
    out = []
    for (c, v), q in sorted(items.items()):
        out.append({"product_code": c, "variation": v, "qty": q if q > 0 else 1})  # a refund row without quantity counts as 1 unit
    return {"key": f"O:tiktok:{o['ref']}", "tracking_code": "", "order_number": clean_code(o["ref"]), "order_channel": "tiktok", "carrier": "",
            "return_date": o["date"], "reason_text": "Hoàn tiền" if o["status"] == "returned" else "Hủy đơn", "order_status": o["status"], "items": out}


def expected_order_refs(db: Session, ws: uuid.UUID, d_from: str, d_to: str, include_cancelled: bool = False) -> list[dict]:
    """Light list used by the reconcile screen: (channel, order number, qty, date, status) of returned marketplace orders."""
    statuses = {"returned", "cancelled"} if include_cancelled else {"returned"}
    return [{"channel": o["channel"], "order_number": clean_code(o["ref"]), "date": o["date"], "qty": o["qty"], "status": o["status"],
             "codes": sorted(o["codes"])} for o in orders_svc.collect(db, ws, d_from, d_to, list(MARKETPLACES)) if o["status"] in statuses]

