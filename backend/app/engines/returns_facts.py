"""Pure rules that turn platform source rows into return facts (ported from the reference app): obligation to send the
goods back, shipping state, money, the single "primary state" shown for a case, source merging and reason grouping."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .common import strip_accents

PRIMARY_STATE_LABEL = {
    "received": "Đã nhận hoàn kho", "needs_check": "Chưa nhận – Cần kiểm tra", "in_transit": "Đang trung chuyển",
    "suspected_lost": "Đơn nghi thất lạc", "lost": "Đã xác nhận mất", "not_required": "Không cần hoàn kho",
    "awaiting_customer": "Khách chưa gửi hàng", "verify": "Cần xác minh dữ liệu", "closed": "Đã xử lý xong",
}
OBLIGATION_LABEL = {"required": "Cần nhận hàng", "not_required": "Không cần nhận", "verify": "Cần xác minh"}
SHIPPING_LABEL = {"unknown": "Cần xác minh", "awaiting_customer": "Khách chưa gửi hàng", "returning": "Đang trung chuyển",
                  "delivered": "Sàn báo đã giao hoàn", "failed": "Giao hàng thất bại", "reported_lost": "Vận chuyển báo thất lạc",
                  "cancelled_before_handover": "Hủy trước bàn giao"}
NEEDS_CHECK_STATES = ("needs_check", "suspected_lost", "lost")

REASON_GROUPS = {"size": "Không vừa size", "description": "Không đúng mô tả", "color": "Không đúng màu",
                 "wrong": "Giao nhầm sản phẩm", "quality": "Hàng lỗi / chất lượng", "damaged": "Hàng hư hỏng",
                 "mind": "Khách đổi ý", "delivery": "Giao hàng thất bại", "other": "Khác / chưa phân loại"}
REASON_PHRASES: tuple[tuple[str, str], ...] = (
    ("does not fit", "size"), ("không vừa", "size"), ("wrong size", "size"), ("item too big or too small", "size"),
    ("ordered wrong size", "size"), ("sai size", "size"), ("not as described", "description"), ("không đúng mô tả", "description"),
    ("product doesn't match description", "description"), ("wrong color", "color"), ("sai màu", "color"), ("wrong item", "wrong"),
    ("wrong product sent", "wrong"), ("giao nhầm", "wrong"), ("defective", "quality"), ("quality issue", "quality"),
    ("poor quality", "quality"), ("hàng lỗi", "quality"), ("damaged", "damaged"), ("hư hỏng", "damaged"), ("change of mind", "mind"),
    ("đổi ý", "mind"), ("delivery failed", "delivery"), ("giao hàng thất bại", "delivery"),
)


def plain(text: Any) -> str:
    return strip_accents(text or "").lower().strip()


def classify_reason(original: str) -> str:
    """Group of the ORIGINAL platform reason. Phrases of two different groups -> 'other'."""
    value = (original or "").lower().strip()
    groups = {g for phrase, g in REASON_PHRASES if phrase in value}
    return groups.pop() if len(groups) == 1 else "other"


_RE = {
    "refund_only": r"refund\s*only|chi\s*hoan\s*tien|hoan\s*tien\s*khong\s*(?:tra|can)",
    "cancelled": r"cancel(?:led|ed)?|da huy|huy don",
    "explicit_pre": r"cancel(?:led|ed)?\s*before\s*(?:ship|handover)|huy truoc (?:giao|ban giao|xuat kho)",
    "returned": r"return(?:ed|ing)\s*(?:to\s*(?:sender|seller)|in\s*transit)|dang (?:hoan|quay dau|trung chuyen)|hang dang quay",
    "failed": r"delivery\s*fail|failed\s*(?:delivery|attempt)|giao\s*(?:hang\s*)?(?:that bai|khong thanh cong)|khach\s*(?:tu choi|khong nhan)|khong lien he|bom hang",
    "lost": r"lost\s*(?:in\s*transit|parcel|package|shipment)?|that lac|van chuyen bao mat",
    "delivered": r"return(?:ed)?\s*(?:delivered|completed|received)|delivered\s*to\s*(?:seller|sender)|da giao hoan|da (?:tra|hoan) ve kho",
    "rejected": r"reject|declin|refus|tu choi yeu cau|yeu cau bi huy",
    "awaiting": r"awaiting\s*(?:buyer|customer|shipment)|waiting\s*(?:for\s*)?(?:buyer|customer)|khach chua gui|cho khach gui",
}


def derive_facts(rows: list[dict], workflow: str = "customer_return") -> dict:
    meta = lambda r: r.get("meta") or {}  # noqa: E731
    text = plain(" ".join(" ".join(str(x or "") for x in (
        r.get("status"), r.get("substatus"), r.get("type") if workflow == "customer_return" else "", meta(r).get("shipping_status"),
        meta(r).get("reason") if workflow == "delivery_failed" else "")) for r in rows))
    has = lambda k: re.search(_RE[k], text) is not None  # noqa: E731
    dates = lambda f: sorted(str(meta(r)[f]) for r in rows if meta(r).get(f))  # noqa: E731
    latest = lambda f: (dates(f) or [None])[-1]  # noqa: E731
    earliest = lambda f: (dates(f) or [None])[0]  # noqa: E731
    customer = workflow == "customer_return"
    refund_only = customer and has("refund_only")
    cancelled, explicit_pre, returned, failed = has("cancelled"), has("explicit_pre"), has("returned"), has("failed")
    reported_lost, delivered = has("lost"), has("delivered")
    handover = any(meta(r).get("handed_at") or meta(r).get("shipped_at") for r in rows)
    rejected = customer and has("rejected")
    awaiting = customer and has("awaiting")
    obligation, shipping = "verify", "unknown"
    if explicit_pre and not handover and not failed and not returned and not reported_lost:
        obligation, shipping = "not_required", "cancelled_before_handover"
    elif refund_only:
        obligation = "not_required"
    elif workflow == "delivery_failed":
        # a cancellation word, a tracking code or "ready to ship" alone never proves the parcel left the warehouse
        if reported_lost:
            obligation, shipping = "required", "reported_lost"
        elif returned:
            obligation, shipping = "required", "returning"
        elif delivered:
            obligation, shipping = "required", "delivered"
        elif failed or (cancelled and handover):
            obligation, shipping = "required", "failed"
    elif rejected or (cancelled and not returned and not delivered):
        obligation = "not_required"
    elif re.search(r"return|tra hang|hoan hang", plain(rows[0].get("type") if rows else "")):
        obligation = "required"
        shipping = ("reported_lost" if reported_lost else "returning" if returned else "delivered" if delivered
                    else "awaiting_customer" if awaiting else "unknown")

    def distinct(values) -> list:
        return sorted({v for v in values if isinstance(v, int) and v >= 0})

    order_amounts = distinct(r.get("order_amount") for r in rows)
    refunds = distinct(meta(r).get("refund_amount") for r in rows)
    values = distinct(meta(r).get("return_value") for r in rows)
    line_value = sum(r["quantity"] * r["unit_amount"] for r in rows) if rows and all(r.get("unit_amount") is not None for r in rows) else None
    return {
        "obligation": obligation, "shipping_state": shipping, "refund_only": refund_only, "source_cancelled": cancelled,
        "ordered_at": earliest("ordered_at"), "cancelled_at": latest("cancelled_at"), "platform_updated_at": latest("platform_updated"),
        "approved_at": earliest("approved_at"), "refund_paid": bool(latest("refund_time")),
        "order_amount": order_amounts[0] if len(order_amounts) == 1 else None,
        "refund_amount": refunds[0] if len(refunds) == 1 else None,
        "goods_value": values[0] if len(values) == 1 else (line_value if not values else None),
        "financial_conflict": len(order_amounts) > 1 or len(refunds) > 1 or len(values) > 1,
    }


def primary_state(*, processing_status: str, no_return_required: bool, has_receipt: bool, data_conflict: bool, shipping_state: str,
                  obligation: str) -> str:
    """The one mutually exclusive state of a case; the order of the checks is the rule."""
    if processing_status in ("completed", "compensated", "closed_unsuccessful"):
        return "closed"
    if processing_status == "lost":
        return "lost"
    if no_return_required and not has_receipt:
        return "not_required"
    if data_conflict or (no_return_required and has_receipt):
        return "verify"
    if has_receipt:
        return "received"
    if shipping_state == "returning":
        return "in_transit"
    if shipping_state == "awaiting_customer":
        return "awaiting_customer"
    if shipping_state == "reported_lost" or processing_status == "suspected_lost":
        return "suspected_lost"
    return "needs_check" if obligation == "required" else "verify"


def _present(v: Any) -> bool:
    return v not in ("", None)


def merge_source(previous: list[dict], incoming: list[dict]) -> list[dict]:
    """Update stored source lines with a newer export. Empty cells never erase data, 0 is a real value, a SKU missing from
    the new file is kept; the case level status / type come from the incoming file."""
    rows = {r["item_key"]: dict(r) for r in previous}
    for row in incoming:
        old = rows.get(row["item_key"])
        if old is None:
            rows[row["item_key"]] = dict(row)
            continue
        merged = {**old, **{k: v for k, v in row.items() if _present(v)}}
        merged["meta"] = {**(old.get("meta") or {}), **{k: v for k, v in (row.get("meta") or {}).items() if _present(v)}}
        rows[row["item_key"]] = merged
    first = incoming[0] if incoming else None
    if first is None:
        return list(rows.values())
    return [{**r, "status": first.get("status") or r.get("status"), "substatus": first.get("substatus") or r.get("substatus"),
             "type": first.get("type") or r.get("type")} for r in rows.values()]


STORED_KEYS = ("item_key", "request", "order", "sku", "seller_sku", "name", "variant", "quantity", "tracking", "requested", "status",
               "substatus", "type", "unit_amount", "order_amount", "source_carrier", "meta")


def stored_row(row: dict) -> dict:
    """What a case keeps from a source line (the verbatim cells stay in the per-import source version only)."""
    return {k: row.get(k) for k in STORED_KEYS}


def source_digest(rows: list[dict]) -> str:
    body = [stored_row(r) for r in sorted(rows, key=lambda r: r["item_key"])]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


DIFF_FIELDS = ("status", "substatus", "type", "tracking", "source_carrier", "seller_sku", "quantity", "unit_amount", "order_amount",
               "name", "variant")
FINANCIAL = ("unit_amount", "order_amount", "refund_amount", "return_value")


def source_changes(before: list[dict], after: list[dict]) -> list[dict]:
    previous = {r["item_key"]: r for r in before}
    changes: list[dict] = []
    for r in after:
        old = previous.get(r["item_key"]) or {}
        label = r.get("seller_sku") or r.get("sku") or r.get("name") or ""
        pairs = [(k, old.get(k), r.get(k)) for k in DIFF_FIELDS]
        pairs += [(k, (old.get("meta") or {}).get(k), v) for k, v in (r.get("meta") or {}).items() if _present(v)]
        for field, a, b in pairs:
            if (a if _present(a) else None) != (b if _present(b) else None):
                changes.append({"sku": label, "field": field, "before": a, "after": b, "financial": field in FINANCIAL})
    return changes
