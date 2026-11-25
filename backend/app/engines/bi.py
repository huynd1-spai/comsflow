"""Pure business rules of the BI module (no DB, no I/O): departments, trends, KPI attainment, RAG, anomaly rules."""
from __future__ import annotations

import hashlib
import math
import re
from datetime import date, timedelta
from typing import Any

from .common import norm

DEPARTMENTS = ["Kinh doanh", "Marketing", "Kho vận", "Hàng hoàn", "Sản xuất", "Tài chính", "Vận hành chung"]
GENERAL = "Vận hành chung"
_ALIASES = {
    "KINH DOANH": "Kinh doanh", "SALES": "Kinh doanh", "BAN HANG": "Kinh doanh", "DON HANG": "Kinh doanh", "ORDERS": "Kinh doanh",
    "MARKETING": "Marketing", "KOC": "Marketing", "MKT": "Marketing",
    "KHO VAN": "Kho vận", "KHO": "Kho vận", "WMS": "Kho vận", "WAREHOUSE": "Kho vận", "VAN HANH KHO": "Kho vận",
    "HANG HOAN": "Hàng hoàn", "HOAN HANG": "Hàng hoàn", "RETURNS": "Hàng hoàn", "REVERSE OPS": "Hàng hoàn",
    "SAN XUAT": "Sản xuất", "PRODUCTION": "Sản xuất",
    "TAI CHINH": "Tài chính", "KE TOAN": "Tài chính", "FINANCE": "Tài chính",
    "VAN HANH CHUNG": "Vận hành chung", "VAN HANH": "Vận hành chung", "CHUNG": "Vận hành chung", "GENERAL": "Vận hành chung",
}
UNITS = ("vnd", "count", "pct", "days", "units")
SEVERITIES = ("info", "warning", "danger")
SEVERITY_RANK = {"danger": 0, "warning": 1, "info": 2}
DEFAULT_RAG = {"green_min": 100.0, "amber_min": 80.0, "cap": 120.0}
FLAT_EPS = 0.005  # relative change below 0.5% is shown as "flat"


def normalize_department(name: Any) -> str:
    n = norm(name)
    if not n:
        return GENERAL
    return _ALIASES.get(n, str(name).strip())


def department_order(name: str) -> tuple[int, str]:
    return (DEPARTMENTS.index(name), name) if name in DEPARTMENTS else (len(DEPARTMENTS), name)


# ------------------------------------------------------------------ formatting (Vietnamese style: 1.234,5)

def fmt_num(v: float | int | None, decimals: int = 0) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "—"
    s = f"{v:,.{decimals}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def fmt_value(v: float | int | None, unit: str = "") -> str:
    if v is None:
        return "—"
    if unit == "vnd":
        return fmt_num(v, 0) + " ₫"
    if unit == "pct":
        return fmt_num(v, 1) + "%"
    if unit == "days":
        return fmt_num(v, 1) + " ngày"
    dec = 0 if float(v).is_integer() else 2
    return fmt_num(v, dec)


# ------------------------------------------------------------------ periods

def previous_window(d_from: str, d_to: str, today: date | None = None) -> tuple[str, str] | None:
    """Window of equal length immediately before the period. A period that runs past today is cut at today first, so a
    month in progress is compared with the same number of days, not with a full month. None when nothing has happened yet."""
    today = today or date.today()
    a, b = date.fromisoformat(d_from), min(date.fromisoformat(d_to), today)
    if b < a:
        return None
    n = (b - a).days + 1
    pe = a - timedelta(days=1)
    return (pe - timedelta(days=n - 1)).isoformat(), pe.isoformat()


_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def valid_month(s: str) -> bool:
    return bool(_MONTH.match(s or ""))


def month_bounds(month: str) -> tuple[str, str]:
    y, mo = int(month[:4]), int(month[5:7])
    first = date(y, mo, 1)
    nxt = date(y + (mo == 12), mo % 12 + 1, 1)
    return first.isoformat(), (nxt - timedelta(days=1)).isoformat()


# ------------------------------------------------------------------ KPI rows coming from providers

