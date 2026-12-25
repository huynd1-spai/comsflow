"""Production module, planning side (DB glue): policy, SKU catalogue (code x colour x size), forecast, preview staging,
reconciliation of incoming quantities and the overview numbers. Rules live in engines/production*.py."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..models_production import (OrderLine, Order, PlanningPolicy, Preview, ProductPhoto, ReceiptLine, Variant, VariantSnapshot)
from ..models_production_quality import FormulaVersion

PREVIEW_MINUTES: dict[str, int] = {"inbound": 15, "stock": 15, "incoming-allocation": 15, "incoming-json": 30}
SALES_SOURCE_NOTE = ("Số bán dùng cho dự kiến sản xuất lấy từ file xuất đơn hàng theo SKU của TikTok Shop đã nhập ở trang Phân tích bán hàng, "
                     "hoặc đồng bộ từ các shop được bật “Tính số bán” (chưa tính Shopee, bán lẻ, đơn sỉ).")


# ---------------------------------------------------------------- helpers

def bad(message: str, errors: list[str] | None = None, code: int = 422):
    raise HTTPException(code, {"message": message, "errors": errors or []})


def conflict(message: str, current: dict | None = None):
    detail: dict[str, Any] = {"message": message}
    if current is not None:
        detail["current"] = json.loads(json.dumps(current, default=str))
    raise HTTPException(409, detail)


def user_name(ctx: Ctx) -> str:
    return ctx.user.full_name or ctx.user.email


def digest(value: Any) -> str:
    if not isinstance(value, (bytes, str)):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def lock(db: Session, key: str) -> None:
    """Transaction-scoped advisory lock."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": key})


def locked_orders_key(ctx: Ctx) -> str:
    return f"prd-catalog:{ctx.workspace_id}"


# ---------------------------------------------------------------- previews

def create_preview(db: Session, ctx: Ctx, kind: str, body: dict) -> Preview:
    p = Preview(workspace_id=ctx.workspace_id, user_id=ctx.user.id, kind=kind, status="pending", body=body)
    db.add(p)
    db.flush()
    db.refresh(p)
    return p


def load_preview(db: Session, ctx: Ctx, preview_id: uuid.UUID, kind: str) -> Preview:
    p = db.scalar(select(Preview).where(Preview.id == preview_id, Preview.workspace_id == ctx.workspace_id, Preview.user_id == ctx.user.id,
                                        Preview.kind == kind).with_for_update().execution_options(populate_existing=True))
    if p is None:
        raise HTTPException(404, "Không tìm thấy bản xem trước của bạn.")
    return p


def check_fresh(p: Preview, message: str) -> None:
    minutes = PREVIEW_MINUTES.get(p.kind)
    if minutes and datetime.now(timezone.utc) - p.created_at > timedelta(minutes=minutes):
        conflict(message)


def finish_preview(p: Preview, result: dict) -> None:
    p.status = "done"
    p.body = {**p.body, "result": result}


# ---------------------------------------------------------------- planning policy

