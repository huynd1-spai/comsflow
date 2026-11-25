"""KPI / alert provider for Finance + Orders + Master Data (see services/kpi_registry.py for the contract).

Conventions
* ``unit == "pct"`` values are percentage numbers (12.5 means 12.5 %), not fractions.
* Finance KPIs and finance alerts carry ``"requires": "finance"``: the provider cannot know the caller's role, so the BI
  router drops them for roles without finance access.
* ``prev`` is the same figure for the window of equal length right before the period (a period running past today is cut at
  today first, see engines.bi.previous_window). It is None when it cannot be computed cheaply.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines.bi import fmt_num, fmt_value, previous_window
from . import finance, orders as orders_svc

log = logging.getLogger(__name__)

REVENUE_DROP_WARN = 20.0     # % drop of revenue vs the previous window -> warning
REVENUE_DROP_DANGER = 40.0   # -> danger
STALE_DRAFT_DAYS = 7
CHANNEL_LABEL = {"tiktok": "TikTok", "shopee": "Shopee", "retail": "Bán lẻ", "wholesale": "Bán sỉ", "internal": "Nội bộ"}
FINANCE_CHANNEL_LABEL = {"tiktok": "TikTok", "shopee": "Shopee", "retail": "Bán lẻ"}


def _memo(db: Session, key: tuple, fn: Callable[[], Any]) -> Any:
    """Per-session memo: the same period is needed by kpis() and alerts() within one request."""
    cache = db.info.setdefault("bi_fo_cache", {})
    if key not in cache:
        cache[key] = fn()
    return cache[key]


def _overview(db: Session, ws: uuid.UUID, a: str, b: str) -> dict:
    return _memo(db, ("overview", ws, a, b), lambda: finance.overview(db, ws, a, b))


def _orders_summary(db: Session, ws: uuid.UUID, a: str, b: str) -> dict:
    return _memo(db, ("orders", ws, a, b), lambda: orders_svc.summary(db, ws, a, b))


def _safe(db: Session, fn: Callable[[], Any]) -> Any:
    """Previous-period figures are a bonus: a failure there must not take the current KPIs down."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        log.exception("finance_orders_kpis: previous-period computation failed")
        db.rollback()
        return None


def _valid_orders(summary: dict) -> int:
    return sum(n for ch in summary["channels"] for st, n in ch["by_status"].items() if st not in ("cancelled", "draft"))


def _has_finance_data(ov: dict) -> bool:
    return any(c["gmv"] or c["orders"] for c in ov["channels"])


def _pct(num: float, den: float) -> float | None:
    return round(num / den * 100, 2) if den else None


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    win = previous_window(d_from, d_to)
    summ = _orders_summary(db, ws, d_from, d_to)
    psumm = _safe(db, lambda: _orders_summary(db, ws, *win)) if win else None
    out: list[dict] = []

    def add(key, label, value, unit, department, module, good, prev=None, requires=None, hint=None):
        row = {"key": key, "label": label, "value": value, "unit": unit, "department": department, "module": module,
               "good_direction": good, "prev": prev}
        if requires:
            row["requires"] = requires
        if hint:
            row["hint"] = hint
        out.append(row)

    # ---- Orders (Kinh doanh)
    add("orders_count", "Số đơn hợp lệ", _valid_orders(summ), "count", "Kinh doanh", "orders", "up",
        _valid_orders(psumm) if psumm else None, hint="Không tính đơn Nháp và Đã hủy.")
    add("net_revenue", "Doanh thu đơn hàng", round(summ["total_revenue"]), "vnd", "Kinh doanh", "orders", "up",
        round(psumm["total_revenue"]) if psumm else None, hint="Không gồm đơn Nháp, Đã hủy, Hoàn/trả.")
    pby = {c["channel"]: c for c in psumm["channels"]} if psumm else {}
    for ch in summ["channels"]:
        if ch["channel"] == "internal":
            continue
        add(f"revenue_{ch['channel']}", f"Doanh thu {CHANNEL_LABEL[ch['channel']]}", round(ch["revenue"]), "vnd", "Kinh doanh", "orders", "up",
            round(pby[ch["channel"]]["revenue"]) if ch["channel"] in pby else None)
    add("draft_orders", "Đơn Nháp chưa xử lý", sum(c["by_status"].get("draft", 0) for c in summ["channels"]), "count", "Kinh doanh", "orders",
        "down", sum(c["by_status"].get("draft", 0) for c in psumm["channels"]) if psumm else None)
    add("unmapped_codes", "Mã SP chưa có trong Dữ liệu gốc", len(summ["unmapped_codes"]), "count", "Vận hành chung", "master", "down",
        len(psumm["unmapped_codes"]) if psumm else None, hint="Mã xuất hiện trong đơn TikTok/Shopee nhưng chưa tạo ở Master Data.")

    # ---- Finance (Tài chính), Owner/Admin only
    ov = _overview(db, ws, d_from, d_to)
    pov = _safe(db, lambda: _overview(db, ws, *win)) if win else None
    has, phas = _has_finance_data(ov), bool(pov) and _has_finance_data(pov)
    t, pt = ov["total"], (pov["total"] if pov else None)

    def fin(key, label, value, unit, good, prev, hint=None):
        add(key, label, value, unit, "Tài chính", "finance", good, prev, requires="finance", hint=hint)

    fin("gmv", "GMV", round(t["gmv"]) if has else None, "vnd", "up", round(pt["gmv"]) if phas else None,
        "Tổng doanh thu các kênh theo file đã nhập và đơn bán lẻ.")
    fin("profit", "Lợi nhuận (tạm tính)", round(t["profit"]) if has else None, "vnd", "up", round(pt["profit"]) if phas else None,
        "Sau chi phí trực tiếp và chi phí phân bổ; tạm tính theo dữ liệu hiện có.")
    fin("ads_ratio", "Tỷ lệ ADS / GMV", _pct(t["ads"], t["gmv"]) if has else None, "pct", "down",
        _pct(pt["ads"], pt["gmv"]) if phas else None)
    fin("cost_ratio", "Tỷ lệ chi phí / GMV", _pct(t["gmv"] - t["profit"], t["gmv"]) if has else None, "pct", "down",
        _pct(pt["gmv"] - pt["profit"], pt["gmv"]) if phas else None, "Chi phí = GMV − lợi nhuận (giá vốn, phí sàn, ADS, chi phí khác).")
    return out


