"""Production module: planning data (settings, forecast, sales analysis). DB glue around engines/production.py."""
from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import production as eng
from ..engines.common import norm, parse_num
from ..models_production import ProductionOrder, ProductionSetting
from . import inventory as inv

PARAMS_KEY = "production.params"
PARAM_DEFAULTS: dict[str, Any] = {"receipt_tolerance_pct": eng.DEFAULT_TOLERANCE_PCT, "forecast_window": "blend"}
SOURCE_NOTE = ("Số liệu bán hàng lấy từ đơn đã nhập vào ERP: TikTok/Shopee từ file xuất đã nhập ở Trung tâm dữ liệu (chưa có kết nối API trực tiếp), "
               "cùng đơn bán lẻ, đơn sỉ và đơn nội bộ nhập trong ERP. Đơn của ngày chưa nhập file sẽ chưa được tính.")


def local_start(iso: str) -> datetime:
    """Midnight of an ISO date in the server's local timezone (same day boundary as ``date.today()``)."""
    return datetime.fromisoformat(iso).astimezone()


def local_day(dt: datetime) -> date:
    return dt.astimezone().date()


def code_of(v: str) -> str:
    return (v or "").strip().upper()


# ---------------------------------------------------------------- workspace parameters

def get_params(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ws, m.Setting.key == PARAMS_KEY))
    return {**PARAM_DEFAULTS, **(row.value if row else {})}


def set_params(db: Session, ws: uuid.UUID, values: dict[str, Any]) -> dict[str, Any]:
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ws, m.Setting.key == PARAMS_KEY))
    merged = {**PARAM_DEFAULTS, **(row.value if row else {}), **values}
    if row:
        row.value = merged
    else:
        db.add(m.Setting(workspace_id=ws, key=PARAMS_KEY, value=merged))
    return merged


# ---------------------------------------------------------------- product settings

def setting_dict(code: str, s: ProductionSetting | None, supplier_names: dict[uuid.UUID, str] | None = None) -> dict[str, Any]:
    base = {"product_code": code, "configured": s is not None, **eng.DEFAULTS, "default_supplier_partner_id": None,
            "default_supplier_name": None, "planned_unit_cost": None, "auto_enabled": False, "active": True, "version": None}
    if s is not None:
        base.update({k: getattr(s, k) for k in ("lead_time_days", "safety_stock_units", "target_cover_days", "moq", "batch_size", "planned_unit_cost",
                                                 "auto_enabled", "active", "version")})
        base["default_supplier_partner_id"] = str(s.default_supplier_partner_id) if s.default_supplier_partner_id else None
        base["default_supplier_name"] = (supplier_names or {}).get(s.default_supplier_partner_id) if s.default_supplier_partner_id else None
    return base


def settings_map(db: Session, ws: uuid.UUID) -> dict[str, ProductionSetting]:
    return {s.product_code: s for s in db.scalars(select(ProductionSetting).where(ProductionSetting.workspace_id == ws))}


def supplier_names(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, str]:
    return {p.id: p.name for p in db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "supplier"))}


def validate_setting(d: dict[str, Any]) -> list[str]:
    errs = []
    for k, (lo, hi) in eng.LIMITS.items():
        v = d.get(k)
        if v is None:
            if k == "planned_unit_cost":
                continue
            errs.append(f"{eng.FIELD_LABEL[k]} là bắt buộc.")
        elif isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            errs.append(f"{eng.FIELD_LABEL[k]} phải là số nguyên từ {lo:,} đến {hi:,}.".replace(",", "."))
    return errs


