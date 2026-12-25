"""Production sub-router: data imports (sales, stock count, planner file), reports and exports."""
from __future__ import annotations

import json
import uuid
from datetime import date as date_cls, datetime

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx
from ..engines.production_sales import MAX_FILE_BYTES
from ..services import production as svc
from ..services import production_imports as imports
from ..services import tiktok_sales, tiktok_shops
from ..services import production_reports as rep
from .production_deps import admin_only, can_plan, file_bytes, read

router = APIRouter()


# ---------------------------------------------------------------- TikTok order export

@router.post("/sales/inspect")
async def sales_inspect(file: UploadFile = File(...), ctx: Ctx = Depends(can_plan)):
    data = await file_bytes(file, MAX_FILE_BYTES)
    return await run_in_threadpool(imports.inspect_sales, data, file.filename or "")  # a 100 MB file takes a while


@router.post("/sales/preview")
async def sales_preview(file: UploadFile = File(...), period_start: date_cls = Form(...), period_end: date_cls = Form(...),
                        exported_at: datetime = Form(...), mode: str = Form(...), ctx: Ctx = Depends(can_plan),
                        db: Session = Depends(get_db)):
    data = await file_bytes(file, MAX_FILE_BYTES)
    res = await run_in_threadpool(imports.preview_sales, db, ctx, data, file.filename or "", period_start, period_end, exported_at, mode)
    db.commit()
    return res


