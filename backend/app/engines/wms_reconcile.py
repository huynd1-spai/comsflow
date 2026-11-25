"""Dispatch reconciliation rules (Đối soát xuất kho): which orders must ship, which of them have a scanned parcel."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Iterable

from .wms import VN_TZ, normalize_code

NOT_SHIPPABLE = ("cancelled", "returned", "draft")
SHIPPED_STATUSES = ("scanned", "handed_over")


def key(v: Any) -> str:
    """Comparable form of an order id / number (case and whitespace insensitive)."""
    return normalize_code(v)


def must_ship(order: dict) -> bool:
    return order.get("status") not in NOT_SHIPPABLE


def order_age_hours(order_date: str | date, now_local: datetime) -> float:
    d = order_date if isinstance(order_date, date) else date.fromisoformat(str(order_date)[:10])
    start = datetime.combine(d, time.min, tzinfo=VN_TZ)
    return round(max(0.0, (now_local - start).total_seconds() / 3600), 1)


def link_keys(shipment: dict) -> set[str]:
    return {k for k in (key(shipment.get("order_ref")), key(shipment.get("order_number"))) if k}


def match(orders: Iterable[dict], shipments: Iterable[dict], order_tracking: dict[str, set[str]] | None = None,
          now_local: datetime | None = None) -> dict:
    """orders: unified order rows ({channel, ref, number, date, status, ...}); shipments: {tracking_code, status, order_ref,
    order_number}; order_tracking: {order key -> set of tracking codes} (e.g. the Shopee 'Mã vận đơn' column).

    Returns {expected, shipped, unshipped: [order + age_hours + has_pending_shipment + shipment_codes], matched_shipments: set(codes)}.
    Cancelled shipments never count as shipped."""
    now_local = now_local or datetime.now(VN_TZ)
    order_tracking = order_tracking or {}
    by_key: dict[str, list[dict]] = {}
    by_code: dict[str, dict] = {}
    for s in shipments:
        by_code[s["tracking_code"]] = s
        for k in link_keys(s):
            by_key.setdefault(k, []).append(s)
    expected = shipped = 0
    unshipped: list[dict] = []
    matched_codes: set[str] = set()
    for o in orders:
        if not must_ship(o):
            continue
        expected += 1
        keys = {k for k in (key(o.get("ref")), key(o.get("number"))) if k}
        found: dict[str, dict] = {}
        for k in keys:
            for s in by_key.get(k, []):
                found[s["tracking_code"]] = s
            for code in order_tracking.get(k, ()):
                if code in by_code:
                    found[code] = by_code[code]
        live = [s for s in found.values() if s["status"] != "cancelled"]
        matched_codes.update(s["tracking_code"] for s in live)
        if any(s["status"] in SHIPPED_STATUSES for s in live):
            shipped += 1
        else:
            unshipped.append({**{k: o.get(k) for k in ("channel", "ref", "number", "date", "customer", "qty", "status")},
                              "age_hours": order_age_hours(o["date"], now_local),
                              "has_pending_shipment": any(s["status"] == "created" for s in live),
                              "shipment_codes": sorted(s["tracking_code"] for s in live)})
    unshipped.sort(key=lambda r: (-r["age_hours"], r["number"] or ""))
    return {"expected": expected, "shipped": shipped, "unshipped": unshipped, "matched_codes": matched_codes}


def is_unlinked(shipment: dict, known_tracking: set[str]) -> bool:
    """A scanned parcel with no order reference and whose tracking code is not found in any imported marketplace row."""
    return not link_keys(shipment) and shipment["tracking_code"] not in known_tracking