def list_settings(db: Session, ws: uuid.UUID) -> list[dict[str, Any]]:
    names = supplier_names(db, ws)
    smap = settings_map(db, ws)
    prods = {p.code.upper(): p for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
    out = []
    for c in sorted(set(prods) | set(smap)):
        d = setting_dict(c, smap.get(c), names)
        d["name"] = prods[c].name if c in prods else ""
        d["in_master"] = c in prods
        out.append(d)
    return out


SETTING_COLUMNS = ["product_code", "lead_time_days", "safety_stock_units", "target_cover_days", "moq", "batch_size", "supplier_code",
                   "planned_unit_cost", "auto_enabled", "active"]
_ALIASES = {
    "product_code": ["product_code", "ma san pham", "ma sp", "ma"], "lead_time_days": ["lead_time_days", "thoi gian san xuat", "lead time"],
    "safety_stock_units": ["safety_stock_units", "ton an toan"], "target_cover_days": ["target_cover_days", "so ngay ton muc tieu"],
    "moq": ["moq"], "batch_size": ["batch_size", "boi so lo", "lo"], "supplier_code": ["supplier_code", "ma ncc", "nha cung cap"],
    "planned_unit_cost": ["planned_unit_cost", "gia von du kien"], "auto_enabled": ["auto_enabled", "tu dong"], "active": ["active", "hoat dong"],
}


def export_settings_csv(db: Session, ws: uuid.UUID) -> str:
    codes = {p.id: p.code for p in db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws))}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SETTING_COLUMNS)
    for c, s in sorted(settings_map(db, ws).items()):
        w.writerow([c, s.lead_time_days, s.safety_stock_units, s.target_cover_days, s.moq, s.batch_size, codes.get(s.default_supplier_partner_id, ""),
                    "" if s.planned_unit_cost is None else s.planned_unit_cost, 1 if s.auto_enabled else 0, 1 if s.active else 0])
    return "﻿" + buf.getvalue()


def _truthy(v: Any) -> bool:
    return norm(v) in ("1", "TRUE", "YES", "CO", "X", "Y")