def _add(out: list, severity: str, module: str, code: str, message: str, link: str | None = None, requires: str | None = None) -> None:
    row = {"severity": severity, "module": module, "code": code, "message": message}
    if link:
        row["link"] = link
    if requires:
        row["requires"] = requires
    out.append(row)


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    out: list[dict] = []
    ov = _overview(db, ws, d_from, d_to)
    for c in ov["channels"]:
        ch, label = c["channel"], FINANCE_CHANNEL_LABEL.get(c["channel"], c["channel"])
        if c["profit"] < 0 and c["gmv"] > 0:
            _add(out, "danger", "finance", f"negative-profit-{ch}",
                 f"Kênh {label} đang lỗ trong kỳ: lợi nhuận {fmt_value(c['profit'], 'vnd')} trên GMV {fmt_value(c['gmv'], 'vnd')}.",
                 "/finance", "finance")
        if not (c["gmv"] or c["orders"]):
            continue  # a channel the shop does not use is not "incomplete"
        rep = ov["reports"].get(ch, {})
        q = rep.get("quality", {}) if isinstance(rep, dict) else {}
        if q.get("missing_days"):
            _add(out, "warning", "finance", f"missing-days-{ch}",
                 f"{label}: thiếu dữ liệu {q['missing_days']} ngày trong kỳ (nhập file hoặc bù ngày thủ công).", "/finance/imports", "finance")
        if q.get("ads_missing"):
            _add(out, "warning", "finance", f"ads-missing-{ch}",
                 f"{label}: chưa có báo cáo ADS cho kỳ này, lợi nhuận chưa trừ đủ quảng cáo.", "/finance/imports", "finance")
        if not c["ready"] and not q.get("missing_days") and not q.get("ads_missing"):
            first = (c.get("warnings") or ["dữ liệu chưa đủ để chốt số"])[0]
            _add(out, "warning", "finance", f"incomplete-data-{ch}", f"{label}: dữ liệu chưa đầy đủ — {first}", "/finance/imports", "finance")

    summ = _orders_summary(db, ws, d_from, d_to)
    un = summ["unmapped_codes"]
    if un:
        names = ", ".join(u["code"] for u in un[:5]) + ("…" if len(un) > 5 else "")
        _add(out, "warning", "master", "unmapped-codes",
             f"{len(un)} mã sản phẩm có trong đơn nhưng chưa có trong Dữ liệu gốc (Master Data): {names}.", "/orders")

    cutoff = date.today() - timedelta(days=STALE_DRAFT_DAYS)
    stale = (db.scalar(select(func.count()).select_from(m.SalesOrder).where(
        m.SalesOrder.workspace_id == ws, m.SalesOrder.status == "draft", m.SalesOrder.date < cutoff)) or 0)
    stale += (db.scalar(select(func.count()).select_from(m.RetailOrder).where(
        m.RetailOrder.workspace_id == ws, m.RetailOrder.status == "draft", m.RetailOrder.date < cutoff)) or 0)
    if stale:
        _add(out, "info", "orders", "stale-drafts", f"{stale} đơn Nháp quá {STALE_DRAFT_DAYS} ngày chưa được xác nhận hoặc hủy.", "/orders")

    win = previous_window(d_from, d_to)
    psumm = _safe(db, lambda: _orders_summary(db, ws, *win)) if win else None
    if psumm and psumm["total_revenue"] > 0:
        drop = (psumm["total_revenue"] - summ["total_revenue"]) / psumm["total_revenue"] * 100
        if drop >= REVENUE_DROP_WARN:
            sev = "danger" if drop >= REVENUE_DROP_DANGER else "warning"
            _add(out, sev, "orders", "revenue-drop",
                 f"Doanh thu giảm {fmt_num(drop, 1)}% so với kỳ trước cùng độ dài ({fmt_value(psumm['total_revenue'], 'vnd')} → "
                 f"{fmt_value(summ['total_revenue'], 'vnd')}).", "/orders")
    return out
