"""KPI + alert provider of the marketing module for the BI dashboard (see services/kpi_registry.py). Never raises on empty data."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models_marketing as mk

from ..engines import marketing as eng
from ..engines import marketing_costs as costs
from . import marketing as svc
from . import marketing_affiliate as affiliate
from . import marketing_reports as rep
from .marketing_data import booking_infos, sample_rows


def _k(key: str, label: str, value, unit: str, good: str, prev=None) -> dict:
    d = {"key": key, "label": label, "value": value, "unit": unit, "department": "Marketing", "module": "marketing", "good_direction": good}
    if prev is not None:
        d["prev"] = prev
    return d


def period_recorded_cost(samples: list[dict], bookings: dict[str, dict], d_from: date, d_to: date) -> int:
    """For a BI period, without double counting across periods: live samples CREATED in it + fees of live bookings that START in it."""
    total = sum(costs.sample_cost(x) for x in samples
                if x["status"] != costs.SAMPLE_CANCELLED and d_from.isoformat() <= (x["created_date"] or "") <= d_to.isoformat())
    return total + sum(b["fee"] + b["agency_fee"] for b in bookings.values()
                       if b["status"] != "cancelled" and d_from <= (b["start"] or b["booked_at"]) <= d_to)


def _latest_batch(batches: list, d_from: date, d_to: date):
    """The active report with the latest end date among those overlapping the period (reports are never added together)."""
    return next((x for x in batches if x.start_date <= d_to and x.end_date >= d_from), None)


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    a, b = date.fromisoformat(d_from), date.fromisoformat(d_to)
    cur = rep.kpi_values(db, ws, a, b)
    pa, pb = eng.prev_period(a, b)
    prev = rep.kpi_values(db, ws, pa, pb)
    rate = cur["on_time_rate"]
    samples, bookings = sample_rows(db, ws), booking_infos(db, ws)
    out = [
        _k("marketing.coop_cost", "Chi phí hợp tác KOC ghi nhận", period_recorded_cost(samples, bookings, a, b), "vnd", "down",
           period_recorded_cost(samples, bookings, pa, pb)),
        _k("marketing.spend", "Chi phí KOC đã trả (thanh toán)", cur["spend"], "vnd", "down", prev["spend"]),
    ]
    batches = affiliate.active_batches(db, ws)
    batch = _latest_batch(batches, a, b)
    if batch is not None:  # no report -> no KPI, instead of a misleading 0
        before = _latest_batch([x for x in batches if x.id != batch.id], pa, pb)
        out.append(_k("marketing.affiliate_gmv", f"GMV Affiliate (báo cáo {batch.start_date:%d/%m}–{batch.end_date:%d/%m})",
                      int((batch.totals or {}).get("gmv", 0)), "vnd", "up", int((before.totals or {}).get("gmv", 0)) if before else None))
    return out + [
        _k("marketing.koc_gmv", "GMV nội dung KOC (theo video, nhập tay / file)", cur["gmv"], "vnd", "up", prev["gmv"]),
        _k("marketing.roi", "ROI video KOC (GMV nội dung / đã trả)", round(cur["roi"], 2) if cur["roi"] is not None else 0, "units", "up",
           round(prev["roi"], 2) if prev["roi"] is not None else None),
        _k("marketing.outstanding", "Công nợ KOC còn phải trả", cur["outstanding_payables"], "vnd", "down"),
        _k("marketing.overdue_payments", "Khoản trả KOC quá hạn", cur["overdue_payments"], "count", "down"),
        _k("marketing.on_time_rate", "Booking hoàn thành đúng hạn (0-100)", round(rate * 100, 1) if rate is not None else 0, "pct", "up"),
    ]


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    today = date.today()
    out: list[dict] = []
    camps = list(db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws, mk.Campaign.status != "closed",
                                                      mk.Campaign.code != eng.NO_CAMPAIGN_CODE)))
    stats = svc.campaign_stats(db, ws)
    for c in camps:
        v = svc.campaign_view(c, stats.get(c.id))
        if v["over_budget"]:
            sev = "danger" if v["over_spent"] else "warning"
            out.append({"severity": sev, "module": "marketing", "code": "marketing.over_budget",
                        "message": f"Chiến dịch {c.code} vượt ngân sách: chi phí ghi nhận {v['recorded_cost']:,} ₫, đã trả {v['spent']:,} ₫ / ngân sách {c.budget:,} ₫.".replace(",", "."),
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
                    "message": f"{len(late)} booking quá hạn giao nhưng chưa giao: " + ", ".join(f"{r['koc_name']} ({r['campaign_code'] or r['campaign_name'] or 'không chiến dịch'})" for r in late[:3]) + (" ..." if len(late) > 3 else ""),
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
    failed = [x for x in sample_rows(db, ws) if x["status"] in costs.SAMPLE_FAILED]
    if failed:
        out.append({"severity": "warning", "module": "marketing", "code": "marketing.sample_failed",
                    "message": f"{len(failed)} đơn mẫu giao thất bại / hoàn hàng cần xử lý: " + ", ".join(x["code"] for x in failed[:3]) + (" ..." if len(failed) > 3 else ""),
                    "link": "/marketing/samples"})
    active = affiliate.active_batches(db, ws)
    clash = [x for x in active if affiliate.overlapping(db, ws, x.shop_key, x.start_date, x.end_date, x.id)]
    if clash:
        out.append({"severity": "info", "module": "marketing", "code": "marketing.batch_overlap",
                    "message": f"{len(clash)} báo cáo Affiliate có kỳ chồng lấn (hệ thống không cộng chúng với nhau).", "link": "/marketing/datacenter"})
    T = mk.ContentTask
    late_tasks = db.scalar(select(func.count()).select_from(T).where(T.workspace_id == ws, T.archived_at.is_(None), T.deadline < today,
                                                                     T.status.not_in(("Đã đăng", "Hoàn thành")))) or 0
    if late_tasks:
        out.append({"severity": "warning", "module": "marketing", "code": "marketing.task_overdue",
                    "message": f"{late_tasks} việc Video / LIVE / Follow-up quá hạn.", "link": "/marketing/content"})
    return out
