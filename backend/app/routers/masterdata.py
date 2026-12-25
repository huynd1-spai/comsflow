"""Master Data: products & SKUs, shops/channels, warehouses & locations, partners, accounts & roles."""
from __future__ import annotations

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from .. import models as m
from ..core.db import get_db
from ..core.deps import Ctx, audit, master_read, master_write
from ..core.deps import role_ctx
from ..services.production_base import drop_grant

router = APIRouter(prefix="/master", tags=["master-data"])
Status = Literal["active", "inactive"]
_CODE = re.compile(r"^[A-Za-z0-9._\-/]{1,60}$")


def _code(v: str) -> str:
    v = (v or "").strip().upper()
    if not _CODE.match(v):
        raise ValueError("Mã chỉ gồm chữ, số và . _ - / (tối đa 60 ký tự).")
    return v


def _commit(db: Session, what: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"{what} bị trùng mã trong workspace.")


def _own(obj, ctx: Ctx, label: str):
    if obj is None or obj.workspace_id != ctx.workspace_id:
        raise HTTPException(404, f"Không tìm thấy {label}.")
    return obj


# ---------------------------------------------------------------- products & SKUs

class SkuIn(BaseModel):
    sku_code: str
    variation: str = ""
    list_price: int | None = Field(default=None, ge=0, le=10**10)
    barcode: str = ""
    status: Status = "active"

    @field_validator("sku_code")
    @classmethod
    def _norm_sku_code(cls, v: str) -> str:
        return _code(v)


class ProductIn(BaseModel):
    code: str
    name: str = Field(min_length=1, max_length=300)
    category: str = ""
    unit: str = "cái"
    status: Status = "active"
    cost_parent_code: str = ""
    note: str = ""
    skus: list[SkuIn] = Field(default_factory=list, max_length=200)

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str) -> str:
        return _code(v)


def _cost_index(db: Session, ws: uuid.UUID) -> tuple[set[str], set[str]]:
    structs = {r.upper() for r in db.scalars(select(m.CostStructure.parent_code).where(m.CostStructure.workspace_id == ws))}
    units = {r.upper() for r in db.scalars(select(m.UnitCost.key).where(m.UnitCost.workspace_id == ws))}
    return structs, units


def _product(p: m.Product, idx: tuple[set[str], set[str]]) -> dict:
    structs, units = idx
    key = (p.cost_parent_code or p.code).upper()
    cost = "structure" if key in structs else "unit" if key in units else "none"
    return {"id": str(p.id), "code": p.code, "name": p.name, "category": p.category, "unit": p.unit, "status": p.status,
            "cost_parent_code": p.cost_parent_code, "note": p.note, "cost_status": cost,
            "skus": [{"id": s.id, "sku_code": s.sku_code, "variation": s.variation, "list_price": s.list_price,
                      "barcode": s.barcode, "status": s.status} for s in p.skus]}


@router.get("/products")
def list_products(q: str | None = None, status: str | None = None, ctx: Ctx = Depends(master_read), db: Session = Depends(get_db)):
    stmt = select(m.Product).where(m.Product.workspace_id == ctx.workspace_id)
    if status:
        stmt = stmt.where(m.Product.status == status)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(m.Product.code.ilike(like) | m.Product.name.ilike(like) | m.Product.category.ilike(like))
    idx = _cost_index(db, ctx.workspace_id)
    return [_product(p, idx) for p in db.scalars(stmt.order_by(m.Product.code).limit(1000))]


def _apply_product(p: m.Product, b: ProductIn) -> None:
    p.code, p.name, p.category, p.unit, p.status, p.note = b.code, b.name, b.category, b.unit, b.status, b.note
    p.cost_parent_code = (b.cost_parent_code or "").strip().upper()
    codes = [s.sku_code for s in b.skus]
    if len(set(codes)) != len(codes):
        raise HTTPException(422, "Mã SKU bị lặp trong cùng sản phẩm.")
    p.skus.clear()
    sess = object_session(p)
    if sess is not None:
        sess.flush()  # delete old children first, otherwise unique keys trip on unchanged codes
    for s in b.skus:
        p.skus.append(m.ProductSku(workspace_id=p.workspace_id, **s.model_dump()))


