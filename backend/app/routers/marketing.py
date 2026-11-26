"""HTTP API of the marketing / KOC module. Mounted under /api/marketing.

KOCs and agencies are Master Data partners (/api/master/partners, type koc / agency). This file holds TikTok accounts, bookings and the
optional extras (campaigns, per-video metrics and their file import, payments); ``marketing_reference.py`` holds the KOC hub, affiliate
reports, samples, cost reports, content tasks and SKU matrix. Reads: owner/admin/manager/accountant;
writes: owner/admin/manager (``models.MODULE_ACCESS['marketing']``).
"""
from __future__ import annotations

import uuid
from datetime import date as date_cls
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx
from ..engines import marketing as eng
from ..services import marketing as svc
from ..services import marketing_import as imp
from ..services import marketing_koc as koc_svc
from ..services import marketing_reports as rep
from ..services import marketing_samples as samples
from . import marketing_reference
from .pnl import _period

router = APIRouter(prefix="/marketing", tags=["marketing"])
router.include_router(marketing_reference.router)
read = module_ctx("marketing")
write = module_ctx("marketing", write=True)


def _commit(db: Session, what: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"{what} bị trùng hoặc đang được dùng ở nơi khác.")


def _dates(date_from: str | None, date_to: str | None) -> tuple[date_cls, date_cls]:
    a, b = _period(date_from or "", date_to or "")
    return date_cls.fromisoformat(a), date_cls.fromisoformat(b)


# ================================================================== KOC accounts
class AccountIn(BaseModel):
    handle: str = Field(min_length=1, max_length=101)
    platform: Literal["tiktok"] = "tiktok"
    followers: int = Field(default=0, ge=0, le=10_000_000_000)
    category: str = Field(default="", max_length=100)
    status: Literal["active", "inactive"] = "active"
    note: str = ""
    version: int | None = None