def sanitize_kpi(row: Any, default_module: str = "") -> tuple[dict | None, str]:
    """Normalise one provider row. Returns (kpi, "") or (None, reason). Never raises."""
    if not isinstance(row, dict):
        return None, "dòng KPI không phải đối tượng"
    key, label = str(row.get("key") or "").strip()[:80], str(row.get("label") or "").strip()
    if not key or not label:
        return None, "thiếu key hoặc label"
    value = row.get("value")
    if isinstance(value, bool) or (value is not None and not isinstance(value, (int, float))):
        return None, f"KPI '{key}': giá trị không phải số"
    if isinstance(value, float) and not math.isfinite(value):
        value = None
    prev = row.get("prev")
    if isinstance(prev, bool) or not isinstance(prev, (int, float)) or (isinstance(prev, float) and not math.isfinite(prev)):
        prev = None
    unit = str(row.get("unit") or "count")
    good = row.get("good_direction") if row.get("good_direction") in ("up", "down") else None
    out = {"key": key, "label": label, "value": value, "prev": prev, "unit": unit if unit in UNITS else "count",
           "department": normalize_department(row.get("department"))[:60], "module": str(row.get("module") or default_module)[:40],
           "good_direction": good}
    if row.get("requires"):
        out["requires"] = str(row["requires"])
    if row.get("hint"):
        out["hint"] = str(row["hint"])
    return out, ""


def sanitize_alert(row: Any, default_module: str = "") -> tuple[dict | None, str]:
    if not isinstance(row, dict):
        return None, "cảnh báo không phải đối tượng"
    code, message = str(row.get("code") or "").strip()[:120], str(row.get("message") or "").strip()
    if not code or not message:
        return None, "thiếu code hoặc message"
    sev = row.get("severity") if row.get("severity") in SEVERITIES else "info"
    module = str(row.get("module") or default_module)[:40]
    out = {"severity": sev, "module": module, "code": code, "message": message, "link": row.get("link") or None,
           "source": "provider", "fingerprint": row.get("fingerprint") or fingerprint(module, code, sev, message)}
    if row.get("requires"):
        out["requires"] = str(row["requires"])
    if row.get("department"):
        out["department"] = normalize_department(row["department"])
    return out, ""


def fingerprint(module: str, code: str, severity: str, message: str) -> str:
    """Identity of an alert CONDITION: when the severity or the message (which carries the numbers) changes, an
    acknowledgement no longer applies."""
    return hashlib.sha1(f"{module}|{code}|{severity}|{message}".encode()).hexdigest()[:16]


# ------------------------------------------------------------------ trends

def trend(value: float | None, prev: float | None, good_direction: str | None) -> dict:
    """Change vs the previous period. tone is good/bad according to which direction is good for the KPI."""
    if value is None or prev is None:
        return {"delta_abs": None, "delta_pct": None, "trend": None, "tone": "neutral"}
    d = value - prev
    pct = (d / abs(prev) * 100) if prev else None
    rel = abs(d) / abs(prev) if prev else (0 if d == 0 else 1)
    direction = "flat" if rel < FLAT_EPS else ("up" if d > 0 else "down")
    if direction == "flat" or good_direction not in ("up", "down"):
        tone = "neutral"
    else:
        tone = "good" if direction == good_direction else "bad"
    return {"delta_abs": d, "delta_pct": pct, "trend": direction, "tone": tone}


# ------------------------------------------------------------------ scorecards

def attainment(actual: float | None, target: float, direction: str, target_max: float | None = None) -> float | None:
    """% attainment (uncapped, 0 or more). None when there is no actual value.

    up:    actual / target
    down:  target / actual (actual <= 0 counts as 999: nothing spent against a ceiling is perfect)
    range: 100 inside [target, target_max]; below -> actual/target; above -> target_max/actual
    """
    if actual is None:
        return None
    if direction == "up":
        return max(0.0, actual / target * 100) if target > 0 else None
    if direction == "down":
        if target < 0:
            return None
        if actual <= 0:
            return 999.0
        return target / actual * 100
    if direction == "range":
        hi = target_max if target_max is not None else target
        if actual < target:
            return max(0.0, actual / target * 100) if target > 0 else 0.0
        if actual > hi:
            return max(0.0, hi / actual * 100) if actual > 0 else 0.0
        return 100.0
    return None


