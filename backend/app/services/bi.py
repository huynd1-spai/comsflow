"""BI glue: runs the KPI providers, builds the dashboard, KPI scorecards, anomaly rules and alert acknowledgements."""
from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import bi as eng
from ..models_bi import AlertAck, AlertRule, BiSetting, KpiTarget
from . import kpi_registry

log = logging.getLogger(__name__)
VN_TZ = timezone(timedelta(hours=7))
MODULE_LABEL = {"finance_orders": "Tài chính & Đơn hàng", "wms": "Kho vận / WMS", "marketing": "Marketing / KOC", "returns": "Hàng hoàn",
                "production": "Sản xuất"}


def vn_today() -> date:
    return datetime.now(VN_TZ).date()


def role_can(role: str, requires: str | None) -> bool:
    """A KPI/alert tagged ``requires: <module>`` is visible only to roles that can READ that module (unknown tag => hidden)."""
    if not requires:
        return True
    acc = m.MODULE_ACCESS.get(requires)
    return bool(acc) and role in acc["read"]


# ------------------------------------------------------------------ providers

def run_providers(db: Session, ws: uuid.UUID, d_from: str, d_to: str, *, with_alerts: bool = True) -> dict[str, Any]:
    """Call every registered provider (kpi_registry.MODULES) in isolation. A broken provider is reported, never raised.

    Returns {"kpis": [...], "alerts": [...], "modules": [{module,label,status,error,kpis,alerts,invalid,ms}]} where status is
    ok | failed | missing (no ``<module>_kpis.py`` yet). KPI rows are sanitised; rows that do not follow the contract are counted
    in ``invalid`` instead of breaking the page."""
    kpis: list[dict] = []
    alerts: list[dict] = []
    modules: list[dict] = []
    for mod in list(kpi_registry.MODULES):
        info = {"module": mod, "label": MODULE_LABEL.get(mod, mod), "status": "ok", "error": None, "kpis": 0, "alerts": 0, "invalid": 0, "ms": 0}
        modules.append(info)
        t0 = time.perf_counter()
        try:
            prov = kpi_registry._provider(mod)
        except Exception as e:  # noqa: BLE001 - a provider file that fails to import
            log.exception("KPI provider %s failed to import", mod)
            info.update(status="failed", error=f"Không nạp được module: {e}")
            continue
        if prov is None:
            info["status"] = "missing"
            continue
        errors: list[str] = []
        for fn_name, sink, sanitize in (("kpis", kpis, eng.sanitize_kpi), ("alerts", alerts, eng.sanitize_alert)):
            fn = getattr(prov, fn_name, None)
            if fn is None or (fn_name == "alerts" and not with_alerts):
                continue
            try:
                rows = list(fn(db, ws, d_from, d_to) or [])
            except Exception as e:  # noqa: BLE001
                log.exception("KPI provider %s.%s failed", mod, fn_name)
                db.rollback()
                errors.append(f"{fn_name}: {e}")
                continue
            for r in rows:
                clean, reason = sanitize(r, mod)
                if clean is None:
                    info["invalid"] += 1
                    log.warning("provider %s returned an invalid %s row: %s", mod, fn_name, reason)
                    continue
                sink.append(clean)
                info[fn_name] += 1
        if errors:
            info.update(status="failed", error="; ".join(errors))
        info["ms"] = round((time.perf_counter() - t0) * 1000)
    return {"kpis": kpis, "alerts": alerts, "modules": modules}


def visible(rows: list[dict], role: str) -> list[dict]:
    return [r for r in rows if role_can(role, r.get("requires"))]


# ------------------------------------------------------------------ dashboard

def _annotate(kpi: dict) -> dict:
    return {**kpi, **eng.trend(kpi["value"], kpi["prev"], kpi["good_direction"])}


