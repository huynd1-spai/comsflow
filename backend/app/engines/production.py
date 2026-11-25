"""Production planning rules as pure functions (no DB, no I/O): velocity, cover, reorder point, suggested quantity,
ABC classification, order status machine, receipt tolerance, weighted-average cost and delivery performance.

All "units" are sale units of a product code, the same unit the shared stock ledger and ``units_sold_by_day_code`` use.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------- defaults & constants

DEFAULTS: dict[str, int] = {"lead_time_days": 14, "safety_stock_units": 0, "target_cover_days": 30, "moq": 1, "batch_size": 1}
LIMITS: dict[str, tuple[int, int]] = {
    "lead_time_days": (0, 365), "safety_stock_units": (0, 1_000_000), "target_cover_days": (0, 365),
    "moq": (1, 1_000_000), "batch_size": (1, 1_000_000), "planned_unit_cost": (0, 100_000_000),
}
FIELD_LABEL = {"lead_time_days": "Thời gian sản xuất (ngày)", "safety_stock_units": "Tồn an toàn", "target_cover_days": "Số ngày tồn mục tiêu",
               "moq": "MOQ", "batch_size": "Bội số lô", "planned_unit_cost": "Giá vốn dự kiến"}

# default blend of the three windows (sums to 1)
BLEND = {7: 0.5, 14: 0.3, 30: 0.2}
OVERSTOCK_FACTOR = 2.0  # overstock when days of cover > factor * (lead time + target cover)
DEFAULT_TOLERANCE_PCT = 5.0

STATUSES = ("draft", "issued", "in_production", "partially_received", "received", "closed", "cancelled")
STATUS_LABEL = {"draft": "Nháp", "issued": "Đã phát hành", "in_production": "Đang sản xuất", "partially_received": "Nhận một phần",
                "received": "Đã nhận đủ", "closed": "Đã đóng", "cancelled": "Đã hủy"}
OPEN_STATUSES = ("issued", "in_production", "partially_received")  # goods still expected (counted as "incoming")
RECEIVABLE = OPEN_STATUSES
# transitions a user may request; partially_received / received are only reached by posting receipts
MANUAL_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"issued", "cancelled"},
    "issued": {"in_production", "cancelled"},
    "in_production": {"cancelled"},
    "partially_received": {"closed"},
    "received": {"closed"},
    "closed": set(),
    "cancelled": set(),
}
FORECAST_STATUS_LABEL = {"ok": "Ổn định", "low": "Sắp hết", "stockout-risk": "Nguy cơ hết hàng", "overstock": "Tồn dư"}


def can_transition(cur: str, new: str) -> bool:
    return new in MANUAL_TRANSITIONS.get(cur, set())


def fmt1(x: float | None) -> str:
    """Vietnamese decimal comma with one digit, used in explanations."""
    return "—" if x is None else f"{x:.1f}".replace(".", ",")


# ---------------------------------------------------------------- velocity & trend

def _iso(d: date) -> str:
    return d.isoformat()


def window_units(daily: dict[str, int], as_of: date, days: int) -> int:
    """Units sold in the ``days`` days ending on ``as_of`` (inclusive)."""
    return sum(int(daily.get(_iso(as_of - timedelta(days=k)), 0)) for k in range(days))


def window_velocity(daily: dict[str, int], as_of: date, days: int) -> float:
    return window_units(daily, as_of, days) / days


def blended_velocity(v7: float, v14: float, v30: float) -> float:
    return BLEND[7] * v7 + BLEND[14] * v14 + BLEND[30] * v30


def pick_velocity(v7: float, v14: float, v30: float, window: str | int = "blend") -> float:
    w = str(window)
    if w == "7":
        return v7
    if w == "14":
        return v14
    if w == "30":
        return v30
    return blended_velocity(v7, v14, v30)


def trend_pct(last7: int, prev7: int) -> float | None:
    """(last 7 days - previous 7 days) / previous 7 days; None when there was nothing to compare with."""
    if prev7 <= 0:
        return None
    return (last7 - prev7) / prev7


# ---------------------------------------------------------------- forecast formulas

def days_of_cover(on_hand: int, incoming: int, velocity: float) -> float | None:
    if velocity <= 0:
        return None
    return (on_hand + incoming) / velocity


def reorder_point(velocity: float, lead_time_days: int, safety_stock: int) -> int:
    """velocity x lead time + safety stock, rounded up to whole units."""
    return math.ceil(round(velocity * lead_time_days + safety_stock, 6))


def raw_need(velocity: float, lead_time_days: int, target_cover_days: int, on_hand: int, incoming: int) -> float:
    return velocity * (lead_time_days + target_cover_days) - on_hand - incoming


def round_order_qty(raw: float, moq: int = 1, batch_size: int = 1) -> int:
    """Round a positive need up to a multiple of the batch size and never below the MOQ (itself rounded up to a batch)."""
    if raw <= 0:
        return 0
    batch = max(1, int(batch_size))
    qty = math.ceil(round(raw, 6) / batch) * batch
    floor_qty = math.ceil(max(1, int(moq)) / batch) * batch
    return max(qty, floor_qty)


def suggested_qty(velocity: float, lead_time_days: int, target_cover_days: int, on_hand: int, incoming: int, moq: int = 1,
                  batch_size: int = 1) -> int:
    """max(0, v x (lead + cover) - on_hand - incoming) rounded up to MOQ / batch. No sales velocity => no suggestion."""
    if velocity <= 0:
        return 0
    return round_order_qty(raw_need(velocity, lead_time_days, target_cover_days, on_hand, incoming), moq, batch_size)


def classify(velocity: float, on_hand: int, incoming: int, lead_time_days: int, safety_stock: int, target_cover_days: int,
             overstock_factor: float = OVERSTOCK_FACTOR) -> str:
    """ok | low | stockout-risk | overstock.

    stockout-risk: stock + incoming cannot cover the demand of one lead time (or nothing at all is left while it sells);
    low: at or under the reorder point; overstock: more than ``factor`` x (lead + target cover) days of stock.
    """
    if velocity <= 0:
        return "ok"
    position = on_hand + incoming
    if position <= 0 or position < velocity * lead_time_days:
        return "stockout-risk"
    if position <= velocity * lead_time_days + safety_stock:
        return "low"
    if position / velocity > overstock_factor * (lead_time_days + target_cover_days):
        return "overstock"
    return "ok"


def plan_product(daily: dict[str, int], as_of: date, on_hand: int, incoming: int, setting: dict[str, Any], window: str | int = "blend",
                 extra_incoming: int = 0) -> dict[str, Any]:
    """Every forecast number of one product plus a human-readable explanation of how it was derived.

    ``extra_incoming`` lets callers treat open drafts as already ordered (used to keep auto reorder idempotent).
    """
    s = {**DEFAULTS, **{k: v for k, v in setting.items() if v is not None and k in DEFAULTS}}
    u7, u14, u30 = (window_units(daily, as_of, n) for n in (7, 14, 30))
    v7, v14, v30 = u7 / 7, u14 / 14, u30 / 30
    v = pick_velocity(v7, v14, v30, window)
    prev7 = window_units(daily, as_of - timedelta(days=7), 7)
    inc = incoming + extra_incoming
    cover = days_of_cover(on_hand, inc, v)
    rop = reorder_point(v, s["lead_time_days"], s["safety_stock_units"]) if v > 0 else s["safety_stock_units"]
    raw = raw_need(v, s["lead_time_days"], s["target_cover_days"], on_hand, inc) if v > 0 else 0.0
    qty = suggested_qty(v, s["lead_time_days"], s["target_cover_days"], on_hand, inc, s["moq"], s["batch_size"])
    status = classify(v, on_hand, inc, s["lead_time_days"], s["safety_stock_units"], s["target_cover_days"])
    w = str(window)
    if w in ("7", "14", "30"):
        vel_text = f"Tốc độ bán = {fmt1(v)} sp/ngày (trung bình {w} ngày gần nhất)."
    else:
        vel_text = (f"Tốc độ bán = 0,5 × {fmt1(v7)} (7 ngày) + 0,3 × {fmt1(v14)} (14 ngày) + 0,2 × {fmt1(v30)} (30 ngày) = {fmt1(v)} sp/ngày.")
    lines = [vel_text]
    if v <= 0:
        lines.append("Không có doanh số trong 30 ngày gần nhất: không tính số ngày tồn và không gợi ý sản xuất.")
    else:
        lines += [
            f"Số ngày tồn = (tồn {on_hand} + đang về {inc}) ÷ {fmt1(v)} = {fmt1(cover)} ngày.",
            f"Điểm đặt hàng = {fmt1(v)} × {s['lead_time_days']} ngày sản xuất + {s['safety_stock_units']} tồn an toàn = {rop}.",
            f"Nhu cầu = {fmt1(v)} × ({s['lead_time_days']} + {s['target_cover_days']} ngày) − tồn {on_hand} − đang về {inc} = {fmt1(raw)}"
            + (f" → làm tròn theo MOQ {s['moq']} / bội số lô {s['batch_size']} = {qty}." if raw > 0 else " → không cần sản xuất thêm."),
        ]
    return {
        "velocity": {"v7": v7, "v14": v14, "v30": v30, "units7": u7, "units14": u14, "units30": u30, "used": v, "window": w},
        "trend_pct": trend_pct(u7, prev7), "units_prev7": prev7,
        "on_hand": on_hand, "incoming": inc, "days_of_cover": cover, "reorder_point": rop, "raw_need": raw if v > 0 else 0.0,
        "suggested_qty": qty, "status": status, "status_label": FORECAST_STATUS_LABEL[status],
        "settings": s, "explain": lines,
    }


# ---------------------------------------------------------------- sales analysis

def abc_classes(units: dict[str, int], a_cut: float = 0.8, b_cut: float = 0.95) -> dict[str, str]:
    """ABC by units: A until the cumulative share BEFORE the item reaches 80 %, B until 95 %, then C. Zero sales => C."""
    total = sum(max(0, u) for u in units.values())
    out: dict[str, str] = {}
    cum = 0
    for code, u in sorted(units.items(), key=lambda kv: (-kv[1], kv[0])):
        if total <= 0 or u <= 0:
            out[code] = "C"
            continue
        before = cum / total
        out[code] = "A" if before < a_cut else "B" if before < b_cut else "C"
        cum += u
    return out


def sell_through(units_sold: int, on_hand: int) -> float | None:
    """Share of the available stock (sold + still on hand) that has been sold in the period."""
    base = units_sold + max(0, on_hand)
    return None if base <= 0 else units_sold / base


def week_start(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


# ---------------------------------------------------------------- orders

def validate_order(d: dict[str, Any], for_issue: bool = False) -> list[str]:
    errs: list[str] = []
    lines = d.get("lines") or []
    if not lines:
        errs.append("Lệnh sản xuất cần ít nhất một dòng sản phẩm.")
    seen: set[tuple[str, str]] = set()
    for i, ln in enumerate(lines, 1):
        code = str(ln.get("product_code") or "").strip().upper()
        if not code:
            errs.append(f"Dòng {i}: thiếu mã sản phẩm.")
        q = ln.get("qty_ordered")
        if not isinstance(q, int) or q < 1 or q > 1_000_000:
            errs.append(f"Dòng {i}: số lượng phải là số nguyên từ 1 đến 1.000.000.")
        c = ln.get("unit_cost", 0)
        if not isinstance(c, int) or c < 0 or c > 1_000_000_000:
            errs.append(f"Dòng {i}: đơn giá không hợp lệ.")
        key = (code, str(ln.get("variation") or "").strip().upper())
        if code and key in seen:
            errs.append(f"Dòng {i}: trùng sản phẩm {code} (gộp số lượng vào một dòng).")
        seen.add(key)
    ps, due = d.get("planned_start"), d.get("due_date")
    if ps and due and due < ps:
        errs.append("Hạn giao phải sau hoặc bằng ngày bắt đầu dự kiến.")
    if for_issue:
        if not d.get("supplier_partner_id"):
            errs.append("Cần chọn nhà cung cấp / xưởng trước khi phát hành.")
        if not due:
            errs.append("Cần nhập hạn giao trước khi phát hành.")
    return errs


def next_number(prefix: str, existing: Iterable[str]) -> str:
    """PREFIX-YYYYMMDD-### : one above the highest suffix already used for that prefix (so deletions never reuse a live number)."""
    top = 0
    for n in existing:
        if n.startswith(prefix):
            tail = n[len(prefix):]
            if tail.isdigit():
                top = max(top, int(tail))
    return f"{prefix}{top + 1:03d}"


