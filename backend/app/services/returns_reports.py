"""Reports & return rate, and the reconciliation of expected vs received returns.

Return rate = returned units / units sold in the same period. "Units sold" comes from ``services.inventory.units_sold_by_day_code``
(TikTok/Shopee from imported files, Retail, wholesale/internal); note that for Shopee the ledger already nets out the quantity the
marketplace reports as returned, so the rate is a conservative indication, not an official platform figure.
Money values are estimates (Finance cost per sale unit as in Retail; lines without a cost are counted separately).
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines import returns as eng
from ..models_returns import ReturnCase
from . import inventory as inv
from . import returns as svc
from . import returns_orders

UNKNOWN = "Chưa rõ"


sku_family_map = svc.sku_family_map


def cases_in_period(db: Session, ws: uuid.UUID, d_from: str, d_to: str, include_cancelled: bool = False) -> list[ReturnCase]:
    q = select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.return_date >= date.fromisoformat(d_from),
                                 ReturnCase.return_date <= date.fromisoformat(d_to))
    if not include_cancelled:
        q = q.where(ReturnCase.status != "cancelled")
    return list(db.scalars(q))


def _rate_row(name: str, units: int, sold: int | None, **extra) -> dict:
    return {"name": name, "returned_units": units, "units_sold": sold, "return_rate": eng.pct(units, sold) if sold else None, **extra}


def overview(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict:
    svc.ensure_defaults(db, ws)
    conds, reasons = svc.conditions_map(db, ws), svc.reasons_map(db, ws)
    cases = cases_in_period(db, ws, d_from, d_to)
    sold_day = inv.units_sold_by_day_code(db, ws, d_from, d_to)
    fam = sku_family_map(db, ws)
    sold_total = 0
    sold_ch: dict[str, int] = defaultdict(int)
    sold_code: dict[str, int] = defaultdict(int)
    sold_week: dict[str, int] = defaultdict(int)
    for (day, code), by in sold_day.items():
        n = sum(by.values())
        sold_total += n
        sold_code[code] += n
        sold_week[eng.week_start(day)] += n
        for ch, q in by.items():
            sold_ch[ch] += q

    cost_cache: dict[tuple[str, str], int | None] = {}

    def cost(code: str, var: str) -> int | None:
        k = (code, var)
        if k not in cost_cache:
            cost_cache[k] = svc._unit_cost(db, ws, code, var, fam)  # noqa: SLF001 - same resolution as retail
        return cost_cache[k]

    tot_units = good = damaged = missing = restocked = physical_inspected = 0
    value_lost = value_recovered = 0
    unknown_cost_lines = 0
    claim_open = claim_paid = claims_filed = 0
    ch_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0})
    code_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0, "lost": 0, "restocked": 0})
    reason_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0, "side": None})
    carrier_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0, "lost": 0, "claims": 0})
    week_u: dict[str, int] = defaultdict(int)
    cond_u: dict[str, int] = defaultdict(int)
    for c in cases:
        items = [svc.item_dict(i, conds) for i in c.items]
        units = sum(eng.returned_units(i) for i in items)
        tot_units += units
        chn = c.order_channel or "khac"
        ch_u[chn]["units"] += units
        ch_u[chn]["cases"] += 1
        r = reasons.get(c.reason_id) if c.reason_id else None
        rn = r["label"] if r else (c.reason_text or UNKNOWN)
        reason_u[rn]["units"] += units
        reason_u[rn]["cases"] += 1
        reason_u[rn]["side"] = r["side"] if r else None
        cn = c.carrier or UNKNOWN
        carrier_u[cn]["units"] += units
        carrier_u[cn]["cases"] += 1
        if c.claim_status != "none":
            carrier_u[cn]["claims"] += 1
            claims_filed += 1
        if c.claim_status in ("filed", "approved"):
            claim_open += c.claim_amount
        if c.claim_status == "paid":
            claim_paid += c.claim_paid_amount
        week_u[eng.week_start(c.return_date.isoformat())] += units
        inspected = c.status in ("inspected", "resolved", "closed")
        for i in items:
            f = eng.code_family(i["product_code"], fam)
            u = eng.returned_units(i)
            code_u[f]["units"] += u
            code_u[f]["cases"] += 1
            if i["condition_label"]:
                cond_u[i["condition_label"]] += i["qty_received"]
            if inspected:
                good += i["qty_good"]
                damaged += i["qty_damaged"]
                missing += i["qty_missing"]
                physical_inspected += i["physical"]
                restocked += i["restocked_qty"]
                lost = eng.lost_units(i)
                code_u[f]["lost"] += lost
                code_u[f]["restocked"] += i["restocked_qty"]
                carrier_u[cn]["lost"] += lost
                if lost or i["restocked_qty"]:
                    unit_cost = cost(i["product_code"], i["variation"])
                    if unit_cost is None:
                        unknown_cost_lines += 1
                    else:
                        value_lost += lost * unit_cost
                        value_recovered += i["restocked_qty"] * unit_cost

    by_channel = sorted((_rate_row(k, v["units"], sold_ch.get(k) if k != "khac" else None, cases=v["cases"]) for k, v in ch_u.items()),
                        key=lambda r: -r["returned_units"])
    by_product = sorted((_rate_row(k, v["units"], sold_code.get(k), lines=v["cases"], lost_units=v["lost"], restocked_units=v["restocked"])
                         for k, v in code_u.items()), key=lambda r: -r["returned_units"])[:100]
    by_reason = sorted(({"name": k, "side": v["side"], "returned_units": v["units"], "cases": v["cases"],
                         "share": eng.pct(v["units"], tot_units), "return_rate": eng.pct(v["units"], sold_total)} for k, v in reason_u.items()),
                       key=lambda r: -r["returned_units"])
    by_carrier = sorted(({"name": k, "returned_units": v["units"], "cases": v["cases"], "lost_units": v["lost"], "claims": v["claims"],
                          "share": eng.pct(v["units"], tot_units)} for k, v in carrier_u.items()), key=lambda r: -r["returned_units"])
    weeks = sorted(set(week_u) | set(sold_week))
    by_week = [{"week": w, "returned_units": week_u.get(w, 0), "units_sold": sold_week.get(w, 0),
                "return_rate": eng.pct(week_u.get(w, 0), sold_week.get(w, 0))} for w in weeks]
    counts: dict[str, int] = defaultdict(int)
    for c in cases:
        counts[c.status] += 1
    return {
        "from": d_from, "to": d_to,
        "totals": {
            "cases": len(cases), "returned_units": tot_units, "units_sold": sold_total, "return_rate": eng.pct(tot_units, sold_total),
            "inspected_physical_units": physical_inspected, "good_units": good, "damaged_units": damaged, "missing_units": missing,
            "restocked_units": restocked, "recovery_rate": eng.pct(restocked, physical_inspected),
            "value_lost_estimate": int(value_lost), "value_recovered_estimate": int(value_recovered), "claim_paid": int(claim_paid),
            "net_value_lost_estimate": int(value_lost - claim_paid), "claim_open_value": int(claim_open), "claims": claims_filed,
            "lines_without_cost": unknown_cost_lines,
        },
        "by_status": dict(counts), "by_channel": by_channel, "by_product": by_product, "by_reason": by_reason, "by_carrier": by_carrier,
        "by_week": by_week, "by_condition": sorted(({"name": k, "units": v} for k, v in cond_u.items()), key=lambda r: -r["units"]),
        "notes": [
            "Tỷ lệ hoàn = số lượng hoàn ÷ số lượng bán cùng kỳ (tính từ đơn đã nhập / đơn bán lẻ / sỉ). Với Shopee, số lượng bán đã trừ phần sàn báo hoàn trả.",
            "Giá trị thiệt hại và giá trị thu hồi là ước tính theo giá vốn hiện hành trong Tài chính (cùng cách tính của Bán lẻ); "
            f"{unknown_cost_lines} dòng chưa có giá vốn không được tính.",
            "Dữ liệu hoàn lấy từ file đã nhập, hồ sơ tạo tay và kiện đã quét; chưa có kết nối API sàn / đơn vị vận chuyển.",
        ],
    }


# ----------------------------------------------------------------------------- reconcile

def _brief(c: ReturnCase, conds: dict[int, dict]) -> dict:
    items = [svc.item_dict(i, conds) for i in c.items]
    exp = sum(i["qty_expected"] for i in items)
    phys = sum(i["physical"] for i in items)
    return {"id": str(c.id), "number": c.number, "tracking_code": c.tracking_code, "order_number": c.order_number, "order_channel": c.order_channel,
            "carrier": c.carrier, "status": c.status, "status_label": eng.STATUS_LABEL[c.status], "return_date": c.return_date.isoformat(),
            "age_days": svc.case_age_days(c), "qty_expected": exp, "qty_physical": phys, "variance": phys - exp if c.status in ("inspected", "resolved", "closed") else None,
            "qty_good": sum(i["qty_good"] for i in items), "qty_damaged": sum(i["qty_damaged"] for i in items),
            "qty_missing": sum(i["qty_missing"] for i in items), "unmatched": c.unmatched, "claim_status": c.claim_status,
            "claim_amount": c.claim_amount}


def reconcile(db: Session, ws: uuid.UUID, d_from: str, d_to: str, overdue_days: int = 7, include_cancelled_orders: bool = False) -> dict:
    svc.ensure_defaults(db, ws)
    conds = svc.conditions_map(db, ws)
    today = date.today()
    cases = cases_in_period(db, ws, d_from, d_to)
    expected_side = [c for c in cases if not c.unmatched]
    received = [c for c in expected_side if c.status != "expected"]
    missing = sorted((c for c in expected_side if c.status == "expected" and (today - c.return_date).days > overdue_days), key=lambda c: c.return_date)
    pending_expected = [c for c in expected_side if c.status == "expected"]
    unexpected = [c for c in cases if c.unmatched]
    inspected = [c for c in cases if c.status in ("inspected", "resolved", "closed")]
    briefs = {c.id: _brief(c, conds) for c in cases}
    mismatch = [briefs[c.id] for c in inspected if not c.unmatched and briefs[c.id]["variance"]]
    # orders in the Orders module that have no return case yet
    refs = returns_orders.expected_order_refs(db, ws, d_from, d_to, include_cancelled_orders)
    all_orders = {(c.order_number, c.order_channel) for c in db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.order_number != ""))}
    all_numbers = {n for n, _ in all_orders}
    orders_without_case = [r for r in refs if r["order_number"] not in all_numbers]
    exp_units = sum(briefs[c.id]["qty_expected"] for c in expected_side)
    phys_units = sum(briefs[c.id]["qty_physical"] for c in inspected if not c.unmatched)
    exp_inspected_units = sum(briefs[c.id]["qty_expected"] for c in inspected if not c.unmatched)
    short = sum(-briefs[c.id]["variance"] for c in inspected if not c.unmatched and briefs[c.id]["variance"] and briefs[c.id]["variance"] < 0)
    excess = sum(briefs[c.id]["variance"] for c in inspected if not c.unmatched and briefs[c.id]["variance"] and briefs[c.id]["variance"] > 0)
    damaged = sum(briefs[c.id]["qty_damaged"] for c in inspected)
    all_open_expected = list(db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.status == "expected")))
    all_waiting = list(db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.status.in_(("received", "inspecting")))))
    return {
        "from": d_from, "to": d_to, "overdue_days": overdue_days,
        "summary": {
            "expected_cases": len(expected_side), "received_cases": len(received), "receive_rate": eng.pct(len(received), len(expected_side)),
            "waiting_cases": len(pending_expected), "missing_cases": len(missing), "unexpected_cases": len(unexpected),
            "mismatch_cases": len(mismatch), "expected_units": exp_units, "inspected_expected_units": exp_inspected_units,
            "inspected_physical_units": phys_units, "short_units": short, "excess_units": excess, "damaged_units": damaged,
            "damaged_rate": eng.pct(damaged, phys_units), "orders_without_case": len(orders_without_case),
        },
        "missing": [briefs[c.id] for c in missing], "unexpected": [briefs[c.id] for c in unexpected], "mismatch": mismatch,
        "orders_without_case": orders_without_case[:300],
        "ageing_expected": eng.ageing_buckets(svc.case_age_days(c) for c in all_open_expected),
        "ageing_uninspected": eng.ageing_buckets(svc.case_age_days(c) for c in all_waiting),
        "notes": ["Đối chiếu giữa hồ sơ hoàn dự kiến (file nhập / đơn đã hoàn từ module Đơn hàng) và kiện thực nhận tại kho.",
                  f"“Chưa về” = đã dự kiến hơn {overdue_days} ngày mà chưa nhận kiện. Kiện nhận không có hồ sơ dự kiến nằm ở “Nhận ngoài dự kiến”.",
                  "Chênh lệch số lượng = thực tế (tốt + hỏng) trừ số lượng dự kiến, chỉ tính hồ sơ đã kiểm đếm."],
    }


def today_minus(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()
