"""Settings of the production module (DB glue). Today one: whether approving a QC batch posts the accepted goods into the
shared stock ledger, and into which warehouse. Receiving goods never touches stock."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx
from ..models_production_quality import ProductionSetting
from . import production as svc
from . import production_base as base
from .production import bad, conflict

STOCK_IN_KEY = "stock_in"


def _row(db: Session, ws: uuid.UUID) -> ProductionSetting | None:
    return db.scalar(select(ProductionSetting).where(ProductionSetting.workspace_id == ws, ProductionSetting.key == STOCK_IN_KEY)
                     .execution_options(populate_existing=True))


def warehouse_name(db: Session, ws: uuid.UUID, warehouse_id: int | None) -> str:
    w = db.scalar(select(m.Warehouse).where(m.Warehouse.id == warehouse_id, m.Warehouse.workspace_id == ws)) if warehouse_id else None
    return w.name if w else ""


def get_stock_in(db: Session, ws: uuid.UUID) -> dict:
    row = _row(db, ws)
    value = row.value if row else {}
    wid = value.get("warehouse_id")
    return {"enabled": bool(value.get("enabled")), "warehouse_id": wid, "warehouse_name": warehouse_name(db, ws, wid),
            "version": row.version if row else 0}


def set_stock_in(db: Session, ctx: Ctx, enabled: bool, warehouse_id: int | None, version: int) -> dict:
    ws = ctx.workspace_id
    svc.lock(db, f"prd-setting:{ws}:{STOCK_IN_KEY}")
    before = get_stock_in(db, ws)
    if before["version"] != version:
        conflict("Thiết lập nhập kho vừa được người khác thay đổi. Hãy tải lại.")
    if warehouse_id is not None:
        w = db.scalar(select(m.Warehouse).where(m.Warehouse.id == warehouse_id, m.Warehouse.workspace_id == ws))
        if w is None:
            bad("Kho đã chọn không tồn tại trong workspace này.")
        if enabled and w.status != "active":
            bad("Kho đã chọn đang ngừng hoạt động. Chọn kho đang hoạt động.")
    if enabled and warehouse_id is None:
        bad("Bật tự động nhập kho khi duyệt QC cần chọn kho nhận hàng.")
    value = {"enabled": enabled, "warehouse_id": warehouse_id}
    row = _row(db, ws)
    if row:
        row.value, row.version, row.updated_by = value, row.version + 1, ctx.user.id
    else:
        db.add(ProductionSetting(workspace_id=ws, key=STOCK_IN_KEY, value=value, version=1, updated_by=ctx.user.id))
    db.flush()
    after = get_stock_in(db, ws)
    base.record(db, ctx, "setting", STOCK_IN_KEY, "update", data={"before": before, "after": after})
    return after


def usable_stock_in(db: Session, ws: uuid.UUID) -> dict | None:
    """The setting when it is on, else None. A warehouse that was deactivated or removed since blocks the approval instead of
    silently dropping the goods from stock."""
    s = get_stock_in(db, ws)
    if not s["enabled"]:
        return None
    w = db.scalar(select(m.Warehouse).where(m.Warehouse.id == s["warehouse_id"], m.Warehouse.workspace_id == ws)) if s["warehouse_id"] else None
    if w is None or w.status != "active":
        conflict("Kho nhận hàng đã chọn trong Thiết lập không còn hoạt động. Chọn lại kho (hoặc tắt nhập kho) trước khi duyệt QC.")
    return s
