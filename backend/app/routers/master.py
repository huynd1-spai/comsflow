"""Master data: unit costs, cost structures (sale units) and workspace settings."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx
from ..engines.variant_cost import resolve, validate_structure
from ..services import finance

router = APIRouter(tags=["master-data"])


# ---- unit costs ---------------------------------------------------------------------------------

class UnitCostIn(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    cost: int = Field(ge=0, le=100_000_000)
    note: str = ""


@router.get("/costs/unit")
def list_unit_costs(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.UnitCost).where(m.UnitCost.workspace_id == ctx.workspace_id).order_by(m.UnitCost.key))
    return [{"key": r.key, "cost": r.cost, "note": r.note} for r in rows]


@router.put("/costs/unit")
def upsert_unit_cost(body: UnitCostIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    row = db.scalar(select(m.UnitCost).where(m.UnitCost.workspace_id == ctx.workspace_id, m.UnitCost.key == body.key))
    if row:
        row.cost, row.note = body.cost, body.note
    else:
        db.add(m.UnitCost(workspace_id=ctx.workspace_id, key=body.key, cost=body.cost, note=body.note))
    audit(db, ctx, "unit_cost.upsert", "unit_cost", body.key, {"cost": body.cost})
    db.commit()
    return {"key": body.key, "cost": body.cost, "note": body.note}


@router.delete("/costs/unit/{key}", status_code=204)
def delete_unit_cost(key: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    row = db.scalar(select(m.UnitCost).where(m.UnitCost.workspace_id == ctx.workspace_id, m.UnitCost.key == key))
    if not row:
        raise HTTPException(404, "Không tìm thấy.")
    db.delete(row)
    audit(db, ctx, "unit_cost.delete", "unit_cost", key)
    db.commit()


# ---- cost structures ----------------------------------------------------------------------------

class StructureIn(BaseModel):
    parent_code: str = Field(min_length=3, max_length=40)
    name: str = ""
    structure: dict[str, Any]


class ResolveIn(BaseModel):
    parent_code: str
    sku_text: str = ""
    quantity: int = Field(default=1, ge=1, le=100_000)
    structure: dict[str, Any] | None = None  # optional: test an unsaved structure


@router.get("/costs/structures")
def list_structures(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.CostStructure).where(m.CostStructure.workspace_id == ctx.workspace_id).order_by(m.CostStructure.parent_code))
    return [{"parent_code": r.parent_code, "name": r.name, "structure": r.structure, "updated_at": r.updated_at} for r in rows]


@router.post("/costs/validate")
def validate(body: StructureIn, ctx: Ctx = Depends(finance_ctx)):
    errs = validate_structure(body.structure)
    return {"ok": not errs, "errors": errs}


@router.put("/costs/structures")
def upsert_structure(body: StructureIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    code = body.parent_code.strip().upper()
    errs = validate_structure(body.structure)
    if errs:
        raise HTTPException(422, {"message": "Cấu trúc giá vốn không hợp lệ.", "errors": errs})
    row = db.scalar(select(m.CostStructure).where(m.CostStructure.workspace_id == ctx.workspace_id, m.CostStructure.parent_code == code))
    if row:
        row.structure, row.name = body.structure, body.name
    else:
        db.add(m.CostStructure(workspace_id=ctx.workspace_id, parent_code=code, name=body.name, structure=body.structure))
    audit(db, ctx, "cost_structure.upsert", "cost_structure", code)
    db.commit()
    return {"parent_code": code, "name": body.name, "structure": body.structure}


@router.delete("/costs/structures/{parent_code}", status_code=204)
def delete_structure(parent_code: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    row = db.scalar(select(m.CostStructure).where(m.CostStructure.workspace_id == ctx.workspace_id,
                                                  m.CostStructure.parent_code == parent_code.upper()))
    if not row:
        raise HTTPException(404, "Không tìm thấy.")
    db.delete(row)
    audit(db, ctx, "cost_structure.delete", "cost_structure", parent_code)
    db.commit()


@router.post("/costs/resolve")
def resolve_cost(body: ResolveIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """Audit one SKU text: which rule matched, the price per sale unit and the item counts."""
    code = body.parent_code.strip().upper()
    structure = body.structure
    if structure is None:
        row = db.scalar(select(m.CostStructure).where(m.CostStructure.workspace_id == ctx.workspace_id, m.CostStructure.parent_code == code))
        structure = row.structure if row else None
    return resolve(structure, body.sku_text, body.quantity, parent_code=code)


# ---- settings -----------------------------------------------------------------------------------

ENUMS = {"allocation": ("gmv", "equal"), "taxPolicyScope": ("auto", "all", "off"), "feeVatMode": ("included", "excluded"),
         "taxTreatment": ("settlement", "reserve"), "adsSource": ("imported", "video", "live", "manual"),
         "agencyBase": ("net-sales", "post-fees")}
PERCENTS = {"returnRate", "opsRate", "adsVat", "agencyRate", "returnCostRecovery", "adsVatRate", "tiktokExpenseShare"}


@router.get("/settings")
def get_all_settings(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    return finance.get_settings(db, ctx.workspace_id)


@router.put("/settings/{key}")
def put_settings(key: str, body: dict[str, Any], ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    if key not in finance.DEFAULT_SETTINGS:
        raise HTTPException(404, "Nhóm thiết lập không tồn tại.")
    allowed = set(finance.DEFAULT_SETTINGS[key])
    clean = {k: v for k, v in body.items() if k in allowed}
    for k, v in clean.items():
        if isinstance(finance.DEFAULT_SETTINGS[key][k], (int, float)) and not isinstance(v, (int, float)):
            raise HTTPException(422, f"{k} phải là số.")
        if isinstance(v, (int, float)) and v < 0:
            raise HTTPException(422, f"{k} không được âm.")
    for k, v in clean.items():
        if k in ENUMS and v not in ENUMS[k]:
            raise HTTPException(422, f"{k} chỉ nhận: {', '.join(ENUMS[k])}.")
        if k in PERCENTS and not (0 <= float(v) <= 100):
            raise HTTPException(422, f"{k} phải trong khoảng 0..100.")
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ctx.workspace_id, m.Setting.key == key))
    if row:
        row.value = {**row.value, **clean}
    else:
        db.add(m.Setting(workspace_id=ctx.workspace_id, key=key, value=clean))
    audit(db, ctx, "settings.update", "settings", key, clean)
    db.commit()
    return finance.get_settings(db, ctx.workspace_id)[key]
