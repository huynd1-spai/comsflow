"""Pure rules of the TikTok Shop Creator List (affiliate) report: 22-column parser and GMV classification. No DB, no I/O.

This GMV is what a creator sold for ONE shop in ONE report period. It is never summed across two batches and never mixed with the
manually entered 30-day whole-channel numbers. GMV is not profit or net revenue.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable

from .common import js_round, norm
from .marketing_koc import extract_username

MAX_ROWS = 100_000
MAX_VALUE = 9_007_199_254_740_991
# (key, TikTok header, kind)
COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("username", "Tên nhà sáng tạo", "text"),
    ("gmv", "GMV nhờ nhà sáng tạo", "money"),
    ("live_gmv", "GMV nhờ buổi LIVE của nhà sáng tạo", "money"),
    ("video_gmv", "GMV đến từ video liên kết", "money"),
    ("refund", "Hoàn tiền", "money"),
    ("orders", "Đơn hàng đã ghi nhận", "count"),
    ("units", "Số món bán ra nhờ nhà sáng tạo", "count"),
    ("refunded_units", "Số món đã hoàn tiền", "count"),
    ("aov", "AOV", "money"),
    ("card_gmv", "GMV nhờ thẻ sản phẩm liên kết", "money"),
    ("ctor", "CTOR", "ratio"),
    ("live_count", "Buổi LIVE", "count"),
    ("video_count", "Video", "count"),
    ("sample_content_count", "Tổng nội dung có hàng mẫu", "count"),
    ("platform_samples", "Hàng mẫu đã vận chuyển", "count"),
    ("showcase_products", "Sản phẩm đã thêm vào trang trưng bày", "count"),
    ("ctr", "CTR", "ratio"),
    ("impressions", "Lượt hiển thị sản phẩm", "count"),
    ("video_views", "Lượt xem video", "count"),
    ("customers", "Khách hàng", "count"),
    ("distinct_products", "Sản phẩm bán ra", "count"),
    ("commission", "Hoa hồng ước tính", "money"),
)
KEYS = tuple(k for k, _, _ in COLUMNS)
LABEL = {k: lbl for k, lbl, _ in COLUMNS}
REQUIRED = ("username", "gmv", "orders")
TOTAL_KEYS = ("gmv", "live_gmv", "video_gmv", "card_gmv", "orders", "units", "commission", "refund")
GROUP_METRICS = ("gmv", "live_gmv", "video_gmv", "card_gmv", "orders", "units", "commission")

MODES = ("historical", "current", "attribution")
MODE_LABEL = {"historical": "Theo booking trong kỳ", "current": "Theo phân loại hiện tại", "attribution": "Theo attribution đã duyệt"}
GROUPS = ("SHOP", "AGENCY", "UNALLOCATED", "ORGANIC")
GROUP_LABEL = {"SHOP": "Shop booking", "AGENCY": "Agency booking", "UNALLOCATED": "Chưa phân bổ", "ORGANIC": "Organic / Chưa khớp"}


# ------------------------------------------------------------------ cells
_BLANK = ("", "-", "--", "—", "–", "N/A", "n/a")


def parse_amount(v: Any) -> int:
    """VND / count cell -> int. Blank = 0, '(1.250₫)' is negative. Grouped thousands are removed; a trailing group of 1-2 digits
    is a decimal part and is rounded (the reference stripped every separator, which inflates decimals). Raises ValueError."""
    if v is None:
        return 0
    if isinstance(v, bool):
        raise ValueError(f"Không thể đọc số: {v}")
    if isinstance(v, (int, float)):
        d = Decimal(str(v))
    else:
        s = re.sub(r"(?i)vnđ|vnd|₫|đ", "", str(v)).replace(" ", "")
        s = re.sub(r"\s", "", s)
        if s in _BLANK:
            return 0
        neg = False
        if s.startswith("(") and s.endswith(")"):
            neg, s = True, s[1:-1]
        if s[:1] in ("-", "+"):
            neg, s = neg or s[0] == "-", s[1:]
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s) and len(set(re.findall(r"[.,]", s))) == 1:
            s = re.sub(r"[.,]", "", s)
        elif m := re.fullmatch(r"(\d{1,3}(?:([.,])\d{3})*|\d+)([.,])(\d{1,2})", s):
            if m[2] and m[2] == m[3]:
                raise ValueError(f"Không thể đọc số: {v}")
            s = f"{re.sub(r'[.,]', '', m[1])}.{m[4]}"
        elif not re.fullmatch(r"\d+", s):
            raise ValueError(f"Không thể đọc số: {v}")
        d = -Decimal(s) if neg else Decimal(s)
    if not d.is_finite() or abs(d) > MAX_VALUE:
        raise ValueError(f"Số không hợp lệ: {v}")
    return int(d.to_integral_value(rounding=ROUND_HALF_UP))


def parse_ratio(v: Any) -> float:
    """'4.34%' / '2,5%' -> 0.0434 / 0.025; a plain number is already a ratio. Blank = 0."""
    if v is None:
        return 0.0
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = re.sub(r"\s", "", str(v)).replace(",", ".")
    if s in _BLANK:
        return 0.0
    try:
        n = Decimal(s.rstrip("%"))
    except InvalidOperation:
        raise ValueError(f"Tỷ lệ không hợp lệ: {v}") from None
    if not n.is_finite() or abs(n) > 1_000_000:
        raise ValueError(f"Tỷ lệ không hợp lệ: {v}")
    return float(n / 100 if s.endswith("%") else n)


# ------------------------------------------------------------------ sheet
def header_key(h: Any) -> str:
    return re.sub(r"\s+", " ", norm(h)).strip()


def find_header_row(rows: list[list[Any]]) -> int:
    """First row (top 30) holding the creator-name header; otherwise row 0 so that the user can map columns by hand."""
    want = header_key(LABEL["username"])
    for i, r in enumerate(rows[:30]):
        if any(header_key(c) == want for c in r):
            return i
    return 0


def default_mapping(headers: list[Any]) -> dict[str, int]:
    keys = [header_key(h) for h in headers]
    return {k: (keys.index(header_key(lbl)) if header_key(lbl) in keys else -1) for k, lbl, _ in COLUMNS}


def mapping_errors(mapping: dict[str, int], width: int) -> list[str]:
    errs = [f"Thiếu mapping cột bắt buộc: {LABEL[k]}." for k in REQUIRED if mapping.get(k, -1) < 0]
    used = [i for i in mapping.values() if i >= 0]
    if len(used) != len(set(used)):
        errs.append("Một cột trong file đang được gán cho nhiều chỉ số.")
    if any(i >= width for i in used):
        errs.append("Mapping trỏ tới cột không có trong file.")
    return errs


def is_description_row(row: list[Any], mapping: dict[str, int]) -> bool:
    """TikTok's export explains every metric in the row under the header."""
    def cell(k: str) -> str:
        i = mapping.get(k, -1)
        return str(row[i] if 0 <= i < len(row) and row[i] is not None else "").strip()

    if re.match(r"(?i)^(chú thích|mô tả|description|giải thích)", cell("username")):
        return True
    gmv = re.sub(r"(?i)vnd", "", cell("gmv"))
    return bool(re.search(r"[^\W\d_]{4,}", gmv))


