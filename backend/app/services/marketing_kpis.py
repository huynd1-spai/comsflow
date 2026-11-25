"""KPI + alert provider of the marketing module for the BI dashboard (see services/kpi_registry.py). Never raises on empty data."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models_marketing as mk

from ..engines import marketing as eng
from . import marketing as svc
from . import marketing_reports as rep


def _k(key: str, label: str, value, unit: str, good: str, prev=None) -> dict:
    d = {"key": key, "label": label, "value": value, "unit": unit, "department": "Marketing", "module": "marketing", "good_direction": good}
    if prev is not None:
        d["prev"] = prev
    return d


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    a, b = date.fromisoformat(d_from), date.fromisoformat(d_to)
    cur = rep.kpi_values(db, ws, a, b)
    pa, pb = eng.prev_period(a, b)
    prev = rep.kpi_values(db, ws, pa, pb)
    rate = cur["on_time_rate"]
    return [
        _k("marketing.active_campaigns", "Chiến dịch KOC đang chạy", cur["active_campaigns"], "count", "up"),
        _k("marketing.spend", "Chi phí Marketing/KOC đã chi", cur["spend"], "vnd", "down", prev["spend"]),
        _k("marketing.koc_gmv", "GMV từ KOC (từ dữ liệu nhập)", cur["gmv"], "vnd", "up", prev["gmv"]),
        _k("marketing.roi", "ROI KOC (GMV / chi phí)", round(cur["roi"], 2) if cur["roi"] is not None else 0, "units", "up",
           round(prev["roi"], 2) if prev["roi"] is not None else None),
        _k("marketing.outstanding", "Công nợ KOC còn phải trả", cur["outstanding_payables"], "vnd", "down"),
        _k("marketing.overdue_payments", "Khoản trả KOC quá hạn", cur["overdue_payments"], "count", "down"),
        _k("marketing.on_time_rate", "Booking giao đúng hạn (0-100)", round(rate * 100, 1) if rate is not None else 0, "pct", "up"),
    ]


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    today = date.today()
    out: list[dict] = []
    camps = list(db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws, mk.Campaign.status != "closed")))
    stats = svc.campaign_stats(db, ws)
    for c in camps:
        v = svc.campaign_view(c, stats.get(c.id))
        if v["over_budget"]:
            sev = "danger" if v["over_spent"] else "warning"
            out.append({"severity": sev, "module": "marketing", "code": "marketing.over_budget",
                        "message": f"Chiến dịch {c.code} vượt ngân sách: cam kết {v['committed']:,} ₫, đã chi {v['spent']:,} ₫ / ngân sách {c.budget:,} ₫.".replace(",", "."),
                        "link": "/marketing/budget"})
    rows = svc.booking_rows(db, ws, today=today)
    overdue_n = sum(r["overdue_count"] for r in rows)
    if overdue_n:
        amt = sum(r["overdue_amount"] for r in rows)
        out.append({"severity": "danger", "module": "marketing", "code": "marketing.overdue_payments",
                    "message": f"{overdue_n} khoản thanh toán KOC quá hạn, tổng {amt:,} ₫.".replace(",", "."), "link": "/marketing/payments"})
    late = [r for r in rows if r["past_due"]]
    if late:
        out.append({"severity": "warning", "module": "marketing", "code": "marketing.booking_late",
                    "message": f"{len(late)} booking quá hạn giao nhưng chưa giao: " + ", ".join(f"{r['koc_name']} ({r['campaign_code']})" for r in late[:3]) + (" ..." if len(late) > 3 else ""),
                    "link": "/marketing/campaigns"})
    nocontent = [r for r in rows if r["status"] in eng.BOOKING_LIVE and r["money"]["paid"] > 0 and r["content"]["posted"] + r["content"]["verified"] == 0]
    if nocontent:
        out.append({"severity": "warning", "module": "marketing", "code": "marketing.spend_without_content",
                    "message": f"{len(nocontent)} KOC đã được trả tiền nhưng chưa có nội dung đăng: " + ", ".join(r["koc_name"] or "?" for r in nocontent[:3]) + (" ..." if len(nocontent) > 3 else ""),
                    "link": "/marketing/content"})
    over_pay = [r for r in rows if r["money"]["overpaid"] > 0]
    if over_pay:
        out.append({"severity": "warning", "module": "marketing", "code": "marketing.overpaid",
                    "message": f"{len(over_pay)} booking đang trả thừa cho KOC.", "link": "/marketing/payments"})
    return out
