"""TikTok Shop P&L (SRS FR-TT-01..04, BR-01, BR-09). Port of the legacy "P&L V7" engine.

Dates are ISO strings (YYYY-MM-DD). Rates in assumptions are fractions (0.05 = 5%).
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Mapping, Sequence

from .common import as_num, norm, to_iso_date
from .variant_cost import CostResolver, bundle_qty_info

TAX_POLICY_EFFECTIVE = "2026-09-29"

REQUIRED_HEADERS = [
    "Loại giao dịch", "Ngày tạo giao dịch", "Số tiền quyết toán ước tính", "Số lượng", "Tên sản phẩm",
    "Tên SKU", "Tổng doanh thu", "Tổng phụ sau giảm giá của người bán",
    "Tổng phụ của khoản hoàn tiền sau giảm giá của người bán",
]
TAX_FEE_ALIASES = {
    "transaction": ["Phí giao dịch ước tính", "Phí giao dịch"],
    "platformCommission": ["Phí hoa hồng của TikTok Shop", "Phí hoa hồng nền tảng", "Hoa hồng nền tảng"],
    "orderHandling": ["Phí xử lý đơn hàng", "Phí xử lý đơn"],
    "sellerShippingEstimated": ["Phí vận chuyển ước tính của người bán", "Phí vận chuyển người bán ước tính"],
    "sellerShippingActual": ["Phí vận chuyển thực tế", "Phí vận chuyển thực tế của người bán"],
    "sellerReturnShipping": ["Phí vận chuyển trả hàng thực tế", "Phí vận chuyển trả hàng của người bán"],
    "sellerShippingReduction": ["Giảm phí vận chuyển của người bán"],
    "adjustment": ["Số tiền điều chỉnh", "Điều chỉnh phí", "Phí điều chỉnh"],
}
CAMPAIGN_ALIASES = {
    "name": ["Tên chiến dịch", "Campaign name", "Campaign"],
    "spend": ["Chi phí", "Cost", "Spend"],
    "netSpend": ["Chi phí ròng", "Net cost", "Net spend"],
    "orders": ["Số lượng đơn hàng SKU", "SKU orders", "Orders"],
    "gross": ["Doanh thu gộp", "Gross revenue", "Gross merchandise value", "GMV"],
    "roi": ["ROI", "ROAS"],
    "status": ["Trạng thái chiến dịch", "Trạng thái", "Campaign status", "Status"],
}


def default_assumptions(**over: Any) -> dict:
    a = {"returnRate": 0.0, "opsRate": 0.0, "adsVat": 0.0, "adsTotal": 0.0, "allocation": "gmv",
         "taxPolicyScope": "auto", "feeVatMode": "included", "taxTreatment": "settlement"}
    a.update(over)
    return a


# ------------------------------------------------------------------ tax increment


def tax_increment_rate(a: Mapping) -> float:
    return 0.005 if a.get("feeVatMode") == "excluded" else 0.005 / 1.10


def tax_policy_applies(day: str, a: Mapping) -> bool:
    scope = a.get("taxPolicyScope", "auto")
    if scope == "off":
        return False
    if scope == "all":
        return True
    return bool(day) and day >= TAX_POLICY_EFFECTIVE


def calc_tax_increment(fee_base: float, day: str, a: Mapping) -> float:
    return max(0.0, float(fee_base or 0)) * tax_increment_rate(a) if tax_policy_applies(day, a) else 0.0


# ------------------------------------------------------------------ sheet parsing


def find_header(rows: Sequence[Sequence[Any]]) -> int:
    need = {norm("Số tiền quyết toán ước tính"), norm("Tên sản phẩm"), norm("Tên SKU")}
    for i, r in enumerate(rows[:30]):
        if need <= {norm(c) for c in (r or [])}:
            return i
    return -1


def parse_rows(rows: Sequence[Sequence[Any]], resolver: CostResolver) -> dict:
    """Parse a 'Sẽ quyết toán' sheet into per-day totals + per-line detail."""
    hr = find_header(rows)
    if hr < 0:
        raise ValueError("Không tìm thấy dòng tiêu đề TikTok Shop trong file.")
    headers = [str(x or "").strip() for x in rows[hr]]
    first: dict[str, int] = {}
    for i, h in enumerate(headers):
        k = norm(h)
        if k and k not in first:
            first[k] = i
    missing = [h for h in REQUIRED_HEADERS if norm(h) not in first]
    if missing:
        raise ValueError("Thiếu cột bắt buộc: " + ", ".join(missing))

    def ix(h: str) -> int:
        return first[norm(h)]

    def ix_any(aliases: Iterable[str]) -> int:
        for h in aliases:
            if norm(h) in first:
                return first[norm(h)]
        return -1

    fee_ix = {k: ix_any(al) for k, al in TAX_FEE_ALIASES.items()}
    detail: list[dict] = []
    warnings: list[dict] = []
    by_date: dict[str, dict] = {}
    audit: dict[str, dict] = {}
    all_orders: set[str] = set()
    active_orders: set[str] = set()
    tot_rows = active_rows = refunded_rows = bundle_rows = extra_shirts = 0
    actual_refund = gross_seller = total_tax_base = 0.0

    def cell(r: Sequence[Any], i: int) -> Any:
        return r[i] if 0 <= i < len(r) else None

    for r in rows[hr + 1:]:
        if not r or not any(str(v if v is not None else "").strip() for v in r):
            continue
        typ = str(cell(r, ix("Loại giao dịch")) or "")
        if typ and norm(typ) != norm("Đơn hàng"):
            continue
        tot_rows += 1
        order = str(cell(r, first.get(norm("ID đơn hàng/điều chỉnh"), -1)) or cell(r, first.get(norm("ID đơn hàng liên quan"), -1)) or "")
        if order:
            all_orders.add(order)
        day = to_iso_date(cell(r, ix("Ngày tạo giao dịch"))) or "unknown"
        gmv = as_num(cell(r, ix("Tổng doanh thu")))
        settle = as_num(cell(r, ix("Số tiền quyết toán ước tính")))
        gross = as_num(cell(r, ix("Tổng phụ sau giảm giá của người bán")))
        refund_after = as_num(cell(r, ix("Tổng phụ của khoản hoàn tiền sau giảm giá của người bán")))
        gross_seller += gross
        if refund_after < 0:
            actual_refund += -refund_after
        product = str(cell(r, ix("Tên sản phẩm")) or "")
        sku = str(cell(r, ix("Tên SKU")) or "")
        line_qty = max(0, int(round(as_num(cell(r, ix("Số lượng"))))))
        is_active = gmv > 0
        res = resolver(product, sku, line_qty)
        bq = int(res.get("bundle_qty") or 1)
        shirts = int(res.get("shirts") or 0)
        if not is_active:
            if refund_after < 0 or gross > 0:
                refunded_rows += 1
        else:
            active_rows += 1
            if order:
                active_orders.add(order)
        cogs = float(res.get("cogs") or 0) if is_active and res.get("unit_cost") is not None else 0.0

        def fee_val(k: str) -> float:
            return as_num(cell(r, fee_ix[k])) if fee_ix[k] >= 0 else 0.0

        charge = lambda v: -(float(v) or 0.0)  # noqa: E731  fees are negative in the file; credits positive
        shipping_core = fee_val("sellerShippingActual") or fee_val("sellerShippingEstimated")
        fee_parts = {
            "transaction": charge(fee_val("transaction")),
            "platformCommission": charge(fee_val("platformCommission")),
            "orderHandling": charge(fee_val("orderHandling")),
            "sellerShipping": charge(shipping_core) + charge(fee_val("sellerReturnShipping")) + charge(fee_val("sellerShippingReduction")),
            "adjustment": charge(fee_val("adjustment")),
        }
        tax_base = max(0.0, sum(fee_parts.values())) if is_active else 0.0
        if is_active:
            total_tax_base += tax_base
        if is_active and bq > 1:
            bundle_rows += 1
            extra_shirts += line_qty * (bq - 1)
        if is_active and res.get("status") == "review":
            warnings.append({"type": "cost", "reason": res.get("reason"), "product": product, "sku": sku, "order": order, "date": day})
        elif is_active and res.get("unit_cost") is None:
            warnings.append({"type": "cost", "reason": res.get("reason"), "product": product, "sku": sku, "order": order, "date": day})
        info = res.get("bundle")
        if is_active and info and info.get("suspicious") and not info.get("matched"):
            warnings.append({"type": "qty", "reason": "SKU có dấu hiệu nhiều áo/combo nhưng chưa đọc được số áo; vui lòng kiểm tra SKU này",
                             "product": product, "sku": sku, "order": order, "date": day})
        item = {"date": day, "order": order, "product": product, "sku": sku, "family": res.get("family"),
                "costKey": res.get("cost_key"), "unitCost": res.get("unit_cost"), "lineQty": line_qty, "bundleQty": bq,
                "shirts": shirts, "cogs": cogs, "gmv": gmv, "settle": settle, "isActive": is_active,
                "reason": res.get("reason"), "feeParts": fee_parts, "taxFeeBase": tax_base}
        detail.append(item)
        d = by_date.setdefault(day, {"date": day, "gmv": 0.0, "settle": 0.0, "cogs": 0.0, "shirts": 0, "taxFeeBase": 0.0,
                                     "activeRows": 0, "orders": set()})
        if is_active:
            d["gmv"] += gmv
            d["settle"] += settle
            d["cogs"] += cogs
            d["shirts"] += shirts
            d["taxFeeBase"] += tax_base
            d["activeRows"] += 1
            if order:
                d["orders"].add(order)
            key = f"{res.get('family')}|||{res.get('cost_key')}"
            a = audit.setdefault(key, {"family": res.get("family"), "costKey": res.get("cost_key"), "unitCost": res.get("unit_cost"),
                                       "rows": 0, "lineQty": 0, "shirts": 0, "cogs": 0.0, "gmv": 0.0, "settle": 0.0,
                                       "taxFeeBase": 0.0, "unmatched": res.get("unit_cost") is None})
            a["rows"] += 1
            a["lineQty"] += line_qty
            a["shirts"] += shirts
            a["cogs"] += cogs
            a["gmv"] += gmv
            a["settle"] += settle
            a["taxFeeBase"] += tax_base

    dates = sorted(by_date.values(), key=lambda x: x["date"])
    for d in dates:
        d["orderCount"] = len(d["orders"])
        d["orders"] = sorted(d["orders"])
    return {
        "headerRow": hr, "dates": dates, "detail": detail, "warnings": warnings,
        "audit": sorted(audit.values(), key=lambda x: -x["cogs"]),
        "diagnostics": {
            "totalRows": tot_rows, "activeRows": active_rows, "refundedRows": refunded_rows,
            "totalOrders": len(all_orders), "activeOrders": len(active_orders), "actualRefund": actual_refund,
            "grossSeller": gross_seller, "actualRefundRate": (actual_refund / gross_seller) if gross_seller else 0,
            "bundleRows": bundle_rows, "extraShirtsFromBundles": extra_shirts, "totalTaxFeeBase": total_tax_base,
        },
    }


# ------------------------------------------------------------------ P&L


def allocate_ads(dates: Sequence[Mapping], a: Mapping, ads_by_date: Mapping[str, float] | None = None,
                 pool: float | None = None) -> dict[str, float]:
    """Spread the ADS pool over the automatic days (equal or by GMV); explicit per-day values win."""
    total = float(a.get("adsTotal", 0) if pool is None else pool)
    res: dict[str, float] = {}
    if dates:
        if a.get("allocation") == "equal":
            for d in dates:
                res[d["date"]] = total / len(dates)
        else:
            g = sum(d["gmv"] for d in dates)
            for d in dates:
                res[d["date"]] = (total * d["gmv"] / g) if g else 0.0
    for d in dates:
        if ads_by_date and d["date"] in ads_by_date:
            res[d["date"]] = max(0.0, float(ads_by_date[d["date"]] or 0))
    return res


def day_row(d: Mapping, ads_raw: float, a: Mapping) -> dict:
    """BR-01 for one day (shared by automatic and manual days)."""
    r = float(a.get("returnRate", 0))
    ops_rate = float(a.get("opsRate", 0))
    ads_vat = float(a.get("adsVat", 0))
    ads_tax = ads_raw * ads_vat
    ads_actual = ads_raw + ads_tax
    gmv, settle, cogs = float(d["gmv"]), float(d["settle"]), float(d["cogs"])
    gmv_after, settle_after, cogs_after = gmv * (1 - r), settle * (1 - r), cogs * (1 - r)
    refund_loss = settle * r
    ops = gmv_after * ops_rate
    tax_base = float(d.get("taxFeeBase") or 0)
    tax_extra = calc_tax_increment(tax_base, d["date"], a)
    tax_deduction = tax_extra if a.get("taxTreatment") == "reserve" else 0.0
    profit_pre_base = settle - cogs - ads_actual - ops
    profit_after_base = settle_after - cogs_after - ads_actual - ops
    profit_pre = profit_pre_base - tax_deduction
    profit_after = profit_after_base - tax_deduction
    profit_after_reserve = profit_after_base - tax_extra
    return {
        **{k: v for k, v in d.items() if k != "orders"},
        "adsRaw": ads_raw, "adsTax": ads_tax, "adsActual": ads_actual, "gmvAfter": gmv_after, "settleAfter": settle_after,
        "cogsAfter": cogs_after, "refundLoss": refund_loss, "ops": ops, "taxFeeBase": tax_base, "taxExtra": tax_extra,
        "taxDeduction": tax_deduction, "profitPreBase": profit_pre_base, "profitAfterBase": profit_after_base,
        "profitAfterReserve": profit_after_reserve, "profitPre": profit_pre, "profitAfter": profit_after,
        "adsRatio": ads_actual / gmv if gmv else 0, "cogsRatio": cogs / gmv if gmv else 0,
        "taxGmvRatio": tax_extra / gmv if gmv else 0, "profitPreRatio": profit_pre / gmv if gmv else 0,
        "profitNetRatio": profit_after / settle_after if settle_after else 0,
    }


TOTAL_KEYS = ["gmv", "gmvAfter", "settle", "settleAfter", "refundLoss", "adsRaw", "adsTax", "adsActual", "cogs", "cogsAfter",
              "taxFeeBase", "taxExtra", "taxDeduction", "ops", "profitPre", "profitAfter", "profitAfterReserve", "shirts"]


def totals(daily: Sequence[Mapping]) -> dict:
    t = {k: sum(float(d.get(k) or 0) for d in daily) for k in TOTAL_KEYS}
    t["orders"] = sum(int(d.get("orderCount") or 0) for d in daily)
    t["adsRatio"] = t["adsActual"] / t["gmv"] if t["gmv"] else 0
    t["cogsRatio"] = t["cogs"] / t["gmv"] if t["gmv"] else 0
    t["taxGmvRatio"] = t["taxExtra"] / t["gmv"] if t["gmv"] else 0
    t["profitPreRatio"] = t["profitPre"] / t["gmv"] if t["gmv"] else 0
    t["profitNetRatio"] = t["profitAfter"] / t["settleAfter"] if t["settleAfter"] else 0
    t["avgProfit"] = t["profitPre"] / len(daily) if daily else 0
    return t


def calc_pnl(parsed_dates: Sequence[Mapping], a: Mapping, ads_by_date: Mapping[str, float] | None = None,
             manual_days: Sequence[Mapping] | None = None) -> dict:
    """Automatic P&L, with enabled manual days replacing the automatic data of the SAME day (BR-09).

    manual day: date, enabled, gmv, settle, cogs, ads, shirts, orders, fee_base, ads_in_file_total,
    source_note. The ADS pool of the remaining automatic days is reduced by ``ads_in_file_total``
    so an ADS amount that is already part of the source total is not subtracted twice (FR-TT-04).
    """
    manual = {m["date"]: m for m in (manual_days or []) if m.get("enabled", True)}
    auto = [d for d in parsed_dates if d["date"] not in manual]
    pool = float(a.get("adsTotal", 0)) - sum(float(m.get("ads_in_file_total") or 0) for m in manual.values())
    warnings: list[str] = []
    if pool < 0 and float(a.get("adsTotal", 0)) > 0:
        warnings.append("ADS đã nằm trong nguồn của các ngày nhập tay vượt tổng ADS; pool ADS tự động được đưa về 0.")
        pool = 0.0
    ads = allocate_ads(auto, a, ads_by_date, pool)
    daily = [dict(day_row(d, float(ads.get(d["date"], 0)), a), source="auto") for d in auto]
    for m in manual.values():
        d = {"date": m["date"], "gmv": float(m.get("gmv") or 0), "settle": float(m.get("settle") or 0),
             "cogs": float(m.get("cogs") or 0), "shirts": int(m.get("shirts") or 0), "taxFeeBase": float(m.get("fee_base") or 0),
             "orderCount": int(m.get("orders") or 0)}
        row = day_row(d, float(m.get("ads") or 0), a)
        row.update(source="manual", sourceNote=m.get("source_note", ""))
        daily.append(row)
    daily.sort(key=lambda x: x["date"])
    return {"daily": daily, "total": totals(daily), "assumptions": dict(a), "warnings": warnings,
            "manualDays": sorted(manual)}


# ------------------------------------------------------------------ ADS campaigns (VIDEO GMV Max)


def _header_index(headers: Sequence[str], aliases: Sequence[str]) -> int:
    h = [norm(x) for x in headers]
    for al in aliases:
        if norm(al) in h:
            return h.index(norm(al))
    return -1


def canonical_product_code(code: str) -> str:
    c = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    if c in ("MIU22", "MIU23"):
        return "MIU2322"
    if c in ("MAN86", "MAN88"):
        return "MAN8688"
    return c


def extract_campaign_codes(name: str) -> list[str]:
    s = norm(name)
    found: list[str] = []
    for m in re.finditer(r"(?:^|[^A-Z0-9])((?:MIU|MAN)\s*[-_ ]?\s*\d{1,5})(?=$|[^A-Z0-9])", s):
        c = canonical_product_code(m.group(1))
        if c and c not in found:
            found.append(c)
    return found


def campaign_is_active(status: str, spend: float, has_status: bool) -> bool:
    if not has_status:
        return spend > 0
    s = norm(status)
    if re.search(r"TAM DUNG|DA DUNG|DUNG HOAT DONG|PAUSED|STOPPED|ENDED|INACTIVE|DISABLED", s):
        return False
    if re.search(r"DANG CHAY|DANG HOAT DONG|HOAT DONG|RUNNING|ACTIVE|DELIVERING|ENABLED", s):
        return True
    return spend > 0


def parse_campaign_rows(rows: Sequence[Sequence[Any]]) -> dict:
    hr = -1
    for i, r in enumerate(rows[:30]):
        hs = [str(x or "").strip() for x in (r or [])]
        if _header_index(hs, CAMPAIGN_ALIASES["name"]) >= 0 and _header_index(hs, CAMPAIGN_ALIASES["spend"]) >= 0:
            hr = i
            break
    if hr < 0:
        raise ValueError("Không tìm thấy dòng tiêu đề file chiến dịch TikTok (cần có “Tên chiến dịch” và “Chi phí”).")
    headers = [str(x or "").strip() for x in rows[hr]]
    ix = {k: _header_index(headers, al) for k, al in CAMPAIGN_ALIASES.items()}
    has_status = ix["status"] >= 0
    campaigns, warnings = [], []
    by_code: dict[str, dict] = {}
    for r in rows[hr + 1:]:
        if not r or not any(str(v if v is not None else "").strip() for v in r):
            continue
        name = str(r[ix["name"]] or "").strip() if ix["name"] < len(r) else ""
        if not name:
            continue

        def g(k: str, default: float = 0.0) -> float:
            return max(0.0, as_num(r[ix[k]])) if ix[k] >= 0 and ix[k] < len(r) else default

        spend = g("spend")
        net_spend = g("netSpend", spend) if ix["netSpend"] >= 0 else spend
        orders, gross = g("orders"), g("gross")
        status = str(r[ix["status"]] or "") if has_status and ix["status"] < len(r) else ""
        codes = extract_campaign_codes(name)
        active = campaign_is_active(status, spend, has_status)
        include, code, reason = False, "", ""
        if not active:
            reason = "Không phát sinh chi phí trong kỳ" if spend <= 0 else "Không ở trạng thái đang chạy"
        elif not codes:
            reason = "Campaign đang chạy nhưng tên không có mã MIU/MAN"
            warnings.append({"type": "campaign", "reason": reason, "name": name, "spend": spend})
        elif len(codes) > 1:
            reason = f"Campaign có nhiều mã ({', '.join(codes)}) — không tự chia chi phí"
            warnings.append({"type": "campaign", "reason": reason, "name": name, "spend": spend})
        else:
            include, code, reason = True, codes[0], "Đã ghép"
        campaigns.append({"name": name, "spend": spend, "netSpend": net_spend, "orders": orders, "gross": gross,
                          "status": status, "codes": codes, "code": code, "active": active, "include": include, "reason": reason})
        if include:
            g_ = by_code.setdefault(code, {"code": code, "campaignCount": 0, "campaignNames": [], "spend": 0.0,
                                           "netSpend": 0.0, "orders": 0.0, "gross": 0.0})
            g_["campaignCount"] += 1
            g_["campaignNames"].append(name)
            g_["spend"] += spend
            g_["netSpend"] += net_spend
            g_["orders"] += orders
            g_["gross"] += gross
    groups = sorted(({**x, "tiktokRoi": x["gross"] / x["spend"] if x["spend"] else 0,
                      "cpa": x["spend"] / x["orders"] if x["orders"] else 0} for x in by_code.values()),
                    key=lambda x: -x["spend"])
    return {"campaigns": campaigns, "groups": groups, "warnings": warnings,
            "total_spend": sum(c["spend"] for c in campaigns if c["include"])}