def rag(att: float | None, green_min: float, amber_min: float) -> str:
    if att is None:
        return "none"
    return "green" if att >= green_min else "amber" if att >= amber_min else "red"


def target_text(direction: str, target: float, target_max: float | None, unit: str) -> str:
    if direction == "range":
        return f"khoảng {fmt_value(target, unit)} – {fmt_value(target_max if target_max is not None else target, unit)}"
    return ("tối thiểu " if direction == "up" else "tối đa ") + fmt_value(target, unit)


def score_item(target: dict, actual: float | None, unit: str, thresholds: dict) -> dict:
    """Result of one target. ``target`` holds direction/target/target_max/weight."""
    d, t, tmax = target["direction"], float(target["target"]), target.get("target_max")
    att = attainment(actual, t, d, None if tmax is None else float(tmax))
    cap = thresholds["cap"]
    capped = None if att is None else min(att, cap)
    status = rag(att, thresholds["green_min"], thresholds["amber_min"])
    if actual is None:
        why = "Chưa có dữ liệu thực tế cho chỉ số này trong tháng (module chưa trả về hoặc chưa nhập dữ liệu) nên không tính điểm — không phải bằng 0."
    elif att is None:
        why = "Mục tiêu không hợp lệ để tính % đạt (cần lớn hơn 0)."
    else:
        if d == "up":
            how = f"{fmt_value(actual, unit)} / {fmt_value(t, unit)} = {fmt_num(att, 1)}%"
        elif d == "down":
            how = ("không phát sinh (0) so với trần " + fmt_value(t, unit) + " → đạt tối đa") if actual <= 0 else \
                f"{fmt_value(t, unit)} / {fmt_value(actual, unit)} = {fmt_num(att, 1)}%"
        else:
            hi = tmax if tmax is not None else t
            how = (f"{fmt_value(actual, unit)} nằm trong khoảng → 100%" if t <= actual <= float(hi) else
                   f"{fmt_value(actual, unit)} lệch khỏi khoảng → {fmt_num(att, 1)}%")
        shown = f"; tính điểm tối đa {fmt_num(cap, 0)}% (đạt vượt không bù cho chỉ số khác)" if att > cap else ""
        why = (f"Thực tế {fmt_value(actual, unit)}, mục tiêu {target_text(d, t, None if tmax is None else float(tmax), unit)}. "
               f"Cách tính: {how}{shown}.")
    return {"actual": actual, "attainment": att, "attainment_capped": capped, "status": status, "explain": why}


def department_score(items: list[dict], thresholds: dict) -> dict:
    """Weighted mean of the capped attainment over the items that HAVE data (missing data is excluded, not zero)."""
    scored = [i for i in items if i.get("attainment_capped") is not None]
    total_items, missing = len(items), len(items) - len(scored)
    wsum = sum(float(i["weight"]) for i in scored)
    if not scored or wsum <= 0:
        return {"score": None, "status": "none", "scored": 0, "missing": missing, "weight_sum": 0,
                "explain": ("Chưa có chỉ số nào có dữ liệu thực tế nên chưa chấm điểm." if total_items
                            else "Phòng ban chưa có mục tiêu trong tháng này.")}
    score = sum(float(i["weight"]) * i["attainment_capped"] for i in scored) / wsum
    parts = " + ".join(f"{fmt_num(float(i['weight']), 1)}×{fmt_num(i['attainment_capped'], 1)}%" for i in scored)
    miss = f" {missing} chỉ số chưa có dữ liệu không được tính." if missing else ""
    return {"score": score, "status": rag(score, thresholds["green_min"], thresholds["amber_min"]), "scored": len(scored),
            "missing": missing, "weight_sum": wsum,
            "explain": f"Điểm = Σ(trọng số × % đạt) / Σ trọng số = ({parts}) / {fmt_num(wsum, 1)} = {fmt_num(score, 1)}%.{miss}"}


def clean_thresholds(raw: dict | None) -> dict:
    t = dict(DEFAULT_RAG)
    for k in t:
        try:
            if raw and raw.get(k) is not None:
                t[k] = float(raw[k])
        except (TypeError, ValueError):
            pass
    return t