def get_policy(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    """The latest formula version; before one is saved, the earlier single policy row (or the defaults)."""
    latest = db.scalar(select(FormulaVersion).where(FormulaVersion.workspace_id == ws).order_by(FormulaVersion.version.desc()).limit(1))
    row = latest or db.get(PlanningPolicy, ws)
    return {**eng.DEFAULT_POLICY, **eng.FORMULA_EXTRAS, **(row.body if row else {}), "version": row.version if row else 0}


def policy_body(p: dict) -> dict:
    return {k: p[k] for k in (*eng.DEFAULT_POLICY, *eng.FORMULA_EXTRAS)}


def save_policy(db: Session, ctx: Ctx, body: dict, version: int) -> dict:
    """Every save is a new, kept version (settings left out keep their current value)."""
    current = get_policy(db, ctx.workspace_id)
    body = {**policy_body(current), **{k: v for k, v in body.items() if v is not None}}
    errs = eng.policy_errors(body)
    if errs:
        bad("Chính sách tồn không hợp lệ.", errs)
    lock(db, f"prd-policy:{ctx.workspace_id}")
    before = get_policy(db, ctx.workspace_id)
    if version != before["version"]:
        conflict("Chính sách đã được người khác thay đổi. Hãy tải lại.", before)
    db.add(FormulaVersion(workspace_id=ctx.workspace_id, version=before["version"] + 1, body=policy_body(body), user_id=ctx.user.id,
                          user_name=user_name(ctx)))
    db.flush()
    audit(db, ctx, "production.policy", "production_policy", ctx.workspace_id, {"before": policy_body(before), "after": policy_body(body)})
    return get_policy(db, ctx.workspace_id)


# ---------------------------------------------------------------- suppliers (Master Data partners of type "supplier")

def suppliers(db: Session, ws: uuid.UUID) -> list[m.Partner]:
    return list(db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "supplier").order_by(m.Partner.name)))


def resolve_supplier(db: Session, ctx: Ctx, name: str) -> m.Partner:
    """The team types the workshop name freely: reuse the supplier partner with that name, else create it."""
    name = name.strip()
    lock(db, f"prd-supplier:{ctx.workspace_id}")
    found = next((p for p in suppliers(db, ctx.workspace_id) if p.name.strip().casefold() == name.casefold()), None)
    if found:
        return found
    taken = {c.upper() for c in db.scalars(select(m.Partner.code).where(m.Partner.workspace_id == ctx.workspace_id))}
    n = 1
    while f"XUONG-{n:03d}" in taken:
        n += 1
    partner = m.Partner(workspace_id=ctx.workspace_id, type="supplier", code=f"XUONG-{n:03d}", name=name[:200],
                        note="Tạo nhanh từ lệnh sản xuất")
    db.add(partner)
    db.flush()
    audit(db, ctx, "production.supplier_create", "partner", partner.id, {"name": partner.name, "code": partner.code})
    return partner


# ---------------------------------------------------------------- SKU catalogue

def variant_dict(v: Variant) -> dict[str, Any]:
    return {"id": v.id, "product_code": v.product_code, "name": v.name, "color": v.color, "size": v.size, "health": v.health,
            "day1": v.day1, "day2": v.day2, "abnormal": v.abnormal, "manual_rate": v.manual_rate, "pilot_qty": v.pilot_qty,
            "stock": v.stock, "inbound": v.inbound, "inventory_source": v.inventory_source,
            "inventory_date": v.inventory_date.isoformat() if v.inventory_date else None, "sales_source": v.sales_source,
            "version": v.version}


def forecast_input(v: Variant) -> dict[str, Any]:
    return {"size": v.size, "health": v.health, "day1": v.day1, "day2": v.day2, "abnormal": v.abnormal, "manual_rate": v.manual_rate,
            "stock": v.stock, "inbound": v.inbound, "pilot_qty": v.pilot_qty}


def list_variants(db: Session, ws: uuid.UUID) -> list[Variant]:
    rows = list(db.scalars(select(Variant).where(Variant.workspace_id == ws)))
    rows.sort(key=lambda v: (v.product_code, v.color_key, eng.SIZES.index(v.size) if v.size in eng.SIZES else 9))
    return rows


def variant_map(db: Session, ws: uuid.UUID) -> dict[tuple[str, str, str], Variant]:
    return {(v.product_code, v.color_key, v.size): v for v in db.scalars(select(Variant).where(Variant.workspace_id == ws))}


def get_variant(db: Session, ws: uuid.UUID, vid: int, for_update: bool = False) -> Variant:
    q = select(Variant).where(Variant.id == vid, Variant.workspace_id == ws)
    v = db.scalar(q.with_for_update().execution_options(populate_existing=True) if for_update else q)
    if v is None:
        raise HTTPException(404, "Không tìm thấy SKU.")
    return v