@router.get("/kocs")
def list_kocs(q: str | None = None, status: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    """KOC partners (Master Data) with TikTok accounts and totals. Create / edit the KOC itself in Master Data > Đối tác."""
    return {"items": rep.koc_list(db, ctx.workspace_id, q, status),
            "note": "KOC là đối tác loại KOC trong Dữ liệu gốc; trang này quản lý tài khoản TikTok và theo dõi hiệu quả."}


@router.get("/accounts")
def list_accounts(partner_id: uuid.UUID | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    stmt = select(mk.KocAccount).where(mk.KocAccount.workspace_id == ctx.workspace_id)
    if partner_id:
        stmt = stmt.where(mk.KocAccount.partner_id == partner_id)
    partners = svc.partner_names(db, ctx.workspace_id, ("koc",))
    return [svc.account_dict(a, partners.get(a.partner_id)) for a in db.scalars(stmt.order_by(mk.KocAccount.handle).limit(2000))]


@router.post("/kocs/{partner_id}/accounts", status_code=201)
def create_account(partner_id: uuid.UUID, body: AccountIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    p = svc.get_partner(db, ctx.workspace_id, partner_id, "koc", "KOC")
    h = svc.clean_handle(body.handle)
    if db.scalar(select(mk.KocAccount.id).where(mk.KocAccount.workspace_id == ctx.workspace_id, mk.KocAccount.handle == h)):
        raise HTTPException(409, f"Handle @{h} đã tồn tại trong workspace.")
    koc_svc.ensure_username_free(db, ctx.workspace_id, h, p.id)
    a = mk.KocAccount(workspace_id=ctx.workspace_id, partner_id=p.id, platform=body.platform, handle=h, followers=body.followers, category=body.category,
                      status=body.status, note=body.note)
    db.add(a)
    db.flush()
    audit(db, ctx, "marketing.account.create", "account", a.id, {"handle": h, "koc_id": str(p.id)})
    _commit(db, "Handle")
    db.refresh(a)
    return svc.account_dict(a, p)


@router.put("/accounts/{aid}")
def update_account(aid: uuid.UUID, body: AccountIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    a = svc.own(db, mk.KocAccount, aid, ctx.workspace_id, "tài khoản TikTok")
    p = db.get(m.Partner, a.partner_id)
    svc.check_version(a, body.version, svc.account_dict(a, p), "Tài khoản")
    h = svc.clean_handle(body.handle)
    if h != a.handle:
        if db.scalar(select(mk.KocAccount.id).where(mk.KocAccount.workspace_id == ctx.workspace_id, mk.KocAccount.handle == h, mk.KocAccount.id != a.id)):
            raise HTTPException(409, f"Handle @{h} đã tồn tại trong workspace.")
        if svc.account_in_use(db, ctx.workspace_id, a.id):
            raise HTTPException(409, "Tài khoản đã gắn với booking: không đổi handle (hãy tạo tài khoản mới).")
        koc_svc.ensure_username_free(db, ctx.workspace_id, h, a.partner_id)
    a.handle, a.platform, a.followers, a.category, a.status, a.note = h, body.platform, body.followers, body.category, body.status, body.note
    a.version += 1
    audit(db, ctx, "marketing.account.update", "account", a.id, {"handle": h, "koc_id": str(a.partner_id)})
    _commit(db, "Handle")
    db.refresh(a)
    return svc.account_dict(a, p)


@router.delete("/accounts/{aid}", status_code=204)
def delete_account(aid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    a = svc.own(db, mk.KocAccount, aid, ctx.workspace_id, "tài khoản TikTok")
    n = svc.account_in_use(db, ctx.workspace_id, a.id)
    if n:
        raise HTTPException(409, f"Tài khoản đang gắn với {n} booking. Hãy đặt trạng thái Ngừng dùng thay vì xóa.")
    if db.scalar(select(mk.KocProfile.id).where(mk.KocProfile.workspace_id == ctx.workspace_id, mk.KocProfile.primary_account_id == a.id)):
        raise HTTPException(409, "Đây là username chính của hồ sơ KOC: hãy đổi username trong hồ sơ trước khi xóa.")
    audit(db, ctx, "marketing.account.delete", "account", a.id, {"handle": a.handle, "koc_id": str(a.partner_id)})
    db.delete(a)
    db.commit()


# ================================================================== agencies
@router.get("/agencies")
def list_agencies(q: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return {"items": rep.agency_list(db, ctx.workspace_id, q),
            "note": "Agency là đối tác loại Agency trong Dữ liệu gốc. Số liệu tính trên mọi booking (không hủy, không nháp)."}


# ================================================================== campaigns
class CampaignIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    start_date: date_cls
    end_date: date_cls
    budget: int = 0
    goal: str = ""
    product_codes: list[str] = Field(default_factory=list)
    note: str = ""
    version: int | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.strip().upper()
        if not v or not all(ch.isalnum() or ch in "-_." for ch in v):
            raise ValueError("Mã chiến dịch chỉ gồm chữ, số, - _ .")
        return v

    @field_validator("product_codes")
    @classmethod
    def _pcs(cls, v: list[str]) -> list[str]:
        return sorted({c.strip().upper() for c in v if c.strip()})


def _camp_engine(b: CampaignIn) -> dict:
    return {"code": b.code, "name": b.name, "start_date": b.start_date.isoformat(), "end_date": b.end_date.isoformat(), "budget": b.budget,
            "product_codes": b.product_codes}


@router.get("/campaigns")
def list_campaigns(status: str | None = None, q: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    stmt = select(mk.Campaign).where(mk.Campaign.workspace_id == ctx.workspace_id, mk.Campaign.code != eng.NO_CAMPAIGN_CODE)
    if status:
        stmt = stmt.where(mk.Campaign.status.in_([s for s in status.split(",") if s]))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(mk.Campaign.code.ilike(like) | mk.Campaign.name.ilike(like))
    camps = list(db.scalars(stmt.order_by(mk.Campaign.start_date.desc(), mk.Campaign.code).limit(500)))
    stats = svc.campaign_stats(db, ctx.workspace_id, camps)
    return [svc.campaign_view(c, stats.get(c.id)) for c in camps]


@router.post("/campaigns", status_code=201)
def create_campaign(body: CampaignIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    errs = eng.validate_campaign(_camp_engine(body))
    if errs:
        raise svc.fail(errs, "Chiến dịch không hợp lệ.")
    if db.scalar(select(mk.Campaign.id).where(mk.Campaign.workspace_id == ctx.workspace_id, mk.Campaign.code == body.code)):
        raise HTTPException(409, f"Mã chiến dịch {body.code} đã tồn tại.")
    c = mk.Campaign(workspace_id=ctx.workspace_id, code=body.code, name=body.name.strip(), start_date=body.start_date, end_date=body.end_date, budget=body.budget,
                    goal=body.goal, product_codes=body.product_codes, note=body.note, status="draft", created_by=ctx.user.id)
    db.add(c)
    db.flush()
    audit(db, ctx, "marketing.campaign.create", "campaign", c.id, {"code": c.code})
    _commit(db, "Mã chiến dịch")
    db.refresh(c)
    return svc.campaign_view(c, None)


@router.get("/campaigns/{cid}")
def get_campaign(cid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    c = svc.own_campaign(db, cid, ctx.workspace_id)
    stats = svc.campaign_stats(db, ctx.workspace_id, [c])
    return {**svc.campaign_view(c, stats.get(c.id)), "bookings": svc.booking_rows(db, ctx.workspace_id, campaign_id=c.id)}


@router.put("/campaigns/{cid}")
def update_campaign(cid: uuid.UUID, body: CampaignIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    c = svc.own_campaign(db, cid, ctx.workspace_id)
    svc.check_version(c, body.version, svc.campaign_dict(c), "Chiến dịch")
    if c.status not in eng.CAMPAIGN_EDITABLE:
        raise HTTPException(409, "Chiến dịch đã đóng: không sửa được.")
    if body.code != c.code and c.status != "draft":
        raise HTTPException(409, "Chỉ đổi được mã chiến dịch khi còn Nháp.")
    errs = eng.validate_campaign(_camp_engine(body))
    if errs:
        raise svc.fail(errs, "Chiến dịch không hợp lệ.")
    if body.code != c.code and db.scalar(select(mk.Campaign.id).where(mk.Campaign.workspace_id == ctx.workspace_id, mk.Campaign.code == body.code)):
        raise HTTPException(409, f"Mã chiến dịch {body.code} đã tồn tại.")
    c.code, c.name, c.start_date, c.end_date, c.budget = body.code, body.name.strip(), body.start_date, body.end_date, body.budget
    c.goal, c.product_codes, c.note = body.goal, body.product_codes, body.note
    c.version += 1
    audit(db, ctx, "marketing.campaign.update", "campaign", c.id)
    _commit(db, "Mã chiến dịch")
    db.refresh(c)
    return svc.campaign_view(c, svc.campaign_stats(db, ctx.workspace_id, [c]).get(c.id))


class StatusIn(BaseModel):
    status: str
    version: int
    reason: str = Field(default="", max_length=300)


@router.post("/campaigns/{cid}/status")
def campaign_status(cid: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    c = svc.own_campaign(db, cid, ctx.workspace_id)
    if body.status not in eng.CAMPAIGN_STATUSES:
        raise svc.fail(["Trạng thái chiến dịch không hợp lệ."])
    svc.change_campaign_status(db, ctx, c, body.status, body.version)
    db.commit()
    db.refresh(c)
    return svc.campaign_view(c, svc.campaign_stats(db, ctx.workspace_id, [c]).get(c.id))


@router.delete("/campaigns/{cid}", status_code=204)
def delete_campaign(cid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    c = svc.own_campaign(db, cid, ctx.workspace_id)
    n = db.scalar(select(func.count()).select_from(mk.Booking).where(mk.Booking.workspace_id == ctx.workspace_id, mk.Booking.campaign_id == c.id)) or 0
    if c.status != "draft" or n:
        raise HTTPException(409, "Chỉ xóa được chiến dịch Nháp chưa có booking. Chiến dịch khác hãy Đóng để giữ lịch sử.")
    audit(db, ctx, "marketing.campaign.delete", "campaign", c.id, {"code": c.code})
    db.delete(c)
    db.commit()


# ================================================================== bookings
class DeliverablesIn(BaseModel):
    videos: int = 0
    lives: int = 0
    followups: int = 0


class BookingIn(BaseModel):
    """A booking needs no campaign. On update, the optional reference fields that are NOT sent keep their value."""
    campaign_id: uuid.UUID | None = None
    campaign_label: str = Field(default="", max_length=200)  # free-text campaign name
    koc_partner_id: uuid.UUID
    account_id: uuid.UUID | None = None
    booking_type: Literal["SHOP", "AGENCY"] | None = None
    agency_partner_id: uuid.UUID | None = None
    agency_fee: int = 0
    owner_name: str = Field(default="", max_length=120)
    start_date: date_cls | None = None
    end_date: date_cls | None = None
    attribution_approved: bool = False
    deliverables: DeliverablesIn = Field(default_factory=DeliverablesIn)
    fixed_fee: int = 0
    commission_percent: float = 0
    booked_at: date_cls | None = None
    due_date: date_cls | None = None
    note: str = ""
    status: Literal["draft", "confirmed", "in_progress", "delivered", "cancelled"] = "draft"  # create only
    version: int | None = None


TERM_FIELDS = ("campaign_label", "agency_fee", "owner_name", "start_date", "end_date", "attribution_approved")


def _terms_values(body: BookingIn, current: mk.BookingTerms | None) -> dict:
    values = {}
    for key in TERM_FIELDS:
        values[key] = getattr(body, key) if key in body.model_fields_set or current is None else getattr(current, key)
    values["booking_type"] = body.booking_type or ("AGENCY" if body.agency_partner_id else "SHOP")
    if values["booking_type"] == "SHOP" and "agency_fee" not in body.model_fields_set:
        values["agency_fee"] = 0
    values["owner_name"], values["campaign_label"] = values["owner_name"].strip(), values["campaign_label"].strip()
    return values


def _booking_engine(b: BookingIn, booked: date_cls, terms: dict) -> dict:
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {"fixed_fee": b.fixed_fee, "commission_percent": b.commission_percent, "deliverables": b.deliverables.model_dump(), "booked_at": booked.isoformat(),
            "due_date": iso(b.due_date), "booking_type": terms["booking_type"], "has_agency": bool(b.agency_partner_id), "agency_fee": terms["agency_fee"],
            "start_date": iso(terms["start_date"]), "end_date": iso(terms["end_date"])}


@router.get("/bookings")
def list_bookings(campaign_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None, agency_id: uuid.UUID | None = None, status: str | None = None,
                  q: str | None = None, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return svc.booking_rows(db, ctx.workspace_id, campaign_id=campaign_id, koc_id=koc_id, agency_id=agency_id, status=status, q=q)


@router.post("/bookings", status_code=201)
def create_booking(body: BookingIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    svc.check_booking_refs(db, ws, body.campaign_id, body.koc_partner_id, body.account_id, body.agency_partner_id, creating=True)
    terms = _terms_values(body, None)
    booked = body.booked_at or terms["start_date"] or date_cls.today()
    errs = eng.validate_booking(_booking_engine(body, booked, terms))
    if errs:
        raise svc.fail(errs, "Booking không hợp lệ.")
    b = mk.Booking(workspace_id=ws, campaign_id=body.campaign_id or svc.no_campaign_id(db, ws), koc_partner_id=body.koc_partner_id,
                   account_id=body.account_id, agency_partner_id=body.agency_partner_id, status=body.status,
                   deliverables=body.deliverables.model_dump(), fixed_fee=body.fixed_fee, commission_percent=body.commission_percent, booked_at=booked,
                   due_date=body.due_date, delivered_at=date_cls.today() if body.status == "delivered" else None, note=body.note, created_by=ctx.user.id)
    db.add(b)
    db.flush()
    db.add(mk.BookingTerms(booking_id=b.id, workspace_id=ws, **terms))
    audit(db, ctx, "marketing.booking.create", "booking", b.id, {"koc_id": str(body.koc_partner_id), "status": body.status,
                                                                 "fee": body.fixed_fee, "agency_fee": terms["agency_fee"]})
    db.commit()
    return svc.get_booking_row(db, ws, b.id)


@router.get("/bookings/{bid}")
def get_booking(bid: uuid.UUID, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    row = svc.get_booking_row(db, ws, bid)
    contents = db.scalars(select(mk.ContentItem).where(mk.ContentItem.workspace_id == ws, mk.ContentItem.booking_id == bid)
                          .order_by(mk.ContentItem.post_date.desc().nullslast(), mk.ContentItem.created_at.desc()))
    return {"booking": row, "content": [svc.content_dict(c) for c in contents],
            "payments": svc.payment_rows(db, ws, booking_id=bid), "samples": samples.list_samples(db, ws, booking_id=bid)["items"],
            "campaign": svc.campaign_dict(db.get(mk.Campaign, uuid.UUID(row["campaign_id"]))) if row["campaign_id"] else None}


@router.put("/bookings/{bid}")
def update_booking(bid: uuid.UUID, body: BookingIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Editable in every status (reference behaviour). The KOC cannot change once content, payments or samples refer to the booking."""
    ws = ctx.workspace_id
    b = svc.own(db, mk.Booking, bid, ws, "booking")
    before = svc.get_booking_row(db, ws, bid)
    svc.check_version(b, body.version, before, "Booking")
    current = db.get(mk.BookingTerms, b.id)
    campaign_id = (body.campaign_id or svc.no_campaign_id(db, ws)) if "campaign_id" in body.model_fields_set else b.campaign_id
    if body.koc_partner_id != b.koc_partner_id and any(svc.has_history(db, ws, b.id)):
        raise HTTPException(409, "Booking đã có nội dung, thanh toán hoặc đơn mẫu: không đổi sang KOC khác. Hãy tạo booking mới.")
    svc.check_booking_refs(db, ws, campaign_id if campaign_id != b.campaign_id else None, body.koc_partner_id, body.account_id,
                           body.agency_partner_id, creating=False, current=b)
    terms = _terms_values(body, current)
    booked = body.booked_at or b.booked_at
    errs = eng.validate_booking(_booking_engine(body, booked, terms))
    if errs:
        raise svc.fail(errs, "Booking không hợp lệ.")
    b.campaign_id, b.koc_partner_id, b.account_id, b.agency_partner_id = campaign_id, body.koc_partner_id, body.account_id, body.agency_partner_id
    b.fixed_fee, b.commission_percent, b.booked_at = body.fixed_fee, body.commission_percent, booked
    b.deliverables, b.due_date, b.note = body.deliverables.model_dump(), body.due_date, body.note
    b.version += 1
    if current is None:
        current = mk.BookingTerms(booking_id=b.id, workspace_id=ws)
        db.add(current)
    for key, value in terms.items():
        setattr(current, key, value)
    db.flush()
    after = svc.get_booking_row(db, ws, bid)
    watched = ("fixed_fee", "agency_fee", "booking_type", "agency_name", "owner_name", "start_date", "end_date", "attribution_approved", "koc_name")
    audit(db, ctx, "marketing.booking.update", "booking", b.id,
          {"koc_id": str(b.koc_partner_id), "changes": {k: [before[k], after[k]] for k in watched if before[k] != after[k]}})
    db.commit()
    return svc.get_booking_row(db, ws, b.id)


@router.post("/bookings/{bid}/status")
def booking_status(bid: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    b = svc.own(db, mk.Booking, bid, ctx.workspace_id, "booking")
    if body.status not in eng.BOOKING_STATUSES:
        raise svc.fail(["Trạng thái booking không hợp lệ."])
    warnings = svc.change_booking_status(db, ctx, b, body.status, body.version, body.reason)
    db.commit()
    return {**svc.get_booking_row(db, ctx.workspace_id, b.id), "warnings": warnings}


@router.delete("/bookings/{bid}", status_code=204)
def delete_booking(bid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    b = svc.own(db, mk.Booking, bid, ws, "booking")
    n_c, n_p, n_s = svc.has_history(db, ws, b.id)
    if b.status != "draft" or n_c or n_p or n_s:
        raise HTTPException(409, "Chỉ xóa được booking Chờ xác nhận chưa có nội dung, thanh toán hoặc đơn mẫu. Booking khác hãy Hủy để giữ lịch sử.")
    audit(db, ctx, "marketing.booking.delete", "booking", b.id, {"koc_id": str(b.koc_partner_id)})
    db.delete(b)
    db.commit()


# ================================================================== content
class ContentIn(BaseModel):
    booking_id: uuid.UUID
    type: Literal["video", "live", "followup"]
    external_id: str | None = Field(default=None, max_length=100)
    url: str = Field(default="", max_length=500)
    title: str = Field(default="", max_length=300)
    post_date: date_cls | None = None
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    orders: int = 0
    gmv: int = 0
    status: Literal["planned", "posted"] = "planned"
    note: str = ""
    version: int | None = None

    @field_validator("external_id")
    @classmethod
    def _ext(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


def _content_engine(b: ContentIn, status: str) -> dict:
    d = b.model_dump()
    d["post_date"] = b.post_date.isoformat() if b.post_date else None
    d["status"] = status
    return d


@router.get("/content")
def list_content(type: str | None = None, status: str | None = None, booking_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None,
                 campaign_id: uuid.UUID | None = None, source: str | None = None, date_from: str | None = None, date_to: str | None = None,
                 q: str | None = None, limit: int = Query(300, ge=1, le=1000), ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    C, B = mk.ContentItem, mk.Booking
    stmt = select(C, B).join(B, B.id == C.booking_id).where(C.workspace_id == ws)
    if type:
        stmt = stmt.where(C.type == type)
    if status:
        stmt = stmt.where(C.status == status)
    if booking_id:
        stmt = stmt.where(C.booking_id == booking_id)
    if koc_id:
        stmt = stmt.where(B.koc_partner_id == koc_id)
    if campaign_id:
        stmt = stmt.where(B.campaign_id == campaign_id)
    if source:
        stmt = stmt.where(C.source == source)
    if date_from:
        stmt = stmt.where(C.post_date >= svc.parse_date(date_from, "Từ ngày"))
    if date_to:
        stmt = stmt.where(C.post_date <= svc.parse_date(date_to, "Đến ngày"))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(C.title.ilike(like) | C.external_id.ilike(like) | C.url.ilike(like))
    partners = svc.partner_names(db, ws, ("koc",))
    camps = {c.id: c for c in db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws))}
    accs = {a.id: a for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws))}
    items = []
    for c, b in db.execute(stmt.order_by(C.post_date.desc().nullslast(), C.created_at.desc()).limit(limit)):
        d = svc.content_dict(c)
        k, cp, ac = partners.get(b.koc_partner_id), camps.get(b.campaign_id), accs.get(b.account_id)
        d.update({"koc_partner_id": str(b.koc_partner_id), "koc_name": k.name if k else None,
                  "campaign_id": None if svc.is_placeholder(cp) else str(b.campaign_id), "campaign_code": svc.campaign_code_of(cp),
                  "handle": ac.handle if ac else None, "booking_status": b.status})
        items.append(d)
    counted = [i for i in items if i["status"] in eng.COUNTED_CONTENT]
    return {"items": items, "totals": {k: sum(i[k] for i in counted) for k in ("views", "likes", "comments", "shares", "orders", "gmv")},
            "counts": {s: sum(1 for i in items if i["status"] == s) for s in eng.CONTENT_STATUSES},
            "note": "Số liệu từ dữ liệu nhập / nhập tay (chưa có API TikTok); chỉ nội dung Đã đăng / Đã xác minh được tính vào hiệu quả, hoa hồng chỉ tính trên nội dung Đã xác minh."}


@router.post("/content", status_code=201)
def create_content(body: ContentIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    b = svc.own(db, mk.Booking, body.booking_id, ws, "booking")
    svc.require_live_booking(b, "nội dung")
    errs = eng.validate_content(_content_engine(body, body.status), body.status)
    if errs:
        raise svc.fail(errs, "Nội dung không hợp lệ.")
    svc.check_external_unique(db, ws, body.type, body.external_id)
    c = mk.ContentItem(workspace_id=ws, booking_id=b.id, type=body.type, external_id=body.external_id, url=body.url, title=body.title, post_date=body.post_date,
                       views=body.views, likes=body.likes, comments=body.comments, shares=body.shares, orders=body.orders, gmv=body.gmv, status=body.status,
                       source="manual", note=body.note)
    db.add(c)
    db.flush()
    audit(db, ctx, "marketing.content.create", "content", c.id, {"koc_id": str(b.koc_partner_id), "booking": str(b.id), "type": body.type})
    _commit(db, "ID nội dung")
    db.refresh(c)
    return svc.content_dict(c)


@router.put("/content/{cid}")
def update_content(cid: uuid.UUID, body: ContentIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    c = svc.own(db, mk.ContentItem, cid, ws, "nội dung")
    svc.check_version(c, body.version, svc.content_dict(c), "Nội dung")
    b = db.get(mk.Booking, c.booking_id)
    svc.require_live_booking(b, "nội dung")
    if c.status == "verified":
        raise HTTPException(409, "Nội dung đã xác minh: hãy bỏ xác minh trước khi sửa số liệu (hoa hồng đang dựa trên số này).")
    if body.booking_id != c.booking_id:
        raise HTTPException(409, "Không chuyển nội dung sang booking khác. Hãy tạo nội dung mới ở booking đúng.")
    errs = eng.validate_content(_content_engine(body, body.status), body.status)
    if errs:
        raise svc.fail(errs, "Nội dung không hợp lệ.")
    svc.check_external_unique(db, ws, body.type, body.external_id, exclude=c.id)
    for k in ("type", "external_id", "url", "title", "post_date", "views", "likes", "comments", "shares", "orders", "gmv", "note"):
        setattr(c, k, getattr(body, k))
    c.status = body.status
    if c.source == "import" and body.status == "planned":
        c.source = "manual"
    c.version += 1
    audit(db, ctx, "marketing.content.update", "content", c.id)
    _commit(db, "ID nội dung")
    db.refresh(c)
    return svc.content_dict(c)


@router.post("/content/{cid}/status")
def content_status(cid: uuid.UUID, body: StatusIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    c = svc.own(db, mk.ContentItem, cid, ctx.workspace_id, "nội dung")
    if body.status not in eng.CONTENT_STATUSES:
        raise svc.fail(["Trạng thái nội dung không hợp lệ."])
    svc.change_content_status(db, ctx, c, body.status, body.version)
    db.commit()
    db.refresh(c)
    return svc.content_dict(c)


@router.delete("/content/{cid}", status_code=204)
def delete_content(cid: uuid.UUID, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    c = svc.own(db, mk.ContentItem, cid, ctx.workspace_id, "nội dung")
    b = db.get(mk.Booking, c.booking_id)
    svc.require_live_booking(b, "nội dung")
    if c.status == "verified":
        raise HTTPException(409, "Nội dung đã xác minh không xóa được: hãy bỏ xác minh trước.")
    audit(db, ctx, "marketing.content.delete", "content", c.id, {"external_id": c.external_id})
    db.delete(c)
    db.commit()


# ================================================================== payments & reconciliation
class PaymentIn(BaseModel):
    booking_id: uuid.UUID
    amount: int
    kind: Literal["fee", "commission", "bonus", "refund"]
    due_date: date_cls | None = None
    paid_date: date_cls | None = None  # when given on create the payment is recorded as already paid
    method: str = Field(default="", max_length=40)
    reference: str = Field(default="", max_length=200)
    note: str = ""
    version: int | None = None


class PayIn(BaseModel):
    paid_date: date_cls | None = None
    method: str = Field(default="", max_length=40)
    reference: str = Field(default="", max_length=200)
    version: int


class VersionIn(BaseModel):
    version: int


class ReverseIn(BaseModel):
    paid_date: date_cls | None = None
    reference: str = Field(default="", max_length=200)
    note: str = ""


def _pay_amount_errors(amount: int) -> list[str]:
    return [] if isinstance(amount, int) and 0 < amount <= eng.MAX_MONEY else ["Số tiền phải là số nguyên VND lớn hơn 0."]


@router.get("/payments")
def list_payments(booking_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, status: str | None = None,
                  kind: str | None = None, overdue: bool = False, date_from: str | None = None, date_to: str | None = None,
                  ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    items = svc.payment_rows(db, ctx.workspace_id, booking_id=booking_id, koc_id=koc_id, campaign_id=campaign_id, status=status, kind=kind, overdue=overdue,
                             date_from=svc.parse_date(date_from, "Từ ngày"), date_to=svc.parse_date(date_to, "Đến ngày"))
    live = [i for i in items if i["status"] != "cancelled"]
    return {"items": items, "totals": {"pending": sum(i["amount"] for i in live if i["status"] == "pending" and i["kind"] != "refund"),
                                      "paid": sum((-i["amount"] if i["kind"] == "refund" else i["amount"]) for i in live if i["status"] == "paid"),
                                      "overdue": sum(i["amount"] for i in live if i["overdue"]), "overdue_count": sum(1 for i in live if i["overdue"])}}


@router.post("/payments", status_code=201)
def create_payment(body: PaymentIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    ws = ctx.workspace_id
    b = svc.own(db, mk.Booking, body.booking_id, ws, "booking")
    if b.status not in eng.BOOKING_LIVE:
        raise HTTPException(409, f"Booking '{eng.BOOKING_LABEL.get(b.status)}': chỉ ghi nhận thanh toán khi Đã chốt, Đang thực hiện hoặc Đã giao.")
    errs = _pay_amount_errors(body.amount)
    if errs:
        raise svc.fail(errs, "Khoản thanh toán không hợp lệ.")
    paid = body.paid_date is not None
    if paid:
        svc.check_paid_date(body.paid_date)
    p = mk.KocPayment(workspace_id=ws, booking_id=b.id, amount=body.amount, kind=body.kind, due_date=body.due_date, paid_date=body.paid_date,
                      method=body.method, status="paid" if paid else "pending", reference=body.reference, note=body.note, created_by=ctx.user.id)
    db.add(p)
    db.flush()
    audit(db, ctx, "marketing.payment.create", "payment", p.id, {"koc_id": str(b.koc_partner_id), "booking": str(b.id), "amount": p.amount, "kind": p.kind, "paid": paid})
    db.commit()
    db.refresh(p)
    return {**svc.payment_dict(p), "warnings": svc.overpay_warnings(db, ws, b.id) if paid else []}


@router.put("/payments/{pid}")
def update_payment(pid: uuid.UUID, body: PaymentIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    p = svc.own(db, mk.KocPayment, pid, ctx.workspace_id, "khoản thanh toán")
    svc.check_version(p, body.version, svc.payment_dict(p), "Khoản thanh toán")
    if p.status != "pending":
        raise HTTPException(409, "Chỉ sửa được khoản đang chờ trả. Khoản đã trả là bất biến: muốn hủy hãy ghi nhận khoản hoàn lại (refund).")
    if body.booking_id != p.booking_id:
        raise HTTPException(409, "Không chuyển khoản thanh toán sang booking khác.")
    errs = _pay_amount_errors(body.amount)
    if errs:
        raise svc.fail(errs, "Khoản thanh toán không hợp lệ.")
    if p.reverses_id and body.kind != "refund":
        raise HTTPException(409, "Khoản hoàn lại gắn với khoản gốc không đổi loại được.")
    p.amount, p.kind, p.due_date, p.method, p.reference, p.note = body.amount, body.kind, body.due_date, body.method, body.reference, body.note
    p.version += 1
    audit(db, ctx, "marketing.payment.update", "payment", p.id)
    db.commit()
    db.refresh(p)
    return svc.payment_dict(p)


@router.post("/payments/{pid}/pay")
def pay_payment(pid: uuid.UUID, body: PayIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    p = svc.own(db, mk.KocPayment, pid, ctx.workspace_id, "khoản thanh toán")
    svc.check_version(p, body.version, svc.payment_dict(p), "Khoản thanh toán")
    if p.status != "pending":
        raise HTTPException(409, f"Khoản thanh toán đang '{p.status}': chỉ đánh dấu trả được khoản đang chờ.")
    b = db.get(mk.Booking, p.booking_id)
    if b.status not in eng.BOOKING_LIVE:
        raise HTTPException(409, f"Booking '{eng.BOOKING_LABEL.get(b.status)}': không ghi nhận thanh toán.")
    p.paid_date = svc.check_paid_date(body.paid_date)
    p.status, p.method, p.reference = "paid", body.method or p.method, body.reference or p.reference
    p.version += 1
    audit(db, ctx, "marketing.payment.pay", "payment", p.id, {"koc_id": str(b.koc_partner_id), "amount": p.amount, "paid_date": p.paid_date.isoformat()})
    db.commit()
    db.refresh(p)
    return {**svc.payment_dict(p), "warnings": svc.overpay_warnings(db, ctx.workspace_id, p.booking_id)}


@router.post("/payments/{pid}/cancel")
def cancel_payment(pid: uuid.UUID, body: VersionIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    p = svc.own(db, mk.KocPayment, pid, ctx.workspace_id, "khoản thanh toán")
    svc.check_version(p, body.version, svc.payment_dict(p), "Khoản thanh toán")
    if p.status != "pending":
        raise HTTPException(409, "Chỉ hủy được khoản đang chờ trả. Khoản đã trả: hãy ghi nhận khoản hoàn lại (refund).")
    p.status, p.version = "cancelled", p.version + 1
    audit(db, ctx, "marketing.payment.cancel", "payment", p.id)
    db.commit()
    db.refresh(p)
    return svc.payment_dict(p)


@router.post("/payments/{pid}/reverse", status_code=201)
def reverse_payment(pid: uuid.UUID, body: ReverseIn, ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """Void a PAID payment by adding a paid ``refund`` record of the same amount (the original stays untouched)."""
    ws = ctx.workspace_id
    p = svc.own(db, mk.KocPayment, pid, ws, "khoản thanh toán")
    if p.status != "paid" or p.kind == "refund":
        raise HTTPException(409, "Chỉ hoàn lại được khoản đã trả (không phải khoản hoàn lại).")
    b = db.get(mk.Booking, p.booking_id)
    if b.status not in eng.BOOKING_LIVE:
        raise HTTPException(409, f"Booking '{eng.BOOKING_LABEL.get(b.status)}': không ghi nhận hoàn lại.")
    if db.scalar(select(mk.KocPayment.id).where(mk.KocPayment.workspace_id == ws, mk.KocPayment.reverses_id == p.id, mk.KocPayment.status != "cancelled")):
        raise HTTPException(409, "Khoản này đã được hoàn lại.")
    pd = svc.check_paid_date(body.paid_date or date_cls.today())
    r = mk.KocPayment(workspace_id=ws, booking_id=p.booking_id, amount=p.amount, kind="refund", paid_date=pd, status="paid", method=p.method,
                      reference=body.reference or f"Hoàn khoản {str(p.id)[:8]}", note=body.note or "Hoàn lại (void) khoản đã trả", reverses_id=p.id, created_by=ctx.user.id)
    db.add(r)
    db.flush()
    audit(db, ctx, "marketing.payment.reverse", "payment", p.id, {"koc_id": str(b.koc_partner_id), "refund": str(r.id), "amount": p.amount})
    db.commit()
    db.refresh(r)
    return {**svc.payment_dict(r), "warnings": []}


@router.get("/reconcile")
def reconcile(koc_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, only_issues: bool = False, ctx: Ctx = Depends(read),
              db: Session = Depends(get_db)):
    return rep.reconcile(db, ctx.workspace_id, koc_id=koc_id, campaign_id=campaign_id, only_issues=only_issues)


@router.get("/reconcile/export")
def reconcile_export(koc_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, only_issues: bool = False, ctx: Ctx = Depends(read),
                     db: Session = Depends(get_db)):
    text = rep.reconcile_csv(rep.reconcile(db, ctx.workspace_id, koc_id=koc_id, campaign_id=campaign_id, only_issues=only_issues))
    return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="doi-soat-koc.csv"'})


# ================================================================== TikTok Data Center (file import)
def _strip(plan: dict) -> dict:
    return {k: v for k, v in plan.items() if not k.startswith("_")}


@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), campaign_id: uuid.UUID | None = Form(default=None), ctx: Ctx = Depends(write),
                         db: Session = Depends(get_db)):
    data = await file.read()
    return _strip(imp.build_plan(db, ctx.workspace_id, file.filename or "file", data, campaign_id))


@router.post("/import/commit")
async def import_commit(file: UploadFile = File(...), campaign_id: uuid.UUID | None = Form(default=None),
                        create_accounts: str = Form(default=""), ctx: Ctx = Depends(write), db: Session = Depends(get_db)):
    """``create_accounts``: comma-separated handles the user explicitly confirmed to register as new KOC accounts."""
    data = await file.read()
    handles = [h for h in create_accounts.split(",") if h.strip()]
    return imp.commit(db, ctx, file.filename or "file", data, campaign_id, handles)


@router.get("/import/history")
def import_history(ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    return imp.history(db, ctx.workspace_id)


# ================================================================== reports
@router.get("/reports/overview")
def report_overview(date_from: str, date_to: str, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _dates(date_from, date_to)
    return rep.overview(db, ctx.workspace_id, a, b)


@router.get("/reports/performance")
def report_performance(group: Literal["koc", "campaign", "agency"] = "koc", date_from: str | None = None, date_to: str | None = None,
                       ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a = b = None
    if date_from or date_to:
        a, b = _dates(date_from, date_to)
    return rep.performance(db, ctx.workspace_id, group, a, b)


@router.get("/budget")
def budget(date_from: str, date_to: str, ctx: Ctx = Depends(read), db: Session = Depends(get_db)):
    a, b = _dates(date_from, date_to)
    return rep.budget_report(db, ctx.workspace_id, a, b)
