"""Production sub-router: incoming-goods slips, warehouse-slip JSON import, receiving report, inspection photos and
product pictures."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit
from ..engines import production_incoming as rules
from ..services import production as svc
from ..services import production_incoming as incoming
from ..services import production_media as media
from ..services import production_slip_ocr as ocr
from .production_deps import can_plan, can_receive, file_bytes, read

router = APIRouter()


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=60)
    sku: str
    color: str
    size: str
    qty: StrictInt | None
    bag: str = Field(default="", max_length=80)
    bag_group: str | None = Field(default=None, max_length=60)
    line_group: str | None = Field(default=None, max_length=60)
    variant_id: int | None = None
    order_id: str | None = None
    remember: bool = False
    mode: str = Field(default="manual", pattern="^(manual|auto|unmatched)$")
    excess_order_id: str | None = None
    split_by_standard: bool = False  # the person confirmed: split by FIFO into separate QC lots per standard


class Form_(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: str
    note: str = ""
    supplier: str = ""
    include_drafts: bool = False
    include_paused: bool = False
    split_by_standard: bool = False
    # header of the paper slip: documents who counted what and when, never affects the allocation
    slip_no: str = Field("", max_length=60)
    inspectors: list[str] = Field(default_factory=list, max_length=10)
    checked_at: str | None = None
    rows: list[Row] = Field(max_length=1000)

    @field_validator("slip_no")
    @classmethod
    def _slip_no(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("inspectors")
    @classmethod
    def _inspectors(cls, v: list[str]) -> list[str]:
        try:
            return rules.clean_inspectors(v)
        except rules.IncomingError as e:
            raise ValueError(str(e)) from None

    @field_validator("checked_at")
    @classmethod
    def _checked_at(cls, v: str | None) -> str | None:
        try:
            return rules.parse_checked_at(v)
        except rules.IncomingError as e:
            raise ValueError(str(e)) from None


class SaveIn(BaseModel):
    version: int
    form: Form_


class OrderVersion(BaseModel):
    id: str
    version: int


class ConfirmIn(SaveIn):
    checked: bool
    accept_unmatched: bool = False
    preview_id: uuid.UUID | None = None
    orders: list[OrderVersion] = Field(default_factory=list, max_length=200)


async def _files(uploads: list[UploadFile] | None) -> list[tuple[str, bytes]]:
    if uploads and len(uploads) > media.UPLOAD_FILES:
        svc.bad("Mỗi lần tải tối đa 4 ảnh.")
    return [(f.filename or "anh", await file_bytes(f)) for f in uploads or []]


# ---------------------------------------------------------------- reading slip photos (fills the grid, books nothing)

@router.get("/incoming-ocr/models")
def ocr_models(ctx: Ctx = Depends(can_receive)):
    return ocr.public(ocr.available(get_settings()))


@router.post("/incoming-ocr")
async def ocr_slip(model: str = Form(...), images: list[UploadFile] = File(...), ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    chosen = ocr.pick(get_settings(), model)
    parsed = media.parse_images(await _files(images))
    # recorded before the call: the photos leave the server even when the model then fails
    audit(db, ctx, "production.slip_ocr", "incoming", "", {"model": chosen.id, "images": [i["sha256"] for i in parsed]})
    db.commit()
    return await run_in_threadpool(ocr.read, chosen, parsed)


# ---------------------------------------------------------------- slips (booking goods needs the "receive" permission)

@router.get("/incoming")
def drafts(ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    return incoming.list_drafts(db, ctx)


@router.post("/incoming", status_code=201)
async def create_draft(images: list[UploadFile] | None = File(None), ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    d = incoming.create_draft(db, ctx, await _files(images))
    db.commit()
    db.refresh(d)
    return incoming.draft_detail(db, d)


@router.get("/incoming/{draft_id}")
def draft(draft_id: uuid.UUID, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    return incoming.draft_detail(db, incoming.get_draft(db, ctx, draft_id))


@router.put("/incoming/{draft_id}")
def save_draft(draft_id: uuid.UUID, body: SaveIn, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    version = incoming.save_draft(db, ctx, draft_id, body.version, body.form.model_dump())
    db.commit()
    return {"version": version}


@router.post("/incoming/{draft_id}/allocate")
def allocate(draft_id: uuid.UUID, body: SaveIn, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    res = incoming.preview_allocation(db, ctx, draft_id, body.version, body.form.model_dump())
    db.commit()
    return res


@router.post("/incoming/{draft_id}/confirm")
def confirm(draft_id: uuid.UUID, body: ConfirmIn, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    res = incoming.confirm_draft(db, ctx, draft_id, body.model_dump(mode="json"))
    db.commit()
    return res


@router.get("/color-aliases")
def aliases(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return incoming.alias_rows(db, ctx.workspace_id)


@router.get("/incoming-report")
def incoming_report(request: Request, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    f: dict = dict(request.query_params)
    for flag in ("include_drafts", "include_paused"):
        f[flag] = f.get(flag) == "true"
    if f.get("limit") and not f["limit"].isdigit():
        svc.bad("Giới hạn không hợp lệ.")
    if f.get("date_from") and f.get("date_to") and f["date_from"] > f["date_to"]:
        svc.bad("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
    res = incoming.report(db, ctx.workspace_id, f)
    res.pop("all_entries")
    return res


# ---------------------------------------------------------------- JSON slips ("Nhập hàng tự động")

class JsonText(BaseModel):
    text: str = Field(min_length=2, max_length=1_000_000)


@router.post("/incoming-json/preview")
def json_preview(body: JsonText, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    res = incoming.preview_json(db, ctx, body.text)
    db.commit()
    return res


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=20)
    sku: str = Field(min_length=1, max_length=90)
    color: str = Field(min_length=1, max_length=200)
    keep_unmatched: bool
    reviewed: bool


class JsonCreate(BaseModel):
    date: str
    supplier: str
    note: str = Field(default="", max_length=500)
    metadata_reviewed: bool
    mappings: list[Mapping] = Field(min_length=1, max_length=250)


@router.post("/incoming-json/{preview_id}/create", status_code=201)
def json_create(preview_id: uuid.UUID, body: JsonCreate, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    res = incoming.create_from_json(db, ctx, preview_id, body.model_dump())
    db.commit()
    return res


@router.get("/incoming-json")
def json_list(ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    return incoming.json_slips(db, ctx)


@router.get("/incoming-json/{draft_id}/source")
def json_source(draft_id: uuid.UUID, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    return incoming.json_source(db, ctx, draft_id)


# ---------------------------------------------------------------- inspection photos

@router.get("/images")
def images(request: Request, page: int = 1, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return media.archive(db, ctx, dict(request.query_params), page)


@router.post("/images", status_code=201)
async def add_images(images: list[UploadFile] = File(...), kind: str = Form(...), target_id: uuid.UUID = Form(...),
                     inspection_date: str = Form(...), category: str = Form("Phiếu kiểm hàng"), note: str = Form(""),
                     ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    added = media.upload_images(db, ctx, kind, target_id, await _files(images),
                                {"inspection_date": inspection_date, "category": category, "note": note})
    db.commit()
    return {"added": added}


class ClassifyIn(BaseModel):
    version: int
    inspection_date: str
    category: str
    note: str = ""


@router.put("/images/{image_id}")
def classify(image_id: uuid.UUID, body: ClassifyIn, ctx: Ctx = Depends(can_receive), db: Session = Depends(get_db)):
    version = media.classify_image(db, ctx, image_id, body.version, body.model_dump(exclude={"version"}))
    db.commit()
    return {"version": version}


@router.get("/images/{image_id}/data")
def image_data(image_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    img = media.get_image(db, ctx, image_id)
    return Response(img.data, media_type=img.mime, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


# ---------------------------------------------------------------- product pictures & default goods type

@router.get("/profiles")
def profiles(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return media.profiles(db, ctx.workspace_id)


@router.post("/profiles")
async def save_profile(product_code: str = Form(...), color: str = Form(""), version: int = Form(...),
                       goods_type: str | None = Form(None), set_goods_type: bool = Form(False), remove_image: bool = Form(False),
                       image: UploadFile | None = File(None), ctx: Ctx = Depends(can_plan), db: Session = Depends(get_db)):
    picture = (image.filename or "anh", await file_bytes(image)) if image else None
    new_version = media.save_profile(db, ctx, product_code, color, version, goods_type or None, set_goods_type, picture, remove_image)
    db.commit()
    return {"version": new_version}


@router.get("/photos")
def photo(product_code: str, color: str = "", ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    data, mime = media.photo_bytes(db, ctx.workspace_id, product_code, color)
    return Response(data, media_type=mime, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})