def validate_thresholds(green_min: float, amber_min: float, cap: float) -> list[str]:
    errs = []
    if not (0 < amber_min < green_min):
        errs.append("Ngưỡng Vàng phải lớn hơn 0 và nhỏ hơn ngưỡng Xanh.")
    if cap < green_min:
        errs.append("Mức tối đa khi tính điểm phải ≥ ngưỡng Xanh.")
    if cap > 1000:
        errs.append("Mức tối đa khi tính điểm không quá 1000%.")
    return errs


# ------------------------------------------------------------------ anomaly rules

def validate_rule(mode: str, operator: str, warn: float | None, danger: float | None) -> list[str]:
    errs = []
    if mode not in ("change_pct", "absolute"):
        errs.append("Kiểu so sánh phải là change_pct (so với kỳ trước) hoặc absolute (ngưỡng tuyệt đối).")
    if operator not in ("lt", "gt"):
        errs.append("Điều kiện phải là lt (nhỏ hơn) hoặc gt (lớn hơn).")
    if warn is None and danger is None:
        errs.append("Cần ít nhất một ngưỡng (Cảnh báo hoặc Nguy hiểm).")
    if warn is not None and danger is not None:
        if operator == "lt" and danger > warn:
            errs.append("Với điều kiện 'nhỏ hơn', ngưỡng Nguy hiểm phải ≤ ngưỡng Cảnh báo.")
        if operator == "gt" and danger < warn:
            errs.append("Với điều kiện 'lớn hơn', ngưỡng Nguy hiểm phải ≥ ngưỡng Cảnh báo.")
    return errs


def _breach(x: float, op: str, thr: float | None) -> bool:
    if thr is None:
        return False
    return x < thr if op == "lt" else x > thr


def evaluate_rule(rule: dict, kpi: dict | None, prev_value: float | None) -> dict:
    """state: ok | warn | danger | skipped. ``prev_value`` is the KPI's value in the previous period (None if unknown)."""
    base = {"rule_id": rule["id"], "name": rule["name"], "kpi_key": rule["kpi_key"], "mode": rule["mode"], "state": "skipped",
            "x": None, "value": None, "prev": prev_value, "reason": ""}
    if kpi is None:
        return {**base, "reason": "Chưa có chỉ số này (module cung cấp chưa trả về dữ liệu hoặc bạn không có quyền xem)."}
    value = kpi.get("value")
    base.update(value=value, unit=kpi.get("unit", ""), label=kpi.get("label", rule["kpi_key"]), module=kpi.get("module", ""),
                requires=kpi.get("requires"))
    if value is None:
        return {**base, "reason": "Chỉ số chưa có dữ liệu trong kỳ."}
    if rule["mode"] == "change_pct":
        if prev_value is None:
            return {**base, "reason": "Không có số liệu kỳ trước để so sánh."}
        if prev_value == 0:
            return {**base, "reason": "Kỳ trước bằng 0 nên không tính được % thay đổi."}
        x = (value - prev_value) / abs(prev_value) * 100
    else:
        x = float(value)
    base["x"] = x
    op, warn, danger = rule["operator"], rule.get("warn_threshold"), rule.get("danger_threshold")
    state = "danger" if _breach(x, op, danger) else "warn" if _breach(x, op, warn) else "ok"
    return {**base, "state": state, "reason": ""}


def rule_alert_message(res: dict, rule: dict) -> str:
    unit, label = res.get("unit", ""), res.get("label", rule["kpi_key"])
    op_txt = "thấp hơn" if rule["operator"] == "lt" else "cao hơn"
    if rule["mode"] == "change_pct":
        thr = rule["danger_threshold"] if res["state"] == "danger" and rule.get("danger_threshold") is not None else rule.get("warn_threshold")
        return (f"{label}: {fmt_num(res['x'], 1)}% so với kỳ trước ({fmt_value(res['prev'], unit)} → {fmt_value(res['value'], unit)}), "
                f"{op_txt} ngưỡng {fmt_num(thr, 1)}% (quy tắc “{rule['name']}”).")
    thr = rule["danger_threshold"] if res["state"] == "danger" and rule.get("danger_threshold") is not None else rule.get("warn_threshold")
    return f"{label} = {fmt_value(res['value'], unit)}, {op_txt} ngưỡng {fmt_value(thr, unit)} (quy tắc “{rule['name']}”)."
