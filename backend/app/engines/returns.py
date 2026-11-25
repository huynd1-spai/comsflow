"""Pure business rules of the returns module (no DB, no I/O): state machine, inspection invariants, rates, ageing.

Quantity semantics of one line (ReturnItem):
  * qty_expected  - what the import / order said should come back (0 for lines added at the inspection bench);
  * qty_received  - quantity recorded on the line when inspecting; it must equal qty_good + qty_damaged + qty_missing;
  * physical      - qty_good + qty_damaged = what is really in the parcel; variance = physical - qty_expected.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable

from .common import js_round

# ----------------------------------------------------------------------------- state machine

STATUS_LABEL = {"expected": "Dự kiến hoàn", "received": "Đã nhận, chưa kiểm", "inspecting": "Đang kiểm", "inspected": "Đã kiểm",
                "resolved": "Đã xử lý", "closed": "Đã đóng", "cancelled": "Đã hủy"}
TRANSITIONS: dict[str, set[str]] = {
    "expected": {"received", "cancelled"},
    "received": {"inspecting", "cancelled"},
    "inspecting": {"inspected", "cancelled"},
    "inspected": {"resolved", "inspecting"},
    "resolved": {"closed", "inspected"},
    "closed": set(),
    "cancelled": set(),
}
OPEN_STATUSES = ("expected", "received", "inspecting", "inspected")  # not yet resolved / closed / cancelled
EDITABLE_HEADER = ("expected", "received", "inspecting", "inspected", "resolved")
DISPOSITION_LABEL = {"pending": "Chưa quyết định", "restock": "Nhập lại kho", "repair": "Sửa chữa", "scrap": "Tiêu hủy",
                     "supplier": "Trả nhà cung cấp", "claim": "Khiếu nại đơn vị vận chuyển"}
CLAIM_LABEL = {"none": "Chưa khiếu nại", "filed": "Đã gửi khiếu nại", "approved": "Được chấp nhận", "rejected": "Bị từ chối", "paid": "Đã được bồi thường"}
CLAIM_TRANSITIONS: dict[str, set[str]] = {"none": {"filed"}, "filed": {"approved", "rejected"}, "approved": {"paid"}, "rejected": {"filed"}, "paid": set()}


def can_transition(cur: str, new: str) -> bool:
    return new in TRANSITIONS.get(cur, set())


# ----------------------------------------------------------------------------- inspection

def physical_qty(it: dict) -> int:
    return int(it.get("qty_good") or 0) + int(it.get("qty_damaged") or 0)


def variance(it: dict) -> int:
    """Physical units minus expected units (negative = short, positive = more than expected)."""
    return physical_qty(it) - int(it.get("qty_expected") or 0)


def label_of(it: dict) -> str:
    return f"{it.get('product_code', '')}{' / ' + it['variation'] if it.get('variation') else ''}"


def validate_counts(it: dict) -> list[str]:
    """Non-negative integers only (used while saving progress)."""
    errs = []
    for f, name in (("qty_received", "thực nhận"), ("qty_good", "tốt"), ("qty_damaged", "hỏng"), ("qty_missing", "thiếu")):
        v = it.get(f)
        if v is None or int(v) != v or v < 0:
            errs.append(f"Dòng {label_of(it)}: số lượng {name} phải là số nguyên không âm.")
    return errs


def validate_inspection(items: list[dict], conditions: dict[int, dict]) -> list[str]:
    """Rules checked when an inspection is completed.

    ``conditions``: id -> {"label", "active", ...}. Every line needs counts that add up and (when something was received) a condition.
    """
    if not items:
        return ["Kiện chưa có dòng hàng nào để kiểm. Hãy thêm ít nhất một dòng."]
    errs: list[str] = []
    for it in items:
        e = validate_counts(it)
        errs += e
        if e:
            continue
        got = int(it["qty_good"]) + int(it["qty_damaged"]) + int(it["qty_missing"])
        if got != int(it["qty_received"]):
            errs.append(f"Dòng {label_of(it)}: tốt ({it['qty_good']}) + hỏng ({it['qty_damaged']}) + thiếu ({it['qty_missing']}) = {got}, "
                        f"phải bằng số thực nhận ({it['qty_received']}).")
        if int(it["qty_received"]) > 0 and not it.get("condition_id"):
            errs.append(f"Dòng {label_of(it)}: chưa chọn tình trạng hàng.")
        cid = it.get("condition_id")
        if cid and cid not in conditions:
            errs.append(f"Dòng {label_of(it)}: tình trạng không tồn tại.")
    return errs


def apply_default_disposition(it: dict, cond: dict | None) -> str:
    """Disposition proposed when an inspection completes (never overrides a decision already taken)."""
    if it.get("disposition", "pending") != "pending" or not cond:
        return it.get("disposition", "pending")
    d = cond.get("default_disposition") or "pending"
    if d == "restock" and (not cond.get("restockable") or int(it.get("qty_good") or 0) <= 0):
        return "pending"
    return d


def restock_remaining(it: dict) -> int:
    return max(0, int(it.get("qty_good") or 0) - int(it.get("restocked_qty") or 0))


def validate_disposition(it: dict, disposition: str, cond: dict | None) -> str | None:
    if disposition == "restock":
        if not cond or not cond.get("restockable"):
            return f"Dòng {label_of(it)}: tình trạng này không được phép nhập lại kho."
        if int(it.get("qty_good") or 0) <= 0:
            return f"Dòng {label_of(it)}: không có hàng tốt để nhập lại kho."
    if disposition != "restock" and int(it.get("restocked_qty") or 0) > 0:
        return f"Dòng {label_of(it)}: đã nhập kho {it['restocked_qty']} nên không thể đổi hướng xử lý."
    return None


def validate_resolve(items: list[dict]) -> list[str]:
    errs = []
    for it in items:
        if it.get("disposition", "pending") == "pending":
            errs.append(f"Dòng {label_of(it)}: chưa chọn hướng xử lý.")
        elif it["disposition"] == "restock" and restock_remaining(it) > 0:
            errs.append(f"Dòng {label_of(it)}: còn {restock_remaining(it)} hàng tốt chưa nhập kho.")
    return errs


def validate_claim(amount: Any, note: str) -> list[str]:
    errs = []
    if not isinstance(amount, int) or amount <= 0:
        errs.append("Số tiền khiếu nại phải lớn hơn 0.")
    if not (note or "").strip():
        errs.append("Cần ghi chú bằng chứng / lý do khiếu nại.")
    return errs


# ----------------------------------------------------------------------------- rates & ageing

def rate(units: float, sold: float) -> float | None:
    """Return rate as a 0..n fraction, None when there is nothing sold to compare with."""
    return None if not sold or sold <= 0 else units / sold


def pct(units: float, sold: float, digits: int = 4) -> float | None:
    r = rate(units, sold)
    return None if r is None else round(r, digits)


AGEING = (("0-3", 0, 3), ("4-7", 4, 7), ("8-14", 8, 14), ("15-30", 15, 30), (">30", 31, 10 ** 6))


def ageing_bucket(days: int) -> str:
    for label, lo, hi in AGEING:
        if lo <= days <= hi:
            return label
    return AGEING[0][0]


def ageing_buckets(days_list: Iterable[int]) -> list[dict]:
    out = {label: 0 for label, _, _ in AGEING}
    for d in days_list:
        out[ageing_bucket(max(0, int(d)))] += 1
    return [{"bucket": k, "count": v} for k, v in out.items()]


def days_between(a: date | datetime | None, b: date | datetime) -> int:
    if a is None:
        return 0
    da = a.date() if isinstance(a, datetime) else a
    db_ = b.date() if isinstance(b, datetime) else b
    return max(0, (db_ - da).days)


def week_start(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def returned_units(it: dict) -> int:
    """Units counted as returned: what was expected, or what was physically recorded when nothing was expected."""
    e = int(it.get("qty_expected") or 0)
    return e if e > 0 else int(it.get("qty_received") or 0)


def lost_units(it: dict) -> int:
    return int(it.get("qty_damaged") or 0) + int(it.get("qty_missing") or 0)


def money(v: float) -> int:
    return js_round(v)


def code_family(code: str, sku_map: dict[str, str]) -> str:
    """Map a SKU / variation code to the product family that sales are counted under (MIU25-SET -> MIU25)."""
    import re
    c = (code or "").strip().upper()
    if c in sku_map:
        return sku_map[c]
    m = re.search(r"(?:MIU|MAN)\d{2,6}", c)
    return m.group(0) if m else c