def snapshot(db: Session, ctx: Ctx, v: Variant, source: str) -> None:
    db.add(VariantSnapshot(workspace_id=ctx.workspace_id, variant_id=v.id, stock=v.stock, inbound=v.inbound, source=source[:300],
                           user_id=ctx.user.id))


def ensure_product(db: Session, ctx: Ctx, code: str, name: str = "") -> None:
    """A code first seen in production also becomes a Master Data product (existing products are never changed)."""
    if len(code) > 60:  # Master Data codes are limited to 60 characters
        return
    if db.scalar(select(m.Product.id).where(m.Product.workspace_id == ctx.workspace_id, func.upper(m.Product.code) == code)):
        return
    db.add(m.Product(workspace_id=ctx.workspace_id, code=code, name=(name or code)[:300], note="Tạo từ phân hệ Sản xuất"))
    db.flush()


def clean_identity(code: str, color: str, size: str) -> tuple[str, str, str]:
    code, color, size = eng.code_of(code), eng.nfc(color).strip(), (size or "").strip().upper()
    errs = []
    if not 1 <= len(code) <= 90:
        errs.append("Mã sản phẩm dài từ 1 đến 90 ký tự.")
    if not 1 <= len(color) <= 200:
        errs.append("Màu dài từ 1 đến 200 ký tự.")
    if size not in eng.SIZES:
        errs.append(f"Size '{size or '(trống)'}' không dùng: chỉ nhận S, M, L, XL.")
    if errs:
        bad("SKU không hợp lệ.", errs)
    return code, color, size


def create_variant(db: Session, ctx: Ctx, code: str, color: str, size: str, name: str = "", **fields: Any) -> Variant:
    code, color, size = clean_identity(code, color, size)
    siblings = list(db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.product_code == code)))
    same_color = next((s for s in siblings if s.color_key == eng.color_key(color)), None)
    if any(s.color_key == eng.color_key(color) and s.size == size for s in siblings):
        conflict(f"SKU {code} / {color} / {size} đã có.")
    ensure_product(db, ctx, code, name)
    v = Variant(workspace_id=ctx.workspace_id, product_code=code, color=same_color.color if same_color else color,
                color_key=eng.color_key(color), size=size, name=(name or (siblings[0].name if siblings else ""))[:300])
    v.health, v.day1, v.day2, v.abnormal, v.abnormal_by_sync, v.manual_rate = eng.STAGES[0], 0, 0, False, False, 0
    v.pilot_qty, v.stock, v.inbound, v.version = 0, None, 0, 1
    v.inventory_source, v.sales_source, v.inventory_date = "Nhập thủ công", "Nhập thủ công", None
    for k, value in fields.items():
        setattr(v, k, value)
    db.add(v)
    db.flush()
    snapshot(db, ctx, v, v.inventory_source)
    audit(db, ctx, "production.sku_create", "production_sku", v.id, variant_dict(v))
    return v


PLAN_FIELDS = ("name", "health", "day1", "day2", "abnormal", "manual_rate", "pilot_qty", "stock", "inbound", "inventory_source")
IDENTITY_FIELDS = ("product_code", "color", "size")


def variant_field_errors(patch: dict[str, Any]) -> list[str]:
    errs = []
    if "health" in patch and patch["health"] not in eng.STAGES:
        errs.append("Vòng đời không hợp lệ.")
    for k, label in (("day1", "Bán ngày 1"), ("day2", "Bán ngày 2"), ("manual_rate", "TB chuẩn nhập tay")):
        if k in patch and (patch[k] is None or not 0 <= patch[k] <= eng.MAX_AMOUNT):
            errs.append(f"{label} phải từ 0 đến 1 tỷ.")
    for k, label, hi in (("stock", "Tồn thực tế", eng.MAX_AMOUNT), ("inbound", "Hàng đang về", eng.MAX_AMOUNT),
                         ("pilot_qty", "SL test", 100_000)):
        if k not in patch or (k == "stock" and patch[k] is None):
            continue
        v = patch[k]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
            errs.append(f"{label} phải là số nguyên từ 0 đến {hi}.")
    for k in ("name", "inventory_source"):
        if k in patch and (patch[k] is None or len(patch[k]) > 300):
            errs.append("Tên / nguồn tồn tối đa 300 ký tự.")
    if "abnormal" in patch and not isinstance(patch["abnormal"], bool):
        errs.append("Cờ ngày bất thường không hợp lệ.")
    return errs


