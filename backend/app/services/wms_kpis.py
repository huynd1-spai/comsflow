"""KPI / alert provider of the WMS module for the BI dashboard (see services/kpi_registry.py). Percent values are 0..100."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from . import wms_reconcile, wms_stats

STALE_HOURS = 24
UNSHIPPED_ALERT_HOURS = 48


def _pct(x: float) -> float:
    return round(x * 100, 1)


def kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    r = wms_reconcile.reconcile(db, ws, d_from, d_to, stale_hours=STALE_HOURS)
    s = r["summary"]
    st = wms_stats.stats(db, ws, d_from, d_to)
    base = {"department": "Kho vận", "module": "wms"}
    return [
        {**base, "key": "wms.scanned", "label": "Vận đơn quét xuất kho", "value": s["scanned_in_period"], "unit": "count", "good_direction": "up"},
        {**base, "key": "wms.handover_rate", "label": "Tỷ lệ đã bàn giao (trên số đã quét)", "value": _pct(s["handover_rate"]), "unit": "pct", "good_direction": "up"},
        {**base, "key": "wms.backlog", "label": f"Tồn chưa bàn giao > {STALE_HOURS}h", "value": s["stale_count"], "unit": "count", "good_direction": "down"},
        {**base, "key": "wms.duplicate_rate", "label": "Tỷ lệ quét trùng", "value": _pct(s["duplicate_rate"]), "unit": "pct", "good_direction": "down"},
        {**base, "key": "wms.unshipped_orders", "label": "Đơn chưa có vận đơn quét xuất kho", "value": s["orders_unshipped"], "unit": "count", "good_direction": "down"},
        {**base, "key": "wms.discrepancy_parcels", "label": "Kiện chênh lệch khi bàn giao", "value": st["handovers"]["discrepancy_abs"], "unit": "count", "good_direction": "down"},
    ]


def alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[dict]:
    r = wms_reconcile.reconcile(db, ws, d_from, d_to, stale_hours=STALE_HOURS)
    s = r["summary"]
    out: list[dict] = []
    if s["stale_count"]:
        oldest = max((x.get("age_hours") or 0) for x in r["stale_shipments"]) if r["stale_shipments"] else 0
        out.append({"severity": "danger" if oldest > 72 else "warning", "module": "wms", "code": "wms.backlog",
                    "message": f"{s['stale_count']} vận đơn đã quét nhưng chưa bàn giao quá {STALE_HOURS} giờ (lâu nhất ~{int(oldest)} giờ).",
                    "link": "/wms/reconcile"})
    if s["pending_stale_codes"]:
        out.append({"severity": "warning", "module": "wms", "code": "wms.pending_scans",
                    "message": f"{s['pending_stale_codes']} mã đã quét hơn {STALE_HOURS} giờ vẫn chờ file đối soát (chưa tính là đã tít).",
                    "link": "/wms/reconcile"})
    if s["handovers_with_discrepancy"]:
        out.append({"severity": "warning", "module": "wms", "code": "wms.discrepancy",
                    "message": f"{s['handovers_with_discrepancy']} phiếu bàn giao có chênh lệch ({s['discrepancy_parcels']} kiện) trong kỳ.",
                    "link": "/wms/handovers"})
    if s["orders_unshipped_over_48h"]:
        n = s["orders_unshipped_over_48h"]
        out.append({"severity": "danger" if n >= 20 else "warning", "module": "wms", "code": "wms.unshipped",
                    "message": f"{n} đơn hàng quá {UNSHIPPED_ALERT_HOURS} giờ chưa có vận đơn quét xuất kho.", "link": "/wms/reconcile"})
    return out
