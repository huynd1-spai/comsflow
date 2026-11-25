"""Cross-module KPI / alert registry feeding the BI dashboard.

Convention: a module exposes ``app/services/<module>_kpis.py`` with

    def kpis(db, ws, d_from, d_to) -> list[dict]      # {"key","label","value","unit","department","module","good_direction","prev"?}
    def alerts(db, ws, d_from, d_to) -> list[dict]    # {"severity": info|warning|danger, "module","code","message","link"?}

``unit`` is one of vnd | count | pct | days | units. ``good_direction`` is "up" or "down". Missing files are skipped,
so modules can be added independently. A provider that raises never breaks the dashboard: its error is reported instead.
"""
from __future__ import annotations

import importlib
import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)
MODULES = ["finance_orders", "wms", "marketing", "returns", "production"]


def _provider(module: str):
    try:
        return importlib.import_module(f"app.services.{module}_kpis")
    except ModuleNotFoundError as e:
        if e.name == f"app.services.{module}_kpis":
            return None
        raise


def _collect(fn_name: str, db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for mod in MODULES:
        p = _provider(mod)
        fn = getattr(p, fn_name, None) if p else None
        if fn is None:
            continue
        try:
            rows.extend(fn(db, ws, d_from, d_to))
        except Exception as e:  # noqa: BLE001 - isolate module failures
            log.exception("KPI provider %s.%s failed", mod, fn_name)
            db.rollback()
            errors.append({"module": mod, "error": str(e)})
    return rows, errors


def collect_kpis(db: Session, ws: uuid.UUID, d_from: str, d_to: str):
    return _collect("kpis", db, ws, d_from, d_to)


def collect_alerts(db: Session, ws: uuid.UUID, d_from: str, d_to: str):
    return _collect("alerts", db, ws, d_from, d_to)