def update_variant(db: Session, ctx: Ctx, vid: int, version: int, patch: dict[str, Any]) -> Variant:
    v = get_variant(db, ctx.workspace_id, vid, for_update=True)
    if version != v.version:
        conflict("SKU đã được người khác thay đổi. Hãy tải lại.", variant_dict(v))
    errs = variant_field_errors(patch)
    if errs:
        bad("Dữ liệu SKU không hợp lệ.", errs)
    before = variant_dict(v)
    if any(k in patch for k in IDENTITY_FIELDS):
        code, color, size = clean_identity(patch.get("product_code", v.product_code), patch.get("color", v.color), patch.get("size", v.size))
        if (code, color, size) != (v.product_code, v.color, v.size):
            if variant_is_used(db, v.id):
                conflict("SKU đã được dùng trong lệnh; hãy tạo SKU mới thay vì đổi mã, màu hoặc size.")
            other = db.scalar(select(Variant.id).where(Variant.workspace_id == ctx.workspace_id, Variant.product_code == code,
                                                       Variant.color_key == eng.color_key(color), Variant.size == size, Variant.id != v.id))
            if other:
                conflict(f"SKU {code} / {color} / {size} đã có.")
            ensure_product(db, ctx, code, v.name)
            v.product_code, v.color, v.color_key, v.size = code, color, eng.color_key(color), size
    changed = {k: patch[k] for k in PLAN_FIELDS if k in patch and patch[k] != getattr(v, k)}
    if "abnormal" in changed or "manual_rate" in changed:
        v.abnormal_by_sync = False  # from now on this is the person's own choice
    if "stock" in changed:
        v.inventory_date = eng.vn_today()
        changed.setdefault("inventory_source", "Nhập thủ công")
    for k, value in changed.items():
        setattr(v, k, value)
    after = variant_dict(v)
    if after == before:
        return v
    v.version += 1
    db.flush()
    if "stock" in changed or "inbound" in changed:
        snapshot(db, ctx, v, v.inventory_source)
    audit(db, ctx, "production.sku_update", "production_sku", v.id, {"before": before, "after": variant_dict(v)})
    return v


def variant_is_used(db: Session, vid: int) -> bool:
    """Used by an order line or by any receipt (also voided ones): its identity is part of history."""
    return bool(db.scalar(select(OrderLine.id).where(OrderLine.variant_id == vid).limit(1))
                or db.scalar(select(ReceiptLine.id).where(ReceiptLine.variant_id == vid).limit(1)))


def delete_variant(db: Session, ctx: Ctx, vid: int, version: int) -> None:
    v = get_variant(db, ctx.workspace_id, vid, for_update=True)
    if version != v.version:
        conflict("SKU đã được người khác thay đổi. Hãy tải lại.", variant_dict(v))
    if variant_is_used(db, vid):
        conflict("SKU đã dùng trong lệnh nên không xóa được.")
    audit(db, ctx, "production.sku_delete", "production_sku", vid, variant_dict(v))
    db.delete(v)


