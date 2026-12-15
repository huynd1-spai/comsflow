"""Production sub-router: the workshop stock sheet (finished goods in the workshop, semi-finished at the sewing houses)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx
from ..services import production_workshop as shop
from .production_deps import can_plan, read

router = APIRouter(prefix="/workshop-stock")


class ConfigIn(BaseModel):
    link: str = Field(min_length=10, max_length=600)
    auto: bool = True


class MapIn(BaseModel):
    product_code: str = Field(min_length=1, max_length=120)
    sheet_color_key: str = Field(min_length=1, max_length=200)
    color_key: str = Field(default="", max_length=200)  # "" = ignore this colour of the sheet


@router.get("")
def overview(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return shop.summary(db, ctx.workspace_id)


@router.put("/config")
def set_config(body: ConfigIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    cfg = shop.save_config(db, ctx, body.link, body.auto)
    db.commit()
    return cfg


@router.post("/sync")
def sync_now(ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = shop.sync(db, ctx.workspace_id, ctx, "manual")
    db.commit()
    return {**res, "summary": shop.summary(db, ctx.workspace_id)}


@router.put("/map")
def map_color(body: MapIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    shop.save_mapping(db, ctx, body.product_code, body.sheet_color_key, body.color_key)
    db.commit()
    return shop.summary(db, ctx.workspace_id)
