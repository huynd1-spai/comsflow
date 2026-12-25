"""Linked TikTok Shops: the Owner/Admin chooses them; settlement is looked at only, nothing is booked."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, finance_ctx
from ..services import tiktoday, tiktok_shops

router = APIRouter(prefix="/tiktok-shop", tags=["tiktok-shop"])
DIGITS = r"^\d{1,32}$"


class ShopPatch(BaseModel):
    enabled: bool | None = None
    removed: bool | None = None
    counts_sales: bool | None = None


@router.get("/status")
def status(ctx: Ctx = Depends(finance_ctx)):
    return {"ready": bool(get_settings().tiktoday_api_key)}


@router.get("/shops")
def shops(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    return tiktok_shops.listing(db, ctx.workspace_id)


@router.post("/shops/link")
def add_link(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    made = tiktok_shops.create_link(db, ctx)
    db.commit()
    return made


@router.post("/shops/refresh")
def refresh(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    found = tiktok_shops.refresh(db, ctx)
    db.commit()
    return found


@router.patch("/shops/{shop_id}")
def change(body: ShopPatch, shop_id: str = Path(pattern=DIGITS), ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    shop = tiktok_shops.update(db, ctx, shop_id, body.enabled, body.removed, body.counts_sales)
    db.commit()
    return shop


@router.get("/statements")
def statements(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    return tiktoday.shop_statements(tiktok_shops.active(db, ctx.workspace_id))


@router.get("/statements/{statement_id}")
def transactions(statement_id: str = Path(pattern=DIGITS), shop_id: str = Query(pattern=DIGITS),
                 ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    tiktok_shops.require(db, ctx.workspace_id, shop_id)
    return tiktoday.shop_transactions(shop_id, statement_id)