def bulk_stage(db: Session, ctx: Ctx, code: str, health: str) -> int:
    if health not in eng.STAGES:
        bad("Vòng đời không hợp lệ.")
    rows = list(db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.product_code == eng.code_of(code))
                           .order_by(Variant.id).with_for_update().execution_options(populate_existing=True)))
    if not rows:
        raise HTTPException(404, "Mã sản phẩm này chưa có SKU.")
    changed = [v for v in rows if v.health != health]
    for v in changed:
        v.health, v.version = health, v.version + 1
    audit(db, ctx, "production.bulk_stage", "production_sku", eng.code_of(code), {"health": health, "changed": len(changed)})
    return len(changed)


def add_catalogue(db: Session, ctx: Ctx, code: str, name: str, colors: list[str], sizes: list[str], goods_type: str | None,
                  mode: str) -> dict:
    """mode "new": a new code with colours x sizes; "append": add the missing SKUs of an existing code (old ones untouched)."""
    code = eng.code_of(code)
    lock(db, f"prd-catalog:{ctx.workspace_id}")
    unique_colors = list({eng.color_key(c): eng.nfc(c).strip() for c in colors if c.strip()}.values())
    if not unique_colors or len(unique_colors) > 100 or not sizes:
        bad("Cần ít nhất một màu (tối đa 100) và một size.")
    if any(s not in eng.SIZES for s in sizes):
        bad("Chỉ nhận size S, M, L, XL.")
    if goods_type is not None and goods_type not in eng.GOODS_TYPES:
        bad("Loại hàng không hợp lệ.")
    existing = {(v.color_key, v.size) for v in db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id,
                                                                                  Variant.product_code == code))}
    if mode == "new" and existing:
        conflict("Mã sản phẩm đã có. Dùng 'Thêm SKU con' trên mã đó để bổ sung màu/size.")
    if mode == "append" and not existing:
        raise HTTPException(404, "Không tìm thấy mã sản phẩm để thêm SKU.")
    created, skipped = [], 0
    for color in unique_colors:
        for size in (s for s in eng.SIZES if s in sizes):
            if (eng.color_key(color), size) in existing:
                skipped += 1
                continue
            created.append(create_variant(db, ctx, code, color, size, name=name).id)
    if mode == "new" and goods_type:
        photo = db.scalar(select(ProductPhoto).where(ProductPhoto.workspace_id == ctx.workspace_id, ProductPhoto.product_code == code,
                                                     ProductPhoto.color_key == ""))
        if photo is None:
            db.add(ProductPhoto(workspace_id=ctx.workspace_id, product_code=code, color_key="", goods_type=goods_type,
                                updated_by=ctx.user.id))
    return {"product_code": code, "created": len(created), "skipped": skipped, "ids": created}


# ---------------------------------------------------------------- product photos / default goods type (read side)

def photo_rows(db: Session, ws: uuid.UUID) -> dict[tuple[str, str], ProductPhoto]:
    return {(p.product_code, p.color_key): p for p in db.scalars(select(ProductPhoto).where(ProductPhoto.workspace_id == ws))}


def photo_url(p: ProductPhoto | None) -> str | None:
    if p is None or not p.image_hash:
        return None
    return f"/production/photos?product_code={quote(p.product_code)}&color={quote(p.color_key)}&v={p.image_hash[:16]}"


def photo_for(photos: dict[tuple[str, str], ProductPhoto], code: str, color: str) -> tuple[str | None, str]:
    """The colour's own photo, else the product's shared photo (labelled as such)."""
    own = photo_url(photos.get((code, eng.color_key(color))))
    if own:
        return own, "color"
    return photo_url(photos.get((code, ""))), "common"


def default_goods_type(photos: dict[tuple[str, str], ProductPhoto], code: str) -> str | None:
    p = photos.get((code, ""))
    return p.goods_type if p else None


# ---------------------------------------------------------------- forecast table