def orders_series(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    """Daily counted revenue per channel (same rule as the Orders summary: no draft / cancelled / returned)."""
    from . import orders as orders_svc
    by_day: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in orders_svc.collect(db, ws, d_from, d_to):
        if r["status"] in ("cancelled", "draft", "returned"):
            continue
        by_day[r["date"]][r["channel"]] += float(r["revenue"] or 0)
    return [{"date": d, **{k: round(v) for k, v in ch.items()}, "total": round(sum(ch.values()))} for d, ch in sorted(by_day.items())]


def dashboard(db: Session, ws: uuid.UUID, role: str, d_from: str, d_to: str) -> dict:
    res = run_providers(db, ws, d_from, d_to)
    kpis = visible(res["kpis"], role)
    by_dept: dict[str, list[dict]] = defaultdict(list)
    for k in kpis:
        by_dept[k["department"]].append(_annotate(k))
    departments = [{"department": d, "kpis": by_dept[d]} for d in sorted(by_dept, key=eng.department_order)]
    alerts = list_alerts(db, ws, role, d_from, d_to, provider_result=res)
    active = [a for a in alerts["alerts"] if a["status"] == "active"]
    series = None
    try:
        series = orders_series(db, ws, d_from, d_to)
    except Exception:  # noqa: BLE001 - charts are optional
        log.exception("dashboard: orders series failed")
        db.rollback()
    win = eng.previous_window(d_from, d_to)
    return {
        "from": d_from, "to": d_to, "previous": {"from": win[0], "to": win[1]} if win else None,
        "departments": departments, "kpi_count": len(kpis),
        "alerts": {"total": len(active), "danger": sum(a["severity"] == "danger" for a in active),
                   "warning": sum(a["severity"] == "warning" for a in active), "info": sum(a["severity"] == "info" for a in active),
                   "acknowledged": len(alerts["alerts"]) - len(active), "top": active[:5]},
        "modules": res["modules"], "charts": {"daily_revenue": series},
        "notes": ["Xu hướng so với kỳ trước cùng độ dài; kỳ đang chạy được cắt tới hôm nay để so sánh công bằng.",
                  "Số liệu TikTok/Shopee đến từ file đã nhập (chưa có kết nối API sàn); lợi nhuận là tạm tính."],
    }


# ------------------------------------------------------------------ KPI catalogue + targets + scorecards

def get_thresholds(db: Session, ws: uuid.UUID) -> dict:
    row = db.scalar(select(BiSetting).where(BiSetting.workspace_id == ws, BiSetting.key == "rag"))
    return eng.clean_thresholds(row.value if row else None)


def save_thresholds(db: Session, ws: uuid.UUID, t: dict) -> dict:
    row = db.scalar(select(BiSetting).where(BiSetting.workspace_id == ws, BiSetting.key == "rag"))
    if row is None:
        row = BiSetting(workspace_id=ws, key="rag", value=t)
        db.add(row)
    else:
        row.value = t
    return t


def catalog(db: Session, ws: uuid.UUID, role: str, d_from: str, d_to: str) -> list[dict]:
    """KPIs that targets / rules can refer to (what the providers answer right now)."""
    rows = visible(run_providers(db, ws, d_from, d_to, with_alerts=False)["kpis"], role)
    seen: set[tuple[str, str]] = set()
    out = []
    for k in rows:
        if (k["department"], k["key"]) in seen:
            continue
        seen.add((k["department"], k["key"]))
        out.append({kk: k.get(kk) for kk in ("key", "label", "department", "module", "unit", "good_direction")})
    return sorted(out, key=lambda k: (eng.department_order(k["department"]), k["label"]))


def _find_kpi(kpis: list[dict], key: str, department: str | None = None) -> dict | None:
    cands = [k for k in kpis if k["key"] == key]
    if department:
        for k in cands:
            if k["department"] == department:
                return k
    return cands[0] if cands else None


def target_dict(t: KpiTarget, owner_names: dict) -> dict:
    return {"id": str(t.id), "department": t.department, "kpi_key": t.kpi_key, "month": t.month, "target": float(t.target),
            "target_max": float(t.target_max) if t.target_max is not None else None, "direction": t.direction, "weight": float(t.weight),
            "owner_user_id": str(t.owner_user_id) if t.owner_user_id else None, "owner_name": owner_names.get(t.owner_user_id),
            "note": t.note, "version": t.version, "updated_at": t.updated_at.isoformat() if t.updated_at else None}


def user_names(db: Session, ids: set) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: (u.full_name or u.email) for u in db.scalars(select(m.User).where(m.User.id.in_(ids)))}


