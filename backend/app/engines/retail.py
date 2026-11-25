"""Retail (Bán lẻ) order maths and validation (SRS FR-RET-01..05, BR-04).

Money is whole VND (int). Percentage discounts are rounded per step with Math.round semantics.
Only ``completed`` orders feed the P&L; ``draft`` and ``cancelled`` never do.
"""
from __future__ import annotations

from typing import Any, Iterable

from .common import js_round

STATUSES = ("draft", "completed", "cancelled")
MAX_LINES = 100
MAX_QTY = 100_000
MAX_TOTAL = 10**12


def _discount(base: int, dtype: str | None, value: float | int | None) -> int:
    if not dtype or not value:
        return 0
    value = float(value)
    if dtype == "percent":
        value = min(max(value, 0.0), 100.0)
        return min(base, js_round(base * value / 100))
    return min(base, max(0, js_round(value)))


def line_amounts(line: dict) -> dict:
    qty = int(line.get("quantity") or 0)
    price = int(line.get("unit_price") or 0)
    base = qty * price
    disc = _discount(base, line.get("discount_type"), line.get("discount_value"))
    unit_cost = line.get("unit_cost")
    cogs = qty * int(unit_cost) if unit_cost is not None else None
    return {
        "gross": base,
        "discount": disc,
        "net": base - disc,
        "cogs": cogs,
        "shirts": qty * int(line.get("shirts_per_unit") or 0),
        "pants": qty * int(line.get("pants_per_unit") or 0),
        "other": qty * int(line.get("other_per_unit") or 0),
    }


def order_amounts(order: dict, allocated_expense: int | float = 0) -> dict:
    """Totals of one order (see BR-04). ``allocated_expense`` = approved shared expenses for P&L."""
    lines = [line_amounts(ln) for ln in order.get("lines") or []]
    gross = sum(x["gross"] for x in lines)
    line_disc = sum(x["discount"] for x in lines)
    net_after_lines = gross - line_disc
    order_disc = _discount(net_after_lines, order.get("discount_type"), order.get("discount_value"))
    goods = net_after_lines - order_disc
    shipping_charged = int(order.get("shipping_charged") or 0)
    revenue = goods + shipping_charged
    missing_cost = any(x["cogs"] is None for x in lines)
    cogs = sum(x["cogs"] or 0 for x in lines)
    direct_other = int(order.get("shipping_cost") or 0) + int(order.get("other_cost") or 0)
    profit_before = revenue - cogs - direct_other
    paid = int(order.get("paid_amount") or 0)
    return {
        "gross": gross,
        "line_discount": line_disc,
        "order_discount": order_disc,
        "goods_revenue": goods,
        "shipping_charged": shipping_charged,
        "revenue": revenue,
        "cogs": cogs,
        "missing_cost": missing_cost,
        "direct_other": direct_other,
        "profit_before_allocation": profit_before,
        "allocated_expense": allocated_expense,
        "profit": profit_before - allocated_expense,
        "remaining": max(0, revenue - paid),
        "shirts": sum(x["shirts"] for x in lines),
        "pants": sum(x["pants"] for x in lines),
        "other_items": sum(x["other"] for x in lines),
        "lines": lines,
    }


