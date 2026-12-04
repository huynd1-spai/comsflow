"""Xử lý hậu mãi (phiếu hoàn tiền cho khách) of the team's V25 returns app. Mounted under /api/returns/v25/aftercare.

    GET    /data                    list + KPI cards + filter choices (filters: search, category, reason, status, product, bank, assigned,
                                    date_from, date_to (Vietnam days, end day included), min_amount, max_amount, page, page_size)
    GET    /duplicates              other open tickets of the same order id
    GET    /tickets/{id}            one ticket (full bank account for owner / admin / manager)
    POST   /tickets                 create; idempotent by ``request_key`` (a replay returns the first ticket, 200 instead of 201)
    PUT    /tickets/{id}            update; ``revision`` must match (409 REVISION_CONFLICT otherwise)
    GET    /tickets/{id}/history    append-only history, newest first
    GET    /config                  categories and reasons (with how many tickets use each)
    POST   /config/items            add a category / reason                      (owner / admin / manager)
    PUT    /config/items/{id}       rename / reorder / restore (revision checked)  (owner / admin / manager)
    DELETE /config/items/{id}       delete when unused, else retire (active = false) (owner / admin / manager)
    GET    /export.csv              every ticket of the filter with the full account number (owner / admin / manager)

Any member with returns write access creates and edits tickets; personal data (customer, phone, bank, notes) is masked for every role
except owner / admin / manager (``services/returns_v25_access.py``) and cannot be searched or filtered by those roles."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.deps import Ctx, module_ctx, role_ctx
from ..services import returns_v25_aftercare as svc

router = APIRouter(prefix="/returns/v25/aftercare", tags=["returns-v25-aftercare"])
read_ctx = module_ctx("returns")
write_ctx = module_ctx("returns", write=True)
manager_ctx = role_ctx("owner", "admin", "manager")


class Filters:
    """The list filters, shared by the list and the CSV export."""

    def __init__(self, search: str = Query("", max_length=200), category: str = "", reason: str = "", status: str = "", product: str = "",
                 bank: str = "", assigned: str = "", date_from: str = "", date_to: str = "", min_amount: int | None = Query(None, ge=0),
                 max_amount: int | None = Query(None, ge=0)):
        self.values = {"search": search, "category": category, "reason": reason, "status": status, "product": product, "bank": bank,
                       "assigned": assigned, "date_from": date_from, "date_to": date_to, "min_amount": min_amount, "max_amount": max_amount}


@router.get("/data")
def data(f: Filters = Depends(), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), ctx: Ctx = Depends(read_ctx),
         db: Session = Depends(get_db)):
    return svc.data(db, ctx, f.values, page, page_size)


@router.get("/duplicates")
def duplicates(order_id: str = Query("", max_length=100), exclude_id: uuid.UUID | None = None, ctx: Ctx = Depends(read_ctx),
               db: Session = Depends(get_db)):
    return svc.duplicates(db, ctx, order_id, exclude_id)


class TicketIn(BaseModel):
    """Values are validated by the service (Vietnamese messages, V25 rules), so every field is accepted as-is here."""
    model_config = ConfigDict(extra="ignore")
    request_key: str | None = Field(default=None, max_length=64)  # new tickets: a uuid made when the form opens
    revision: int | None = Field(default=None, ge=0)              # updates: the revision the form was loaded with
    order_id: Any = None
    customer_name: Any = None
    customer_phone: Any = None
    product_code: Any = None
    product_name: Any = None
    quantity: Any = None
    refund_amount: Any = None
    category_id: Any = None
    reason_id: Any = None
    status: Any = None
    bank_name: Any = None
    bank_account: Any = None
    account_holder: Any = None
    assigned_to_name: Any = None
    payment_reference: Any = None
    notes: Any = None


def _fields(body: TicketIn) -> tuple[dict, set[str]]:
    return {k: getattr(body, k) for k in svc.EDITABLE}, {k for k in body.model_fields_set if k in svc.EDITABLE}


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return svc.ticket_detail(db, ctx, ticket_id)


@router.post("/tickets", status_code=201)
def create_ticket(body: TicketIn, response: Response, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    fields, provided = _fields(body)
    ticket, _created, replay = svc.save_ticket(db, ctx, None, fields, provided, body.request_key, None)
    if replay:
        response.status_code = 200
    return {"ticket": ticket, "already_created": replay}


@router.put("/tickets/{ticket_id}")
def update_ticket(ticket_id: uuid.UUID, body: TicketIn, ctx: Ctx = Depends(write_ctx), db: Session = Depends(get_db)):
    fields, provided = _fields(body)
    ticket, _created, _replay = svc.save_ticket(db, ctx, ticket_id, fields, provided, None, body.revision)
    return {"ticket": ticket, "already_created": False}


@router.get("/tickets/{ticket_id}/history")
def ticket_history(ticket_id: uuid.UUID, ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return svc.history(db, ctx, ticket_id)


@router.get("/config")
def get_config(ctx: Ctx = Depends(read_ctx), db: Session = Depends(get_db)):
    return svc.config_list(db, ctx)


class ConfigIn(BaseModel):
    kind: str = Field(max_length=20)
    name: Any = None
    sort_order: Any = None


class ConfigPatch(BaseModel):
    revision: int = Field(ge=0)
    name: Any = None
    sort_order: Any = None
    restore: bool = False


@router.post("/config/items", status_code=201)
def create_config(body: ConfigIn, ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    return svc.config_create(db, ctx, body.model_dump())


@router.put("/config/items/{config_id}")
def update_config(config_id: str, body: ConfigPatch, ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    return svc.config_update(db, ctx, config_id, body.model_dump())


@router.delete("/config/items/{config_id}")
def delete_config(config_id: str, revision: int = Query(ge=0), ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    return svc.config_delete(db, ctx, config_id, revision)


@router.get("/export.csv")
def export_csv(f: Filters = Depends(), ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    text, _rows = svc.export_csv(db, ctx, f.values)
    name = f"COMSFLOW-Hau-mai-{datetime.now(svc.VN):%Y-%m-%d}.csv"
    return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