def forecast_table(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    from . import production_supply as supply  # waiting goods and 5-day sales read the order and sales layers

    policy = get_policy(db, ws)
    photos = photo_rows(db, ws)
    today = eng.vn_today()
    variants = list_variants(db, ws)
    waiting = supply.waiting_goods(db, ws, today, today + timedelta(days=eng.effective_days(policy)))
    five = supply.five_day_rates(db, ws)
    from . import production_workshop as workshop  # noqa: PLC0415  (reads the workshop sheet that staff refresh every evening)

    shop = workshop.match(db, ws, variants)
    sold = supply.sales_window(db, ws, 7)
    items = []
    for v in variants:
        url, source = photo_for(photos, v.product_code, v.color)
        mine = waiting.get(v.id, {"valid": 0, "other": 0, "earliest_eta": None, "sources": []})
        rate5 = five["rates"].get((v.product_code, v.color_key, v.size)) if five["complete"] else None
        mine_shop = shop["by_variant"].get(v.id, {"finished": 0, "semi": 0})
        # Finished goods in the workshop's warehouse are stock the company can ship. Goods still at the sewing houses normally belong to an
        # open order that is already in the waiting goods, so the larger of the two counts, never the sum (no double counting).
        waiting_total = max(mine["valid"], mine_shop["semi"])
        stock_all = None if v.stock is None else v.stock + mine_shop["finished"]
        fc = eng.forecast({**forecast_input(v), "stock": stock_all, "inbound": waiting_total, "rate5": rate5}, policy_body(policy))
        sale7 = sold["by_sku"].get((v.product_code.upper(), v.color_key, v.size), {"orders": 0, "qty": 0})
        warning = ""
        if mine["earliest_eta"] and fc["cover"] is not None:
            wait = (date.fromisoformat(mine["earliest_eta"]) - today).days
            if fc["cover"] < wait:
                warning = (f"Có thể hết tồn trước ngày hàng về: tồn đủ khoảng {eng.num_text(fc['cover'])} ngày, "
                           f"hàng sớm nhất về sau {wait} ngày.")
        items.append({**variant_dict(v), "forecast": fc, "priority": eng.suggested_priority(fc["flag"]),
                      "valid_pending": mine["valid"], "other_pending": mine["other"], "pending_sources": mine["sources"],
                      "earliest_eta": mine["earliest_eta"], "eta_warning": warning,
                      "sold_orders_7d": sale7["orders"], "sold_qty_7d": sale7["qty"],
                      "workshop_finished": mine_shop["finished"], "workshop_semi": mine_shop["semi"],
                      "supply_total": (v.stock or 0) + mine_shop["finished"] + waiting_total,
                      "goods_type": default_goods_type(photos, v.product_code), "photo_url": url, "photo_source": source})
    return {"policy": policy, "defaults": {**eng.DEFAULT_POLICY, **eng.FORMULA_EXTRAS}, "items": items, "today": today.isoformat(),
            "five_day": {k: five[k] for k in ("complete", "days", "missing")}, "source_note": SALES_SOURCE_NOTE,
            "sold_window": {k: sold[k] for k in ("start", "end", "days")},
            "workshop": {"synced_at": shop["sync"].at.isoformat() if shop["sync"] else None, "unmatched": len(shop["unmatched"])}}


# ---------------------------------------------------------------- reconcile incoming quantities with the orders

def _order_state(db: Session, ws: uuid.UUID, for_share: bool = False) -> tuple[list[Order], str]:
    q = select(Order).where(Order.workspace_id == ws).order_by(Order.id).execution_options(populate_existing=True)
    orders = list(db.scalars(q.with_for_update(read=True) if for_share else q))
    fingerprint = digest([[str(o.id), o.version, o.status, o.cancelled, o.deleted_at is not None,
                           sorted([ln.id, ln.variant_id, ln.qty, ln.received] for ln in o.lines)] for o in orders])
    return orders, fingerprint


def preview_inbound(db: Session, ctx: Ctx, ids: list[int], include_drafts: bool, include_paused: bool) -> dict:
    from . import production_ledger as ledgers

    closed = ledgers.closures(db, ctx.workspace_id)
    if not 1 <= len(ids) <= 2000 or len(set(ids)) != len(ids):
        bad("Chọn từ 1 đến 2.000 SKU, không trùng.")
    variants = list(db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.id.in_(ids))))
    if len(variants) != len(ids):
        conflict("SKU đã thay đổi hoặc không còn tồn tại. Hãy tải lại.")
    orders, fingerprint = _order_state(db, ctx.workspace_id, for_share=True)
    excluded: dict[uuid.UUID, str] = {}
    for o in orders:
        reason = ("Đã xóa" if o.deleted_at else "Đã chốt hoàn tất" if o.id in closed else "Đã hủy phần còn lại" if o.cancelled
                  else "Nháp" if o.status == "Nháp" and not include_drafts
                  else "Tạm dừng" if o.status == "Tạm dừng" and not include_paused else "")
        if reason:
            excluded[o.id] = reason
    rows = []
    for v in sorted(variants, key=lambda v: (v.product_code, v.color_key, v.size)):
        sources = [{"order_id": str(o.id), "code": o.code, "status": o.status, "ordered": ln.qty, "received": ln.received,
                    "pending": ln.qty - ln.received}
                   for o in orders if o.id not in excluded for ln in o.lines if ln.variant_id == v.id and ln.qty > ln.received]
        rows.append({"id": v.id, "version": v.version, "sku": v.product_code, "color": v.color, "size": v.size, "previous": v.inbound,
                     "inbound": sum(s["pending"] for s in sources), "sources": sources})
    errors = ["Tổng hàng đang về vượt 1 tỷ/SKU; cần đối soát lại lệnh."] if any(r["inbound"] > eng.MAX_AMOUNT for r in rows) else []
    body = {"rows": rows, "errors": errors, "ignored": [{"code": o.code, "reason": excluded[o.id]} for o in orders if o.id in excluded],
            "include_drafts": include_drafts, "include_paused": include_paused, "fingerprint": fingerprint}
    p = create_preview(db, ctx, "inbound", body)
    return {"id": str(p.id), **body, "fetched_at": p.created_at.isoformat()}


