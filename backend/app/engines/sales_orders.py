"""Wholesale / internal order rules. Money maths is shared with Retail (same discount / shipping rules)."""
from __future__ import annotations

from .retail import MAX_LINES, MAX_QTY, MAX_TOTAL, order_amounts

STATUSES = ("draft", "confirmed", "completed", "cancelled")
TYPES = ("wholesale", "internal")

# from -> allowed targets. A completed order can only be cancelled (history is kept, nothing is deleted).
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("confirmed", "cancelled"),
    "confirmed": ("completed", "draft", "cancelled"),
    "completed": ("cancelled",),
    "cancelled": (),
}
EDITABLE = ("draft", "confirmed")


def can_transition(src: str, dst: str) -> bool:
    return dst in TRANSITIONS.get(src, ())


def validate(order: dict, target_status: str | None = None) -> list[str]:
    errs: list[str] = []
    status = target_status or order.get("status") or "draft"
    typ = order.get("order_type")
    if typ not in TYPES:
        errs.append("Loại đơn phải là sỉ hoặc nội bộ.")
    if status not in STATUSES:
        errs.append("Trạng thái không hợp lệ.")
    if not order.get("date"):
        errs.append("Thiếu ngày đơn.")
    if typ == "wholesale" and not (order.get("partner_id") or str(order.get("customer_name") or "").strip()):
        errs.append("Đơn sỉ cần chọn khách hàng (đối tác) hoặc nhập tên khách.")
    if typ == "internal" and not str(order.get("purpose") or "").strip():
        errs.append("Đơn nội bộ cần ghi mục đích (mẫu, gửi KOC, quà tặng...).")
    lines = order.get("lines") or []
    if not (1 <= len(lines) <= MAX_LINES):
        errs.append(f"Đơn cần từ 1 đến {MAX_LINES} dòng sản phẩm.")
    for i, ln in enumerate(lines, 1):
        tag = f"Dòng {i}"
        if not str(ln.get("product_code") or "").strip():
            errs.append(f"{tag}: thiếu mã sản phẩm.")
        q = ln.get("quantity")
        if not isinstance(q, int) or isinstance(q, bool) or not (1 <= q <= MAX_QTY):
            errs.append(f"{tag}: số lượng phải là số nguyên 1..{MAX_QTY}.")
        p = ln.get("unit_price")
        if not isinstance(p, int) or isinstance(p, bool) or p < 0:
            errs.append(f"{tag}: đơn giá phải là số nguyên không âm (đơn nội bộ có thể là 0).")
        if ln.get("discount_type") == "percent" and not (0 <= float(ln.get("discount_value") or 0) <= 100):
            errs.append(f"{tag}: giảm giá % phải trong 0..100.")
        if ln.get("cost_mode") == "manual" and ln.get("unit_cost") is not None and not str(ln.get("cost_note") or "").strip():
            errs.append(f"{tag}: giá vốn nhập riêng cần ghi chú nguồn.")
    for k in ("shipping_charged", "shipping_cost", "other_cost", "paid_amount"):
        v = order.get(k)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
            errs.append(f"{k}: phải là số nguyên không âm.")
    if order.get("discount_type") == "percent" and not (0 <= float(order.get("discount_value") or 0) <= 100):
        errs.append("Giảm giá toàn đơn % phải trong 0..100.")
    if not errs:
        a = order_amounts(order)
        if a["revenue"] > MAX_TOTAL or a["cogs"] > MAX_TOTAL:
            errs.append("Tổng doanh thu hoặc giá vốn vượt giới hạn.")
        if status != "cancelled" and int(order.get("paid_amount") or 0) > a["revenue"]:
            errs.append("Tiền đã trả không được vượt tổng phải thanh toán.")
        if status == "completed" and a["missing_cost"]:
            errs.append("Còn dòng thiếu giá vốn: chưa thể Hoàn thành.")
    return errs
