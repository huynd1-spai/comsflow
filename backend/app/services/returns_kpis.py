"""KPI / alert provider of the returns module (contract: services/kpi_registry.py). ``pct`` values are percentage numbers."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engines.wms import day_bounds
from ..models_returns import ReturnCase, ReturnClaim, ReturnReceipt
from . import returns as svc
from . import returns_reports as rep

DEPT = "Hàng hoàn"
MODULE = "returns"
BACKLOG_DAYS = 2
RECEIPT_WAIT_DAYS = 2
RATE_ALERT = 0.15
MIN_UNITS_FOR_RATE_ALERT = 10
CLOSED_STATES = ("closed", "not_required")


def _p(v: float | None) -> float | None:
    return None if v is None else round(v * 100, 2)


def _live(ws: uuid.UUID) -> list:
    return [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive]


def _count(db: Session, *where) -> int:
    return db.scalar(select(func.count()).select_from(ReturnCase).where(*where)) or 0


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    t = rep.overview(db, ws, d_from, d_to)["totals"]
    open_cases = _count(db, *_live(ws), ReturnCase.primary_state.not_in(CLOSED_STATES))
    uninspected = _count(db, *_live(ws), svc.state_condition("waiting_inspection"))
    start, end = day_bounds(date.fromisoformat(d_from), date.fromisoformat(d_to))
    days = [(c.inspected_at - c.received_at).total_seconds() / 86400 for c in db.scalars(
        select(ReturnCase).where(*_live(ws), ReturnCase.inspected_at >= start, ReturnCase.inspected_at < end, ReturnCase.received_at.is_not(None)))]
    avg_days = round(sum(days) / len(days), 2) if days else None

    def row(key, label, value, unit, good, hint=None):
        r = {"key": key, "label": label, "value": value, "unit": unit, "department": DEPT, "module": MODULE, "good_direction": good, "prev": None}
        if hint:
            r["hint"] = hint
        return r

    return [
        row("return_rate", "Tỷ lệ hoàn", _p(t["return_rate"]), "pct", "down",
            "Số đơn có yêu cầu hoàn ÷ mẫu số (tổng đơn bán) đã nhập tay cho kỳ này." if t.get("return_rate_basis") == "denominator" else
            "Tạm tính: số lượng hoàn ÷ số lượng bán trong kỳ (chưa nhập mẫu số)."),
        row("return_open_cases", "Hồ sơ hoàn đang mở", open_cases, "count", "down", "Chưa xử lý xong và có hàng cần theo dõi (hiện tại)."),
        row("return_uninspected", "Hồ sơ đã nhận chưa kiểm xong", uninspected, "count", "down"),
        row("return_avg_days_inspect", "Số ngày TB từ nhận đến kiểm", avg_days, "days", "down"),
        row("return_recovery_rate", "Tỷ lệ thu hồi nhập lại kho", _p(t["recovery_rate"]), "pct", "up", "Hàng nhập lại kho ÷ hàng thực nhận đã kiểm."),
        row("return_open_claims_value", "Số tiền khiếu nại đang mở", t["claim_open_value"], "vnd", "down", "Tổng số tiền yêu cầu của khiếu nại chưa kết thúc."),
    ]


def _alert(out: list, severity: str, code: str, message: str, link: str) -> None:
    out.append({"severity": severity, "module": MODULE, "code": code, "message": message, "link": link})


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    out: list[dict] = []
    today = svc.today_local()
    now = svc.now()
    overdue = list(db.scalars(select(ReturnCase).where(*_live(ws), svc.overdue_condition(today))))
    if overdue:
        oldest = max((today - c.expected_at).days for c in overdue)
        _alert(out, "danger" if oldest > 30 else "warning", "returns-overdue",
               f"{len(overdue)} hồ sơ quá ngày dự kiến hàng về mà chưa nhận (trễ nhất {oldest} ngày).", "/returns/reconcile")
    waiting = list(db.scalars(select(ReturnCase).where(*_live(ws), svc.state_condition("waiting_inspection"))))
    backlog = [c for c in waiting if c.received_at and (now - c.received_at).days >= BACKLOG_DAYS]
    if backlog:
        oldest = max((now - c.received_at).days for c in backlog)
        _alert(out, "danger" if oldest >= 7 or len(backlog) >= 20 else "warning", "returns-inspection-backlog",
               f"{len(backlog)} hồ sơ đã nhận quá {BACKLOG_DAYS} ngày chưa kiểm xong (lâu nhất {oldest} ngày).", "/returns/inspection")
    receipts = [r for r in db.scalars(select(ReturnReceipt).where(
        ReturnReceipt.workspace_id == ws, ReturnReceipt.active, ReturnReceipt.match_state.in_(("unmatched", "ambiguous"))))
        if (now - r.received_at).days >= RECEIPT_WAIT_DAYS]
    if receipts:
        _alert(out, "warning", "returns-unmatched-receipts",
               f"{len(receipts)} kiện đã nhận quá {RECEIPT_WAIT_DAYS} ngày chưa ghép được hồ sơ.", "/returns/reconcile")
    t = rep.overview(db, ws, d_from, d_to)["totals"]
    by_orders = t.get("return_rate_basis") == "denominator"
    base = (t.get("denominator_orders") or 0) if by_orders else t["units_sold"]
    if t["return_rate"] is not None and t["return_rate"] > RATE_ALERT and base >= MIN_UNITS_FOR_RATE_ALERT:
        what = f"{t['return_orders']}/{t['denominator_orders']} đơn" if by_orders else f"{t['returned_units']}/{t['units_sold']} sản phẩm"
        _alert(out, "danger" if t["return_rate"] > 2 * RATE_ALERT else "warning", "returns-rate-high",
               f"Tỷ lệ hoàn {t['return_rate'] * 100:.1f}% vượt ngưỡng {RATE_ALERT * 100:.0f}% ({what}).", "/returns")
    claimed = select(ReturnClaim.case_id).where(ReturnClaim.workspace_id == ws)
    reasons = svc.reasons_map(db, ws)
    problem = [c for c in db.scalars(select(ReturnCase).where(*_live(ws), ReturnCase.goods_problem, ReturnCase.inspection_status != "pending",
                                                             ReturnCase.primary_state != "closed", ReturnCase.id.not_in(claimed)))
               if not c.reason_id or reasons.get(c.reason_id, {}).get("side") == "carrier"]
    if problem:
        lost = sum(i.qty_damaged + i.qty_missing for c in problem for i in c.items if i.active)
        _alert(out, "warning", "returns-unclaimed-damage",
               f"{len(problem)} hồ sơ có hàng thiếu / lỗi ({lost} sản phẩm) nghi do vận chuyển nhưng chưa lập khiếu nại.", "/returns/aftercare")
    return out