def confirm_inbound(db: Session, ctx: Ctx, preview_id: uuid.UUID) -> dict:
    p = load_preview(db, ctx, preview_id, "inbound")
    if p.status == "done":
        return {**p.body["result"], "replayed": True}
    if p.body["errors"]:
        bad("Sửa lỗi đối soát trước khi cập nhật.", p.body["errors"])
    check_fresh(p, "Bản đối soát quá 15 phút; hãy đối soát lại.")
    _, fingerprint = _order_state(db, ctx.workspace_id, for_share=True)
    if fingerprint != p.body["fingerprint"]:
        conflict("Lệnh hoặc giao nhận đã thay đổi; hãy đối soát lại.")
    rows = {r["id"]: r for r in p.body["rows"]}
    current = list(db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.id.in_(list(rows)))
                              .order_by(Variant.id).with_for_update().execution_options(populate_existing=True)))
    if len(current) != len(rows) or any(v.version != rows[v.id]["version"] for v in current):
        conflict("SKU đã được cập nhật; hãy đối soát lại.")
    for v in current:
        v.inbound, v.version = rows[v.id]["inbound"], v.version + 1  # replaces the previous figure, never adds to it
        snapshot(db, ctx, v, "Đối soát lệnh sản xuất")
    result = {"count": len(current)}
    finish_preview(p, result)
    audit(db, ctx, "production.inbound_reconcile", "preview", p.id,
          {"rows": [{k: r[k] for k in ("id", "sku", "color", "size", "previous", "inbound")} for r in rows.values()],
           "include_drafts": p.body["include_drafts"], "include_paused": p.body["include_paused"]})
    return {**result, "replayed": False}


def parse_day(value: str | None, label: str = "Ngày") -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        bad(f"{label} không hợp lệ (YYYY-MM-DD).")