def dates_from_filename(name: str) -> tuple[str, str] | None:
    """'..._20261016-20261016.xlsx' -> ISO start / end suggestion (the user must confirm it)."""
    found = re.findall(r"(?<!\d)(20\d{6})(?!\d)", name or "")
    if not found:
        return None
    try:
        a, b = (date(int(x[:4]), int(x[4:6]), int(x[6:8])).isoformat() for x in (found[0], found[1] if len(found) > 1 else found[0]))
    except ValueError:
        return None
    return a, b


def parse_sheet(rows: list[list[Any]], mapping: dict[str, int] | None = None, max_errors: int = 100) -> dict:
    """-> {header_row, headers, mapping, description_rows, records, errors, errors_total}. Any error blocks the import."""
    if not rows:
        return {"header_row": 0, "headers": [], "mapping": {}, "description_rows": 0, "records": [], "errors": [{"row": 0, "message": "File không có dữ liệu."}], "errors_total": 1}
    hi = find_header_row(rows)
    headers = [str(h).strip() if h is not None else "" for h in rows[hi]]
    mp = default_mapping(headers)
    if mapping:
        mp.update({k: int(v) for k, v in mapping.items() if k in mp})
    out: dict[str, Any] = {"header_row": hi + 1, "headers": headers, "mapping": mp, "description_rows": 0, "records": [], "errors": [], "errors_total": 0}
    errors: list[dict] = []
    structural = mapping_errors(mp, len(headers))
    if structural:
        out["errors"] = [{"row": hi + 1, "message": m} for m in structural]
        out["errors_total"] = len(structural)
        return out
    body = rows[hi + 1:]
    if len(body) > MAX_ROWS + 1:
        out["errors"], out["errors_total"] = [{"row": 0, "message": f"File vượt {MAX_ROWS:,} dòng dữ liệu.".replace(",", ".")}], 1
        return out
    seen: dict[str, int] = {}
    total = 0
    cols = [(k, mp[k], kind) for k, _, kind in COLUMNS]
    for offset, r in enumerate(body):
        line = hi + 2 + offset
        if not any(c is not None and str(c).strip() for c in r):
            continue
        if offset == 0 and is_description_row(r, mp):
            out["description_rows"] = 1
            continue
        rec: dict[str, Any] = {"row_no": line}
        row_errs: list[str] = []
        for key, i, kind in cols:
            v = r[i] if 0 <= i < len(r) else None
            if kind == "text":
                rec["username"] = str(v if v is not None else "").strip()
                continue
            try:
                rec[key] = parse_ratio(v) if kind == "ratio" else parse_amount(v)
            except ValueError as e:
                row_errs.append(f"{LABEL[key]}: {e}")
        rec["username_norm"] = extract_username(rec["username"])
        if not rec["username_norm"] or len(rec["username_norm"]) > 150:
            row_errs.append("Thiếu username hoặc username chứa khoảng trắng / quá dài.")
        elif rec["username_norm"] in seen:
            row_errs.append(f"Username {rec['username_norm']} xuất hiện nhiều lần trong file (dòng {seen[rec['username_norm']]}); phải kiểm tra trước khi nhập.")
        else:
            seen[rec["username_norm"]] = line
        if row_errs:
            total += 1
            if len(errors) < max_errors:
                errors.append({"row": line, "message": "; ".join(row_errs)})
            continue
        rec["raw"] = {h: ("" if i >= len(r) or r[i] is None else str(r[i])) for i, h in enumerate(headers) if h}
        out["records"].append(rec)
    if not out["records"] and not total:
        total, errors = 1, [{"row": 0, "message": "File không có dòng dữ liệu nào."}]
    out["errors"], out["errors_total"] = errors, total
    return out