@router.post("/products", status_code=201)
def create_product(body: ProductIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = m.Product(workspace_id=ctx.workspace_id)
    _apply_product(p, body)
    db.add(p)
    audit(db, ctx, "product.create", "product", body.code)
    _commit(db, "Sản phẩm/SKU")
    return _product(p, _cost_index(db, ctx.workspace_id))


@router.put("/products/{pid}")
def update_product(pid: uuid.UUID, body: ProductIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = _own(db.get(m.Product, pid), ctx, "sản phẩm")
    _apply_product(p, body)
    audit(db, ctx, "product.update", "product", p.id)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Sản phẩm/SKU bị trùng mã trong workspace.")
    _commit(db, "Sản phẩm/SKU")
    return _product(p, _cost_index(db, ctx.workspace_id))


@router.delete("/products/{pid}", status_code=204)
def delete_product(pid: uuid.UUID, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = _own(db.get(m.Product, pid), ctx, "sản phẩm")
    audit(db, ctx, "product.delete", "product", p.code)
    db.delete(p)
    db.commit()


class CodesIn(BaseModel):
    codes: list[str] = Field(min_length=1, max_length=200)


@router.post("/products/from-codes", status_code=201)
def products_from_codes(body: CodesIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    """Create minimal products for codes seen in imported orders but missing in Master Data."""
    have = {c.upper() for c in db.scalars(select(m.Product.code).where(m.Product.workspace_id == ctx.workspace_id))}
    created = []
    for raw in body.codes:
        try:
            code = _code(raw)
        except ValueError:
            continue
        if code in have:
            continue
        db.add(m.Product(workspace_id=ctx.workspace_id, code=code, name=code, cost_parent_code=code))
        have.add(code)
        created.append(code)
    audit(db, ctx, "product.bulk_create", "product", "", {"codes": created})
    db.commit()
    return {"created": created}


# ---------------------------------------------------------------- shops

class ShopIn(BaseModel):
    channel: Literal["tiktok", "shopee", "retail", "wholesale", "internal", "other"]
    code: str
    name: str = Field(min_length=1, max_length=200)
    status: Status = "active"
    note: str = ""

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str) -> str:
        return _code(v)


def _shop(s: m.Shop) -> dict:
    return {"id": s.id, "channel": s.channel, "code": s.code, "name": s.name, "status": s.status, "note": s.note}


@router.get("/shops")
def list_shops(ctx: Ctx = Depends(master_read), db: Session = Depends(get_db)):
    return [_shop(s) for s in db.scalars(select(m.Shop).where(m.Shop.workspace_id == ctx.workspace_id).order_by(m.Shop.channel, m.Shop.code))]


@router.post("/shops", status_code=201)
def create_shop(body: ShopIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    s = m.Shop(workspace_id=ctx.workspace_id, **body.model_dump())
    db.add(s)
    _commit(db, "Shop")
    return _shop(s)


@router.put("/shops/{sid}")
def update_shop(sid: int, body: ShopIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    s = _own(db.get(m.Shop, sid), ctx, "shop")
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    _commit(db, "Shop")
    return _shop(s)


@router.delete("/shops/{sid}", status_code=204)
def delete_shop(sid: int, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    s = _own(db.get(m.Shop, sid), ctx, "shop")
    db.delete(s)
    db.commit()


# ---------------------------------------------------------------- warehouses

class LocationIn(BaseModel):
    code: str
    name: str = ""
    note: str = ""

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str) -> str:
        return _code(v)


class WarehouseIn(BaseModel):
    code: str
    name: str = Field(min_length=1, max_length=200)
    address: str = ""
    status: Status = "active"
    note: str = ""
    locations: list[LocationIn] = Field(default_factory=list, max_length=500)

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str) -> str:
        return _code(v)


def _wh(w: m.Warehouse) -> dict:
    return {"id": w.id, "code": w.code, "name": w.name, "address": w.address, "status": w.status, "note": w.note,
            "locations": [{"id": x.id, "code": x.code, "name": x.name, "note": x.note} for x in w.locations]}


def _apply_wh(w: m.Warehouse, b: WarehouseIn) -> None:
    w.code, w.name, w.address, w.status, w.note = b.code, b.name, b.address, b.status, b.note
    codes = [x.code for x in b.locations]
    if len(set(codes)) != len(codes):
        raise HTTPException(422, "Mã vị trí kho bị lặp.")
    w.locations.clear()
    sess = object_session(w)
    if sess is not None:
        sess.flush()
    for x in b.locations:
        w.locations.append(m.WarehouseLocation(workspace_id=w.workspace_id, **x.model_dump()))


@router.get("/warehouses")
def list_warehouses(ctx: Ctx = Depends(master_read), db: Session = Depends(get_db)):
    return [_wh(w) for w in db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ctx.workspace_id).order_by(m.Warehouse.code))]


@router.post("/warehouses", status_code=201)
def create_warehouse(body: WarehouseIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    w = m.Warehouse(workspace_id=ctx.workspace_id)
    _apply_wh(w, body)
    db.add(w)
    _commit(db, "Kho")
    return _wh(w)


@router.put("/warehouses/{wid}")
def update_warehouse(wid: int, body: WarehouseIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    w = _own(db.get(m.Warehouse, wid), ctx, "kho")
    _apply_wh(w, body)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Kho/vị trí bị trùng mã.")
    _commit(db, "Kho")
    return _wh(w)


@router.delete("/warehouses/{wid}", status_code=204)
def delete_warehouse(wid: int, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    w = _own(db.get(m.Warehouse, wid), ctx, "kho")
    used = db.scalar(select(func.count()).select_from(m.SalesOrder).where(m.SalesOrder.warehouse_id == wid))
    if used:
        raise HTTPException(409, f"Kho đang gắn với {used} đơn hàng. Hãy chuyển trạng thái sang Ngừng dùng thay vì xóa.")
    db.delete(w)
    db.commit()


# ---------------------------------------------------------------- partners

class PartnerIn(BaseModel):
    type: Literal["koc", "agency", "supplier", "carrier", "customer"]
    code: str
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=255)
    tax_code: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=400)
    status: Status = "active"
    note: str = ""
    extra: dict = Field(default_factory=dict)

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str) -> str:
        return _code(v)


def _partner(p: m.Partner) -> dict:
    return {"id": str(p.id), "type": p.type, "code": p.code, "name": p.name, "phone": p.phone, "email": p.email,
            "tax_code": p.tax_code, "address": p.address, "status": p.status, "note": p.note, "extra": p.extra}


@router.get("/partners")
def list_partners(type: str | None = None, q: str | None = None, ctx: Ctx = Depends(master_read), db: Session = Depends(get_db)):
    stmt = select(m.Partner).where(m.Partner.workspace_id == ctx.workspace_id)
    if type:
        stmt = stmt.where(m.Partner.type == type)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(m.Partner.code.ilike(like) | m.Partner.name.ilike(like) | m.Partner.phone.ilike(like))
    return [_partner(p) for p in db.scalars(stmt.order_by(m.Partner.type, m.Partner.code).limit(1000))]


@router.post("/partners", status_code=201)
def create_partner(body: PartnerIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = m.Partner(workspace_id=ctx.workspace_id, **body.model_dump())
    db.add(p)
    audit(db, ctx, "partner.create", "partner", body.code)
    _commit(db, "Đối tác")
    return _partner(p)


@router.put("/partners/{pid}")
def update_partner(pid: uuid.UUID, body: PartnerIn, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = _own(db.get(m.Partner, pid), ctx, "đối tác")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit(db, ctx, "partner.update", "partner", p.id)
    _commit(db, "Đối tác")
    return _partner(p)


@router.delete("/partners/{pid}", status_code=204)
def delete_partner(pid: uuid.UUID, ctx: Ctx = Depends(master_write), db: Session = Depends(get_db)):
    p = _own(db.get(m.Partner, pid), ctx, "đối tác")
    used = db.scalar(select(func.count()).select_from(m.SalesOrder).where(m.SalesOrder.partner_id == pid))
    if used:
        raise HTTPException(409, f"Đối tác đang gắn với {used} đơn hàng. Hãy chuyển sang Ngừng dùng thay vì xóa.")
    audit(db, ctx, "partner.delete", "partner", p.code)
    db.delete(p)
    db.commit()


# ---------------------------------------------------------------- accounts & roles

def _members(db: Session, ws: uuid.UUID) -> list[dict]:
    rows = db.execute(select(m.User, m.Member).join(m.Member, m.Member.user_id == m.User.id)
                      .where(m.Member.workspace_id == ws).order_by(m.Member.joined_at)).all()
    return [{"user_id": str(u.id), "email": u.email, "full_name": u.full_name, "role": mem.role, "is_active": u.is_active,
             "can": {"finance": mem.role in m.FINANCE_ROLES, "master_write": mem.role in m.MASTER_WRITE_ROLES,
                     "orders_read": mem.role in m.ORDERS_READ_ROLES, "orders_write": mem.role in m.ORDERS_WRITE_ROLES,
                     "modules": m.module_can(mem.role)}}
            for u, mem in rows]


@router.get("/members")
def list_members(ctx: Ctx = Depends(master_read), db: Session = Depends(get_db)):
    return {"members": _members(db, ctx.workspace_id), "roles": list(m.ROLES),
            "matrix": {"owner": "Toàn quyền", "admin": "Toàn quyền (kể cả Tài chính)", "manager": "Sửa Master Data & Đơn hàng",
                       "accountant": "Xem Master Data, Đơn hàng, Marketing, BI", "warehouse": "Vận hành Kho vận, Hàng hoàn; xem Sản xuất", "viewer": "Chỉ xem Master Data"}}


class RoleIn(BaseModel):
    role: Literal["owner", "admin", "manager", "accountant", "warehouse", "viewer"]


@router.put("/members/{user_id}")
def set_role(user_id: uuid.UUID, body: RoleIn, ctx: Ctx = Depends(role_ctx("owner", "admin")), db: Session = Depends(get_db)):
    mem = db.get(m.Member, (ctx.workspace_id, user_id))
    if not mem:
        raise HTTPException(404, "Không tìm thấy thành viên.")
    if (mem.role == "owner" or body.role == "owner") and ctx.role != "owner":
        raise HTTPException(403, "Chỉ Owner được thay đổi vai trò Owner.")
    if mem.role == "owner" and body.role != "owner":
        owners = db.scalar(select(func.count()).select_from(m.Member).where(m.Member.workspace_id == ctx.workspace_id, m.Member.role == "owner"))
        if owners <= 1:
            raise HTTPException(409, "Workspace phải còn ít nhất một Owner.")
    if mem.role != body.role:
        drop_grant(db, ctx.workspace_id, user_id)
    mem.role = body.role
    audit(db, ctx, "member.role", "member", user_id, {"role": body.role})
    db.commit()
    return {"members": _members(db, ctx.workspace_id)}


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, ctx: Ctx = Depends(role_ctx("owner", "admin")), db: Session = Depends(get_db)):
    mem = db.get(m.Member, (ctx.workspace_id, user_id))
    if not mem:
        raise HTTPException(404, "Không tìm thấy thành viên.")
    if mem.role == "owner":
        raise HTTPException(409, "Không thể gỡ Owner. Hãy chuyển vai trò trước.")
    if user_id == ctx.user.id:
        raise HTTPException(409, "Không thể tự gỡ chính mình.")
    audit(db, ctx, "member.remove", "member", user_id)
    drop_grant(db, ctx.workspace_id, user_id)
    db.delete(mem)
    db.commit()
