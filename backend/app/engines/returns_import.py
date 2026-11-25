"""Pure parsing of return / cancel files with flexible Vietnamese or English headers."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .common import norm, parse_num, to_iso_date

# normalised header aliases per logical field (exact match first, then "header contains alias")
ALIASES: dict[str, tuple[str, ...]] = {
    "tracking": ("MA VAN DON", "VAN DON", "TRACKING", "TRACKING NUMBER", "TRACKING CODE", "TRACKING ID", "MA VD", "MVD", "SO VAN DON", "WAYBILL"),
    "order": ("MA DON HANG", "MA DON", "SO DON HANG", "ORDER ID", "ORDER NUMBER", "ORDER NO", "ID DON HANG", "ORDER", "DON HANG"),
    "channel": ("KENH", "KENH BAN", "SAN TMDT", "NEN TANG", "SAN", "CHANNEL", "PLATFORM"),
    "reason": ("LY DO HOAN", "LY DO HUY", "LY DO TRA HANG", "LY DO", "REASON"),
    "product": ("MA SAN PHAM", "MA SKU", "SKU", "MA SP", "MA HANG", "SAN PHAM", "TEN SAN PHAM", "PRODUCT", "PRODUCT CODE", "ITEM"),
    "variation": ("PHAN LOAI HANG", "TEN PHAN LOAI HANG", "PHAN LOAI", "BIEN THE", "VARIATION", "SIZE", "MAU SIZE"),
    "qty": ("SO LUONG HOAN", "SO LUONG", "SL", "QTY", "QUANTITY"),
    "date": ("NGAY HOAN", "NGAY HUY", "NGAY TRA", "NGAY TAO", "NGAY DAT HANG", "NGAY", "DATE"),
    "carrier": ("DON VI VAN CHUYEN", "DVVC", "VAN CHUYEN", "CARRIER", "SHIPPING CARRIER"),
}
_MIN_FIELDS_FOR_HEADER = 2


def map_headers(headers: list[Any]) -> dict[str, int]:
    """field -> column index. Exact normalised match wins over a substring match; a column is used by one field only."""
    hs = [norm(h) for h in headers]
    used: set[int] = set()
    out: dict[str, int] = {}
    for field in ("tracking", "order", "product", "variation", "qty", "date", "carrier", "reason", "channel"):
        pick = None
        for alias in ALIASES[field]:
            for i, h in enumerate(hs):
                if i not in used and h and h == alias:
                    pick = i
                    break
            if pick is not None:
                break
        if pick is None:
            for alias in ALIASES[field]:
                if len(alias) < 4:
                    continue
                for i, h in enumerate(hs):
                    if i not in used and h and alias in h:
                        pick = i
                        break
                if pick is not None:
                    break
        if pick is not None:
            out[field] = pick
            used.add(pick)
    return out


def find_header_row(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    """First row (of the first 30) that maps a tracking or order column plus at least one more field."""
    for i, r in enumerate(rows[:30]):
        mp = map_headers(list(r))
        if ("tracking" in mp or "order" in mp) and len(mp) >= _MIN_FIELDS_FOR_HEADER:
            return i, mp
    return -1, {}


def normalize_channel(raw: Any) -> str:
    n = norm(raw)
    if not n:
        return ""
    if "TIKTOK" in n or n in ("TTS", "TIK TOK"):
        return "tiktok"
    if "SHOPEE" in n or n in ("SPX",):
        return "shopee"
    if "LAZADA" in n:
        return "lazada"
    if n in ("BAN LE", "RETAIL"):
        return "retail"
    if n in ("SI", "BAN SI", "WHOLESALE"):
        return "wholesale"
    return re.sub(r"[^a-z0-9]+", "-", str(raw).strip().lower()).strip("-")[:20] or "other"


def clean_code(raw: Any) -> str:
    """Tracking / order codes come as text or as Excel numbers (123.0): normalise to a plain upper-case string."""
    if raw is None:
        return ""
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return re.sub(r"\s+", "", str(raw)).upper()


def parse_rows(rows: list[list[Any]], *, default_channel: str = "", today: date | None = None) -> dict:
    """Parse a sheet into case groups.

    Returns {"header_row", "columns", "groups": [...], "errors": [...], "rows": n, "duplicate_rows": n, "missing": [..fields..]}.
    A group is one case: {"key", "tracking_code", "order_number", "order_channel", "carrier", "return_date", "reason_text", "items": [...]}.
    """
    today = today or date.today()
    hi, mp = find_header_row(rows)
    if hi < 0:
        return {"header_row": -1, "columns": {}, "groups": [], "errors": [], "rows": 0, "duplicate_rows": 0,
                "missing": ["tracking|order"], "fatal": "Không tìm thấy dòng tiêu đề có cột Mã vận đơn hoặc Mã đơn hàng."}
    groups: dict[str, dict] = {}
    errors: list[dict] = []
    seen: set[tuple] = set()
    dup = 0
    n = 0
    for ridx, r in enumerate(rows[hi + 1:], start=hi + 2):
        if not any(v is not None and str(v).strip() != "" for v in r):
            continue
        n += 1

        def cell(field: str) -> Any:
            i = mp.get(field)
            return r[i] if i is not None and i < len(r) else None

        tracking = clean_code(cell("tracking"))
        order = clean_code(cell("order"))
        if not tracking and not order:
            errors.append({"row": ridx, "message": "Thiếu cả mã vận đơn và mã đơn hàng."})
            continue
        qty_raw = cell("qty")
        if qty_raw in (None, ""):
            qty = 1
        else:
            q = parse_num(qty_raw)
            if q != int(q) or q <= 0:
                errors.append({"row": ridx, "message": f"Số lượng không hợp lệ: {qty_raw}."})
                continue
            qty = int(q)
        dt_raw = cell("date")
        dt = to_iso_date(dt_raw) if dt_raw not in (None, "") else ""
        if dt_raw not in (None, "") and not dt:
            errors.append({"row": ridx, "message": f"Ngày không hợp lệ: {dt_raw}."})
            continue
        channel = normalize_channel(cell("channel")) or default_channel
        code = re.sub(r"\s+", " ", str(cell("product") or "").strip()).upper()
        variation = re.sub(r"\s+", " ", str(cell("variation") or "").strip())
        key = f"T:{tracking}" if tracking else f"O:{channel}:{order}"
        g = groups.setdefault(key, {"key": key, "tracking_code": tracking, "order_number": order, "order_channel": channel,
                                    "carrier": "", "return_date": dt or today.isoformat(), "reason_text": "", "items": []})
        if order and not g["order_number"]:
            g["order_number"] = order
        if channel and not g["order_channel"]:
            g["order_channel"] = channel
        carrier = str(cell("carrier") or "").strip()
        if carrier and not g["carrier"]:
            g["carrier"] = carrier
        reason = str(cell("reason") or "").strip()
        if reason and not g["reason_text"]:
            g["reason_text"] = reason
        if dt and g["return_date"] > dt:
            g["return_date"] = dt
        if code:
            ik = (key, code, norm(variation))
            if ik in seen:
                dup += 1
                continue
            seen.add(ik)
            g["items"].append({"product_code": code, "variation": variation, "qty": qty})
        elif not g["items"]:
            pass  # a line without a product is allowed: the case is created without items, filled at the bench
    return {"header_row": hi, "columns": mp, "groups": list(groups.values()), "errors": errors, "rows": n, "duplicate_rows": dup,
            "missing": [f for f in ("product", "qty") if f not in mp], "fatal": ""}
