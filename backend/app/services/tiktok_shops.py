"""Which TikTok Shops a workspace owns and reads."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.deps import Ctx, audit
from ..models_production import Variant
from ..models_tiktok import TikTokLink, TikTokProductCode, TikTokSalesShop, TikTokShop
from . import tiktoday

CLOCK_SKEW = timedelta(minutes=5)
LINK_LIFE = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _when(text: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _own(db: Session, ws) -> list[TikTokShop]:
    return list(db.scalars(select(TikTokShop).where(TikTokShop.workspace_id == ws).order_by(func.lower(TikTokShop.name), TikTokShop.shop_id)))


def _view(row: TikTokShop) -> dict:
    return {"shop_id": row.shop_id, "name": row.name or row.shop_id, "region": row.region, "enabled": row.enabled, "linked": row.linked}


def active(db: Session, ws) -> list[dict]:
    """Shops whose data the workspace reads: kept, switched on."""
    return [_view(r) for r in _own(db, ws) if r.removed_at is None and r.enabled]


def require(db: Session, ws, shop_id: str) -> None:
    if not any(s["shop_id"] == shop_id for s in active(db, ws)):
        raise HTTPException(404, "Workspace này không có shop đó hoặc shop đang tắt.")


def listing(db: Session, ws) -> dict:
    rows = _own(db, ws)
    pending = db.scalar(select(func.max(TikTokLink.expires_at)).where(TikTokLink.workspace_id == ws))
    counts = set(db.scalars(select(TikTokSalesShop.shop_id).where(TikTokSalesShop.workspace_id == ws)))
    return {"ready": bool(get_settings().tiktoday_api_key),
            "shops": [{**_view(r), "counts_sales": r.shop_id in counts} for r in rows if r.removed_at is None],
            "removed": [_view(r) for r in rows if r.removed_at is not None],
            "link_expires_at": pending.isoformat() if pending and pending > _now() else None}


def create_link(db: Session, ctx: Ctx) -> dict:
    with tiktoday.connect() as client:
        made = client.link()
        quota = client.quota_left
    now = _now()
    expires = _when(made["expires_at"]) or now + LINK_LIFE
    db.add(TikTokLink(workspace_id=ctx.workspace_id, created_at=now, expires_at=expires))
    audit(db, ctx, "tiktok.shop_link", "tiktok_shop", "", {})
    return {"url": made["authorize_url"], "expires_at": expires.isoformat(), "quota_left": quota}


def refresh(db: Session, ctx: Ctx) -> dict:
    """Ask TikToday which shops are linked. A shop nobody owns is taken only if it authorised while one of this
    workspace's links was open, so another company's shop can never be picked up."""
    with tiktoday.connect() as client:
        linked = {s["shop_id"]: s for s in client.shops()}
        quota = client.quota_left
    ws = ctx.workspace_id
    windows = db.execute(select(TikTokLink.created_at, TikTokLink.expires_at).where(TikTokLink.workspace_id == ws)).all()
    known = {r.shop_id: r for r in db.scalars(select(TikTokShop).where(TikTokShop.shop_id.in_(linked)))}
    added = []
    for shop_id, shop in linked.items():
        at = _when(shop["connected_at"])
        asked = at is not None and any(a - CLOCK_SKEW <= at <= b + CLOCK_SKEW for a, b in windows)
        row = known.get(shop_id)
        if row is None:
            if not asked:
                continue
            row = TikTokShop(shop_id=shop_id, workspace_id=ws)
            db.add(row)
        elif asked and row.removed_at is not None and at > row.removed_at:  # authorised again after being dropped
            row.workspace_id, row.removed_at, row.enabled = ws, None, True
        elif row.workspace_id != ws:
            continue
        else:
            row.name, row.region, row.linked = shop["shop_name"] or row.name, shop["region"] or row.region, True
            continue
        row.name, row.region, row.linked = shop["shop_name"], shop["region"], True
        added.append(shop["shop_name"] or shop_id)
    for row in _own(db, ws):
        if row.shop_id not in linked:
            row.linked = False
    if added:
        audit(db, ctx, "tiktok.shop_add", "tiktok_shop", "", {"names": added})
    return {"added": added, "quota_left": quota}


def update(db: Session, ctx: Ctx, shop_id: str, enabled: bool | None, removed: bool | None, counts_sales: bool | None = None) -> dict:
    row = db.get(TikTokShop, shop_id)
    if row is None or row.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy shop.")
    if enabled is not None:
        row.enabled = enabled
    if removed is not None:
        row.removed_at = _now() if removed else None
    mark = db.get(TikTokSalesShop, shop_id)
    if mark is not None and mark.workspace_id != ctx.workspace_id:  # the shop moved: the old choice does not follow it
        db.delete(mark)
        db.flush()
        mark = None
    if counts_sales and mark is None:
        db.add(TikTokSalesShop(shop_id=shop_id, workspace_id=ctx.workspace_id))
    elif counts_sales is False and mark is not None:
        db.delete(mark)
    audit(db, ctx, "tiktok.shop_update", "tiktok_shop", shop_id, {"enabled": enabled, "removed": removed, "counts_sales": counts_sales})
    return _view(row)


def product_codes(db: Session, ws) -> dict[str, str]:
    """TikTok product id -> internal code."""
    return dict(db.execute(select(TikTokProductCode.product_id, TikTokProductCode.code).where(TikTokProductCode.workspace_id == ws)).all())


def catalogue_codes(db: Session, ws) -> list[dict]:
    found = db.execute(select(Variant.product_code, func.max(Variant.name)).where(Variant.workspace_id == ws)
                       .group_by(Variant.product_code).order_by(Variant.product_code)).all()
    return [{"code": code, "name": name or ""} for code, name in found]


def set_product_code(db: Session, ctx: Ctx, product_id: str, code: str) -> dict:
    """An empty code removes the choice, so the title and Seller SKU are read again."""
    row = db.get(TikTokProductCode, (ctx.workspace_id, product_id))
    if not code:
        if row is not None:
            db.delete(row)
    elif not db.scalar(select(Variant.id).where(Variant.workspace_id == ctx.workspace_id, Variant.product_code == code).limit(1)):
        raise HTTPException(422, "Mã này chưa có trong danh mục sản xuất.")
    elif row is None:
        db.add(TikTokProductCode(workspace_id=ctx.workspace_id, product_id=product_id, code=code))
    else:
        row.code = code
    audit(db, ctx, "tiktok.product_code", "tiktok_product", product_id, {"code": code})
    return {"product_id": product_id, "code": code}
