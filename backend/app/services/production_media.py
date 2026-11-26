"""Photos kept inside PostgreSQL (so they travel with database backups): inspection-slip evidence and product pictures.
Images are only served through authenticated endpoints and are never sent to an external service."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..models_production import ImageMeta, IncomingDraft, InspectionImage, JsonSource, ProductPhoto, Receipt, Variant
from . import production as svc
from .production import bad, conflict, user_name

CATEGORIES = ("Phiếu kiểm hàng", "Phiếu giao hàng", "Biên bản đối soát", "Khác")
UPLOAD_FILES, UPLOAD_BYTES = 4, 8 * 1024 * 1024
SLIP_FILES, SLIP_BYTES = 40, 80 * 1024 * 1024
PRODUCT_BYTES = 2 * 1024 * 1024


def image_mime(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_images(files: list[tuple[str, bytes]]) -> list[dict]:
    if len(files) > UPLOAD_FILES or sum(len(d) for _, d in files) > UPLOAD_BYTES:
        bad("Mỗi lần tải tối đa 4 ảnh, tổng dung lượng 8 MB.")
    out = []
    for name, data in files:
        mime = image_mime(data)
        if mime is None:
            bad(f"{name}: chỉ nhận ảnh JPEG, PNG hoặc WebP (không nhận PDF/HEIC/SVG).")
        out.append({"name": (name or "anh")[:250], "data": data, "mime": mime, "sha256": svc.digest(data)})
    return list({i["sha256"]: i for i in out}.values())


def block_recorded_images(db: Session, ctx: Ctx, shas: list[str], own_draft: uuid.UUID | None, message: str) -> None:
    """The very same photo bytes must not back two recorded deliveries."""
    for sha in sorted(set(shas)):
        svc.lock(db, f"prd-image:{ctx.workspace_id}:{sha}")
        q = (select(InspectionImage.id).outerjoin(IncomingDraft, IncomingDraft.id == InspectionImage.draft_id)
             .where(InspectionImage.workspace_id == ctx.workspace_id, InspectionImage.sha256 == sha,
                    (InspectionImage.receipt_id.is_not(None)) | (IncomingDraft.state == "confirmed")))
        if own_draft is not None:
            q = q.where((InspectionImage.draft_id.is_(None)) | (InspectionImage.draft_id != own_draft))
        if db.scalar(q.limit(1)):
            conflict(message)


def add_images(db: Session, ctx: Ctx, images: list[dict], draft_id: uuid.UUID | None = None, receipt_id: uuid.UUID | None = None,
               meta: dict | None = None) -> int:
    parent = InspectionImage.draft_id == draft_id if draft_id else InspectionImage.receipt_id == receipt_id
    have = db.execute(select(InspectionImage.sha256, InspectionImage.size_bytes).where(parent)).all()
    new = [i for i in images if i["sha256"] not in {h.sha256 for h in have}]  # identical bytes are skipped silently
    if len(have) + len(new) > SLIP_FILES or sum(h.size_bytes for h in have) + sum(len(i["data"]) for i in new) > SLIP_BYTES:
        bad("Một phiếu lưu tối đa 40 ảnh / 80 MB.")
    for i in new:
        row = InspectionImage(id=uuid.uuid4(), workspace_id=ctx.workspace_id, draft_id=draft_id, receipt_id=receipt_id, name=i["name"],
                              mime=i["mime"], sha256=i["sha256"], size_bytes=len(i["data"]), data=i["data"], user_id=ctx.user.id,
                              user_name=user_name(ctx))
        db.add(row)
        db.flush()
        if meta:
            db.add(ImageMeta(image_id=row.id, workspace_id=ctx.workspace_id, updated_by=ctx.user.id, version=1, **meta))
    db.flush()
    return len(new)


# ---------------------------------------------------------------- inspection archive

def _writable(ctx: Ctx, owner: uuid.UUID | None) -> bool:
    p = eng.permissions_of(ctx.role)
    return p["receive"] and (owner == ctx.user.id or p["admin"])


def _can_see(ctx: Ctx, draft: IncomingDraft | None) -> bool:
    return draft is None or draft.state == "confirmed" or draft.user_id == ctx.user.id or eng.permissions_of(ctx.role)["admin"]


def upload_target(db: Session, ctx: Ctx, kind: str, target_id: uuid.UUID) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """(draft_id, receipt_id) the new photos belong to. A receipt created from a slip stores them on that slip."""
    if kind == "receipt":
        r = db.scalar(select(Receipt).where(Receipt.id == target_id, Receipt.workspace_id == ctx.workspace_id))
        if r is None:
            raise HTTPException(404, "Không tìm thấy phiếu nhận.")
        if r.draft_id is None:
            if not _writable(ctx, r.user_id):
                bad("Chỉ người lập phiếu hoặc quản trị viên được thêm ảnh.", code=403)
            return None, r.id
        kind, target_id = "draft", r.draft_id
    if kind != "draft":
        bad("Đối tượng đính kèm không hợp lệ.")
    d = db.scalar(select(IncomingDraft).where(IncomingDraft.id == target_id, IncomingDraft.workspace_id == ctx.workspace_id))
    if d is None or not _can_see(ctx, d):
        raise HTTPException(404, "Không tìm thấy phiếu được phép truy cập.")
    if not _writable(ctx, d.user_id):
        bad("Chỉ người lập phiếu hoặc quản trị viên được thêm ảnh.", code=403)
    return d.id, None


def classification(data: dict) -> dict:
    try:
        day = date.fromisoformat(data.get("inspection_date") or "")
    except ValueError:
        bad("Chọn ngày kiểm trên phiếu.")
    category, note = data.get("category") or CATEGORIES[0], (data.get("note") or "").strip()
    if category not in CATEGORIES:
        bad("Loại chứng từ không hợp lệ.")
    if len(note) > 1000:
        bad("Ghi chú tối đa 1.000 ký tự.")
    return {"inspection_date": day, "category": category, "note": note}


def upload_images(db: Session, ctx: Ctx, kind: str, target_id: uuid.UUID, files: list[tuple[str, bytes]], data: dict) -> int:
    meta = classification(data)
    images = parse_images(files)
    if not images:
        bad("Chọn ít nhất một ảnh.")
    draft_id, receipt_id = upload_target(db, ctx, kind, target_id)
    svc.lock(db, f"prd-slip-images:{draft_id or receipt_id}")
    added = add_images(db, ctx, images, draft_id=draft_id, receipt_id=receipt_id, meta=meta)
    audit(db, ctx, "production.image_upload", "incoming" if draft_id else "receipt", draft_id or receipt_id,
          {"added": added, "names": [i["name"] for i in images]})
    return added


def archive(db: Session, ctx: Ctx, f: dict[str, Any], page: int = 1, page_size: int = 24) -> dict:
    q = (select(InspectionImage, ImageMeta, IncomingDraft, Receipt, JsonSource)
         .outerjoin(ImageMeta, ImageMeta.image_id == InspectionImage.id)
         .outerjoin(IncomingDraft, IncomingDraft.id == InspectionImage.draft_id)
         .outerjoin(Receipt, Receipt.id == InspectionImage.receipt_id)
         .outerjoin(JsonSource, JsonSource.draft_id == InspectionImage.draft_id)
         .where(InspectionImage.workspace_id == ctx.workspace_id))
    items = []
    for img, meta, draft, receipt, src in db.execute(q.order_by(InspectionImage.uploaded_at.desc(), InspectionImage.name)):
        if not _can_see(ctx, draft):
            continue
        if receipt is not None:
            orders = [{"id": str(receipt.order_id), "code": receipt.order_code}]
            supplier, products = receipt.supplier_name, sorted({x.product_code for x in receipt.lines})
            colors, source, slip_day = sorted({x.color for x in receipt.lines}), "direct", receipt.received_date.isoformat()
            code, state, owner = f"{receipt.order_code} · {receipt.number}", "confirmed", receipt.user_id
        else:
            rows = draft.form.get("rows") or []
            orders = [{"id": x["order_id"], "code": x["code"]} for x in (draft.result or {}).get("receipts", [])]
            supplier = draft.form.get("supplier") or ""
            products = sorted({r["sku"] for r in rows if r.get("sku")})
            colors = sorted({r["color"] for r in rows if r.get("color")})
            source, slip_day = "json" if src else "manual", draft.form.get("date")
            code, state, owner = src.document_id if src else f"Phiếu {str(draft.id)[:8]}", draft.state, draft.user_id
        json_day = (src.source.get("document") or {}).get("inspection_date") if src else None
        if meta is not None and meta.inspection_date:
            day, day_source = meta.inspection_date.isoformat(), "classified"
        elif json_day:
            day, day_source = json_day, "json"
        else:
            day, day_source = slip_day or img.uploaded_at.astimezone(eng.VN_TZ).date().isoformat(), "receipt"
        items.append({"id": str(img.id), "name": img.name, "bytes": img.size_bytes, "source": source, "state": state, "code": code,
                      "target": {"kind": "draft" if img.draft_id else "receipt", "id": str(img.draft_id or img.receipt_id)},
                      "inspection_date": day, "date_source": day_source,
                      "category": meta.category if meta else CATEGORIES[0], "note": meta.note if meta else "",
                      "version": meta.version if meta else 0, "uploaded_at": img.uploaded_at.isoformat(), "uploader": img.user_name,
                      "supplier": supplier, "products": products, "colors": colors, "orders": orders,
                      "can_write": _writable(ctx, owner), "can_open_draft": img.draft_id is not None and _writable(ctx, owner)})
    words = eng.searchable(f.get("q") or "").split()
    content = [x for x in items
               if all(w in eng.searchable(" ".join([x["name"], x["code"], x["supplier"], *x["products"], *x["colors"],
                                                    *[o["code"] for o in x["orders"]]])) for w in words)
               and (not f.get("category") or x["category"] == f["category"]) and (not f.get("source") or x["source"] == f["source"])]
    months: dict[str, int] = {}
    for x in content:
        months[x["inspection_date"][:7]] = months.get(x["inspection_date"][:7], 0) + 1
    shown = [x for x in content if (not f.get("date_from") or x["inspection_date"] >= f["date_from"])
             and (not f.get("date_to") or x["inspection_date"] <= f["date_to"])
             and (not f.get("target_id") or x["target"]["id"] == f["target_id"])]
    shown.sort(key=lambda x: x["inspection_date"], reverse=True)
    start = (max(1, page) - 1) * page_size
    return {"images": shown[start:start + page_size], "total": len(shown), "slips": len({x["target"]["id"] for x in shown}),
            "bytes": sum(x["bytes"] for x in shown), "page": max(1, page), "page_size": page_size,
            "months": [{"month": k, "count": v} for k, v in sorted(months.items(), reverse=True)], "categories": list(CATEGORIES)}


def get_image(db: Session, ctx: Ctx, image_id: uuid.UUID) -> InspectionImage:
    img = db.scalar(select(InspectionImage).where(InspectionImage.id == image_id, InspectionImage.workspace_id == ctx.workspace_id))
    if img is None or (img.draft_id and not _can_see(ctx, db.get(IncomingDraft, img.draft_id))):
        raise HTTPException(404, "Không tìm thấy ảnh.")
    return img


def classify_image(db: Session, ctx: Ctx, image_id: uuid.UUID, version: int, data: dict) -> int:
    img = get_image(db, ctx, image_id)
    parent = db.get(IncomingDraft, img.draft_id) if img.draft_id else db.get(Receipt, img.receipt_id)
    if not _writable(ctx, parent.user_id):
        bad("Chỉ người lập phiếu hoặc quản trị viên được phân loại ảnh.", code=403)
    values = classification(data)
    svc.lock(db, f"prd-image-meta:{image_id}")
    meta = db.get(ImageMeta, image_id)
    if (meta.version if meta else 0) != version:
        conflict("Ảnh đã được người khác phân loại. Hãy tải lại.")
    if meta is None:
        meta = ImageMeta(image_id=image_id, workspace_id=ctx.workspace_id, version=1, updated_by=ctx.user.id, **values)
        db.add(meta)
    else:
        for k, v in values.items():
            setattr(meta, k, v)
        meta.version, meta.updated_by = meta.version + 1, ctx.user.id
    audit(db, ctx, "production.image_classify", "image", image_id,
          {**values, "inspection_date": values["inspection_date"].isoformat()})
    return meta.version


# ---------------------------------------------------------------- product pictures & default goods type

def profiles(db: Session, ws: uuid.UUID) -> list[dict]:
    photos = svc.photo_rows(db, ws)
    by_code: dict[str, dict] = {}
    for v in db.scalars(select(Variant).where(Variant.workspace_id == ws)):
        p = by_code.setdefault(v.product_code, {"name": v.name, "colors": {}})
        p["name"] = p["name"] or v.name
        p["colors"].setdefault(v.color_key, {"label": v.color, "sizes": set()})["sizes"].add(v.size)
    for (code, key), photo in photos.items():
        p = by_code.setdefault(code, {"name": "", "colors": {}})
        if key:
            p["colors"].setdefault(key, {"label": photo.color_label, "sizes": set()})
    out = []
    for code in sorted(by_code):
        common = photos.get((code, ""))
        colors = []
        for key, c in sorted(by_code[code]["colors"].items()):
            own = photos.get((code, key))
            colors.append({"key": key, "color": c["label"], "sizes": [s for s in eng.SIZES if s in c["sizes"]],
                           "image_url": svc.photo_url(own), "image_name": own.image_name if own else "", "version": own.version if own else 0})
        out.append({"product_code": code, "name": by_code[code]["name"], "goods_type": common.goods_type if common else None,
                    "image_url": svc.photo_url(common), "image_name": common.image_name if common else "",
                    "version": common.version if common else 0, "colors": colors})
    return out


def save_profile(db: Session, ctx: Ctx, code: str, color: str, version: int, goods_type: str | None, set_goods_type: bool,
                 image: tuple[str, bytes] | None, remove_image: bool) -> int:
    """``color`` empty: the product (goods type + shared photo). Otherwise the colour's own photo."""
    code, key = eng.code_of(code), eng.color_key(color)
    if image and remove_image:
        bad("Chọn thay ảnh hoặc gỡ ảnh, không chọn cả hai.")
    if goods_type is not None and goods_type not in eng.GOODS_TYPES:
        bad("Loại hàng không hợp lệ.")
    siblings = list(db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.product_code == code)))
    svc.lock(db, f"prd-photo:{ctx.workspace_id}:{code}:{key}")
    row = db.scalar(select(ProductPhoto).where(ProductPhoto.workspace_id == ctx.workspace_id, ProductPhoto.product_code == code,
                                               ProductPhoto.color_key == key))
    label = next((v.color for v in siblings if v.color_key == key), row.color_label if row else "")
    if not siblings and row is None:
        raise HTTPException(404, "Mã sản phẩm chưa có SKU.")
    if key and not label:
        bad("Màu chưa có trong danh mục của mã này. Thêm SKU màu trước khi đặt ảnh.")
    if (row.version if row else 0) != version:
        conflict("Thiết lập đã được người khác cập nhật. Tải lại trước khi lưu.")
    if row is None:
        row = ProductPhoto(workspace_id=ctx.workspace_id, product_code=code, color_key=key, color_label=label, version=1,
                           image_mime="", image_name="", image_hash="", updated_by=ctx.user.id)
        db.add(row)
    else:
        row.version, row.updated_by = row.version + 1, ctx.user.id
    if not key and set_goods_type:
        row.goods_type = goods_type  # existing orders keep the type saved on their own lines
    if image:
        name, data = image
        mime = image_mime(data)
        if mime is None or not 0 < len(data) <= PRODUCT_BYTES:
            bad("Ảnh sản phẩm là JPEG, PNG hoặc WebP, tối đa 2 MB.")
        row.image, row.image_mime, row.image_name, row.image_hash = data, mime, name[:250], svc.digest(data)
    elif remove_image:
        row.image, row.image_mime, row.image_name, row.image_hash = None, "", "", ""
    db.flush()
    audit(db, ctx, "production.product_profile", "product", code,
          {"color": label, "goods_type": row.goods_type, "image_hash": row.image_hash, "version": row.version})
    return row.version


def photo_bytes(db: Session, ws: uuid.UUID, code: str, color: str) -> tuple[bytes, str]:
    row = db.scalar(select(ProductPhoto).where(ProductPhoto.workspace_id == ws, ProductPhoto.product_code == eng.code_of(code),
                                               ProductPhoto.color_key == eng.color_key(color)))
    if row is None or not row.image_hash:
        raise HTTPException(404, "Chưa có ảnh.")
    return row.image, row.image_mime


def image_count(db: Session, ws: uuid.UUID) -> int:
    return int(db.scalar(select(func.count()).select_from(InspectionImage).where(InspectionImage.workspace_id == ws)))
