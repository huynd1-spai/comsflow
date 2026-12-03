"""Work of the team's returns app (V25) inside the ERP returns module. Mounted under /api/returns/v25.

    GET  /overview                          header strip counters
    GET  /cases                             delivery hub list (+ counts per delivery status)
    GET  /cases/{id}                        one case: extras, hub flags, refund block, audit trail
    PUT  /cases/{id}/delivery               delivery reconciliation update (revision checked)
    POST /cases/{id}/redelivery             confirm / reopen "phát lại hàng thành công"
    PUT  /cases/{id}/refund-classification  refund-only classification (idempotent by operation_id)
    GET  /refund/summary                    counts by group
    GET/POST /contacts, PUT /contacts/{id}  delivery contact book
    GET/POST /denominators, PUT/DELETE /denominators/{id}
    GET  /report                            V25 report (three units, ratio only with a matching denominator)

Any member with returns access reads and works; personal data (customer name, phones, buyer username) is masked for every
role except owner / admin / manager (``services/returns_v25_access.py``)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx, module_ctx, role_ctx
from ..services import returns as svc
from ..services import returns_v25_delivery as delivery
from ..services import returns_v25_refund as refund
from ..services import returns_v25_report as report

router = APIRouter(prefix="/returns/v25", tags=["returns-v25"])
read_ctx = module_ctx("returns")
write_ctx = module_ctx("returns", write=True)
sales_ctx = role_ctx("owner", "admin", "manager", "accountant", "warehouse")  # who may type the manual sales totals
manager_ctx = role_ctx("owner", "admin", "manager")


@router.get("/overview")
def overview(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    svc.ensure_defaults(db, ctx.workspace_id)
    return report.overview(db, ctx)


# ============================================================ delivery hub

@router.get("/cases")
def list_cases(delivery_status: str = "", carrier: str = "", q: str = "", followup: str = "", stage: str = "", channel: str = "",
               include_all: bool = False, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
               ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return delivery.list_hub(db, ctx, delivery_status=delivery_status, carrier=carrier, q=q, followup=followup, stage=stage, channel=channel,
                             include_all=include_all, page=page, page_size=page_size)


@router.get("/cases/{case_id}")
def get_case(case_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return delivery.case_detail(db, ctx, case_id)


class DeliveryIn(BaseModel):
    revision: int = Field(ge=0)
    status: str = Field(max_length=100)
    contact_id: str | None = Field(default=None, max_length=100)
    carrier: str | None = Field(default=None, max_length=100)
    courier_name: str | None = Field(default=None, max_length=200)
    courier_phone: str | None = Field(default=None, max_length=40)
    branch_name: str | None = Field(default=None, max_length=200)
    branch_phone: str | None = Field(default=None, max_length=40)
    refresh_contact: bool = False
    followup_at: str | None = None
    claim_no: str | None = Field(default=None, max_length=120)
    evidence_url: str | None = Field(default=None, max_length=2000)
    note: str | None = Field(default=None, max_length=5000)
    reported: bool | None = None
    reported_at: str | None = None
    return_tracking: str | None = Field(default=None, max_length=200)
    redelivery_confirmed: bool | None = None
    redelivery_delivered_at: str | None = None
    redelivery_date_changed: bool | None = None
    reopen_redelivery: bool | None = None


@router.put("/cases/{case_id}/delivery")
def update_delivery(case_id: uuid.UUID, body: DeliveryIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return delivery.update_delivery(db, ctx, case_id, body.model_dump(), set(body.model_fields_set))


class RedeliveryIn(BaseModel):
    action: str = Field(pattern="^(confirm|reopen)$")
    revision: int | None = Field(default=None, ge=0)
    delivered_at: str | None = None
    date_changed: bool | None = None
    note: str = Field(default="", max_length=5000)
    status: str | None = Field(default=None, max_length=100)  # reopen: the status the case goes back to


@router.post("/cases/{case_id}/redelivery")
def redelivery(case_id: uuid.UUID, body: RedeliveryIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return delivery.redelivery_action(db, ctx, case_id, body.model_dump(exclude_none=True))


# ============================================================ refund-only classification

class RefundIn(BaseModel):
    revision: int = Field(ge=0)
    operation_id: str = Field(max_length=64)
    group: str | None = Field(default=None, max_length=20)          # refund_only | sample | source
    manual_reason: str | None = Field(default=None, max_length=20)  # missing_items | wrong_items | other
    custom_reason: str | None = Field(default=None, max_length=1000)  # text (3-1000 chars) when manual_reason is "other"
    check_status: str | None = Field(default=None, max_length=30)   # platform_rejected | platform_approved | pending_review


@router.put("/cases/{case_id}/refund-classification")
def refund_classification(case_id: uuid.UUID, body: RefundIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return refund.classify(db, ctx, case_id, body.model_dump())


@router.get("/refund/summary")
def refund_summary(date_from: str = Query(alias="from"), date_to: str = Query(alias="to"), channel: str = "all",
                   ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return report.refund_summary(db, ctx, date_from, date_to, channel)


# ============================================================ contact book

class ContactIn(BaseModel):
    carrier: str = Field(max_length=100)
    courier_name: str = Field(max_length=200)
    courier_phone: str = Field(default="", max_length=40)
    branch_name: str = Field(default="", max_length=200)
    branch_phone: str = Field(default="", max_length=40)
    contact_note: str = Field(default="", max_length=2000)
    active: bool = True


class ContactPatch(BaseModel):
    revision: int = Field(ge=0)
    carrier: str | None = Field(default=None, max_length=100)
    courier_name: str | None = Field(default=None, max_length=200)
    courier_phone: str | None = Field(default=None, max_length=40)
    branch_name: str | None = Field(default=None, max_length=200)
    branch_phone: str | None = Field(default=None, max_length=40)
    contact_note: str | None = Field(default=None, max_length=2000)
    active: bool | None = None


@router.get("/contacts")
def contacts(active: bool | None = None, carrier: str = "", q: str = "", ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return delivery.contact_list(db, ctx, active=active, carrier=carrier, q=q)


@router.post("/contacts", status_code=201)
def create_contact(body: ContactIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return delivery.contact_create(db, ctx, body.model_dump())


@router.put("/contacts/{contact_id}")
def update_contact(contact_id: str, body: ContactPatch, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    return delivery.contact_update(db, ctx, contact_id, body.model_dump(exclude_unset=True))


# ============================================================ denominators and report

class DenominatorIn(BaseModel):
    from_: str = Field(alias="from")
    to: str
    channel: str = "tiktok"
    customer_key: str = Field(default="", max_length=300)
    total_orders: int
    note: str = Field(default="", max_length=1000)
    revision: int = 0
    model_config = {"populate_by_name": True}


class DenominatorPatch(BaseModel):
    revision: int = Field(ge=0)
    total_orders: int | None = None
    note: str | None = Field(default=None, max_length=1000)


@router.get("/denominators")
def denominators(date_from: str = Query("", alias="from"), date_to: str = Query("", alias="to"), channel: str = "",
                 ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return report.list_denominators(db, ctx, a=date_from, b=date_to, channel=channel)


@router.post("/denominators", status_code=201)
def create_denominator(body: DenominatorIn, ctx: Ctx = Depends(sales_ctx), db: Session = Depends(get_db)):
    data = body.model_dump()
    data["from"] = data.pop("from_")
    return report.denominator_create(db, ctx, data)


@router.put("/denominators/{denominator_id}")
def update_denominator(denominator_id: uuid.UUID, body: DenominatorPatch, ctx: Ctx = Depends(sales_ctx), db: Session = Depends(get_db)):
    return report.denominator_update(db, ctx, denominator_id, body.model_dump(exclude_unset=True))


@router.delete("/denominators/{denominator_id}")
def delete_denominator(denominator_id: uuid.UUID, revision: int = Query(ge=0), ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    return report.denominator_delete(db, ctx, denominator_id, revision)


@router.get("/report")
def v25_report(date_from: str = Query(alias="from"), date_to: str = Query(alias="to"), channel: str = "all", source: str = "all", sku: str = "",
               carrier: str = "", ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return report.build_report(db, ctx, date_from, date_to, channel=channel, source=source, sku=sku, carrier=carrier)
