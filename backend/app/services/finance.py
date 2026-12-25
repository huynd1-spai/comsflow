"""Glue between the database and the pure engines: settings, cost resolver, per-channel P&L,
expense allocation and the cross-channel overview."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import expenses as exp
from ..engines import retail as retail_engine
from ..engines import shopee as shopee_engine
from ..engines import tiktok as tiktok_engine
from ..engines.common import date_range
from ..engines.variant_cost import make_cost_map, make_resolver

DEFAULT_SETTINGS: dict[str, dict[str, Any]] = {
    "tiktok": {"returnRate": 5, "opsRate": 0, "adsVat": 0, "adsTotal": 0, "allocation": "gmv", "taxPolicyScope": "auto",
               "feeVatMode": "included", "taxTreatment": "settlement", "adsSource": "imported"},
    "shopee": {"returnRate": 5, "agencyRate": 0, "agencyBase": "net-sales", "returnCostRecovery": 100, "adsVatRate": 0},
    "shared": {"tiktokExpenseShare": 50},
}

CHANNELS = ("tiktok", "shopee", "retail")


def get_settings(db: Session, ws: uuid.UUID) -> dict[str, dict[str, Any]]:
    out = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    for row in db.scalars(select(m.Setting).where(m.Setting.workspace_id == ws)):
        out.setdefault(row.key, {}).update(row.value or {})
    return out


def tiktok_assumptions(s: dict) -> dict:
    t = s["tiktok"]
    return tiktok_engine.default_assumptions(
        returnRate=max(0, float(t["returnRate"])) / 100, opsRate=max(0, float(t["opsRate"])) / 100,
        adsVat=max(0, float(t["adsVat"])) / 100, adsTotal=max(0, float(t["adsTotal"])), allocation=t["allocation"],
        taxPolicyScope=t["taxPolicyScope"], feeVatMode=t["feeVatMode"], taxTreatment=t["taxTreatment"])


def build_resolver(db: Session, ws: uuid.UUID):
    unit = [(r.key, float(r.cost)) for r in db.scalars(select(m.UnitCost).where(m.UnitCost.workspace_id == ws))]
    structs = {r.parent_code: {**r.structure} for r in db.scalars(select(m.CostStructure).where(m.CostStructure.workspace_id == ws))}
    return make_resolver(make_cost_map(unit), structs)


def _facts(db: Session, ws: uuid.UUID, kind: str, d_from: str | None = None, d_to: str | None = None) -> list[m.FactRow]:
    q = select(m.FactRow).where(m.FactRow.workspace_id == ws, m.FactRow.kind == kind)
    if d_from:
        q = q.where(m.FactRow.row_date >= date.fromisoformat(d_from))
    if d_to:
        q = q.where(m.FactRow.row_date <= date.fromisoformat(d_to))
    return list(db.scalars(q))


# ---------------------------------------------------------------- ADS pool for TikTok

def tiktok_ads_pool(db: Session, ws: uuid.UUID, d_from: str, d_to: str, source: str) -> dict:
    """Imported VIDEO / LIVE spend prorated to the viewed period; or the manual total."""
    if source == "manual":
        return {"pool": None, "covered_days": [], "periods": [], "source": "manual"}
    kinds = {"imported": ["campaignRows", "tiktokLiveRows"], "video": ["campaignRows"], "live": ["tiktokLiveRows"]}.get(source, [])
    pool, periods, covered = 0.0, [], set()
    view = set(date_range(d_from, d_to))
    for kind in kinds:
        for r in _facts(db, ws, kind):
            p = r.payload
            ps, pe, spend = p.get("periodStart"), p.get("periodEnd"), float(p.get("spend") or 0)
            if not ps or not pe:
                continue
            days = date_range(ps, pe)
            ov = [d for d in days if d in view]
            if not ov or not days:
                continue
            pool += spend * len(ov) / len(days)
            covered.update(ov)
            periods.append({"kind": kind, "from": ps, "to": pe, "spend": spend, "prorated": len(ov) < len(days)})
    return {"pool": pool, "covered_days": sorted(covered), "periods": periods, "source": source}


# ---------------------------------------------------------------- per-channel reports

def tiktok_report(db: Session, ws: uuid.UUID, d_from: str, d_to: str, settings: dict | None = None, resolver=None) -> dict:
    s = settings or get_settings(db, ws)
    a = tiktok_assumptions(s)
    rows = _facts(db, ws, "tiktokRows", d_from, d_to)
    resolver = resolver or build_resolver(db, ws)
    payloads = [r.payload for r in rows]
    headers = sorted({k for p in payloads for k in p.keys()})
    sheet = [headers] + [[p.get(h) for h in headers] for p in payloads] if payloads else []
    parsed = tiktok_engine.parse_rows(sheet, resolver) if sheet else {"dates": [], "detail": [], "warnings": [], "audit": [], "diagnostics": {}}
    manual = [{"date": r.date.isoformat(), "enabled": r.enabled, "gmv": float(r.gmv), "settle": float(r.settle), "cogs": float(r.cogs),
               "ads": float(r.ads), "shirts": r.shirts, "orders": r.orders, "fee_base": float(r.fee_base),
               "ads_in_file_total": float(r.ads_in_file_total), "source_note": r.source_note}
              for r in db.scalars(select(m.ManualPnlDay).where(m.ManualPnlDay.workspace_id == ws, m.ManualPnlDay.channel == "tiktok",
                                                                m.ManualPnlDay.date >= date.fromisoformat(d_from),
                                                                m.ManualPnlDay.date <= date.fromisoformat(d_to)))]
    pool_info = tiktok_ads_pool(db, ws, d_from, d_to, s["tiktok"].get("adsSource", "imported"))
    if pool_info["pool"] is not None:
        a = {**a, "adsTotal": pool_info["pool"]}
    res = tiktok_engine.calc_pnl([d for d in parsed["dates"] if d_from <= d["date"] <= d_to], a, manual_days=manual)
    # days after today cannot have data yet, so they are not "missing"
    view_days = [d for d in date_range(d_from, d_to) if d <= date.today().isoformat()]
    data_days = {d["date"] for d in res["daily"]}
    missing_days = [d for d in view_days if d not in data_days]
    warnings = [w["reason"] for w in parsed["warnings"][:50]] + res["warnings"]
    ads_missing = bool(view_days) and pool_info["source"] != "manual" and not pool_info["periods"]
    if ads_missing:
        warnings.append("Chưa có báo cáo ADS (VIDEO/LIVE) cho kỳ này: lợi nhuận chưa trừ đủ quảng cáo.")
    if missing_days:
        warnings.append(f"Thiếu dữ liệu {len(missing_days)} ngày trong kỳ (nhập file hoặc bù ngày thủ công).")
    return {"channel": "tiktok", "from": d_from, "to": d_to, **res, "diagnostics": parsed.get("diagnostics", {}),
            "audit": parsed.get("audit", []), "ads": pool_info, "missing_days": missing_days, "warnings": warnings,
            "quality": {"ready": not warnings, "missing_days": len(missing_days), "ads_missing": ads_missing,
                        "cost_warnings": len(parsed["warnings"])}}


def shopee_report(db: Session, ws: uuid.UUID, d_from: str, d_to: str, settings: dict | None = None, resolver=None) -> dict:
    s = settings or get_settings(db, ws)
    sp = s["shopee"]
    rows = [r.payload for r in _facts(db, ws, "shopeeRows", d_from, d_to)]
    ads = [{**r.payload} for r in _facts(db, ws, "shopeeAds")]
    resolver = resolver or build_resolver(db, ws)
    res = shopee_engine.estimate(
        rows, ads, date_from=d_from, date_to=d_to, resolver=resolver, agency_rate=float(sp["agencyRate"]),
        return_rate=float(sp["returnRate"]), agency_base=sp["agencyBase"], return_cost_recovery=float(sp["returnCostRecovery"]),
        ads_vat_rate=float(sp["adsVatRate"]))
    return {"channel": "shopee", "from": d_from, "to": d_to, **res}


def _order_dict(o: m.RetailOrder) -> dict:
    return {
        "id": str(o.id), "number": o.number, "date": o.date.isoformat(), "status": o.status, "customer_name": o.customer_name,
        "phone": o.phone, "address": o.address, "source": o.source, "payment_method": o.payment_method, "note": o.note,
        "discount_type": o.discount_type, "discount_value": float(o.discount_value or 0), "shipping_charged": o.shipping_charged,
        "shipping_cost": o.shipping_cost, "other_cost": o.other_cost, "paid_amount": o.paid_amount,
        "version": o.version, "calculation_version": o.calculation_version,
        "created_at": o.created_at.isoformat() if o.created_at else None, "updated_at": o.updated_at.isoformat() if o.updated_at else None,
        "lines": [{"id": ln.id, "product_code": ln.product_code, "product_name": ln.product_name, "variation": ln.variation,
                   "quantity": ln.quantity, "unit_price": ln.unit_price, "discount_type": ln.discount_type,
                   "discount_value": float(ln.discount_value or 0), "cost_mode": ln.cost_mode, "unit_cost": ln.unit_cost,
                   "cost_key": ln.cost_key, "cost_origin": ln.cost_origin, "cost_note": ln.cost_note,
                   "shirts_per_unit": ln.shirts_per_unit, "pants_per_unit": ln.pants_per_unit, "other_per_unit": ln.other_per_unit}
                  for ln in o.lines],
    }


def order_dict(o: m.RetailOrder) -> dict:
    d = _order_dict(o)
    d["amounts"] = retail_engine.order_amounts(d)
    return d


def without_finance(order: dict) -> dict:
    """A retail order for someone who may follow orders but has no finance access: no cost, profit or customer contact."""
    a = order["amounts"]
    return {**order, "finance_hidden": True, "phone": "", "address": "", "shipping_cost": None, "other_cost": None,
            "lines": [{**ln, "unit_cost": None, "cost_key": "", "cost_origin": "", "cost_note": ""} for ln in order["lines"]],
            "amounts": {**a, "cogs": None, "missing_cost": False, "direct_other": None, "profit_before_allocation": None,
                        "allocated_expense": None, "profit": None, "lines": [{**x, "cogs": None} for x in a["lines"]]}}


def retail_report(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict:
    orders = list(db.scalars(select(m.RetailOrder).where(m.RetailOrder.workspace_id == ws, m.RetailOrder.date >= date.fromisoformat(d_from),
                                                          m.RetailOrder.date <= date.fromisoformat(d_to))))
    ds = [_order_dict(o) for o in orders]
    summ = retail_engine.summarize(ds, d_from, d_to)
    drafts = summ["counts"].get("draft", 0)
    warnings = [f"{drafts} đơn Nháp chưa tính vào P&L."] if drafts else []
    return {"channel": "retail", "from": d_from, "to": d_to, **summ, "warnings": warnings,
            "quality": {"ready": True, "draft_orders": drafts}}


# ---------------------------------------------------------------- expenses

def _expense_dict(e: m.Expense) -> dict:
    return {"id": str(e.id), "kind": e.kind, "name": e.name, "category": e.category, "budget_purpose": e.budget_purpose,
            "channel": e.channel, "channels": e.channels, "allocation_shares": e.allocation_shares,
            "period_start": e.period_start.isoformat() if e.period_start else None,
            "period_end": e.period_end.isoformat() if e.period_end else None, "amount": float(e.amount), "status": e.status,
            "allocation_basis": e.allocation_basis, "driver": e.driver,
            "rate_percent": float(e.rate_percent) if e.rate_percent is not None else None,
            "unit_amount": float(e.unit_amount) if e.unit_amount is not None else None, "vat_rate": float(e.vat_rate),
            "vat_included": e.vat_included, "deduct_vat": e.deduct_vat, "note": e.note, "version": e.version}


def expense_dict(e: m.Expense) -> dict:
    return _expense_dict(e)


def channel_bases(reports: dict[str, dict]) -> dict[str, dict[str, dict[str, float]]]:
    """metric -> channel -> date -> value, from the already computed channel reports."""
    out: dict[str, dict[str, dict[str, float]]] = {"gmv": defaultdict(dict), "orders": defaultdict(dict), "shirts": defaultdict(dict)}
    tk = reports.get("tiktok")
    if tk:
        for d in tk["daily"]:
            out["gmv"]["tiktok"][d["date"]] = d["gmv"]
            out["orders"]["tiktok"][d["date"]] = d.get("orderCount", 0)
            out["shirts"]["tiktok"][d["date"]] = d.get("shirts", 0)
    sp = reports.get("shopee")
    if sp:
        for d in sp["daily"]:
            out["gmv"]["shopee"][d["date"]] = d["gmv"]
            out["orders"]["shopee"][d["date"]] = d["orders"]
    rt = reports.get("retail")
    if rt:
        for d in rt["daily"]:
            out["gmv"]["retail"][d["date"]] = d["revenue"]
            out["orders"]["retail"][d["date"]] = d["orders"]
            out["shirts"]["retail"][d["date"]] = d["shirts"]
    return out


def expense_allocation(db: Session, ws: uuid.UUID, d_from: str, d_to: str, reports: dict[str, dict], settings: dict) -> dict:
    """Approved expenses allocated to channels for the viewed period, with an audit trail."""
    share = float(settings["shared"].get("tiktokExpenseShare", 50))
    bases = channel_bases(reports)
    view_days = date_range(d_from, d_to)
    by_channel = {c: 0.0 for c in CHANNELS}
    lines: list[dict] = []
    unmatched: list[dict] = []
    for e in db.scalars(select(m.Expense).where(m.Expense.workspace_id == ws, m.Expense.status == "approved")):
        ed = _expense_dict(e)
        if e.kind == "fixed":
            basis_metric = ed["allocation_basis"]
            basis = bases.get(basis_metric, {}) if basis_metric in bases else None
            a = exp.allocate_fixed(ed, d_from, d_to, basis, share)
            for ch, v in a["by_channel"].items():
                by_channel[ch] += v
                if v:
                    lines.append({"expense_id": ed["id"], "name": ed["name"], "kind": "fixed", "channel": ch, "amount": v})
            for u in a["unmatched"]:
                unmatched.append({"expense_id": ed["id"], "name": ed["name"], **u})
        else:
            for ch in exp.variable_channels(ed):
                if ch not in reports:
                    continue
                if ed["driver"] == "revenue" and ed["rate_percent"]:
                    r = exp.variable_revenue_fee(ed["rate_percent"], bases["gmv"].get(ch, {}), view_days, ed["vat_rate"],
                                                 ed["vat_included"], ed["deduct_vat"])
                    total = r["total"]
                    if r["missing_days"] and not r["rows"]:
                        unmatched.append({"expense_id": ed["id"], "name": ed["name"], "channel": ch, "reason": "Kênh chưa có nguồn doanh thu trong kỳ"})
                        continue
                    if r["partial"]:
                        unmatched.append({"expense_id": ed["id"], "name": ed["name"], "channel": ch,
                                          "reason": f"Chỉ tính phần có nguồn ({len(r['rows'])}/{len(view_days)} ngày)", "partial": True})
                    by_channel[ch] += total
                    lines.append({"expense_id": ed["id"], "name": ed["name"], "kind": "variable-revenue", "channel": ch, "amount": total,
                                  "audit": r["rows"][:400]})
                elif ed["driver"] == "order" and ed["unit_amount"]:
                    n = sum(bases["orders"].get(ch, {}).values())
                    total = exp.variable_order_fee(n, ed["unit_amount"], ed["vat_rate"], ed["vat_included"], ed["deduct_vat"])
                    by_channel[ch] += total
                    lines.append({"expense_id": ed["id"], "name": ed["name"], "kind": "variable-order", "channel": ch, "amount": total,
                                  "orders": n})
    return {"by_channel": by_channel, "total": sum(by_channel.values()), "lines": lines, "unmatched": unmatched}


# ---------------------------------------------------------------- overview

def channel_summary(channel: str, rep: dict, extra: float) -> dict:
    if channel == "tiktok":
        t = rep["total"]
        base = t["profitAfter"]
        return {"channel": channel, "revenue_label": "GMV", "gmv": t["gmv"], "settle": t["settle"], "cogs": t["cogsAfter"],
                "ads": t["adsActual"], "fees": t["gmv"] - t["settle"], "other_direct": t["ops"] + t["taxDeduction"],
                "orders": t.get("orders", 0), "shirts": t["shirts"], "profit_base": base, "additional_expense": extra,
                "profit": base - extra, "ready": rep["quality"]["ready"], "warnings": rep["warnings"][:5]}
    if channel == "shopee":
        t = rep["total"]
        base = t["profitAfter"]
        return {"channel": channel, "revenue_label": "GMV", "gmv": t["gmv"], "settle": t["settle"], "cogs": t["cogs"], "ads": t["adsActual"],
                "fees": t["fees"], "other_direct": t["agency"], "orders": t["orders"], "shirts": 0, "profit_base": base,
                "additional_expense": extra, "profit": base - extra, "ready": rep["quality"]["ready"], "warnings": rep["warnings"][:5]}
    k = rep["kpi"]
    base = k["profit_before_allocation"]
    return {"channel": channel, "revenue_label": "Doanh thu", "gmv": k["revenue"], "settle": k["revenue"], "cogs": k["cogs"], "ads": 0,
            "fees": 0, "other_direct": k["direct_other"], "orders": k["orders"], "shirts": k["shirts"], "profit_base": base,
            "additional_expense": extra, "profit": base - extra, "ready": rep["quality"]["ready"], "warnings": rep["warnings"]}


def overview(db: Session, ws: uuid.UUID, d_from: str, d_to: str, channels: list[str] | None = None) -> dict:
    settings = get_settings(db, ws)
    resolver = build_resolver(db, ws)
    want = [c for c in (channels or list(CHANNELS)) if c in CHANNELS]
    reports: dict[str, dict] = {}
    if "tiktok" in want:
        reports["tiktok"] = tiktok_report(db, ws, d_from, d_to, settings, resolver)
    if "shopee" in want:
        reports["shopee"] = shopee_report(db, ws, d_from, d_to, settings, resolver)
    if "retail" in want:
        reports["retail"] = retail_report(db, ws, d_from, d_to)
    alloc = expense_allocation(db, ws, d_from, d_to, reports, settings)
    summaries = [channel_summary(c, reports[c], alloc["by_channel"].get(c, 0.0)) for c in want]
    tot = {k: sum(s[k] for s in summaries) for k in ("gmv", "cogs", "ads", "fees", "other_direct", "orders", "profit_base",
                                                       "additional_expense", "profit")}
    return {"from": d_from, "to": d_to, "channels": summaries, "total": tot, "expense_allocation": alloc,
            "all_ready": all(s["ready"] for s in summaries), "reports": reports}
