"""Shopee provisional P&L from Order.all + ADS reports (SRS FR-SP-01/02, BR-02).

Port of the baseline "Shopee provisional engine v1". Records are dicts of raw sheet columns
(``fields``); the resolver is the shared COGS resolver from :mod:`variant_cost`.
"""
from __future__ import annotations

import re
from datetime import date as _date, timedelta
from typing import Any, Callable, Iterable, Mapping, Sequence

from .common import date_range, norm, parse_num, to_iso_date
from .variant_cost import CostResolver, bundle_qty

_CODE = re.compile(r"(?:MIU|MAN)\d{2,6}")


def value(obj: Mapping[str, Any], *keys: str) -> Any:
    """First non-empty cell whose header matches one of ``keys`` (accent/case-insensitive)."""
    if not obj:
        return ""
    idx: dict[str, str] = {}
    for k in obj.keys():
        idx.setdefault(norm(k), k)
    for key in keys:
        real = idx.get(norm(key))
        if real is not None and obj[real] not in ("", None):
            return obj[real]
    return ""


def money(obj: Mapping[str, Any], *keys: str) -> float:
    return parse_num(value(obj, *keys))


def revenue_line(f: Mapping[str, Any]) -> float:
    for k, v in f.items():
        if norm(k) == "TONG SO TIEN NGUOI MUA THANH TOAN":
            return parse_num(v)
    return money(f, "Giá ưu đãi", "Thành tiền sản phẩm", "Doanh thu dòng SP (VND)")


def code_from(title: str, sku: str) -> str:
    sku_codes = _CODE.findall(str(sku or "").upper())
    name_codes = _CODE.findall(str(title or "").upper())
    return (name_codes[-1] if name_codes else None) or (sku_codes[-1] if sku_codes else None) or "UNKNOWN"


def campaign_code(raw: Mapping[str, Any]) -> dict:
    f = raw.get("fields", raw)
    name = str(value(f, "Tên Dịch vụ Hiển thị", "Tên dịch vụ hiển thị", "Tên chiến dịch", "Campaign name", "Campaign") or "")
    found = list(dict.fromkeys(_CODE.findall(name.upper())))
    if re.search(r"cấp độ shop|cap do shop|shop\s*level|tự động chọn sản phẩm", name, re.I):
        return {"name": name, "code": "SHOP", "reason": "shop"}
    return {"name": name, "code": found[0] if len(found) == 1 else "",
            "reason": "multiple" if len(found) > 1 else ("unmapped" if not found else "product")}