def parse_settings_records(db: Session, ws: uuid.UUID, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate imported rows (preview). Each result: {row, product_code, data, errors, action: create|update}."""
    suppliers = {p.code.upper(): p.id for p in db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "supplier"))}
    existing = settings_map(db, ws)
    out, seen = [], set()
    for i, rec in enumerate(records, 2):
        nrec = {norm(k).lower(): v for k, v in rec.items()}

        def pick(field: str) -> Any:
            for a in _ALIASES[field]:
                if norm(a).lower() in nrec:
                    return nrec[norm(a).lower()]
            return None

        errs: list[str] = []
        code = code_of(str(pick("product_code") or ""))
        if not code:
            errs.append("Thiếu mã sản phẩm.")
        elif code in seen:
            errs.append(f"Mã {code} xuất hiện nhiều lần trong file.")
        seen.add(code)
        data: dict[str, Any] = {}
        for k in ("lead_time_days", "safety_stock_units", "target_cover_days", "moq", "batch_size", "planned_unit_cost"):
            raw = pick(k)
            if raw is None or str(raw).strip() == "":
                data[k] = existing[code].__getattribute__(k) if code in existing else (None if k == "planned_unit_cost" else eng.DEFAULTS[k])
                continue
            num = parse_num(raw)
            if num != int(num):
                errs.append(f"{eng.FIELD_LABEL[k]}: '{raw}' không phải số nguyên.")
                data[k] = None
            else:
                data[k] = int(num)
        errs += validate_setting(data)
        sup = str(pick("supplier_code") or "").strip().upper()
        data["default_supplier_partner_id"] = suppliers.get(sup) if sup else (existing[code].default_supplier_partner_id if code in existing else None)
        if sup and sup not in suppliers:
            errs.append(f"Mã nhà cung cấp '{sup}' không có trong Dữ liệu gốc (loại NCC).")
        for k, dflt in (("auto_enabled", False), ("active", True)):
            raw = pick(k)
            data[k] = dflt if raw is None or str(raw).strip() == "" else _truthy(raw)
            if raw is None or str(raw).strip() == "":
                if code in existing:
                    data[k] = getattr(existing[code], k)
        out.append({"row": i, "product_code": code, "data": {**data, "default_supplier_partner_id": str(data["default_supplier_partner_id"]) if data["default_supplier_partner_id"] else None},
                    "_supplier_id": data["default_supplier_partner_id"], "errors": errs, "action": "update" if code in existing else "create"})
    return out


# ---------------------------------------------------------------- open quantities

def open_quantities(db: Session, ws: uuid.UUID) -> tuple[dict[str, int], dict[str, int]]:
    """(incoming, drafts) per product code. incoming = remaining qty of issued/in-production/partially-received orders;
    drafts = qty of draft orders (not yet committed, so NOT part of ``incoming``)."""
    incoming: dict[str, int] = defaultdict(int)
    drafts: dict[str, int] = defaultdict(int)
    for o in db.scalars(select(ProductionOrder).where(ProductionOrder.workspace_id == ws, ProductionOrder.status.in_(("draft", *eng.OPEN_STATUSES)))):
        for ln in o.lines:
            if o.status == "draft":
                drafts[ln.product_code] += ln.qty_ordered
            else:
                incoming[ln.product_code] += max(0, ln.qty_ordered - ln.qty_received)
    return dict(incoming), dict(drafts)


# ---------------------------------------------------------------- forecast

_SEVERITY = {"stockout-risk": 0, "low": 1, "ok": 2, "overstock": 3}


def daily_by_code(sold: dict[tuple[str, str], dict[str, int]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for (day, code), by in sold.items():
        out[code][day] = sum(by.values())
    return out


def forecast(db: Session, ws: uuid.UUID, as_of: date | None = None, window: str = "blend", include_inactive: bool = False) -> dict[str, Any]:
    as_of = as_of or date.today()
    sold = inv.units_sold_by_day_code(db, ws, (as_of - timedelta(days=29 + 7)).isoformat(), as_of.isoformat())  # 37 days: 30 + previous-7 comparison
    daily = daily_by_code(sold)
    levels = inv.stock_levels(db, ws)
    incoming, drafts = open_quantities(db, ws)
    smap = settings_map(db, ws)
    names = supplier_names(db, ws)
    prods = {p.code.upper(): p for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
    last_sale = max((day for (day, _c) in sold), default=None)
    universe = {c for c, p in prods.items() if p.status == "active"} | set(smap) | set(daily) | {c for c, q in levels.items() if q} | set(incoming)
    items: list[dict[str, Any]] = []
    for code in sorted(universe):
        s = smap.get(code)
        if s is not None and not s.active and not include_inactive:
            continue
        sd = setting_dict(code, s, names)
        on_hand = levels.get(code, 0)
        plan = eng.plan_product(daily.get(code, {}), as_of, on_hand, incoming.get(code, 0), sd, window)
        d_qty = drafts.get(code, 0)
        after = eng.suggested_qty(plan["velocity"]["used"], sd["lead_time_days"], sd["target_cover_days"], on_hand, incoming.get(code, 0) + d_qty,
                                  sd["moq"], sd["batch_size"])
        cost = sd["planned_unit_cost"]
        items.append({
            "product_code": code, "name": prods[code].name if code in prods else "", "in_master": code in prods,
            "configured": sd["configured"], "active": sd["active"], "auto_enabled": sd["auto_enabled"],
            "supplier_id": sd["default_supplier_partner_id"], "supplier_name": sd["default_supplier_name"], "planned_unit_cost": cost,
            "on_hand": on_hand, "incoming": plan["incoming"], "draft_qty": d_qty, "velocity": plan["velocity"], "trend_pct": plan["trend_pct"],
            "days_of_cover": plan["days_of_cover"], "reorder_point": plan["reorder_point"], "raw_need": plan["raw_need"],
            "suggested_qty": plan["suggested_qty"], "suggested_after_drafts": after, "est_value": plan["suggested_qty"] * cost if cost else None,
            "status": plan["status"], "status_label": plan["status_label"], "settings": plan["settings"], "explain": plan["explain"],
        })
    items.sort(key=lambda r: (_SEVERITY[r["status"]], r["days_of_cover"] if r["days_of_cover"] is not None else 1e9, r["product_code"]))
    counts = {k: sum(1 for r in items if r["status"] == k) for k in eng.FORECAST_STATUS_LABEL}
    return {"as_of": as_of.isoformat(), "window": window, "last_sale_date": last_sale, "counts": counts,
            "to_produce": sum(1 for r in items if r["suggested_qty"] > 0), "items": items,
            "notes": ["Tồn kho lấy từ sổ kho; xuất bán chỉ trừ tồn sau khi bấm 'Đồng bộ xuất bán từ đơn hàng' ở trang Tồn kho.",
                      "Hàng đang về = phần chưa nhận của lệnh đã phát hành; lệnh Nháp chưa tính (xem cột 'Nháp').", SOURCE_NOTE]}


# ---------------------------------------------------------------- sales analysis

def analysis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict[str, Any]:
    f, t = date.fromisoformat(d_from), date.fromisoformat(d_to)
    as_of = min(t, date.today())
    start = min(f, as_of - timedelta(days=36))
    sold = inv.units_sold_by_day_code(db, ws, start.isoformat(), as_of.isoformat())
    daily = daily_by_code(sold)
    in_period = {k: v for k, v in sold.items() if d_from <= k[0] <= d_to}
    units: dict[str, int] = defaultdict(int)
    chan_by_code: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    chan_tot: dict[str, int] = defaultdict(int)
    day_tot: dict[str, int] = defaultdict(int)
    for (day, code), by in in_period.items():
        for ch, q in by.items():
            units[code] += q
            chan_by_code[code][ch] += q
            chan_tot[ch] += q
            day_tot[day] += q
    levels = inv.stock_levels(db, ws)
    names = {p.code.upper(): p.name for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
    abc = eng.abc_classes(dict(units))
    total = sum(units.values())
    days_in_period = max(1, (min(t, date.today()) - f).days + 1) if f <= date.today() else 1
    rows = []
    for code in sorted(set(units) | {c for c, q in levels.items() if q > 0}):
        u = units.get(code, 0)
        dd = daily.get(code, {})
        u7, u14, u30 = (eng.window_units(dd, as_of, n) for n in (7, 14, 30))
        prev7 = eng.window_units(dd, as_of - timedelta(days=7), 7)
        v = u / days_in_period
        oh = levels.get(code, 0)
        rows.append({"product_code": code, "name": names.get(code, ""), "units": u, "share": (u / total) if total else 0.0, "abc": abc.get(code, "C"),
                     "velocity_period": v, "v7": u7 / 7, "v14": u14 / 14, "v30": u30 / 30, "trend_pct": eng.trend_pct(u7, prev7),
                     "channels": dict(chan_by_code.get(code, {})), "on_hand": oh, "sell_through": eng.sell_through(u, oh),
                     "days_of_cover": (oh / v) if v > 0 else None})
    rows.sort(key=lambda r: (-r["units"], r["product_code"]))
    last_day = min(t, date.today())
    day_series = [{"date": (f + timedelta(days=i)).isoformat(), "units": day_tot.get((f + timedelta(days=i)).isoformat(), 0)}
                  for i in range(max(0, (last_day - f).days + 1))]
    weeks: dict[str, int] = defaultdict(int)
    for r in day_series:
        weeks[eng.week_start(r["date"])] += r["units"]
    return {"from": d_from, "to": d_to, "as_of": as_of.isoformat(), "total_units": total, "products": rows, "days": day_series,
            "weeks": [{"week": w, "units": u} for w, u in sorted(weeks.items())],
            "channels": [{"channel": c, "units": u, "share": (u / total) if total else 0.0} for c, u in sorted(chan_tot.items(), key=lambda kv: -kv[1])],
            "abc_counts": {k: sum(1 for r in rows if r["abc"] == k and r["units"] > 0) for k in "ABC"},
            "source_note": SOURCE_NOTE, "velocity_note": f"Tốc độ trong kỳ = số bán ÷ {days_in_period} ngày đã qua của kỳ; tốc độ 7/14/30 ngày tính đến {as_of.isoformat()}."}