@router.post("/sales/{preview_id}/confirm")
def sales_confirm(preview_id: uuid.UUID, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.confirm_sales(db, ctx, preview_id)
    db.commit()
    return res


@router.get("/sales/report")
def sales_report(date_from: str | None = None, date_to: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = svc.parse_day(date_from, "Từ ngày"), svc.parse_day(date_to, "Đến ngày")
    if a and b and a > b:
        svc.bad("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
    return {**imports.sales_report(db, ctx.workspace_id, a, b), "tiktok_ready": bool(get_settings().tiktoday_api_key)}


@router.get("/sales/tiktok")
def sales_tiktok(days: int = Query(30, ge=1, le=31), ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    return imports.tiktok_orders(db, ctx.workspace_id, days)


class SyncDays(BaseModel):
    days: int = Field(ge=1, le=31)


class SyncShop(BaseModel):
    shop_id: str = Field(pattern=r"^\d{1,32}$")


@router.get("/sales/tiktok/sync")
def sales_tiktok_sync_status(ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    return tiktok_sales.status(db, ctx.workspace_id)


@router.post("/sales/tiktok/sync/preview")
def sales_tiktok_sync_preview(body: SyncDays, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = tiktok_sales.preview(db, ctx, body.days)
    db.commit()
    return res


@router.post("/sales/tiktok/sync/undo")
def sales_tiktok_sync_undo(body: SyncShop, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = tiktok_sales.undo(db, ctx, body.shop_id)
    db.commit()
    return res


@router.post("/sales/tiktok/sync/{preview_id}/confirm")
def sales_tiktok_sync_confirm(preview_id: uuid.UUID, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = tiktok_sales.confirm(db, ctx, preview_id)
    db.commit()
    return res


@router.get("/sales/tiktok/products")
def sales_tiktok_products(ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    return imports.tiktok_products(db, ctx.workspace_id)


@router.get("/sales/tiktok/products/{product_id}")
def sales_tiktok_product(product_id: str = Path(pattern=r"^\d{1,32}$"), shop_id: str = Query(pattern=r"^\d{1,32}$"),
                         ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    return imports.tiktok_product(db, ctx.workspace_id, shop_id, product_id)


class SkuKey(BaseModel):
    sku: str
    color: str
    size: str


class SyncIn(BaseModel):
    mode: str
    keys: list[SkuKey] | None = Field(default=None, max_length=10000)


class TikTokCode(BaseModel):
    code: str = Field(default="", max_length=90)


@router.put("/sales/tiktok/products/{product_id}/code")
def sales_tiktok_code(body: TikTokCode, product_id: str = Path(pattern=r"^\d{1,32}$"), ctx: Ctx = Depends(can_plan),
                      db: Session = Depends(get_db)):
    chosen = tiktok_shops.set_product_code(db, ctx, product_id, body.code.strip())
    db.commit()
    return chosen

@router.post("/sales/sync")
def sales_sync(body: SyncIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.sync_sales(db, ctx, body.mode, None if body.keys is None else [k.model_dump() for k in body.keys])
    db.commit()
    return res


@router.get("/color-maps")
def color_maps(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"maps": imports.get_color_maps(db, ctx.workspace_id)}


class ColorMapsIn(BaseModel):
    maps: dict[str, list[list[str]]]


@router.put("/color-maps")
def put_color_maps(body: ColorMapsIn, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.set_color_maps(db, ctx, body.maps)
    db.commit()
    return {"maps": res}


# ---------------------------------------------------------------- stock-count sheet & planner file

def _json_field(value: str | None, label: str, kind: type):
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        svc.bad(f"{label} không hợp lệ.")
    if not isinstance(parsed, kind) or (kind is list and not all(type(x) is int for x in parsed)) \
            or (kind is dict and not all(isinstance(x, str) for x in parsed.values())):
        svc.bad(f"{label} không hợp lệ.")
    return parsed


@router.post("/stock/preview")
async def stock_preview(file: UploadFile = File(...), blank_as_zero: bool = Form(True), create_missing: bool = Form(False),
                        ids: str | None = Form(None), mapping: str | None = Form(None), ctx: Ctx = Depends(can_plan),
                        db: Session = Depends(get_db)):
    res = imports.preview_stock(db, ctx, await file_bytes(file, MAX_FILE_BYTES), file.filename or "", blank_as_zero, create_missing,
                                _json_field(ids, "Danh sách SKU", list), _json_field(mapping, "Ánh xạ cột", dict))
    db.commit()
    return res


@router.post("/stock/{preview_id}/confirm")
def stock_confirm(preview_id: uuid.UUID, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.confirm_stock(db, ctx, preview_id)
    db.commit()
    return res


@router.post("/planner/preview")
async def planner_preview(file: UploadFile = File(...), ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.preview_planner(db, ctx, await file_bytes(file, MAX_FILE_BYTES), file.filename or "")
    db.commit()
    return res


@router.post("/planner/{preview_id}/confirm")
def planner_confirm(preview_id: uuid.UUID, ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    res = imports.confirm_planner(db, ctx, preview_id)
    db.commit()
    return res


# ---------------------------------------------------------------- reports & exports

@router.get("/reports/share")
def share(request: Request, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return rep.share_report(db, ctx.workspace_id, _filters(request))


@router.get("/reports/pending")
def pending(request: Request, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return rep.pending_report(db, ctx.workspace_id, _filters(request))


def _filters(request: Request) -> dict:
    f: dict = dict(request.query_params)
    for flag in ("include_drafts", "include_paused"):
        f[flag] = f.get(flag) == "true"
    if f.get("scope") not in (None, "", "pending", "all") or f.get("basis") not in (None, "", "pending", "placed"):
        svc.bad("Bộ lọc báo cáo không hợp lệ.")
    if f.get("limit") and not f["limit"].isdigit():
        svc.bad("Giới hạn không hợp lệ.")
    return f


@router.get("/export/{kind}")
def export(kind: str, request: Request, format: str = "csv", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    if format not in ("csv", "xlsx"):
        svc.bad("Chỉ xuất CSV hoặc XLSX.")
    rows = rep.export_rows(db, ctx.workspace_id, kind, _filters(request))
    if format == "xlsx":
        content, media = rep.to_xlsx(rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content, media = rep.to_csv(rows), "text/csv; charset=utf-8"
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="comsflow-{kind}.{format}"'})


# admin_only is re-exported for symmetry with the other sub-router
__all__ = ["router", "admin_only"]