def estimate(
    source_rows: Iterable[Mapping[str, Any]],
    ad_rows: Sequence[Mapping[str, Any]],
    *,
    date_from: str,
    date_to: str,
    resolver: CostResolver,
    agency_rate: float = 0,
    return_rate: float = 5,
    agency_base: str = "net-sales",
    return_cost_recovery: float = 100,
    ads_vat_rate: float = 0,
    expenses: float = 0,
) -> dict:
    f_rate = min(1.0, max(0.0, return_rate / 100))
    a_rate = min(1.0, max(0.0, agency_rate / 100))
    recover = min(1.0, max(0.0, return_cost_recovery / 100))
    ad_tax = max(0.0, ads_vat_rate / 100)

    groups: dict[str, dict] = {}
    warnings: list[str] = []
    missing_cost_details: list[dict] = []
    combo_review: list[dict] = []
    input_lines = invalid_lines = unknown_cost_lines = suspicious_bundle = 0

    for record in source_rows:
        f = record.get("fields", record)
        order = str(record.get("order") or value(f, "Mã đơn hàng", "Order ID") or "").strip()
        dated = to_iso_date(record.get("date") or value(f, "Ngày đặt hàng", "Ngày tạo đơn"))
        if not order or not dated:
            invalid_lines += 1
            continue
        if dated < date_from or dated > date_to:
            continue
        input_lines += 1
        status = str(value(f, "Trạng Thái Đơn Hàng", "Trạng thái đơn hàng") or "")
        canceled = bool(re.search(r"DA HUY|CANCEL", norm(status)))
        item = str(value(f, "Tên sản phẩm") or "")
        variation = str(value(f, "Tên phân loại hàng", "Tên phân loại") or "")
        seller_sku = str(value(f, "SKU phân loại hàng", "SKU phân loại") or "")
        q = max(0.0, money(f, "Số lượng"))
        ret_qty = min(q, max(0.0, money(f, "Số lượng sản phẩm được hoàn trả")))
        ret_status = str(value(f, "Trạng thái Trả hàng/Hoàn tiền", "Trạng thái trả hàng/hoàn tiền") or "")
        return_maybe = bool(ret_status) and not re.search(r"KHONG|NONE|CHUA|NO RETURN", norm(ret_status))
        code = code_from(item, seller_sku)
        res = resolver(f"{item} {code}", f"{variation} {seller_sku}", 1)
        mult = max(1, int(res.get("bundle_qty") or bundle_qty(variation) or 1))
        unit_cost = None if res.get("unit_cost") is None else max(0.0, float(res["unit_cost"])) * (1 if res.get("source") == "structure" else mult)
        combo_suspected = bool(re.search(r"\bSET\b|COMBO|PACK|BO\s+\d|KEM\s+AO", norm(item))) and mult == 1 and not re.search(r"\bLE\b", norm(variation))

        if not canceled and q > 0 and unit_cost is None:
            unknown_cost_lines += 1
            missing_cost_details.append({"order": order, "date": dated, "title": item, "variation": variation, "sellerSku": seller_sku,
                                         "code": code, "qty": q, "returned": ret_qty, "mult": mult,
                                         "reason": res.get("reason") or "Chưa có giá vốn", "comboSuspected": combo_suspected})
        if not canceled and q > 0 and combo_suspected:
            suspicious_bundle += 1
            combo_review.append({"order": order, "date": dated, "title": item, "variation": variation, "code": code, "qty": q, "mult": mult})

        gross = revenue_line(f)
        per_item = gross / q if q > 0 else 0.0
        g = groups.get(order)
        if g is None:
            g = {"order": order, "date": dated, "status": status, "canceled": canceled, "lines": 0, "qty": 0.0, "returnQty": 0.0,
                 "gmv": 0.0, "gross": 0.0, "returnedRevenue": 0.0, "rawCogs": 0.0, "cogsReturned": 0.0, "missingCost": 0, "code": code,
                 "productCodes": set(), "codeRevenue": {}, "feeFixed": 0.0, "feeService": 0.0, "feeTxn": 0.0,
                 "feeReturnShipping": 0.0, "returnFlag": False, "returnFlagUnquantified": False}
            groups[order] = g
        g["lines"] += 1
        g["qty"] += q * mult
        g["returnQty"] += ret_qty * mult
        g["returnFlag"] = g["returnFlag"] or return_maybe
        g["returnFlagUnquantified"] = g["returnFlagUnquantified"] or (return_maybe and ret_qty == 0)
        g["productCodes"].add(code)
        if not canceled:
            g["gross"] += gross
            g["returnedRevenue"] += per_item * ret_qty
            g["gmv"] += per_item * (q - ret_qty)
            g["codeRevenue"][code] = g["codeRevenue"].get(code, 0.0) + per_item * (q - ret_qty)
            if unit_cost is None:
                g["missingCost"] += 1
            else:
                g["rawCogs"] += unit_cost * q
                g["cogsReturned"] += unit_cost * ret_qty
        # order-level fees repeat on every SKU row: keep the max non-zero (counted once)
        for key, label in (("feeFixed", "Phí cố định"), ("feeService", "Phí Dịch Vụ"), ("feeTxn", "Phí xử lý giao dịch"),
                           ("feeReturnShipping", "Phí vận chuyển trả hàng (đơn Trả hàng/hoàn tiền)")):
            g[key] = max(g[key], abs(money(f, label)))

    valid = [x for x in groups.values() if not x["canceled"]]
    canceled_orders = [x for x in groups.values() if x["canceled"]]
    returned = [x for x in valid if x["returnQty"] > 0]
    valid_by_code: dict[str, float] = {}
    revenue_base = sum(o["gmv"] for o in valid)
    for o in valid:
        codes = list(o["productCodes"])
        single = codes[0] if len(codes) == 1 and codes[0] != "UNKNOWN" else ""
        o["code"] = single or ("MIXED" if len(codes) > 1 else "UNKNOWN")
        for c, v in o["codeRevenue"].items():
            valid_by_code[c] = valid_by_code.get(c, 0.0) + v

    # ---- ADS: only verified, in-range periods that fully and uniquely cover the date range
    all_ads = [r for r in ad_rows if r.get("periodVerified") is True and r.get("periodStart") and r.get("periodEnd")
               and r["periodStart"] <= date_to and r["periodEnd"] >= date_from]
    eligible = [r for r in all_ads if r["periodStart"] >= date_from and r["periodEnd"] <= date_to]
    range_dates: set[str] = set()
    coverage: dict[str, dict] = {}
    overlap_ads = False
    for r in eligible:
        key = f"{r['periodStart']}|{r['periodEnd']}"
        if key not in coverage:
            coverage[key] = {"from": r["periodStart"], "to": r["periodEnd"], "rows": 0, "spend": 0.0}
            for d in date_range(r["periodStart"], r["periodEnd"], 366):
                if d in range_dates:
                    overlap_ads = True
                range_dates.add(d)
        coverage[key]["rows"] += 1
        coverage[key]["spend"] += money(r.get("fields", r), "Chi phí", "Cost", "Spend")
    full_dates = date_range(date_from, date_to, 370)
    ads_complete = bool(eligible) and all(d in range_dates for d in full_dates) and not overlap_ads
    all_ads_spend = sum(max(0.0, money(r.get("fields", r), "Chi phí", "Cost", "Spend")) for r in eligible)
    use_ads = all_ads_spend if ads_complete else 0.0
    ads_pools: dict[str, float] = {}
    general_ads = 0.0
    if ads_complete:
        for row in eligible:
            spend = max(0.0, money(row.get("fields", row), "Chi phí", "Cost", "Spend"))
            c = campaign_code(row)
            if c["code"] != "SHOP" and c["code"] and valid_by_code.get(c["code"], 0) > 0:
                ads_pools[c["code"]] = ads_pools.get(c["code"], 0.0) + spend
            else:
                general_ads += spend

    daily: dict[str, dict] = {}
    line_items: list[dict] = []
    products: dict[str, dict] = {}
    totals = {k: 0.0 for k in ("gmv", "gross", "returnedRevenue", "returnReserve", "fees", "returnShipping", "agency", "cogs",
                               "adsActual", "profitAfter")}
    for o in valid:
        revenue = o["gmv"]
        reserve = revenue * f_rate
        sales_after = revenue - reserve
        fees = o["feeFixed"] + o["feeService"] + o["feeTxn"] + o["feeReturnShipping"]
        cogs = o["rawCogs"] - recover * o["cogsReturned"] - recover * f_rate * (o["rawCogs"] - o["cogsReturned"])
        agency_basis = max(0.0, sales_after - fees) if agency_base == "post-fees" else sales_after
        agency = agency_basis * a_rate
        ads_before = 0.0
        if ads_complete:
            specific = 0.0
            for c, v in o["codeRevenue"].items():
                tot = valid_by_code.get(c, 0.0)
                spend = ads_pools.get(c, 0.0)
                if tot and spend:
                    specific += spend * v / tot
            ads_before = specific + general_ads * (revenue / revenue_base if revenue_base else 0)
        ads = ads_before * (1 + ad_tax)
        profit = sales_after - fees - cogs - ads - agency
        entry = {"date": o["date"], "order": o["order"], "status": o["status"], "code": o["code"], "qty": o["qty"],
                 "returnQty": o["returnQty"], "gmv": revenue, "gross": o["gross"], "returnedRevenue": o["returnedRevenue"],
                 "returnReserve": reserve, "fees": fees, "returnShipping": o["feeReturnShipping"], "agency": agency,
                 "cogs": cogs, "ads": ads, "profit": profit, "missingCost": o["missingCost"],
                 "returnFlagUnquantified": o["returnFlagUnquantified"]}
        line_items.append(entry)
        d = daily.setdefault(o["date"], {"date": o["date"], "gmv": 0.0, "orders": 0, "fees": 0.0, "ads": 0.0, "cogs": 0.0,
                                         "profit": 0.0, "agency": 0.0, "returnReserve": 0.0})
        for k in ("gmv", "fees", "ads", "cogs", "profit", "agency", "returnReserve"):
            d[k] += entry[k]
        d["orders"] += 1
        pr = products.setdefault(o["code"], {"code": o["code"], "gmv": 0.0, "ads": 0.0, "fees": 0.0, "cogs": 0.0, "agency": 0.0,
                                             "profit": 0.0, "orders": 0})
        for k in ("gmv", "ads", "fees", "cogs", "agency", "profit"):
            pr[k] += entry[k]
        pr["orders"] += 1
        for k in ("gmv", "gross", "returnedRevenue", "returnReserve", "fees", "returnShipping", "agency", "cogs"):
            totals[k] += entry[k]
        totals["adsActual"] += ads
        totals["profitAfter"] += profit
    totals.update({"adsBeforeTax": use_ads, "adsVat": use_ads * ad_tax, "orders": len(valid), "canceledOrders": len(canceled_orders),
                   "returnedOrders": len(returned), "skuLines": input_lines, "missingCostLines": unknown_cost_lines})
    totals["settle"] = totals["gmv"] - totals["fees"] - totals["returnReserve"] - totals["agency"]
    unmatched_ads = use_ads * (1 + ad_tax) if ads_complete and revenue_base == 0 else 0.0
    if unmatched_ads and full_dates:
        totals["adsActual"] += unmatched_ads
        totals["profitAfter"] -= unmatched_ads
        daily[full_dates[0]] = {"date": full_dates[0], "gmv": 0.0, "orders": 0, "fees": 0.0, "ads": unmatched_ads, "cogs": 0.0,
                                "profit": -unmatched_ads, "agency": 0.0, "returnReserve": 0.0}
    if not ads_complete:
        warnings.append("Các báo cáo ADS Shopee bị chồng kỳ, chưa tự trừ quảng cáo để tránh tính hai lần." if overlap_ads
                        else "Chưa có báo cáo ADS khớp đủ ngày trong kỳ: P&L chưa bao gồm quảng cáo.")
    if not eligible and ad_rows:
        warnings.append("Có dữ liệu ADS nhưng ngoài kỳ bán hàng đang chọn. Không tự trừ quảng cáo khác ngày.")
    if unknown_cost_lines:
        warnings.append(f"{unknown_cost_lines} dòng SKU thiếu giá vốn; lợi nhuận hiện tại CHƯA TRỪ đủ giá vốn.")
    if suspicious_bundle:
        warnings.append(f"{suspicious_bundle} dòng sản phẩm có dấu hiệu set/combo nhưng chưa xác nhận số món và cost gói.")
    if any(o["returnFlagUnquantified"] for o in valid):
        warnings.append("Có yêu cầu hoàn/trả không có số lượng hoàn rõ ràng; cần xem lại từng đơn.")
    extra = max(0.0, float(expenses or 0))
    return {
        "type": "raw-provisional",
        "daily": sorted(daily.values(), key=lambda x: x["date"]),
        "orders": line_items,
        "codes": sorted(products.values(), key=lambda x: -x["gmv"]),
        "total": totals,
        "additional": {"total": extra},
        "profit": totals["profitAfter"] - extra,
        "warnings": warnings,
        "notes": ["Phí vận chuyển (dự kiến) trong Order.all không đồng nghĩa shop chịu toàn bộ, nên không tự trừ thêm."],
        "quality": {
            "adsComplete": ads_complete, "adsOverlapping": overlap_ads, "adsPeriods": list(coverage.values()),
            "missingCostLines": unknown_cost_lines, "missingCostDetails": missing_cost_details, "comboReviewDetails": combo_review,
            "suspiciousBundle": suspicious_bundle, "rows": input_lines, "validOrders": len(valid),
            "canceledOrders": len(canceled_orders), "returnOrders": len(returned),
            "missingDates": [d for d in full_dates if d not in range_dates],
            "ready": ads_complete and not unknown_cost_lines and not suspicious_bundle and not invalid_lines,
        },
    }
