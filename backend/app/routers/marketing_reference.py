"""Reference-flow endpoints of the marketing module (KOC hub, affiliate reports, samples, cost reports, tasks, SKU matrix).

Mounted into the ``/api/marketing`` router by ``routers/marketing.py``; same role matrix (read: ORDERS_READ_ROLES, write: managers).
"""
from __future__ import annotations

import json
import uuid
from datetime import date as date_cls
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx, module_ctx
from ..engines import marketing_costs as costs
from ..services import marketing as svc
from ..services import marketing_affiliate as affiliate
from ..services import marketing_cost_reports as reports
from ..services import marketing_hub as hub
from ..services import marketing_koc as koc
from ..services import marketing_products as products
from ..services import marketing_samples as samples
from ..services import marketing_tasks as tasks
from ..services.marketing_data import agency_names

router = APIRouter()
read = module_ctx("marketing")
write = module_ctx("marketing", write=True)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(data: bytes, filename: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ================================================================== KOC hub
def _hub_filters(q: str = "", source: str = "", agency: str = "", owner: str = "", crm_status: str = "", gmv: str = "", sort: str = "gmv",
                 batch_id: uuid.UUID | None = None, mode: str = "historical", status: str = "active") -> dict:
    return {"q": q, "source": source, "agency": agency, "owner": owner, "crm_status": crm_status, "gmv": gmv, "sort": sort,
            "batch_id": batch_id, "mode": mode, "status": status}


@router.get("/koc-hub")
def koc_hub(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), filters: dict = Depends(_hub_filters),
            ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return hub.koc_page(db, ctx.workspace_id, page, page_size, **filters)


@router.get("/koc-hub/export")
def koc_hub_export(filters: dict = Depends(_hub_filters), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return _xlsx(hub.export_kocs(db, ctx.workspace_id, **filters), "danh-sach-koc.xlsx")


class ProfileIn(BaseModel):
    """Full KOC record. ``channel_*`` = manually entered 30-day sales of the whole TikTok channel (null = not entered)."""
    name: str = Field(max_length=200)
    username: str = Field(max_length=700)
    source_type: Literal["SHOP", "AGENCY", "ORGANIC"] = "ORGANIC"
    agency_partner_id: uuid.UUID | None = None
    owner_name: str = Field(default="", max_length=120)
    crm_status: str = Field(default="Mới", max_length=30)
    followers: int | None = None
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=255)
    city: str = Field(default="", max_length=100)
    contact_name: str = Field(default="", max_length=180)
    tiktok_url: str = Field(default="", max_length=700)
    notes: str = Field(default="", max_length=5000)
    channel_gmv_30d: int | None = None
    channel_orders_30d: int | None = None
    channel_live_gmv_30d: int | None = None
    channel_video_gmv_30d: int | None = None
    channel_card_gmv_30d: int | None = None
    channel_metrics_as_of: date_cls | None = None
    channel_metrics_source_url: str = Field(default="", max_length=2048)
    status: Literal["active", "inactive"] | None = None
    version: int = 0


@router.post("/koc-profiles", status_code=201)
def create_profile(body: ProfileIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    pid = koc.save_profile(db, ctx, body.model_dump(), None)
    return koc.profile_dict(koc.get_koc(db, ctx.workspace_id, pid), agency_names(db, ctx.workspace_id))


@router.get("/koc-profiles/{pid}")
def get_profile(pid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return koc.profile_dict(koc.get_koc(db, ctx.workspace_id, pid), agency_names(db, ctx.workspace_id))


@router.put("/koc-profiles/{pid}")
def update_profile(pid: uuid.UUID, body: ProfileIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    koc.save_profile(db, ctx, body.model_dump(), pid)
    return koc.profile_dict(koc.get_koc(db, ctx.workspace_id, pid), agency_names(db, ctx.workspace_id))


@router.get("/koc-profiles/{pid}/360")
def profile_360(pid: uuid.UUID, batch_id: uuid.UUID | None = None, mode: str = "historical", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return hub.koc_360(db, ctx.workspace_id, pid, batch_id, mode)


class BulkTarget(BaseModel):
    id: uuid.UUID
    version: int


class BulkPatch(BaseModel):
    source_type: str | None = None
    agency_partner_id: uuid.UUID | None = None
    owner_name: str | None = None
    crm_status: str | None = None
    model_config = {"extra": "forbid"}


class BulkIn(BaseModel):
    targets: list[BulkTarget]
    patch: BulkPatch


@router.post("/koc-hub/bulk")
def bulk_edit(body: BulkIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    patch = body.patch.model_dump(exclude_unset=True)
    return koc.bulk_update(db, ctx, [(t.id, t.version) for t in body.targets], patch)


@router.get("/koc-hub/template")
def import_template(ctx: Ctx = Depends(read)):
    return _xlsx(koc.template_xlsx(), "mau-nhap-koc.xlsx")


@router.post("/koc-hub/import/preview")
async def koc_import_preview(file: UploadFile = File(...), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return koc.public_plan(koc.import_plan(db, ctx.workspace_id, file.filename or "file", await file.read()))


@router.post("/koc-hub/import/commit")
async def koc_import_commit(file: UploadFile = File(...), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return koc.import_commit(db, ctx, file.filename or "file", await file.read())


class AgencyProfileIn(BaseModel):
    contact_name: str = Field(default="", max_length=180)
    owner_name: str = Field(default="", max_length=120)
    coop_status: str = "Đang hợp tác"
    reference_fee: int | None = None
    contract: str = Field(default="", max_length=500)
    version: int = 0


@router.put("/agencies/{pid}/profile")
def agency_profile(pid: uuid.UUID, body: AgencyProfileIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return koc.save_agency_profile(db, ctx, pid, body.model_dump())


# ================================================================== affiliate (Creator List) reports
def _mapping(raw: str) -> dict | None:
    if not raw.strip():
        return None
    try:
        data = json.loads(raw)
        return {str(k): int(v) for k, v in data.items()}
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "Mapping cột không hợp lệ.")


async def _report_form(file: UploadFile = File(...), shop_id: int | None = Form(default=None), shop_name: str = Form(default=""),
                       start_date: str = Form(default=""), end_date: str = Form(default=""), mapping: str = Form(default="")) -> dict:
    return {"filename": file.filename or "file", "data": await file.read(), "shop_id": shop_id, "shop_name": shop_name,
            "start": svc.parse_date(start_date, "Từ ngày"), "end": svc.parse_date(end_date, "Đến ngày"), "mapping": _mapping(mapping)}


@router.post("/affiliate/preview")
def affiliate_preview(form: dict = Depends(_report_form), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    filename, data = form.pop("filename"), form.pop("data")
    return affiliate.preview(db, ctx.workspace_id, filename, data, **form)


@router.post("/affiliate/commit")
def affiliate_commit(form: dict = Depends(_report_form), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    filename, data = form.pop("filename"), form.pop("data")
    return affiliate.commit(db, ctx, filename, data, **form)


@router.get("/affiliate/batches")
def affiliate_batches(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return affiliate.list_batches(db, ctx.workspace_id)


@router.post("/affiliate/batches/{bid}/rollback")
def affiliate_rollback(bid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return affiliate.rollback(db, ctx, bid)


@router.get("/affiliate/batches/{bid}/export")
def affiliate_export(bid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    batch = affiliate.pick_batch(db, ctx.workspace_id, bid)
    return _xlsx(reports.export_batch(db, ctx.workspace_id, batch), "gmv-affiliate.xlsx")


@router.get("/affiliate/overview")
def affiliate_overview(batch_id: uuid.UUID | None = None, mode: str = "historical", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return hub.overview(db, ctx.workspace_id, batch_id, mode)


@router.get("/affiliate/unmatched")
def affiliate_unmatched(batch_id: uuid.UUID | None = None, q: str = "", offset: int = Query(0, ge=0), limit: int = Query(75, ge=1, le=200),
                        ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    batch = affiliate.pick_batch(db, ctx.workspace_id, batch_id)
    found = affiliate.unmatched(db, ctx.workspace_id, batch, q, offset, limit) if batch else {"total": 0, "offset": 0, "items": []}
    return {**found, "batch": affiliate.batch_dict(batch) if batch else None,
            "batches": [affiliate.batch_dict(b) for b in affiliate.active_batches(db, ctx.workspace_id)]}


class DecisionIn(BaseModel):
    username: str = Field(min_length=1, max_length=700)
    koc_id: uuid.UUID | None = None  # null = explicitly NOT one of our KOCs
    shop_key: str = Field(default="*", max_length=200)
    note: str = Field(default="", max_length=1000)


@router.get("/affiliate/decisions")
def list_decisions(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return affiliate.decision_rows(db, ctx.workspace_id)


@router.post("/affiliate/decisions")
def save_decision(body: DecisionIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return affiliate.save_decision(db, ctx, body.username, body.koc_id, body.shop_key, body.note)


@router.delete("/affiliate/decisions/{did}", status_code=204)
def remove_decision(did: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    affiliate.delete_decision(db, ctx, did)


@router.get("/affiliate/comparison")
def comparison(batch_id: uuid.UUID | None = None, mode: str = "historical", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    data = reports.comparison(db, ctx.workspace_id, batch_id, mode)
    return {**data, "batches": [affiliate.batch_dict(b) for b in affiliate.active_batches(db, ctx.workspace_id)]}


@router.get("/affiliate/comparison/export")
def comparison_export(batch_id: uuid.UUID | None = None, mode: str = "historical", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return _xlsx(reports.export_comparison(reports.comparison(db, ctx.workspace_id, batch_id, mode)), "shop-vs-agency.xlsx")


# ================================================================== samples
class SampleItemIn(BaseModel):
    sku_code: str = Field(default="", max_length=100)
    product_code: str = Field(default="", max_length=60)
    color: str = Field(default="", max_length=80)
    size: str = Field(default="", max_length=30)
    qty: int
    unit_cost: int | None = None  # null = prefill from the SKU override / cost structure


class SampleIn(BaseModel):
    koc_partner_id: uuid.UUID
    booking_id: uuid.UUID | None = None
    source_type: Literal["SHOP", "AGENCY", "ORGANIC"] | None = None
    agency_partner_id: uuid.UUID | None = None
    code: str = Field(default="", max_length=60)
    status: str = "Chờ duyệt"
    warehouse_id: int | None = None
    carrier: str = Field(default="", max_length=120)
    tracking: str = Field(default="", max_length=80)
    created_date: date_cls | None = None
    ship_date: date_cls | None = None
    delivered_date: date_cls | None = None
    ship_cost: int = 0
    packing_cost: int = 0
    other_cost: int = 0
    phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=400)
    notes: str = Field(default="", max_length=5000)
    items: list[SampleItemIn] = Field(default_factory=list)
    create_order: bool = False  # create the internal order that takes the goods out of stock
    version: int | None = None


class SampleStatusIn(BaseModel):
    status: str
    version: int
    ship_date: date_cls | None = None
    delivered_date: date_cls | None = None
    tracking: str | None = None


class LinkOrderIn(BaseModel):
    order_id: uuid.UUID
    koc_partner_id: uuid.UUID | None = None
    booking_id: uuid.UUID | None = None


@router.get("/samples")
def list_samples(campaign_id: uuid.UUID | None = None, booking_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None, ctx: Ctx = Depends(read),
                 db: Session = Depends(get_db)):
    return samples.list_samples(db, ctx.workspace_id, campaign_id=campaign_id, booking_id=booking_id, koc_id=koc_id)


@router.get("/samples/available-orders")
def available_orders(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    """Internal orders whose purpose mentions KOC and that are not yet a sample record."""
    return samples.available_orders(db, ctx.workspace_id)


@router.post("/samples", status_code=201)
def create_sample(body: SampleIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return samples.create(db, ctx, body.model_dump())


@router.post("/samples/link-order", status_code=201)
def link_order(body: LinkOrderIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return samples.link_order(db, ctx, body.order_id, body.koc_partner_id, body.booking_id)


@router.post("/samples/adopt-legacy")
def adopt_legacy(ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return samples.adopt_legacy(db, ctx)


@router.get("/samples/{sid}")
def get_sample(sid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return samples.get_view(db, ctx.workspace_id, sid)


@router.put("/samples/{sid}")
def update_sample(sid: uuid.UUID, body: SampleIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return samples.update(db, ctx, sid, body.model_dump())


@router.post("/samples/{sid}/status")
def sample_status(sid: uuid.UUID, body: SampleStatusIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return samples.set_status(db, ctx, sid, body.status, body.version, body.ship_date, body.delivered_date, body.tracking)


@router.delete("/samples/{sid}", status_code=204)
def archive_sample(sid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    samples.archive(db, ctx, sid)


# ================================================================== recorded cost reports
def _report_params(preset: str = "ALL", date_from: str = "", date_to: str = "", date_field: str = "created_date", source: str = "",
                   agency: str = "", owner: str = "", status: str = "", carrier: str = "", sku: str = "", q: str = "", grouping: str = "auto") -> dict:
    if date_field not in costs.DATE_FIELDS:
        raise HTTPException(422, "Loại ngày không hợp lệ.")
    return {"preset": preset, "d_from": svc.parse_date(date_from, "Từ ngày"), "d_to": svc.parse_date(date_to, "Đến ngày"), "search": q,
            "grouping": grouping, "filters": {"date_field": date_field, "source": source, "agency": agency, "owner": owner, "status": status,
                                              "carrier": carrier, "sku": sku}}


@router.get("/sample-report")
def sample_report(params: dict = Depends(_report_params), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    data = reports.report(db, ctx.workspace_id, **params)
    data["rows"] = data["rows"][:2000]
    return data


@router.get("/sample-report/export")
def sample_report_export(kind: Literal["budget", "samples"] = "budget", params: dict = Depends(_report_params), ctx: Ctx = Depends(read),
                         db: Session = Depends(get_db)):
    data = reports.report(db, ctx.workspace_id, **params)
    if kind == "budget":
        return _xlsx(reports.export_budget(data, params["filters"]), "ngan-sach-hang-mau.xlsx")
    return _xlsx(reports.export_samples(data), "don-hang-mau.xlsx")


@router.get("/staff")
def staff(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"items": reports.staff(db, ctx.workspace_id),
            "note": "Theo người phụ trách của booking không bị hủy. Đây không phải KPI doanh số của nhân viên."}


# ================================================================== content tasks
class TaskIn(BaseModel):
    koc_partner_id: uuid.UUID | None = None
    booking_id: uuid.UUID | None = None
    type: str = "video"
    title: str = Field(default="", max_length=300)
    deadline: date_cls | None = None
    posted_date: date_cls | None = None
    url: str = Field(default="", max_length=700)
    status: str = "Chưa thực hiện"
    owner_name: str = Field(default="", max_length=120)
    views: int | None = None
    notes: str = Field(default="", max_length=5000)
    version: int | None = None


@router.get("/tasks")
def list_tasks(koc_id: uuid.UUID | None = None, booking_id: uuid.UUID | None = None, type: str = "", status: str = "", owner: str = "",
               overdue: bool = False, q: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return tasks.list_tasks(db, ctx.workspace_id, koc_id=koc_id, booking_id=booking_id, type_=type, status=status, owner=owner, overdue=overdue, q=q)


@router.post("/tasks", status_code=201)
def create_task(body: TaskIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return tasks.create_task(db, ctx, body.model_dump())


@router.put("/tasks/{tid}")
def update_task(tid: uuid.UUID, body: TaskIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return tasks.update_task(db, ctx, tid, body.model_dump())


@router.delete("/tasks/{tid}", status_code=204)
def archive_task(tid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    tasks.archive_task(db, ctx, tid)


# ================================================================== product families & SKUs
class VariantIn(BaseModel):
    sku_code: str = Field(max_length=100)
    color: str = Field(default="", max_length=80)
    size: str = Field(default="", max_length=30)
    unit_cost: int | None = None
    lifecycle: str = "Mở bán"
    version: int = 0


class FamilyIn(BaseModel):
    product_code: str = Field(max_length=60)
    name: str = Field(max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    variants: list[VariantIn]


class MatrixIn(BaseModel):
    product_code: str
    colors: str = Field(max_length=2000)
    sizes: str = Field(max_length=500)
    existing: list[str] = Field(default_factory=list, max_length=1000)


@router.get("/products")
def product_families(q: str = "", lifecycle: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"items": products.families(db, ctx.workspace_id, q, lifecycle), "lifecycles": list(costs.LIFECYCLES),
            "note": "Danh mục dùng chung với Dữ liệu gốc. Giá vốn đơn mẫu = giá ghi đè theo SKU, nếu trống lấy theo bảng giá vốn. "
                    "Đổi giá ở đây không sửa giá đã chụp trên đơn mẫu cũ."}


@router.post("/products/matrix")
def product_matrix(body: MatrixIn, ctx: Ctx = Depends(read)):
    try:
        return {"variants": costs.build_matrix(body.product_code, body.colors, body.sizes, body.existing)}
    except ValueError as e:
        raise svc.fail([str(e)], "Chưa tạo được ma trận SKU.")


@router.post("/products/bulk-upsert")
def product_upsert(body: FamilyIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    return products.bulk_upsert(db, ctx, body.model_dump())