def validate_order(order: dict, *, target_status: str | None = None) -> list[str]:
    """Problems that block saving; completing additionally needs every cost known."""
    errs: list[str] = []
    status = target_status or order.get("status") or "draft"
    if status not in STATUSES:
        errs.append("Trạng thái không hợp lệ.")
    if not order.get("date"):
        errs.append("Thiếu ngày bán.")
    name = str(order.get("customer_name") or "").strip()
    if not (1 <= len(name) <= 150):
        errs.append("Tên khách phải từ 1 đến 150 ký tự.")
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
            errs.append(f"{tag}: đơn giá phải là số nguyên không âm.")
        if ln.get("discount_type") == "percent" and not (0 <= float(ln.get("discount_value") or 0) <= 100):
            errs.append(f"{tag}: giảm giá % phải trong 0..100.")
        if ln.get("cost_mode") == "manual" and ln.get("unit_cost") is not None and not str(ln.get("cost_note") or "").strip():
            errs.append(f"{tag}: giá vốn nhập riêng cần ghi chú nguồn.")
        per = sum(int(ln.get(k) or 0) for k in ("shirts_per_unit", "pants_per_unit", "other_per_unit"))
        if per and not (1 <= per <= 20):
            errs.append(f"{tag}: tổng số món mỗi đơn vị bán phải từ 1 đến 20.")
        if ln.get("unit_cost") is not None and int(ln["unit_cost"]) < 0:
            errs.append(f"{tag}: giá vốn không được âm.")
    for k in ("shipping_charged", "shipping_cost", "other_cost", "paid_amount"):
        v = order.get(k)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
            errs.append(f"{k}: phải là số nguyên không âm.")
    if order.get("discount_type") == "percent" and not (0 <= float(order.get("discount_value") or 0) <= 100):
        errs.append("Giảm giá toàn đơn % phải trong 0..100.")
    if not errs:
        amt = order_amounts(order)
        if amt["revenue"] > MAX_TOTAL or amt["cogs"] > MAX_TOTAL:
            errs.append("Tổng doanh thu hoặc giá vốn vượt giới hạn.")
        if status != "cancelled" and int(order.get("paid_amount") or 0) > amt["revenue"]:
            errs.append("Tiền đã trả không được vượt tổng phải thanh toán.")
        if status == "completed" and amt["missing_cost"]:
            errs.append("Đơn còn dòng thiếu giá vốn: chỉ lưu Nháp, chưa thể Hoàn thành.")
    return errs


def summarize(orders: Iterable[dict], date_from: str | None = None, date_to: str | None = None) -> dict:
    """KPI + per-day + per-product rows for COMPLETED orders in the period (BR-04)."""
    daily: dict[str, dict[str, Any]] = {}
    products: dict[str, dict[str, Any]] = {}
    counts = {"draft": 0, "completed": 0, "cancelled": 0}
    for o in orders:
        d = str(o.get("date") or "")
        if date_from and d < date_from or date_to and d > date_to:
            continue
        st = o.get("status") or "draft"
        counts[st] = counts.get(st, 0) + 1
        if st != "completed":
            continue
        a = o["_amounts"] if "_amounts" in o else order_amounts(o)
        row = daily.setdefault(d, {"date": d, "orders": 0, "revenue": 0, "cogs": 0, "direct_other": 0,
                                   "profit_before_allocation": 0, "shirts": 0})
        row["orders"] += 1
        row["revenue"] += a["revenue"]
        row["cogs"] += a["cogs"]
        row["direct_other"] += a["direct_other"]
        row["profit_before_allocation"] += a["profit_before_allocation"]
        row["shirts"] += a["shirts"]
        # order discount is spread over products by their share of post-line-discount goods
        net_total = sum(x["net"] for x in a["lines"]) or 0
        for ln, la in zip(o.get("lines") or [], a["lines"]):
            share = (la["net"] / net_total) if net_total else 0
            code = str(ln.get("product_code") or "?")
            p = products.setdefault(code, {"product_code": code, "quantity": 0, "revenue": 0.0, "cogs": 0})
            p["quantity"] += int(ln.get("quantity") or 0)
            p["revenue"] += la["net"] - a["order_discount"] * share
            p["cogs"] += la["cogs"] or 0
    days = sorted(daily.values(), key=lambda r: r["date"])
    kpi = {
        "orders": sum(r["orders"] for r in days),
        "revenue": sum(r["revenue"] for r in days),
        "cogs": sum(r["cogs"] for r in days),
        "direct_other": sum(r["direct_other"] for r in days),
        "profit_before_allocation": sum(r["profit_before_allocation"] for r in days),
        "shirts": sum(r["shirts"] for r in days),
    }
    for p in products.values():
        p["revenue"] = round(p["revenue"], 2)
    return {"kpi": kpi, "daily": days, "products": sorted(products.values(), key=lambda p: -p["revenue"]), "counts": counts}
