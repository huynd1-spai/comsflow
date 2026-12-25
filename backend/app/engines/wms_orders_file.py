"""Full outbound order file (13 fields, ported from the reference app). One line = one product of one parcel.
Atomic per order: any invalid or contradicting line rejects the whole order; other orders are still imported."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .common import norm, strip_accents
from .returns_intake import identifier, text_of
from .wms import normalize_code, valid_code

MAX_ROWS = 10_000
# field -> (label, extra header names)
FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "tracking_code": ("Mã vận đơn", ("Tracking ID", "Tracking Number")),
    "order_id": ("Mã đơn hàng", ("Order ID",)),
    "channel": ("Sàn", ("Kênh",)),
    "shop": ("Gian hàng", ("Shop",)),
    "carrier": ("Đơn vị vận chuyển", ("ĐVVC", "DVVC", "Carrier")),
    "due_date": ("Ngày cần xuất (YYYY-MM-DD)", ("Ngày cần xuất",)),
    "status": ("Trạng thái", ()),
    "sku": ("SKU", ("Seller SKU",)),
    "product_name": ("Tên sản phẩm", ("Product Name",)),
    "color": ("Màu", ()),
    "size": ("Size", ()),
    "quantity": ("Số lượng", ("Quantity", "SL")),
    "warehouse": ("Kho", ()),
}
REQUIRED = ("tracking_code", "order_id", "channel", "shop", "carrier", "due_date", "sku", "product_name", "quantity", "warehouse")
STATUSES = ("pending", "awaiting_scan", "cancelled", "blocked")


def _fold(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", strip_accents(s or "").lower())


def auto_mapping(headers: list[str], manual: dict[str, str] | None = None) -> dict[str, str]:
    manual = manual or {}
    out: dict[str, str] = {}
    for field, (label, aliases) in FIELDS.items():
        if manual.get(field) in headers:
            out[field] = manual[field]
            continue
        wanted = {_fold(x) for x in (field, label, *aliases)}
        found = [h for h in headers if _fold(h) in wanted]
        if len(found) == 1:
            out[field] = found[0]
    return out


def channel_of(raw: str) -> str:
    n = norm(raw)
    for needle, channel in (("TIKTOK", "tiktok"), ("TIK TOK", "tiktok"), ("SHOPEE", "shopee"), ("LAZADA", "lazada")):
        if needle in n:
            return channel
    return {"BAN LE": "retail", "RETAIL": "retail", "SI": "wholesale", "BAN SI": "wholesale", "WHOLESALE": "wholesale",
            "NOI BO": "internal", "INTERNAL": "internal"}.get(n, "other")


def parse_row(get) -> dict:
    """get(field) -> raw cell. Raises ValueError listing every problem of the line."""
    problems: list[str] = []
    out: dict[str, Any] = {}
    code = normalize_code(text_of(get("tracking_code")))
    if valid_code(code):
        problems.append("Mã vận đơn không hợp lệ")
    out["tracking_code"] = code
    try:
        if isinstance(get("tracking_code"), (int, float)):
            identifier(get("tracking_code"), True)
        out["order_id"] = identifier(get("order_id"), True)
    except ValueError as e:
        problems.append(str(e))
        out["order_id"] = text_of(get("order_id"))
    for field, limit in (("channel", 100), ("shop", 100), ("carrier", 100), ("sku", 100), ("product_name", 300), ("warehouse", 100)):
        value = text_of(get(field))
        if not value or len(value) > limit:
            problems.append(f"{FIELDS[field][0]}: bắt buộc, tối đa {limit} ký tự")
        out[field] = value
    for field in ("color", "size"):
        out[field] = text_of(get(field))[:100]
    due = re.sub(r"[ T]00:00(?::00)?$", "", text_of(get("due_date")))  # a date cell read from XLSX
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            raise ValueError
        out["due_date"] = date.fromisoformat(due).isoformat()
    except ValueError:
        problems.append("Ngày cần xuất phải theo YYYY-MM-DD")
        out["due_date"] = due
    status = text_of(get("status")) or "awaiting_scan"
    if status not in STATUSES:
        problems.append(f"Trạng thái phải là {' / '.join(STATUSES)}")
    out["status"] = status
    qty = text_of(get("quantity"))
    if not qty.isdigit() or not 1 <= int(qty) <= 100_000:
        problems.append("Số lượng phải là số nguyên 1–100.000")
        out["quantity"] = 0
    else:
        out["quantity"] = int(qty)
    if out["channel"]:
        out["channel_key"] = channel_of(out["channel"])
    if problems:
        err = ValueError("; ".join(problems))
        err.partial = out  # type: ignore[attr-defined]
        raise err
    return out


def order_key(r: dict) -> tuple[str, str, str]:
    return (r.get("channel_key") or channel_of(r.get("channel", "")), r.get("shop", ""), r.get("order_id", ""))


def validate_rows(rows: list[tuple[int, Any]]) -> tuple[list[tuple[int, dict]], list[dict]]:
    """rows: [(row number, getter)] -> (valid lines, errors). A bad or contradicting line rejects its whole order."""
    valid: list[tuple[int, dict]] = []
    errors: list[dict] = []
    bad_orders: set[tuple] = set()
    for number, get in rows:
        try:
            valid.append((number, parse_row(get)))
        except ValueError as e:
            partial = getattr(e, "partial", {})
            errors.append({"row": number, "code": partial.get("tracking_code", ""), "message": str(e)})
            bad_orders.add(order_key(partial))
    parcels: dict[str, dict] = {}
    orders: dict[tuple, tuple] = {}
    for _, r in valid:
        key = order_key(r)
        previous = parcels.get(r["tracking_code"])
        if previous and (order_key(previous) != key or any(previous[k] != r[k] for k in ("carrier", "warehouse", "due_date", "status"))):
            bad_orders |= {key, order_key(previous)}
        parcels[r["tracking_code"]] = r
        signature = (r["warehouse"], r["channel"], r["shop"])
        if orders.setdefault(key, signature) != signature:
            bad_orders.add(key)
    kept = []
    for number, r in valid:
        if order_key(r) in bad_orders:
            errors.append({"row": number, "code": r["tracking_code"],
                           "message": "Đơn có dòng lỗi hoặc các dòng cùng đơn/kiện có thông tin mâu thuẫn; không nhập một phần đơn."})
        else:
            kept.append((number, r))
    errors.sort(key=lambda e: e["row"])
    return kept, errors
