"""Pure business rules of the Marketing / KOC module (no DB, no I/O): state machines, money maths, ratios, budget allocation.

Definitions (all VND are integers):
  commission_due = round(gmv of VERIFIED content x commission_percent / 100), never negative
  total_due      = fixed_fee + commission_due + bonus        (bonus = agreed bonus payments that are not cancelled; 0 when none)
  paid           = sum(paid fee / commission / bonus) - sum(paid refund)
  outstanding    = total_due - paid                          (negative = over-payment)
Performance (only posted / verified content, numbers come from manual entry or imported files):
  ROI = gmv / spend, CPO = spend / orders, engagement = (likes + comments + shares) / views;  a zero denominator gives ``None``.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any, Iterable

from .common import js_round

MAX_MONEY = 10_000_000_000_000  # 10 trillion VND, a sanity ceiling
MAX_COUNT = 10_000_000_000_000

# ---------------------------------------------------------------- campaigns
CAMPAIGN_STATUSES = ("draft", "active", "closed")
CAMPAIGN_TRANSITIONS: dict[str, tuple[str, ...]] = {"draft": ("active", "closed"), "active": ("closed",), "closed": ()}
CAMPAIGN_EDITABLE = ("draft", "active")
CAMPAIGN_LABEL = {"draft": "Nháp", "active": "Đang chạy", "closed": "Đã đóng"}

# ---------------------------------------------------------------- bookings
# Reference flow: Chờ xác nhận / Đã xác nhận / Đang triển khai / Hoàn thành / Đã hủy, changed FREELY (no preconditions).
# "settled" (Đã tất toán) is the optional payments extra; only entering it has conditions (nothing owed).
BOOKING_STATUSES = ("draft", "confirmed", "in_progress", "delivered", "settled", "cancelled")
BOOKING_TRANSITIONS: dict[str, tuple[str, ...]] = {a: tuple(b for b in BOOKING_STATUSES if b != a) for a in BOOKING_STATUSES}
BOOKING_LIVE = ("confirmed", "in_progress", "delivered")  # money may move
BOOKING_OPEN = ("draft", "confirmed", "in_progress", "delivered")
BOOKING_LABEL = {"draft": "Chờ xác nhận", "confirmed": "Đã xác nhận", "in_progress": "Đang triển khai", "delivered": "Hoàn thành",
                 "settled": "Đã tất toán", "cancelled": "Đã hủy"}
BOOKING_TYPES = ("SHOP", "AGENCY")
NO_CAMPAIGN_CODE = "~NONE"  # hidden placeholder row: a booking needs no campaign ("~" cannot be typed as a campaign code)

# ---------------------------------------------------------------- content
CONTENT_TYPES = ("video", "live", "followup")
CONTENT_STATUSES = ("planned", "posted", "verified")
CONTENT_TRANSITIONS: dict[str, tuple[str, ...]] = {"planned": ("posted",), "posted": ("verified", "planned"), "verified": ("posted",)}
CONTENT_TYPE_LABEL = {"video": "Video", "live": "LIVE", "followup": "Follow-up"}
CONTENT_LABEL = {"planned": "Dự kiến", "posted": "Đã đăng", "verified": "Đã xác minh"}
DELIVERABLE_KEY = {"video": "videos", "live": "lives", "followup": "followups"}
COUNTED_CONTENT = ("posted", "verified")  # statuses that count towards performance numbers

# ---------------------------------------------------------------- payments
PAY_KINDS = ("fee", "commission", "bonus", "refund")
PAY_STATUSES = ("pending", "paid", "cancelled")
PAY_KIND_LABEL = {"fee": "Phí cố định", "commission": "Hoa hồng", "bonus": "Thưởng", "refund": "Hoàn lại"}


def can_transition(table: dict[str, tuple[str, ...]], src: str, dst: str) -> bool:
    return dst in table.get(src, ())


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# ================================================================== money
def commission_due(verified_gmv: int, percent: float) -> int:
    """Commission on the GMV of verified content only; never negative."""
    if verified_gmv <= 0 or percent <= 0:
        return 0
    return max(0, js_round(verified_gmv * float(percent) / 100))


def booking_money(fixed_fee: int, percent: float, verified_gmv: int, paid_by_kind: dict[str, int] | None = None, bonus_agreed: int = 0) -> dict:
    """Due / paid / outstanding of one booking. ``paid_by_kind`` holds the sums of PAID payments per kind (positive numbers)."""
    p = paid_by_kind or {}
    comm = commission_due(verified_gmv, percent)
    total_due = int(fixed_fee or 0) + comm + int(bonus_agreed or 0)
    paid = int(p.get("fee", 0)) + int(p.get("commission", 0)) + int(p.get("bonus", 0)) - int(p.get("refund", 0))
    outstanding = total_due - paid
    return {"fixed_fee": int(fixed_fee or 0), "commission_percent": float(percent or 0), "verified_gmv": int(verified_gmv or 0),
            "commission_due": comm, "bonus": int(bonus_agreed or 0), "total_due": total_due, "paid": paid, "outstanding": outstanding,
            "overpaid": max(0, -outstanding)}


def net_paid(paid_by_kind: dict[str, int]) -> int:
    return int(paid_by_kind.get("fee", 0)) + int(paid_by_kind.get("commission", 0)) + int(paid_by_kind.get("bonus", 0)) - int(paid_by_kind.get("refund", 0))


def is_overdue(due: date | None, status: str, today: date) -> bool:
    return status == "pending" and due is not None and due < today


# ================================================================== ratios
def ratio(num: float, den: float, digits: int = 4) -> float | None:
    if not den:
        return None
    return round(num / den, digits)


def perf_metrics(spend: int, gmv: int, orders: int, views: int, likes: int, comments: int, shares: int) -> dict:
    """ROI / CPO / engagement with zero-division guards (None = cannot be computed)."""
    cpo = (spend / orders) if orders else None
    return {"spend": int(spend), "gmv": int(gmv), "orders": int(orders), "views": int(views), "likes": int(likes), "comments": int(comments),
            "shares": int(shares), "roi": ratio(gmv, spend), "cpo": js_round(cpo) if cpo is not None and spend > 0 else None,
            "engagement": ratio(likes + comments + shares, views)}


# ================================================================== validation
def validate_campaign(d: dict) -> list[str]:
    errs: list[str] = []
    if not str(d.get("code") or "").strip():
        errs.append("Thiếu mã chiến dịch.")
    if not str(d.get("name") or "").strip():
        errs.append("Thiếu tên chiến dịch.")
    s, e = d.get("start_date"), d.get("end_date")
    if not s or not e:
        errs.append("Cần ngày bắt đầu và kết thúc.")
    elif s > e:
        errs.append("Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.")
    elif (date.fromisoformat(e) - date.fromisoformat(s)).days > 800:
        errs.append("Chiến dịch dài tối đa 800 ngày.")
    b = d.get("budget")
    if not _is_int(b) or b < 0 or b > MAX_MONEY:
        errs.append("Ngân sách phải là số nguyên VND không âm.")
    pcs = d.get("product_codes") or []
    if len(pcs) > 100:
        errs.append("Tối đa 100 mã sản phẩm cho một chiến dịch.")
    return errs


def validate_booking(d: dict) -> list[str]:
    """Basic data checks only: a booking can be saved and moved between statuses without deliverables, due date or campaign."""
    errs: list[str] = []
    fee = d.get("fixed_fee")
    if not _is_int(fee) or fee < 0 or fee > MAX_MONEY:
        errs.append("Phí booking phải là số nguyên VND không âm.")
    agency_fee = d.get("agency_fee", 0)
    if not _is_int(agency_fee) or agency_fee < 0 or agency_fee > MAX_MONEY:
        errs.append("Phí Agency phải là số nguyên VND không âm.")
    booking_type = d.get("booking_type") or ("AGENCY" if d.get("has_agency") else "SHOP")
    if booking_type not in BOOKING_TYPES:
        errs.append("Booking phải thuộc Shop hoặc Agency.")
    elif booking_type == "AGENCY" and not d.get("has_agency"):
        errs.append("Agency booking cần chọn Agency.")
    elif booking_type == "SHOP" and d.get("has_agency"):
        errs.append("Shop booking không gắn Agency; hãy chọn loại Agency booking.")
    if agency_fee and booking_type == "SHOP":
        errs.append("Shop booking không có phí Agency.")
    pct = d.get("commission_percent")
    try:
        ok = pct is not None and 0 <= float(pct) <= 100
    except (TypeError, ValueError):
        ok = False
    if not ok:
        errs.append("Hoa hồng % phải trong khoảng 0..100.")
    dl = d.get("deliverables") or {}
    for k, label in (("videos", "video"), ("lives", "LIVE"), ("followups", "follow-up")):
        v = dl.get(k, 0)
        if not _is_int(v) or v < 0 or v > 1000:
            errs.append(f"Số {label} cam kết phải là số nguyên 0..1000.")
    if not d.get("booked_at"):
        errs.append("Thiếu ngày booking.")
    elif d.get("due_date") and d["due_date"] < d["booked_at"]:
        errs.append("Hạn giao phải sau hoặc bằng ngày booking.")
    if d.get("start_date") and d.get("end_date") and d["end_date"] < d["start_date"]:
        errs.append("Ngày kết thúc booking phải sau hoặc bằng ngày bắt đầu.")
    return errs


def validate_content(d: dict, status: str | None = None) -> list[str]:
    errs: list[str] = []
    status = status or d.get("status") or "planned"
    if d.get("type") not in CONTENT_TYPES:
        errs.append("Loại nội dung phải là video, LIVE hoặc follow-up.")
    if status not in CONTENT_STATUSES:
        errs.append("Trạng thái nội dung không hợp lệ.")
    for k, label in (("views", "Lượt xem"), ("likes", "Lượt thích"), ("comments", "Bình luận"), ("shares", "Chia sẻ"), ("orders", "Đơn hàng")):
        v = d.get(k, 0)
        if not _is_int(v) or v < 0 or v > MAX_COUNT:
            errs.append(f"{label} phải là số nguyên không âm.")
    g = d.get("gmv", 0)
    if not _is_int(g) or g < 0 or g > MAX_MONEY:
        errs.append("GMV phải là số nguyên VND không âm.")
    if status in COUNTED_CONTENT and not d.get("post_date"):
        errs.append("Nội dung đã đăng / xác minh cần có ngày đăng.")
    if status == "verified" and not any(int(d.get(k) or 0) > 0 for k in ("views", "orders", "gmv", "likes")):
        errs.append("Chỉ xác minh được nội dung có số liệu (lượt xem, đơn hàng hoặc GMV từ file/nhập tay).")
    return errs


def settle_blockers(money: dict, content_status_counts: dict[str, int], pending_payments: int = 0) -> list[str]:
    """A booking may be settled only when nothing is owed, nothing is pending and all content is verified/posted."""
    errs = []
    if money["outstanding"] != 0:
        errs.append(f"Còn chênh lệch thanh toán {money['outstanding']:,} ₫ (phải trả − đã trả phải bằng 0).".replace(",", "."))
    if pending_payments:
        errs.append(f"Còn {pending_payments} khoản thanh toán chưa trả hoặc chưa hủy.")
    planned = int(content_status_counts.get("planned", 0))
    if planned:
        errs.append(f"Còn {planned} nội dung chưa đăng (Dự kiến): hãy cập nhật hoặc xóa.")
    return errs


# ================================================================== budget
def budget_flags(budget: int, committed: int, spent: int) -> dict:
    """Over-budget warning: committed fixed fees (or actual spend) above a set budget. Budget 0 = no budget set."""
    has = budget > 0
    return {"has_budget": has, "remaining": budget - committed if has else None, "used_pct": ratio(max(committed, spent), budget) if has else None,
            "over_committed": has and committed > budget, "over_spent": has and spent > budget, "over_budget": has and (committed > budget or spent > budget)}


def month_keys(d_from: date, d_to: date) -> list[str]:
    out, y, m = [], d_from.year, d_from.month
    while (y, m) <= (d_to.year, d_to.month):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def allocate_budget_by_month(budget: int, start: date, end: date) -> dict[str, int]:
    """Spread a campaign budget over the months it spans, pro rata by days (remainder goes to the last month)."""
    days = (end - start).days + 1
    if days <= 0 or budget <= 0:
        return {}
    out: dict[str, int] = {}
    cur = start
    while cur <= end:
        last = date(cur.year, cur.month, calendar.monthrange(cur.year, cur.month)[1])
        seg_end = min(last, end)
        n = (seg_end - cur).days + 1
        out[f"{cur.year:04d}-{cur.month:02d}"] = (budget * n) // days
        cur = seg_end + timedelta(days=1)
    key = list(out)[-1]
    out[key] += budget - sum(out.values())
    return out


def prev_period(d_from: date, d_to: date) -> tuple[date, date]:
    n = (d_to - d_from).days + 1
    return d_from - timedelta(days=n), d_from - timedelta(days=1)


def safe_csv(v: Any) -> Any:
    """Neutralise spreadsheet formula injection in exported text cells."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def sum_by(rows: Iterable[dict], key: str) -> int:
    return sum(int(r.get(key) or 0) for r in rows)
