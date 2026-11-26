"""Pure cost rules of the reference flow: RECORDED cooperation cost (not cash paid), sample reports and SKU matrix. No DB, no I/O.

recorded cost = sample goods (qty x snapshot unit cost) + shipping + packing + other + booking fee + agency fee
A fee counts as soon as the booking is not cancelled, whether or not it has been paid. Commission and bonus (optional payment
extras) are NOT part of it. Cancelled samples and cancelled bookings are excluded EVERYWHERE (the reference app was inconsistent).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from .common import strip_accents

SAMPLE_STATUSES = ("Chờ duyệt", "Đã duyệt", "Chờ lấy hàng", "Đang đóng gói", "Đã xuất kho", "Đang vận chuyển", "Đã giao thành công",
                   "Giao thất bại", "Hoàn hàng", "Đã hủy")
SAMPLE_CANCELLED = "Đã hủy"
SAMPLE_FAILED = ("Giao thất bại", "Hoàn hàng")
# Fulfilment status -> status the linked internal order should have; None = leave the order alone (goods need a return process).
ORDER_TARGET: dict[str, str | None] = {
    "Chờ duyệt": "draft", "Đã duyệt": "draft", "Chờ lấy hàng": "draft", "Đang đóng gói": "draft",
    "Đã xuất kho": "confirmed", "Đang vận chuyển": "confirmed", "Đã giao thành công": "completed",
    "Giao thất bại": None, "Hoàn hàng": None, "Đã hủy": "cancelled",
}
STATUS_FROM_ORDER = {"draft": "Chờ duyệt", "confirmed": "Đã xuất kho", "completed": "Đã giao thành công", "cancelled": "Đã hủy"}
DATE_FIELDS = ("created_date", "ship_date", "delivered_date")
PRESETS = ("ALL", "TODAY", "7D", "30D", "MONTH", "PREV_MONTH", "QUARTER", "CUSTOM")
FILTER_KEYS = ("source", "agency", "owner", "status", "carrier", "sku")


def vn_today(now: datetime | None = None) -> date:
    return ((now or datetime.now(timezone.utc)).astimezone(timezone.utc) + timedelta(hours=7)).date()


def preset_range(preset: str, today: date, d_from: date | None = None, d_to: date | None = None) -> tuple[date | None, date | None]:
    first = today.replace(day=1)
    if preset == "TODAY":
        return today, today
    if preset == "7D":
        return today - timedelta(days=6), today
    if preset == "30D":
        return today - timedelta(days=29), today
    if preset == "MONTH":
        return first, today
    if preset == "PREV_MONTH":
        last = first - timedelta(days=1)
        return last.replace(day=1), last
    if preset == "QUARTER":
        return date(today.year, (today.month - 1) // 3 * 3 + 1, 1), today
    if preset == "CUSTOM":
        return d_from, d_to
    return None, None


# ------------------------------------------------------------------ one sample
def units_of(sample: dict) -> int:
    return sum(int(i.get("qty") or 0) for i in sample.get("items") or [])


def goods_cost(sample: dict) -> int:
    return sum(int(i.get("qty") or 0) * int(i.get("unit_cost") or 0) for i in sample.get("items") or [])


def extra_cost(sample: dict) -> int:
    return int(sample.get("packing_cost") or 0) + int(sample.get("other_cost") or 0)


def sample_cost(sample: dict) -> int:
    return goods_cost(sample) + int(sample.get("ship_cost") or 0) + extra_cost(sample)


def sku_of(item: dict) -> str:
    return str(item.get("sku_code") or item.get("product_code") or "").upper() or "CHƯA RÕ SKU"


# ------------------------------------------------------------------ filtering
def _fold(s: Any) -> str:
    return strip_accents(s).lower()


def filter_samples(samples: Iterable[dict], filters: dict, d_from: date | None, d_to: date | None, search: str = "") -> tuple[list[dict], int]:
    """-> (rows, excluded because the chosen date field is empty). ``source`` / ``agency`` / ``owner`` are already resolved on rows."""
    field = filters.get("date_field") if filters.get("date_field") in DATE_FIELDS else "created_date"
    q = _fold(search).strip().lstrip("@")
    rows: list[dict] = []
    no_date = 0
    for s in samples:
        if filters.get("source") and s.get("source_type") != filters["source"]:
            continue
        if filters.get("agency") and s.get("agency_partner_id") != filters["agency"]:
            continue
        if filters.get("owner") and (s.get("owner") or "") != filters["owner"]:
            continue
        if filters.get("status") and s.get("status") != filters["status"]:
            continue
        if filters.get("carrier") and (s.get("carrier") or "") != filters["carrier"]:
            continue
        if filters.get("sku") and filters["sku"].upper() not in {sku_of(i) for i in s.get("items") or []}:
            continue
        if q and not any(q in _fold(s.get(k)) for k in ("code", "tracking", "status", "carrier", "notes", "koc_name", "username")):
            continue
        if d_from or d_to:
            day = s.get(field)
            if not day:
                no_date += 1
                continue
            if (d_from and day < d_from.isoformat()) or (d_to and day > d_to.isoformat()):
                continue
        rows.append(s)
    return rows, no_date


def summarize(samples: list[dict], bookings: dict[str, dict], filters: dict, d_from: date | None, d_to: date | None, search: str = "") -> dict:
    """Sample / budget report. ``bookings``: id -> {koc_id, koc_name, fee, agency_fee, status}.

    Fee attribution (reference rule): with NO filter at all every live booking is counted and the part not linked to any sample is
    reported as unallocated. With any filter only bookings linked from a matching sample are counted, each ONCE; the rest is
    reported separately as unlinked."""
    field = filters.get("date_field") if filters.get("date_field") in DATE_FIELDS else "created_date"
    rows, excluded_no_date = filter_samples(samples, filters, d_from, d_to, search)
    counted = [s for s in rows if s.get("status") != SAMPLE_CANCELLED]
    kocs: dict[str, dict] = {}
    skus: dict[str, dict] = {}
    days: dict[str, dict] = {}
    cities: dict[str, int] = {}
    linked: set[str] = set()
    units = goods = ship = extra = missing_date = missing_cost = 0

    def koc_slot(kid: str, s: dict) -> dict:
        return kocs.setdefault(kid, {"koc_id": kid, "name": s.get("koc_name") or "Chưa liên kết KOC", "username": s.get("username") or "",
                                     "source": s.get("source_type") or "ORGANIC", "agency": s.get("agency_name") or "", "owner": s.get("owner") or "",
                                     "orders": 0, "units": 0, "goods_cost": 0, "ship_cost": 0, "extra_cost": 0, "fee": 0, "total": 0})

    for s in counted:
        g, n, sh, ex = goods_cost(s), units_of(s), int(s.get("ship_cost") or 0), extra_cost(s)
        units, goods, ship, extra = units + n, goods + g, ship + sh, extra + ex
        if s.get("booking_id"):
            linked.add(s["booking_id"])
        if any(i.get("unit_cost") is None for i in s.get("items") or []):
            missing_cost += 1
        k = koc_slot(s.get("koc_id") or "", s)
        for key, val in (("orders", 1), ("units", n), ("goods_cost", g), ("ship_cost", sh), ("extra_cost", ex), ("total", g + sh + ex)):
            k[key] += val
        city = s.get("city") or "Chưa có tỉnh/thành"
        cities[city] = cities.get(city, 0) + 1
        day = s.get(field)
        if day:
            d = days.setdefault(day, {"day": day, "orders": 0, "units": 0, "goods_cost": 0, "ship_cost": 0, "total": 0})
            for key, val in (("orders", 1), ("units", n), ("goods_cost", g), ("ship_cost", sh), ("total", g + sh + ex)):
                d[key] += val
        else:
            missing_date += 1
        seen: set[str] = set()
        for i in s.get("items") or []:
            code, qty = sku_of(i), int(i.get("qty") or 0)
            v = skus.setdefault(code, {"sku": code, "qty": 0, "cost": 0, "orders": 0})
            v["qty"] += qty
            v["cost"] += qty * int(i.get("unit_cost") or 0)
            if code not in seen:
                v["orders"] += 1
                seen.add(code)

    include_all = not (d_from or d_to) and not any(filters.get(k) for k in FILTER_KEYS) and not search.strip()
    booking_fee = agency_fee = unlinked = unlinked_n = unallocated = 0
    for bid, b in bookings.items():
        if b.get("status") == "cancelled":
            continue
        cost = int(b.get("fee") or 0) + int(b.get("agency_fee") or 0)
        if not include_all and bid not in linked:
            if cost:
                unlinked, unlinked_n = unlinked + cost, unlinked_n + 1
            continue
        booking_fee += int(b.get("fee") or 0)
        agency_fee += int(b.get("agency_fee") or 0)
        if bid in linked and b.get("koc_id") in kocs:
            kocs[b["koc_id"]]["fee"] += cost
            kocs[b["koc_id"]]["total"] += cost
        else:
            unallocated += cost
    total = goods + ship + extra + booking_fee + agency_fee
    return {
        "rows": rows, "excluded_cancelled": len(rows) - len(counted), "excluded_no_date": excluded_no_date, "missing_date": missing_date,
        "missing_cost_orders": missing_cost, "fee_mode": "all-bookings" if include_all else "linked-only",
        "unlinked_fee": unlinked, "unlinked_bookings": unlinked_n, "unallocated_fee": unallocated,
        "kpis": {"total": total, "goods_cost": goods, "ship_cost": ship, "extra_cost": extra, "booking_fee": booking_fee, "agency_fee": agency_fee,
                 "units": units, "orders": len(counted), "kocs": len(kocs),
                 "avg_per_order": total // len(counted) if counted else 0, "avg_per_koc": total // len(kocs) if kocs else 0},
        "kocs": sorted(kocs.values(), key=lambda k: (-k["total"], -k["units"], k["name"])),
        "skus": sorted(skus.values(), key=lambda v: (-v["qty"], v["sku"])),
        "timeline": [days[d] for d in sorted(days)],
        "cities": [{"name": k, "count": v} for k, v in sorted(cities.items(), key=lambda kv: (-kv[1], kv[0]))],
    }


def group_timeline(timeline: list[dict], grouping: str = "auto") -> tuple[str, list[dict]]:
    """auto: more than 200 days of span -> month, more than 55 -> week (Monday), else day."""
    if not timeline:
        return "day", []
    if grouping not in ("day", "week", "month"):
        span = (date.fromisoformat(timeline[-1]["day"]) - date.fromisoformat(timeline[0]["day"])).days
        grouping = "month" if span > 200 else "week" if span > 55 else "day"
    out: dict[str, dict] = {}
    for row in timeline:
        d = date.fromisoformat(row["day"])
        key = row["day"][:7] if grouping == "month" else (d - timedelta(days=d.weekday())).isoformat() if grouping == "week" else row["day"]
        slot = out.setdefault(key, {"key": key, "orders": 0, "units": 0, "goods_cost": 0, "ship_cost": 0, "total": 0})
        for k in ("orders", "units", "goods_cost", "ship_cost", "total"):
            slot[k] += row[k]
    return grouping, [out[k] for k in sorted(out)]


# ------------------------------------------------------------------ product family -> SKU matrix
LIFECYCLES = ("Mở bán", "Tăng trưởng", "Duy trì/giảm sút", "Xả kho")
MATRIX_LIMIT = 200
PRODUCT_CODE_RE = re.compile(r"[A-Z0-9][A-Z0-9._-]{1,39}")
SKU_CODE_RE = re.compile(r"[A-Z0-9][A-Z0-9._-]{1,59}")  # the same limit as Master Data SKU codes (60)


def color_code(label: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", strip_accents(label).upper())[:16]


def build_matrix(product_code: str, colors: str, sizes: str, existing: Iterable[str] = ()) -> list[dict]:
    """colors: 'Đen:DEN, Trắng' (comma / newline); sizes: 'S, M L'. SKU = CODE-COLOURCODE-SIZE. Existing SKUs are skipped.
    Raises ValueError with a Vietnamese message."""
    code = str(product_code or "").strip().upper()
    if not PRODUCT_CODE_RE.fullmatch(code):
        raise ValueError("Mã sản phẩm cha: 2–40 ký tự A–Z, 0–9, dấu . _ -")
    color_list = []
    for token in re.split(r"[,;\n]+", colors or ""):
        parts = [p.strip() for p in re.split(r"[|:]", token.strip())]
        if parts[0]:
            color_list.append((parts[0], color_code(parts[1] if len(parts) > 1 and parts[1] else parts[0])))
    size_list = list(dict.fromkeys(s.strip().upper() for s in re.split(r"[,;\s]+", sizes or "") if s.strip()))
    if not color_list or not size_list:
        raise ValueError("Nhập ít nhất một màu và một size để tạo ma trận.")
    if any(not c for _, c in color_list):
        raise ValueError("Mã màu không hợp lệ.")
    if len(color_list) * len(size_list) > MATRIX_LIMIT:
        raise ValueError(f"Một lần tạo tối đa {MATRIX_LIMIT} tổ hợp màu × size.")
    seen = {str(s).upper() for s in existing}
    out = []
    for label, ccode in color_list:
        for size in size_list:
            sku = f"{code}-{ccode}-{color_code(size) or size}"
            if sku not in seen:
                seen.add(sku)
                out.append({"sku_code": sku, "color": label, "size": size})
    return out
