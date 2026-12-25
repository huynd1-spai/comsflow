"""Production sub-router: 01 sample production (sample files, versions, acceptance, locking, market notes) and documents."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx
from ..services import production_base as base
from ..services import production_samples as samples
from .production_deps import file_bytes, need, read

router = APIRouter()
can_edit = need("sample_edit")
can_approve = need("sample_approve")


class SampleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    temp_code: str = ""
    product_code: str = ""
    category: str = ""
    goods_type: str | None = None
    season: str = ""
    owner_name: str = ""
    workshop: str = ""
    due_date: date | None = None


class SamplePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    name: str | None = None
    temp_code: str | None = None
    product_code: str | None = None
    category: str | None = None
    goods_type: str | None = None
    season: str | None = None
    owner_name: str | None = None
    workshop: str | None = None
    due_date: date | None = None


class SizeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nominal: str | None = None
    minus: str | None = None
    plus: str | None = None


class MeasurementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    name: str = ""
    method: str = ""
    unit: str = ""
    mode: str = ""
    colors: list[str] = Field(default_factory=list, max_length=100)
    guide_file_id: str | None = None
    required: StrictBool = True
    sizes: dict[str, SizeSpec] = Field(default_factory=dict)


class CheckItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    text: str = ""
    category: str = ""
    required: StrictBool = True


class CheckAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    result: str
    note: str = ""


class ContentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material: str = ""
    composition: str = ""
    weight: str = ""
    color_notes: str = ""
    print_position: str = ""
    stitching: str = ""
    trims: str = ""
    acceptance: str = ""
    colors: list[str] = Field(default_factory=list, max_length=100)
    sizes: list[str] = Field(default_factory=list, max_length=4)
    measurements: list[MeasurementIn] = Field(default_factory=list, max_length=100)
    checklist: list[CheckItemIn] = Field(default_factory=list, max_length=100)
    sample_check: list[CheckAnswerIn] = Field(default_factory=list, max_length=100)


class SaveContentIn(BaseModel):
    version: int
    content: ContentIn


class MoveIn(BaseModel):
    version: int
    status: str
    reason: str = ""


class ReasonIn(BaseModel):
    version: int
    reason: str = ""


class RejectIn(BaseModel):
    version: int
    failed_points: list[str] = Field(max_length=100)
    note: str
    requested_by: str
    evidence_ids: list[str] = Field(default_factory=list, max_length=40)


class ApproveIn(BaseModel):
    version: int
    note: str = ""


class MarketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=500)
    observed_on: date
    confidence: str
    competitor: str = Field(default="", max_length=200)
    channel: str = Field(default="", max_length=100)
    link: str = Field(default="", max_length=1000)
    price: StrictInt | None = None
    observed_sold: StrictInt | None = None
    audience: str = Field(default="", max_length=1000)
    comment: str = Field(default="", max_length=3000)


def _detail(db: Session, ctx: Ctx, sample_id: uuid.UUID) -> dict:
    db.commit()
    return samples.detail(db, ctx.workspace_id, sample_id)


@router.get("/samples")
def list_samples(q: str = "", status: str = "", owner: str = "", page: int = 1, page_size: int = 20, ctx: Ctx = Depends(read),
                 db: Session = Depends(get_db)):
    return samples.list_samples(db, ctx.workspace_id, q, status, owner, page, page_size)


@router.post("/samples", status_code=201)
def create_sample(body: SampleIn, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    s = samples.create_sample(db, ctx, body.model_dump())
    return _detail(db, ctx, s.id)


@router.get("/samples/{sample_id}")
def sample_detail(sample_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return samples.detail(db, ctx.workspace_id, sample_id)


@router.put("/samples/{sample_id}")
def update_sample(sample_id: uuid.UUID, body: SamplePatch, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    patch = {k: v for k, v in body.model_dump(exclude={"version"}).items() if k in body.model_fields_set}
    samples.update_header(db, ctx, sample_id, body.version, patch)
    return _detail(db, ctx, sample_id)


@router.post("/samples/{sample_id}/status")
def move_sample(sample_id: uuid.UUID, body: MoveIn, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    samples.transition(db, ctx, sample_id, body.version, body.status, body.reason)
    return _detail(db, ctx, sample_id)


@router.post("/samples/{sample_id}/versions", status_code=201)
def new_version(sample_id: uuid.UUID, body: ReasonIn, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    samples.new_version(db, ctx, sample_id, body.version, body.reason)
    return _detail(db, ctx, sample_id)


@router.put("/sample-versions/{version_id}")
def save_version(version_id: uuid.UUID, body: SaveContentIn, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    v = samples.save_content(db, ctx, version_id, body.version, body.content.model_dump())
    return _detail(db, ctx, v.sample_id)


@router.post("/sample-versions/{version_id}/files", status_code=201)
async def add_files(version_id: uuid.UUID, files: list[UploadFile] = File(...), version: int = Form(...), kind: str = Form(...),
                    color: str = Form(""), note: str = Form(""), business_date: date | None = Form(None),
                    ctx: Ctx = Depends(need("sample_edit", "sample_approve")), db: Session = Depends(get_db)):
    if kind != "reject_evidence":
        base.require(db, ctx, "sample_edit")
    payload = [(f.filename or "tep", await file_bytes(f)) for f in files[:5]]
    v = samples.add_files(db, ctx, version_id, version, payload, kind, color, note, business_date)
    return _detail(db, ctx, v.sample_id)


@router.get("/sample-versions/{version_id}/evidence")
def review_evidence(version_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    """Photos reviewers attached for failed points (they are not part of the standard itself)."""
    v = samples.get_version(db, ctx.workspace_id, version_id)
    return {"files": [base.file_dict(f) for f in base.files_for(db, ctx.workspace_id, sample_version_id=v.id) if f.kind == "reject_evidence"]}


@router.delete("/sample-versions/{version_id}/files/{file_id}")
def remove_file(version_id: uuid.UUID, file_id: uuid.UUID, version: int, ctx: Ctx = Depends(can_edit), db: Session = Depends(get_db)):
    v = samples.remove_file(db, ctx, version_id, version, file_id)
    return _detail(db, ctx, v.sample_id)


@router.post("/sample-versions/{version_id}/reject")
def reject_version(version_id: uuid.UUID, body: RejectIn, ctx: Ctx = Depends(can_approve), db: Session = Depends(get_db)):
    s = samples.reject(db, ctx, version_id, body.version, body.failed_points, body.note, body.requested_by, body.evidence_ids)
    return _detail(db, ctx, s.id)


@router.post("/sample-versions/{version_id}/approve")
def approve_version(version_id: uuid.UUID, body: ApproveIn, response: Response, idempotency_key: str = Header(default=""),
                    ctx: Ctx = Depends(can_approve), db: Session = Depends(get_db)):
    result, replayed = base.idempotent(db, ctx, f"sample-approve:{version_id}", idempotency_key, body.model_dump(),
                                       lambda: samples.approve(db, ctx, version_id, body.version, body.note))
    db.commit()
    return {**result, "replayed": replayed}


@router.post("/samples/{sample_id}/market-notes", status_code=201)
def add_market_note(sample_id: uuid.UUID, body: MarketIn, ctx: Ctx = Depends(need("sample_edit", "plan")),
                    db: Session = Depends(get_db)):
    samples.add_market_note(db, ctx, sample_id, body.model_dump())
    return _detail(db, ctx, sample_id)


@router.get("/files/{file_id}/data")
def file_data(file_id: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    f = base.get_file(db, ctx.workspace_id, file_id)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if f.mime == "application/pdf":
        headers["Content-Disposition"] = "attachment; filename=\"tai-lieu.pdf\""
    return Response(f.data, media_type=f.mime, headers=headers)
