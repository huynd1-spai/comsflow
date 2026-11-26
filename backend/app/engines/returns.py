"""Pure business rules of the returns module (no DB, no I/O).

Warehouse flow follows the reference app: physical receipt -> inspection (count + condition per SKU, whole case or per
parcel) -> internal processing status set by a manager (free, with three guards) + any number of claims.
Extras of this ERP that never block that flow: a good / damaged split per line, a disposition per line and restocking good
units into the shared stock ledger.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from .common import js_round

# ----------------------------------------------------------------------------- vocabularies

# code, label, restockable, default disposition
CONDITIONS: tuple[tuple[str, str, bool, str], ...] = (
    ("full", "Nhận đủ · nguyên vẹn", True, "restock"),
    ("short", "Nhận thiếu", True, "restock"),
    ("damaged", "Hư hỏng", False, "scrap"),
    ("wrong", "Sai sản phẩm", False, "pending"),
    ("empty", "Kiện rỗng", False, "claim"),
    ("swapped", "Hàng bị tráo", False, "claim"),
    ("missing_tag", "Mất tag", False, "repair"),
    ("used", "Hàng đã qua sử dụng", False, "pending"),
    ("dirty", "Hàng bị bẩn", False, "repair"),
    ("torn", "Rách / hỏng", False, "scrap"),
    ("missing_accessory", "Thiếu phụ kiện", False, "repair"),
    ("other", "Vấn đề khác", False, "pending"),
)
CONDITION_CODES = tuple(c[0] for c in CONDITIONS)
CONDITION_LABEL = {"pending": "Chờ kiểm", **{c[0]: c[1] for c in CONDITIONS}}

PROCESSING = {"pending": "Chờ xử lý", "checking": "Đang kiểm tra", "claim_open": "Đang khiếu nại",
              "claim_submitted": "Đã gửi khiếu nại", "claim_won": "Khiếu nại thành công", "claim_lost": "Khiếu nại thất bại",
              "suspected_lost": "Nghi mất", "lost": "Xác nhận mất", "compensated": "Đã được bồi hoàn", "completed": "Hoàn thành",
              "closed_unsuccessful": "Đóng không thành công"}
VERIFICATION = {"pending": "Chờ xử lý", "checking": "Đang xác minh", "resolved": "Đã xác minh", "rejected": "Chưa thống nhất"}
DISPOSITION_LABEL = {"pending": "Chưa quyết định", "restock": "Nhập lại kho", "repair": "Sửa chữa", "scrap": "Tiêu hủy",
                     "supplier": "Trả nhà cung cấp", "claim": "Khiếu nại đơn vị vận chuyển"}
CLAIM_STATUS = {"open": "Đang khiếu nại", "submitted": "Đã gửi", "won": "Thành công · chờ đối soát tiền",
                "lost": "Không thành công", "paid": "Đã ghi nhận bồi thường", "closed": "Đã đóng"}
OPEN_CLAIMS = ("open", "submitted", "won")
ENDED_CLAIMS = ("paid", "lost", "closed")
PARTIES = {"carrier": "Đơn vị vận chuyển", "platform": "Sàn", "warehouse": "Kho", "customer": "Khách hàng", "other": "Khác"}
MATCH_LABEL = {"unmatched": "Chưa có nguồn", "matched": "Đã ghép", "ambiguous": "Cần xác minh", "conflict": "Đã rút bằng chứng / xung đột"}


# ----------------------------------------------------------------------------- inspection

def label_of(it: dict) -> str:
    return it.get("product_code") or it.get("name") or "?"


def item_signature(items: list[dict]) -> str:
    return hashlib.sha256(json.dumps(sorted([str(i["id"]), int(i["qty_expected"])] for i in items)).encode()).hexdigest()


def validate_inspection(items: list[dict], lines: list[dict], condition: str, whole: bool) -> list[str]:
    """``items``: the active SKU lines [{id, qty_expected, product_code}]; ``lines``: what was counted
    [{id, quantity, condition?, qty_good?}]. ``whole`` = inspecting the whole case (not a single parcel)."""
    if condition not in CONDITION_CODES:
        return ["Tình trạng kiểm hàng không hợp lệ."]
    if not items:
        return ["Hồ sơ chưa có dòng SKU để kiểm. Thêm dòng hàng trước."]
    by_id = {i["id"]: i for i in items}
    if len(lines) != len(items) or {x["id"] for x in lines} != set(by_id):
        return ["Kiểm đếm phải có đủ mọi SKU đang hoạt động; SKU không có trong kiện ghi 0."]
    errs: list[str] = []
    for x in lines:
        it = by_id[x["id"]]
        q = x.get("quantity")
        if not isinstance(q, int) or isinstance(q, bool) or not 0 <= q <= 100_000:
            errs.append(f"Dòng {label_of(it)}: số lượng thực nhận phải là số nguyên 0–100.000.")
            continue
        if x.get("condition") and x["condition"] not in CONDITION_CODES:
            errs.append(f"Dòng {label_of(it)}: tình trạng không hợp lệ.")
        good = x.get("qty_good")
        if good is not None and not 0 <= good <= q:
            errs.append(f"Dòng {label_of(it)}: số hàng tốt phải từ 0 đến số thực nhận ({q}).")
        if whole and x.get("condition") == "full" and q != it["qty_expected"]:
            errs.append(f"Dòng {label_of(it)}: SKU đánh dấu đủ phải đúng số lượng nguồn ({it['qty_expected']}).")
    if errs:
        return errs
    if whole and condition == "full" and any(x["quantity"] != by_id[x["id"]]["qty_expected"] for x in lines):
        errs.append("Nhận đủ yêu cầu số lượng mỗi SKU đúng bằng nguồn.")
    if whole and condition == "short" and not any(x["quantity"] < by_id[x["id"]]["qty_expected"] for x in lines):
        errs.append("Chỉ chọn thiếu hàng khi ít nhất một SKU thiếu.")
    if condition == "empty" and any(x["quantity"] for x in lines):
        errs.append("Kiện rỗng phải có mọi số lượng bằng 0.")
    return errs


def line_quality(condition: str, line: dict, expected: int) -> str:
    """Condition that applies to one line: its own; else 'full' / 'short' from the count; else the case condition."""
    if line.get("condition"):
        return line["condition"]
    if condition == "full":
        return "full"
    if condition == "short":
        return "short" if line["quantity"] < expected else "full"
    return "short" if line["quantity"] < expected else condition


def inspection_result(items: list[dict], condition: str, lines: list[dict]) -> tuple[str, list[dict]]:
    """Whole-case inspection -> (case inspection status, [{id, quantity, condition, qty_good}])."""
    by_id = {i["id"]: i for i in items}
    state = condition
    if condition == "full":
        state = next((x["condition"] for x in lines if x.get("condition") and x["condition"] != "full"), "full")
    out = [{"id": x["id"], "quantity": x["quantity"], "condition": line_quality(condition, x, by_id[x["id"]]["qty_expected"]),
            "qty_good": x.get("qty_good")} for x in lines]
    return state, out


def aggregate_parcels(items: list[dict], observations: list[dict], partial: bool) -> tuple[str, list[dict]]:
    """Combine the latest inspection of every inspected parcel. ``observations``: [{condition, lines}]."""
    quantities = []
    for it in items:
        seen = [(o["condition"], next((x for x in o["lines"] if x["id"] == it["id"]), None)) for o in observations]
        total = sum(x["quantity"] for _, x in seen if x)
        good = [x["qty_good"] for _, x in seen if x and x.get("qty_good") is not None]
        problem = next((x["condition"] for _, x in seen if x and x.get("condition") and x["condition"] != "full"), None)
        quality = problem or (None if partial else "short" if total < it["qty_expected"] else "full" if total == it["qty_expected"] else "other")
        quantities.append({"id": it["id"], "quantity": total, "condition": quality or "", "qty_good": sum(good) if good else None})
    problem = next((c for o in observations for c in [o["condition"], *(x.get("condition") for x in o["lines"])] if c and c != "full"), None)
    if problem:
        state = problem
    elif partial:
        state = "pending"
    elif all(q["quantity"] == i["qty_expected"] for q, i in zip(quantities, items)):
        state = "full"
    elif all(q["quantity"] == 0 for q in quantities):
        state = "empty"
    else:
        state = "short" if any(q["quantity"] < i["qty_expected"] for q, i in zip(quantities, items)) else "other"
    if state == "empty" and any(q["quantity"] for q in quantities):
        state = "other"
    return state, quantities


def stock_split(quantity: int, expected: int, restockable: bool, qty_good: int | None, partial: bool) -> tuple[int, int, int]:
    """(good, damaged, missing) of a counted line. Good defaults to everything when the condition allows restocking."""
    good = qty_good if qty_good is not None else (quantity if restockable else 0)
    good = max(0, min(good, quantity))
    return good, quantity - good, 0 if partial else max(0, expected - quantity)


# ----------------------------------------------------------------------------- processing status guards

def processing_errors(new_status: str, *, has_paid_claim: bool, has_open_claim: bool, no_physical_return: bool, inspection_status: str,
                      inspection_partial: bool, inspection_stale: bool, parcels_total: int, parcels_received: int,
                      has_receipt: bool) -> str | None:
    """The status is free for a manager except for these three facts that may not be claimed without evidence."""
    if new_status not in PROCESSING:
        return "Trạng thái xử lý không hợp lệ."
    if new_status == "compensated" and not has_paid_claim:
        return "Chưa có số tiền và ngày thực nhận bồi thường để xác nhận đã được bồi hoàn."
    if new_status == "completed":
        if has_open_claim:
            return "Còn hồ sơ khiếu nại chưa kết thúc hoặc chưa xác nhận tiền."
        checked = (inspection_status == "full" and not inspection_partial and not inspection_stale
                   and parcels_received == parcels_total and (parcels_total > 0 or has_receipt))
        if not no_physical_return and not checked:
            return "Chỉ hoàn thành khi kiểm đủ mới nhất, hoặc quản lý xác nhận không yêu cầu trả hàng vật lý."
    return None


def claim_errors(status: str, reason: str, requested: int | None, approved: int | None, received: int | None, received_on: date | None) -> list[str]:
    errs = []
    if status not in CLAIM_STATUS:
        errs.append("Trạng thái khiếu nại không hợp lệ.")
    if len((reason or "").strip()) < 8:
        errs.append("Lý do khiếu nại cần ít nhất 8 ký tự.")
    for v in (requested, approved, received):
        if v is not None and not 0 <= v <= 999_999_999_999:
            errs.append("Số tiền khiếu nại không hợp lệ.")
            break
    if received is not None and not received_on:
        errs.append("Số tiền thực nhận cần ngày thực nhận để đối soát.")
    if status == "paid" and (received is None or not received_on):
        errs.append("Đã nhận tiền cần số tiền và ngày thực nhận.")
    return errs


# ----------------------------------------------------------------------------- extras: restocking

def restock_remaining(it: dict) -> int:
    return max(0, int(it.get("qty_good") or 0) - int(it.get("restocked_qty") or 0))


def validate_disposition(it: dict, disposition: str, restockable: bool) -> str | None:
    if disposition not in DISPOSITION_LABEL or disposition == "pending":
        return f"Dòng {label_of(it)}: hướng xử lý không hợp lệ."
    if disposition == "restock":
        if not restockable:
            return f"Dòng {label_of(it)}: tình trạng này không được phép nhập lại kho."
        if int(it.get("qty_good") or 0) <= 0:
            return f"Dòng {label_of(it)}: không có hàng tốt để nhập lại kho."
    elif int(it.get("restocked_qty") or 0) > 0:
        return f"Dòng {label_of(it)}: đã nhập kho {it['restocked_qty']} nên không thể đổi hướng xử lý."
    return None


# ----------------------------------------------------------------------------- rates & ageing

def pct(units: float, sold: float, digits: int = 4) -> float | None:
    """Fraction 0..n, None when there is nothing sold to compare with."""
    return None if not sold or sold <= 0 else round(units / sold, digits)


AGEING = (("0-3", 0, 3), ("4-7", 4, 7), ("8-14", 8, 14), ("15-30", 15, 30), (">30", 31, 10 ** 6))


def ageing_bucket(days: int) -> str:
    return next((label for label, lo, hi in AGEING if lo <= days <= hi), AGEING[0][0])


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
