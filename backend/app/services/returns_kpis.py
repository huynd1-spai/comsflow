"""KPI / alert provider of the returns module (contract: services/kpi_registry.py). ``pct`` values are percentage numbers."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engines import returns as eng
from ..models_returns import ReturnCase, ReturnItem
from . import returns as svc
from . import returns_reports as rep

DEPT = "Hàng hoàn"
MODULE = "returns"
OVERDUE_DAYS = 7
BACKLOG_DAYS = 2
RATE_ALERT = 0.15
MIN_UNITS_FOR_RATE_ALERT = 10


def _p(v: float | None) -> float | None:
    return None if v is None else round(v * 100, 2)


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    ov = rep.overview(db, ws, d_from, d_to)
    t = ov["totals"]
    counts = svc.status_counts(db, ws)
    open_cases = sum(counts[s] for s in eng.OPEN_STATUSES)
    uninspected = counts["received"] + counts["inspecting"]
    d0, d1 = date.fromisoformat(d_from), date.fromisoformat(d_to)
    days = [(c.inspected_at - c.received_at).total_seconds() / 86400 for c in db.scalars(
        select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.inspected_at.is_not(None), ReturnCase.received_at.is_not(None),
                                 func.date(ReturnCase.inspected_at) >= d0, func.date(ReturnCase.inspected_at) <= d1))]
    avg_days = round(sum(days) / len(days), 2) if days else None

    def row(key, label, value, unit, good, hint=None):
        r = {"key": key, "label": label, "value": value, "unit": unit, "department": DEPT, "module": MODULE, "good_direction": good, "prev": None}
        if hint:
            r["hint"] = hint
        return r

    return [
        row("return_rate", "Tỷ lệ hoàn", _p(t["return_rate"]), "pct", "down", "Số lượng hoàn ÷ số lượng bán trong kỳ."),
        row("return_open_cases", "Hồ sơ hoàn đang mở", open_cases, "count", "down", "Dự kiến, đã nhận, đang kiểm hoặc chưa xử lý (hiện tại)."),
        row("return_uninspected", "Kiện đã nhận chưa kiểm", uninspected, "count", "down"),
        row("return_avg_days_inspect", "Số ngày TB từ nhận đến kiểm xong", avg_days, "days", "down"),
        row("return_recovery_rate", "Tỷ lệ thu hồi nhập lại kho", _p(t["recovery_rate"]), "pct", "up", "Hàng nhập lại kho ÷ hàng thực nhận đã kiểm."),
        row("return_open_claims_value", "Giá trị khiếu nại ĐVVC đang mở", t["claim_open_value"], "vnd", "down"),
    ]


def _alert(out: list, severity: str, code: str, message: str, link: str) -> None:
    out.append({"severity": severity, "module": MODULE, "code": code, "message": message, "link": link})


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    out: list[dict] = []
    today = date.today()
    now = datetime.now(timezone.utc)
    expected = list(db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.status == "expected")))
    overdue = [c for c in expected if (today - c.return_date).days > OVERDUE_DAYS]
    if overdue:
        oldest = max((today - c.return_date).days for c in overdue)
        _alert(out, "danger" if oldest > 30 else "warning", "returns-overdue",
               f"{len(overdue)} kiện hoàn dự kiến quá {OVERDUE_DAYS} ngày chưa về kho (lâu nhất {oldest} ngày).", "/returns/reconcile")
    waiting = list(db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.status.in_(("received", "inspecting")))))
    backlog = [c for c in waiting if c.received_at and (now - c.received_at).days >= BACKLOG_DAYS]
    if backlog:
        oldest = max((now - c.received_at).days for c in backlog)
        _alert(out, "danger" if oldest >= 7 or len(backlog) >= 20 else "warning", "returns-inspection-backlog",
               f"{len(backlog)} kiện đã nhận quá {BACKLOG_DAYS} ngày chưa kiểm xong (lâu nhất {oldest} ngày).", "/returns/inspection")
    t = rep.overview(db, ws, d_from, d_to)["totals"]
    if t["return_rate"] is not None and t["return_rate"] > RATE_ALERT and t["units_sold"] >= MIN_UNITS_FOR_RATE_ALERT:
        _alert(out, "danger" if t["return_rate"] > 2 * RATE_ALERT else "warning", "returns-rate-high",
               f"Tỷ lệ hoàn {t['return_rate'] * 100:.1f}% vượt ngưỡng {RATE_ALERT * 100:.0f}% ({t['returned_units']}/{t['units_sold']} sản phẩm).", "/returns")
    q = (select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.claim_status == "none",
                                  ReturnCase.status.in_(("inspected", "resolved")))
         .where(select(func.count()).select_from(ReturnItem).where(ReturnItem.case_id == ReturnCase.id,
                                                                    (ReturnItem.qty_damaged + ReturnItem.qty_missing) > 0).scalar_subquery() > 0))
    reasons = svc.reasons_map(db, ws)
    unclaimed = [c for c in db.scalars(q) if not c.reason_id or reasons.get(c.reason_id, {}).get("side") == "carrier"]
    if unclaimed:
        lost = sum(i.qty_damaged + i.qty_missing for c in unclaimed for i in c.items)
        _alert(out, "warning", "returns-unclaimed-damage",
               f"{len(unclaimed)} hồ sơ có hàng hỏng / thiếu ({lost} sản phẩm) nghi do vận chuyển nhưng chưa gửi khiếu nại ĐVVC.", "/returns/aftercare")
    return out