def order_value(lines: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Totals in VND: ordered value, received value, value still expected."""
    ordered = received = expected = 0
    for ln in lines:
        c = int(ln.get("unit_cost") or 0)
        o, r = int(ln.get("qty_ordered") or 0), int(ln.get("qty_received") or 0)
        ordered += o * c
        received += r * c
        expected += max(0, o - r) * c
    return {"ordered": ordered, "received": received, "expected": expected}


# ---------------------------------------------------------------- receipts

def receipt_limit(ordered: int, tolerance_pct: float = DEFAULT_TOLERANCE_PCT) -> int:
    """Most that may be received in total against a line: ordered + tolerance (floored to whole units)."""
    return ordered + math.floor(ordered * tolerance_pct / 100 + 1e-9)


def check_receipt_line(ordered: int, already: int, qty: int, tolerance_pct: float = DEFAULT_TOLERANCE_PCT) -> dict[str, Any]:
    total = already + qty
    limit = receipt_limit(ordered, tolerance_pct)
    return {"total_after": total, "limit": limit, "over_ordered": total > ordered, "exceeds_tolerance": total > limit,
            "remaining": max(0, ordered - total)}


def status_after_receipt(lines: Sequence[tuple[int, int]], had_production: bool = False) -> str:
    """Order status implied by (ordered, received) per line: received / partially_received, or back to issued / in_production when empty."""
    if lines and all(r >= o for o, r in lines):
        return "received"
    if any(r > 0 for _, r in lines):
        return "partially_received"
    return "in_production" if had_production else "issued"


def weighted_avg_cost(rows: Iterable[tuple[int, int | None]]) -> tuple[int | None, int]:
    """(weighted average unit cost rounded half up, total quantity) over (qty, unit_cost) pairs with qty > 0 and cost > 0."""
    qty = value = 0
    for q, c in rows:
        if q > 0 and c and c > 0:
            qty += q
            value += q * c
    return (None, 0) if qty == 0 else (int(value / qty + 0.5), qty)


# ---------------------------------------------------------------- delivery performance

def delivery_stats(orders: Iterable[dict[str, Any]], today: date) -> dict[str, Any]:
    """Scorecard over orders ``{status, due_date, completed_on, lines: [(ordered, received)]}``.

    Completed = received/closed with a completion date and a due date. on_time: completed_on <= due_date. avg_delay_days is the
    mean of max(0, completed_on - due_date); avg_days_vs_due keeps the sign (negative = early). fill_rate = sum(min(received, ordered)) / sum(ordered)
    over completed orders. overdue = still open and past due.
    """
    done = on_time = 0
    delays: list[int] = []
    signed: list[int] = []
    ordered = filled = 0
    overdue = 0
    for o in orders:
        st, due, comp = o.get("status"), o.get("due_date"), o.get("completed_on")
        if st in ("received", "closed") and comp and due:
            done += 1
            diff = (comp - due).days
            on_time += 1 if diff <= 0 else 0
            delays.append(max(0, diff))
            signed.append(diff)
        if st in ("received", "closed"):
            for ordq, rec in o.get("lines", []):
                ordered += ordq
                filled += min(rec, ordq)
        if st in OPEN_STATUSES and due and due < today:
            overdue += 1
    return {
        "orders_completed": done, "on_time": on_time, "on_time_rate": (on_time / done) if done else None,
        "avg_delay_days": (sum(delays) / done) if done else None, "avg_days_vs_due": (sum(signed) / done) if done else None,
        "fill_rate": (filled / ordered) if ordered else None, "overdue_open": overdue,
    }
