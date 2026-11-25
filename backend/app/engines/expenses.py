"""Additional expenses: VAT handling, fixed-cost allocation, variable costs (SRS FR-EXP-*, BR-05..08).

Only ``approved`` expenses are deducted from P&L. Channels: tiktok, shopee, retail.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .common import date_range

CHANNELS = ("tiktok", "shopee", "retail")
LEGACY_CHANNELS = ("tiktok", "shopee")


def calc_expense_amount(amount: float, vat_rate: float = 0, vat_included: bool = False, deduct_vat: bool = False) -> float:
    """BR-06: strip VAT only when the amount already includes it AND it is deductible."""
    x = float(amount or 0)
    v = float(vat_rate or 0) / 100
    if deduct_vat and vat_included and v > 0:
        return x / (1 + v)
    return x


def vat_removed(amount: float, vat_rate: float, vat_included: bool, deduct_vat: bool) -> float:
    return float(amount or 0) - calc_expense_amount(amount, vat_rate, vat_included, deduct_vat)


def channel_shares(expense: Mapping[str, Any], tiktok_share_setting: float = 50.0) -> dict[str, float]:
    """BR-08: explicit allocation_shares must total 100%; legacy 'all' keeps the old TikTok/Shopee split."""
    shares = expense.get("allocation_shares")
    if shares:
        return {c: float(shares.get(c, 0) or 0) for c in CHANNELS}
    ch = expense.get("channel") or "all"
    if ch == "all":
        t = min(100.0, max(0.0, float(tiktok_share_setting)))
        return {"tiktok": t, "shopee": 100.0 - t, "retail": 0.0}
    return {c: (100.0 if c == ch else 0.0) for c in CHANNELS}


def validate_shares(shares: Mapping[str, float]) -> bool:
    return abs(sum(float(v or 0) for v in shares.values()) - 100.0) <= 0.001


DailyBasis = Mapping[str, Mapping[str, float | None]]  # channel -> date -> metric (None = no source)


def allocate_fixed(
    expense: Mapping[str, Any],
    view_from: str,
    view_to: str,
    basis: DailyBasis | None = None,
    tiktok_share_setting: float = 50.0,
) -> dict:
    """Allocate one fixed expense to the viewed period per channel and day (BR-07).

    expense: amount, period_start, period_end, allocation_basis in {days, once, gmv, orders, shirts},
    VAT fields. ``basis[channel][date]`` carries the daily metric for gmv/orders/shirts.
    Returns {"by_channel": {ch: amount}, "by_day": {ch: {date: amount}}, "unmatched": [..]}.
    """
    ps = str(expense.get("period_start") or "")
    pe = str(expense.get("period_end") or ps)
    method = expense.get("allocation_basis") or "days"
    net = calc_expense_amount(expense.get("amount", 0), expense.get("vat_rate", 0),
                              bool(expense.get("vat_included")), bool(expense.get("deduct_vat")))
    shares = channel_shares(expense, tiktok_share_setting)
    out = {"by_channel": {c: 0.0 for c in CHANNELS}, "by_day": {c: {} for c in CHANNELS}, "unmatched": []}
    if not ps:
        return out
    full_days = date_range(ps, pe) or [ps]
    in_view = [d for d in full_days if view_from <= d <= view_to]
    if not in_view:
        return out
    ratio = len(in_view) / len(full_days)

    for ch in CHANNELS:
        pct = shares[ch]
        if pct <= 0:
            continue
        part = net * pct / 100
        if method == "once":
            if view_from <= ps <= view_to:
                out["by_channel"][ch] += part
                out["by_day"][ch][ps] = out["by_day"][ch].get(ps, 0) + part
            continue
        if method == "days":
            per_day = part / len(full_days)
            for d in in_view:
                out["by_channel"][ch] += per_day
                out["by_day"][ch][d] = out["by_day"][ch].get(d, 0) + per_day
            continue
        # gmv / orders / shirts: spread over eligible days that actually have the metric
        metric = (basis or {}).get(ch, {})
        eligible = {d: float(metric[d]) for d in in_view if metric.get(d) is not None and float(metric[d]) > 0}
        total = sum(eligible.values())
        if not eligible or total <= 0:
            out["unmatched"].append({"channel": ch, "reason": f"Thiếu căn cứ {method} của kênh {ch}", "amount": part * ratio})
            continue
        portion = part * ratio
        for d, v in eligible.items():
            share = portion * v / total
            out["by_channel"][ch] += share
            out["by_day"][ch][d] = out["by_day"][ch].get(d, 0) + share
    return out


def variable_revenue_fee(
    rate_percent: float,
    gmv_by_day: Mapping[str, float | None],
    days: Iterable[str],
    vat_rate: float = 0,
    vat_included: bool = False,
    deduct_vat: bool = False,
) -> dict:
    """FR-EXP-03 / BR-05: fee = max(0, GMV) x rate on every day that has a source.

    A day with no source (None / key missing) is reported as missing, never turned into 0.
    """
    if not (0 < float(rate_percent) <= 100):
        raise ValueError("ratePercent phải lớn hơn 0 và không quá 100.")
    rows, missing = [], []
    for d in days:
        g = gmv_by_day.get(d)
        if g is None:
            missing.append(d)
            continue
        base = max(0.0, float(g))
        fee = base * rate_percent / 100
        counted = calc_expense_amount(fee, vat_rate, vat_included, deduct_vat)
        rows.append({"date": d, "base": base, "rate_percent": rate_percent, "fee": fee,
                     "vat_removed": fee - counted, "amount": counted})
    return {
        "rows": rows,
        "total_fee": sum(r["fee"] for r in rows),
        "total": sum(r["amount"] for r in rows),
        "missing_days": missing,
        "partial": bool(missing) and bool(rows),
    }


def variable_order_fee(order_count: float, unit_amount: float, vat_rate: float = 0, vat_included: bool = False,
                       deduct_vat: bool = False) -> float:
    return calc_expense_amount(max(0.0, order_count) * float(unit_amount or 0), vat_rate, vat_included, deduct_vat)


def variable_channels(item: Mapping[str, Any]) -> list[str]:
    """Legacy variable costs with channel 'all' and no ``channels`` apply to the two marketplaces only."""
    chans = item.get("channels")
    if chans:
        return [c for c in chans if c in CHANNELS]
    ch = item.get("channel") or "all"
    return list(LEGACY_CHANNELS) if ch == "all" else [ch]