def totals_of(records: Iterable[dict]) -> dict:
    t = {k: 0 for k in TOTAL_KEYS}
    positive = n = 0
    for r in records:
        n += 1
        positive += 1 if r["gmv"] > 0 else 0
        for k in TOTAL_KEYS:
            t[k] += r[k]
    return {**t, "rows": n, "positive": positive}


# ------------------------------------------------------------------ matching & classification
@dataclass(frozen=True)
class BookingPeriod:
    koc: str
    booking_type: str  # SHOP | AGENCY
    start: date | None
    end: date | None
    status: str
    attribution_approved: bool = False


def overlaps(start: date | None, end: date | None, period: tuple[date, date]) -> bool:
    """A missing date is open-ended (reference rule)."""
    return (start is None or start <= period[1]) and (end is None or end >= period[0])


class Classifier:
    """aliases: username -> set of KOC ids; decisions: (username, shop_key or '*') -> KOC id or None (explicitly not ours);
    sources: KOC id -> current profile source type. Cancelled bookings are ignored everywhere."""

    def __init__(self, aliases: dict[str, set[str]], decisions: dict[tuple[str, str], str | None], bookings: Iterable[BookingPeriod],
                 sources: dict[str, str]):
        self.aliases, self.decisions, self.sources = aliases, decisions, sources
        self.bookings: dict[str, list[BookingPeriod]] = {}
        for b in bookings:
            if b.status != "cancelled":
                self.bookings.setdefault(b.koc, []).append(b)

    def match(self, username: str, shop_key: str) -> tuple[str | None, str]:
        """A manual decision (shop-specific first, then '*') wins; otherwise the username must point to exactly one KOC."""
        for key in ((username, shop_key), (username, "*")):
            if key in self.decisions:
                koc = self.decisions[key]
                return koc, "manual" if koc else "manual-unmatched"
        found = self.aliases.get(username) or set()
        if len(found) == 1:
            return next(iter(found)), "auto"
        return None, "ambiguous" if found else "not-matched"

    def classify(self, username: str, shop_key: str, period: tuple[date, date], mode: str = "historical") -> tuple[str | None, str, str]:
        """-> (koc id, group, reason)."""
        koc, why = self.match(username, shop_key)
        if not koc:
            return None, "ORGANIC", why
        if mode == "current":
            return koc, self.sources.get(koc) or "ORGANIC", "current"
        selected = [b for b in self.bookings.get(koc, []) if overlaps(b.start, b.end, period)]
        if mode == "attribution":
            if len(selected) == 1 and selected[0].attribution_approved:
                return koc, selected[0].booking_type, "approved-booking"
            return koc, "UNALLOCATED", "no-approved-single-booking"
        types = {b.booking_type for b in selected}
        if len(types) == 1:
            return koc, types.pop(), "historical"
        return koc, "UNALLOCATED", "overlapping-booking" if types else "no-booking-in-period"


def ratios(gmv: int, cost: int) -> dict:
    """GMV / cost (2 decimals) and cost per 1.000 đ GMV (floor). None when the denominator is zero."""
    return {"gmv_per_cost": js_round(gmv / cost * 100) / 100 if cost > 0 else None,
            "cost_per_1000_gmv": cost * 1000 // gmv if gmv > 0 else None}