def scorecard(db: Session, ws: uuid.UUID, role: str, month: str) -> dict:
    d_from, d_to = eng.month_bounds(month)
    th = get_thresholds(db, ws)
    res = run_providers(db, ws, d_from, d_to, with_alerts=False)
    all_kpis = res["kpis"]  # unfiltered on purpose: we must know which targets point at KPIs the caller may not see
    targets = list(db.scalars(select(KpiTarget).where(KpiTarget.workspace_id == ws, KpiTarget.month == month)
                              .order_by(KpiTarget.department, KpiTarget.kpi_key)))
    names = user_names(db, {t.owner_user_id for t in targets})
    groups: dict[str, list[dict]] = defaultdict(list)
    hidden = 0
    for t in targets:
        k = _find_kpi(all_kpis, t.kpi_key, t.department)
        if k is not None and not role_can(role, k.get("requires")):
            hidden += 1
            continue
        td = target_dict(t, names)
        unit = k["unit"] if k else ""
        sc = eng.score_item(td, k["value"] if k else None, unit, th)
        if k is None:
            sc["explain"] = "Chưa có chỉ số này từ các module (module chưa có dữ liệu KPI hoặc đang lỗi) — hiển thị là chưa có dữ liệu, không phải 0."
        groups[t.department].append({**td, **sc, "label": k["label"] if k else t.kpi_key, "unit": unit,
                                     "good_direction": k["good_direction"] if k else None, "module": k["module"] if k else None,
                                     "kpi_found": k is not None, "target_text": eng.target_text(t.direction, float(t.target), None if t.target_max is None else float(t.target_max), unit)})
    departments = []
    for d in sorted(groups, key=eng.department_order):
        departments.append({"department": d, "items": groups[d], **eng.department_score(groups[d], th)})
    overall_items = [i for g in groups.values() for i in g]
    return {"month": month, "from": d_from, "to": d_to, "partial": d_to > vn_today().isoformat(), "thresholds": th,
            "departments": departments, "overall": eng.department_score(overall_items, th), "hidden_targets": hidden,
            "modules": res["modules"],
            "notes": ["Thực tế lấy từ các module trong cả tháng (tháng đang chạy: tính đến hôm nay).",
                      "Chỉ số chưa có dữ liệu không được tính là 0 và không tham gia điểm phòng ban.",
                      f"Màu: Xanh ≥ {eng.fmt_num(th['green_min'], 0)}%, Vàng ≥ {eng.fmt_num(th['amber_min'], 0)}%, còn lại Đỏ; "
                      f"mỗi chỉ số tính tối đa {eng.fmt_num(th['cap'], 0)}% khi lấy điểm phòng ban."]}


# ------------------------------------------------------------------ acknowledgements

def _ack_dict(a: AlertAck, names: dict, today: date) -> dict:
    expired = a.snooze_until is not None and a.snooze_until < today
    return {"id": a.id, "module": a.module, "code": a.code, "fingerprint": a.fingerprint, "severity": a.severity, "message": a.message,
            "note": a.note, "requires": a.requires, "snooze_until": a.snooze_until.isoformat() if a.snooze_until else None, "acknowledged_by": str(a.acknowledged_by) if a.acknowledged_by else None,
            "acknowledged_by_name": names.get(a.acknowledged_by), "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
            "revoked_at": a.revoked_at.isoformat() if a.revoked_at else None, "expired": expired and a.revoked_at is None,
            "active": a.revoked_at is None and not expired}


def apply_acks(db: Session, ws: uuid.UUID, alerts: list[dict], today: date | None = None) -> list[dict]:
    """Annotate alerts with ``status``: active | acknowledged | snoozed. An acknowledgement only matches the SAME condition
    (same fingerprint); a snooze that has run out makes the alert active again."""
    today = today or vn_today()
    if not alerts:
        return alerts
    fps = {a["fingerprint"] for a in alerts}
    rows = db.scalars(select(AlertAck).where(AlertAck.workspace_id == ws, AlertAck.fingerprint.in_(fps), AlertAck.revoked_at.is_(None))
                      .order_by(AlertAck.id))
    latest: dict[tuple[str, str, str], AlertAck] = {}
    for r in rows:
        latest[(r.module, r.code, r.fingerprint)] = r
    names = user_names(db, {r.acknowledged_by for r in latest.values()})
    out = []
    for a in alerts:
        ack = latest.get((a["module"], a["code"], a["fingerprint"]))
        d = _ack_dict(ack, names, today) if ack else None
        if d and d["active"]:
            status = "snoozed" if d["snooze_until"] else "acknowledged"
        else:
            status = "active"
        out.append({**a, "status": status, "ack": d})
    return out


