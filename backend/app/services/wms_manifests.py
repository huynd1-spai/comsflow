"""Label-PDF sources ("file nguồn"): preview, all-or-nothing save, reconciliation per file, archive / restore.

Context chosen by the user: warehouse, shop and the date the parcels must ship. Platform and carrier are read from the
labels; choosing differently is refused. Existing parcels keep their history."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import wms_carriers, wms_pdf
from ..models_wms import Manifest, ManifestItem, Shipment
from . import wms as svc
from .wms_prescan import lock_codes, pending_count, reconcile_prescans

NOTE = "Nguồn tem PDF: chưa có chi tiết SKU/sản phẩm; bổ sung bằng file đơn hàng đầy đủ khi cần."


def parse(data: bytes) -> dict:
    try:
        return wms_pdf.parse_pdf(data)
    except wms_pdf.PdfError as e:
        raise svc.invalid(str(e))


def _context(db: Session, ws: uuid.UUID, pdf: dict, warehouse_id: int | None, shop: str, due_date: str, channel: str,
             carrier_id: uuid.UUID | None) -> dict:
    errors = []
    shop = (shop or "").strip()
    if warehouse_id is None:
        errors.append("Chọn kho xuất.")
    if not shop or len(shop) > 100:
        errors.append("Nhập tên gian hàng (tối đa 100 ký tự).")
    try:
        due = date.fromisoformat(due_date)
    except (ValueError, TypeError):
        due = None
        errors.append("Chọn ngày cần xuất.")
    if errors:
        raise svc.invalid("Thiếu thông tin nguồn.", errors)
    svc.get_warehouse(db, ws, warehouse_id)
    if len(pdf["channels"]) != 1 or len(pdf["carriers"]) != 1:
        raise svc.invalid("Chưa nhận dạng được duy nhất một sàn và một hãng trong PDF; xem lỗi từng trang.",
                          [f"Trang {e['page']}: {e['message']}" for e in pdf["errors"][:20]] or None)
    detected_channel, detected = pdf["channels"][0], pdf["carriers"][0]
    if channel and channel != detected_channel:
        raise svc.invalid(f"Nội dung PDF là {wms_pdf.CHANNEL_NAME[detected_channel]}, khác sàn bạn chọn. Chọn Tự nhận dạng hoặc đúng sàn.")
    catalog = svc.carriers_for_inference(db, ws)
    wanted = wms_carriers.family_keys([wms_carriers.carrier_key(detected)])
    if carrier_id:
        chosen = next((c for c in catalog if c["id"] == carrier_id), None)
        if chosen is None or not wms_carriers.keys_of(chosen) & wanted:
            raise svc.invalid(f"Nội dung PDF nhận dạng {detected}, khác hãng bạn chọn. Chọn Tự nhận dạng hoặc đúng hãng.")
    else:
        chosen = wms_carriers.match_name(detected, catalog)
        if chosen is None:
            raise svc.invalid(f"Chưa có hãng {detected} trong Master Data > Đối tác (đơn vị vận chuyển). Thêm hãng rồi đọc lại file.")
    return {"warehouse_id": warehouse_id, "shop": shop, "due_date": due, "channel": detected_channel,
            "carrier_id": chosen["id"], "carrier_name": chosen["name"]}


def _existing(db: Session, ws: uuid.UUID, codes: list[str], lock: bool = False) -> dict[str, Shipment]:
    out: dict[str, Shipment] = {}
    for i in range(0, len(codes), 2000):
        q = select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code.in_(codes[i:i + 2000])).order_by(Shipment.id)
        if lock:
            q = q.with_for_update()
        for s in db.scalars(q.execution_options(populate_existing=True)):
            out[s.tracking_code] = s
    return out


def _conflicts(existing: dict[str, Shipment], pdf: dict, c: dict) -> list[dict]:
    """A known parcel must agree with the label; empty fields of a stored parcel are compatible (and get filled)."""
    out = []
    for label in pdf["labels"]:
        s = existing.get(label["tracking_code"])
        if s is None:
            continue
        same_carrier = (not (s.carrier_id or s.carrier_name)) or (
            s.carrier_id == c["carrier_id"] if s.carrier_id else
            wms_carriers.carrier_key(s.carrier_name) == wms_carriers.carrier_key(c["carrier_name"]))
        if ((s.order_ref and s.order_ref != label["order_id"]) or (s.order_channel and s.order_channel != c["channel"])
                or (s.warehouse_id is not None and s.warehouse_id != c["warehouse_id"]) or (s.shop and s.shop != c["shop"])
                or not same_carrier):
            out.append({"tracking_code": label["tracking_code"], "page": label["pages"][0],
                        "message": "Đã có trong hệ thống nhưng khác mã đơn, kho, hãng, sàn hoặc shop. Kiểm tra nguồn trước khi lưu."})
    return out


def _summary(pdf: dict) -> dict:
    return {"page_count": pdf["page_count"], "shipments": len(pdf["labels"]), "orders": pdf["order_count"],
            "duplicate_pages": pdf["duplicate_pages"], "continuation_pages": pdf["continuation_pages"],
            "carriers": pdf["carriers"], "channels": pdf["channels"], "errors": pdf["errors"][:200], "error_count": len(pdf["errors"])}


def preview(db: Session, ws: uuid.UUID, data: bytes, filename: str, warehouse_id: int | None, shop: str, due_date: str, channel: str,
            carrier_id: uuid.UUID | None) -> dict:
    pdf = parse(data)
    base = {"filename": filename, "hash": pdf["hash"], **_summary(pdf),
            "labels": [{"tracking_code": x["tracking_code"], "order_id": x["order_id"], "pages": x["pages"]} for x in pdf["labels"][:200]]}
    if len(pdf["channels"]) != 1 or len(pdf["carriers"]) != 1:
        return {**base, "can_commit": False, "conflicts": [], "existing": 0, "already_scanned": 0, "pending_prescans": 0,
                "existing_manifest": None, "channel": None, "carrier_name": None}
    c = _context(db, ws, pdf, warehouse_id, shop, due_date, channel, carrier_id)
    codes = [x["tracking_code"] for x in pdf["labels"]]
    existing = _existing(db, ws, codes)
    conflicts = _conflicts(existing, pdf, c)
    old = db.scalar(select(Manifest).where(Manifest.workspace_id == ws, Manifest.file_hash == pdf["hash"]))
    blocked = old is not None and (old.archived_at is not None or not _same_context(old, c))
    return {**base, "channel": c["channel"], "carrier_name": c["carrier_name"], "conflicts": conflicts[:200],
            "existing": len(existing), "already_scanned": sum(1 for s in existing.values() if s.scanned_at),
            "pending_prescans": pending_count(db, ws, codes, c["warehouse_id"], c["carrier_id"]),
            "existing_manifest": None if old is None else {"id": str(old.id), "archived": old.archived_at is not None,
                                                           "same_context": _same_context(old, c)},
            "can_commit": bool(codes) and not pdf["errors"] and not conflicts and not blocked}


def _same_context(m_: Manifest, c: dict) -> bool:
    return (m_.warehouse_id == c["warehouse_id"] and m_.carrier_id == c["carrier_id"] and m_.shop == c["shop"]
            and m_.order_channel == c["channel"] and m_.due_date == c["due_date"])


def commit(db: Session, ctx: Ctx, data: bytes, filename: str, warehouse_id: int | None, shop: str, due_date: str, channel: str,
           carrier_id: uuid.UUID | None) -> dict:
    ws = ctx.workspace_id
    pdf = parse(data)
    if pdf["errors"] or not pdf["labels"]:
        raise svc.invalid("PDF còn trang lỗi hoặc không có vận đơn. Không lưu một phần file nguồn.",
                          [f"Trang {e['page']}: {e['message']}" for e in pdf["errors"][:20]] or None)
    c = _context(db, ws, pdf, warehouse_id, shop, due_date, channel, carrier_id)
    codes = [x["tracking_code"] for x in pdf["labels"]]
    lock_codes(db, ws, codes)
    old = db.scalar(select(Manifest).where(Manifest.workspace_id == ws, Manifest.file_hash == pdf["hash"]))
    if old is not None:
        if old.archived_at is not None:
            raise HTTPException(409, "File này đã bị loại bỏ. Khôi phục tại mục “Theo file nguồn”; không tạo nguồn trùng.")
        if not _same_context(old, c):
            raise HTTPException(409, "File này đã lưu với thông tin nguồn khác. Mở nguồn cũ để kiểm tra; không tạo bản trùng.")
        match = reconcile_prescans(db, ctx, codes)
        db.commit()
        return {"id": str(old.id), "reused": True, "total": len(codes), "new_shipments": 0, "reconciled_scans": match["matched"],
                "reconciled_duplicates": match["duplicates"]}
    existing = _existing(db, ws, codes, lock=True)
    conflicts = _conflicts(existing, pdf, c)
    if conflicts:
        raise HTTPException(409, f"Không lưu: {len(conflicts)} mã xung đột, ví dụ {conflicts[0]['tracking_code']}. Xem trước để kiểm tra.")
    manifest = Manifest(id=uuid.uuid4(), workspace_id=ws, filename=(filename or "tem.pdf")[:255], file_hash=pdf["hash"],
                        warehouse_id=c["warehouse_id"], carrier_id=c["carrier_id"], carrier_name=c["carrier_name"],
                        order_channel=c["channel"], shop=c["shop"], due_date=c["due_date"], page_count=pdf["page_count"],
                        duplicate_pages=pdf["duplicate_pages"], continuation_pages=pdf["continuation_pages"], created_by=ctx.user.id,
                        archive_reason="")
    db.add(manifest)
    created = 0
    for label in pdf["labels"]:
        s = existing.get(label["tracking_code"])
        if s is None:
            s = Shipment(id=uuid.uuid4(), workspace_id=ws, tracking_code=label["tracking_code"], carrier_id=c["carrier_id"],
                         carrier_name=c["carrier_name"], order_channel=c["channel"], shop=c["shop"], order_ref=label["order_id"],
                         order_number=label["order_id"], warehouse_id=c["warehouse_id"], status="created", hold="", hold_reason="",
                         source="pdf", ship_date=c["due_date"], note=NOTE, created_by=ctx.user.id, version=1)
            db.add(s)
            existing[s.tracking_code] = s
            created += 1
            continue
        fills = {"carrier_id": c["carrier_id"] if not (s.carrier_id or s.carrier_name) else None,
                 "carrier_name": c["carrier_name"] if not (s.carrier_id or s.carrier_name) else None,
                 "order_channel": c["channel"] if not s.order_channel else None, "shop": c["shop"] if not s.shop else None,
                 "order_ref": label["order_id"] if not s.order_ref else None,
                 "order_number": label["order_id"] if not s.order_number else None,
                 "warehouse_id": c["warehouse_id"] if s.warehouse_id is None else None,
                 "ship_date": c["due_date"] if s.ship_date is None else None}
        changed = {k: v for k, v in fills.items() if v is not None}
        if changed:
            for k, v in changed.items():
                setattr(s, k, v)
            s.version += 1
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "File hoặc vận đơn vừa được lưu ở nơi khác: hãy xem trước lại.")
    match = reconcile_prescans(db, ctx, codes)
    db.flush()
    for label in pdf["labels"]:
        s = existing[label["tracking_code"]]
        db.add(ManifestItem(workspace_id=ws, manifest_id=manifest.id, shipment_id=s.id, tracking_code=s.tracking_code,
                            order_id=label["order_id"], pages=label["pages"], scanned_before_import=s.scanned_at is not None,
                            handed_before_import=s.handed_over_at is not None))
    audit(db, ctx, "wms.manifest.import", "wms_manifest", manifest.id,
          {"filename": manifest.filename, "carrier": c["carrier_name"], "hash": pdf["hash"], "shipments": len(codes),
           "pages": pdf["page_count"]})
    db.commit()
    return {"id": str(manifest.id), "reused": False, "total": len(codes), "new_shipments": created,
            "reconciled_scans": match["matched"], "reconciled_duplicates": match["duplicates"]}


# ----------------------------------------------------------------------------- reading

def get(db: Session, ws: uuid.UUID, manifest_id: uuid.UUID, lock: bool = False) -> Manifest:
    q = select(Manifest).where(Manifest.id == manifest_id, Manifest.workspace_id == ws)
    x = db.scalar(q.with_for_update() if lock else q)
    if x is None:
        raise HTTPException(404, "Không tìm thấy file nguồn.")
    return x


def _header(db: Session, ws: uuid.UUID, rows: list[Manifest]) -> list[dict]:
    n = svc.Names(db, ws, users=[u for x in rows for u in (x.created_by, x.archived_by)], warehouses=(x.warehouse_id for x in rows))
    counts = {}
    if rows:
        counts = {mid: (total, orders) for mid, total, orders in db.execute(
            select(ManifestItem.manifest_id, func.count(), func.count(func.distinct(ManifestItem.order_id)))
            .where(ManifestItem.manifest_id.in_([x.id for x in rows])).group_by(ManifestItem.manifest_id))}
    return [{"id": str(x.id), "filename": x.filename, "warehouse_id": x.warehouse_id, "warehouse_name": n.wh.get(x.warehouse_id),
             "carrier_name": x.carrier_name, "order_channel": x.order_channel, "shop": x.shop, "due_date": x.due_date.isoformat(),
             "page_count": x.page_count, "duplicate_pages": x.duplicate_pages, "continuation_pages": x.continuation_pages,
             "expected": counts.get(x.id, (0, 0))[0], "orders": counts.get(x.id, (0, 0))[1], "by": n.user.get(x.created_by, ""),
             "created_at": svc.iso(x.created_at), "archived_at": svc.iso(x.archived_at), "archive_reason": x.archive_reason,
             "archived_by": n.user.get(x.archived_by, "")} for x in rows]


def listing(db: Session, ws: uuid.UUID, archived: bool = False) -> list[dict]:
    cond = Manifest.archived_at.is_not(None) if archived else Manifest.archived_at.is_(None)
    return _header(db, ws, list(db.scalars(select(Manifest).where(Manifest.workspace_id == ws, cond).order_by(Manifest.created_at.desc()).limit(100))))


def report(db: Session, ws: uuid.UUID, manifest_id: uuid.UUID) -> dict:
    """Per-file progress. "Scanned everything" is not the same as "handed over everything"."""
    manifest = get(db, ws, manifest_id)
    pairs = db.execute(select(ManifestItem, Shipment).join(Shipment, Shipment.id == ManifestItem.shipment_id)
                       .where(ManifestItem.manifest_id == manifest.id).order_by(ManifestItem.id)).all()
    n = svc.shipment_names(db, ws, [s for _, s in pairs])
    rows = []
    for item, s in pairs:
        changed = s.warehouse_id != manifest.warehouse_id or (manifest.carrier_id is not None and s.carrier_id != manifest.carrier_id)
        rows.append({**svc.shipment_dict(s, n), "order_id": item.order_id, "pages": item.pages, "context_changed": changed,
                     "scanned_before_import": item.scanned_before_import, "handed_before_import": item.handed_before_import})
    total = len(rows)
    scanned = sum(1 for r in rows if r["scanned_at"])
    handed = sum(1 for r in rows if r["handed_over_at"] and r["status"] == "handed_over" and not r["context_changed"])
    exceptions = sum(1 for r in rows if r["state"] in ("cancelled", "blocked", "review") or r["context_changed"])
    live = manifest.archived_at is None and total > 0 and exceptions == 0
    return {"manifest": _header(db, ws, [manifest])[0], "rows": rows,
            "totals": {"expected": total, "orders": len({r["order_id"] for r in rows}), "scanned": scanned, "unscanned": total - scanned,
                       "handed": handed, "not_handed": total - handed, "exceptions": exceptions,
                       "scanned_before_import": sum(r["scanned_before_import"] for r in rows),
                       "handed_before_import": sum(r["handed_before_import"] for r in rows),
                       "scan_complete": live and scanned == total, "complete": live and handed == total}}


def set_archived(db: Session, ctx: Ctx, manifest_id: uuid.UUID, archived: bool, reason: str) -> dict:
    note = svc.reason_required(reason)
    x = get(db, ctx.workspace_id, manifest_id, lock=True)
    if (x.archived_at is not None) == archived:
        return {"id": str(x.id), "archived": archived, "reused": True}
    x.archived_at = datetime.now(timezone.utc) if archived else None
    x.archived_by, x.archive_reason = (ctx.user.id, note) if archived else (None, "")
    audit(db, ctx, "wms.manifest.archive" if archived else "wms.manifest.restore", "wms_manifest", x.id, {"reason": note})
    db.commit()
    return {"id": str(x.id), "archived": archived, "reused": False}