# ------------------------------------------------------------------ rules + alerts

def rule_dict(r: AlertRule) -> dict:
    return {"id": str(r.id), "name": r.name, "kpi_key": r.kpi_key, "mode": r.mode, "operator": r.operator,
            "warn_threshold": float(r.warn_threshold) if r.warn_threshold is not None else None,
            "danger_threshold": float(r.danger_threshold) if r.danger_threshold is not None else None, "enabled": r.enabled,
            "note": r.note, "version": r.version}


def evaluate_rules(db: Session, ws: uuid.UUID, role: str, d_from: str, d_to: str, current: list[dict]) -> tuple[list[dict], list[dict]]:
    """(rule results for every rule, alerts for the breached enabled rules). ``current`` = sanitised, UNFILTERED KPI rows."""
    rules = [rule_dict(r) for r in db.scalars(select(AlertRule).where(AlertRule.workspace_id == ws).order_by(AlertRule.created_at))]
    prev_rows: list[dict] | None = None
    win = eng.previous_window(d_from, d_to)
    results, alerts = [], []
    for rule in rules:
        k = _find_kpi(current, rule["kpi_key"])
        if k is not None and not role_can(role, k.get("requires")):
            k = None  # same answer as "not available": do not leak finance numbers through rule results
        prev = k.get("prev") if k else None
        if k is not None and prev is None and rule["mode"] == "change_pct" and win:
            if prev_rows is None:
                prev_rows = run_providers(db, ws, win[0], win[1], with_alerts=False)["kpis"]
            pk = _find_kpi(prev_rows, rule["kpi_key"], k["department"])
            prev = pk["value"] if pk else None
        if not rule["enabled"]:
            results.append({"rule_id": rule["id"], "name": rule["name"], "kpi_key": rule["kpi_key"], "mode": rule["mode"], "state": "disabled",
                            "x": None, "value": k["value"] if k else None, "prev": prev, "reason": "Quy tắc đang tắt.", "unit": k["unit"] if k else ""})
            continue
        res = eng.evaluate_rule(rule, k, prev)
        results.append(res)
        if res["state"] in ("warn", "danger"):
            sev = "danger" if res["state"] == "danger" else "warning"
            alerts.append({"severity": sev, "module": "bi", "code": f"rule-{rule['kpi_key']}", "message": eng.rule_alert_message(res, rule),
                           "link": None, "source": "rule", "rule_id": rule["id"], "department": k["department"] if k else None,
                           "fingerprint": eng.fingerprint("bi", rule["id"], sev, ""), **({"requires": k["requires"]} if k and k.get("requires") else {})})
    return results, alerts


def list_alerts(db: Session, ws: uuid.UUID, role: str, d_from: str, d_to: str, provider_result: dict | None = None,
                with_rules: bool = True) -> dict:
    res = provider_result or run_providers(db, ws, d_from, d_to)
    alerts = list(res["alerts"])
    rule_results: list[dict] = []
    if with_rules:
        rule_results, rule_alerts = evaluate_rules(db, ws, role, d_from, d_to, res["kpis"])
        alerts += rule_alerts
    alerts = visible(alerts, role)
    alerts.sort(key=lambda a: (eng.SEVERITY_RANK[a["severity"]], a["module"], a["code"]))
    return {"alerts": apply_acks(db, ws, alerts), "rules": rule_results, "modules": res["modules"]}


def ack_history(db: Session, ws: uuid.UUID, limit: int, offset: int) -> dict:
    from sqlalchemy import func
    total = db.scalar(select(func.count()).select_from(AlertAck).where(AlertAck.workspace_id == ws)) or 0
    rows = list(db.scalars(select(AlertAck).where(AlertAck.workspace_id == ws).order_by(AlertAck.id.desc()).limit(limit).offset(offset)))
    names = user_names(db, {r.acknowledged_by for r in rows})
    today = vn_today()
    return {"total": total, "items": [_ack_dict(r, names, today) for r in rows]}
