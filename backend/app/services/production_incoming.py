"""Incoming goods (DB glue): slips typed in per bag, FIFO allocation preview and confirmation, the unmatched ledger,
remembered colour spellings, warehouse-slip JSON import and the receiving report."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..engines import production_incoming as rules
from ..engines.production_reports import receiving_report
from ..models_production import (ColorAlias, IncomingDraft, InspectionImage, JsonSource, Order, Receipt, ReceiptVoid,
                                 UnmatchedReceipt, Variant)
from . import production as svc
from . import production_orders as ords
from . import production_standards as standards
from .production import bad, conflict, user_name
from .production_media import add_images, block_recorded_images, parse_images

MAX_ROWS = 1000


# ---------------------------------------------------------------- form validation

def clean_form(form: dict) -> dict:
    errors = []
    day = form.get("date") or ""
    try:
        date.fromisoformat(day)
    except ValueError:
        errors.append("Ngày nhận không hợp lệ.")
    if len(form.get("note") or "") > 1000:
        errors.append("Ghi chú tối đa 1.000 ký tự.")
    if len(form.get("supplier") or "") > 200:
        errors.append("Tên nhà xưởng tối đa 200 ký tự.")
    rows = form.get("rows") or []
    if not 1 <= len(rows) <= MAX_ROWS:
        errors.append("Mỗi phiếu cần từ 1 đến 1.000 ô mã–màu–size.")
    for n, r in enumerate(rows, 1):
        if not 1 <= len(r.get("sku", "").strip()) <= 90 or not 1 <= len(r.get("color", "").strip()) <= 200:
            errors.append(f"Ô {n}: cần mã và màu.")
        if r.get("size") not in eng.SIZES:
            errors.append(f"Ô {n}: size phải là S, M, L hoặc XL.")
        qty = r.get("qty")
        if qty is not None and not 0 <= qty <= eng.MAX_QTY:
            errors.append(f"Ô {n}: số lượng phải là số nguyên từ 0 đến 1.000.000.")
    try:
        form = {**form, **rules.clean_header(form)}
    except rules.IncomingError as e:
        errors.append(str(e))
    if errors:
        bad("Phiếu nhập chưa hợp lệ.", errors[:30])
    return form


# ---------------------------------------------------------------- drafts

def get_draft(db: Session, ctx: Ctx, draft_id: uuid.UUID, for_update: bool = False) -> IncomingDraft:
    q = select(IncomingDraft).where(IncomingDraft.id == draft_id, IncomingDraft.workspace_id == ctx.workspace_id)
    d = db.scalar(q.with_for_update().execution_options(populate_existing=True) if for_update else q)
    if d is None or (d.user_id != ctx.user.id and "admin" not in ctx.caps):
        raise HTTPException(404, "Không tìm thấy phiếu được phép truy cập.")
    return d


def draft_summary(d: IncomingDraft) -> dict:
    return {"id": str(d.id), "state": d.state, "version": d.version, "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None, "by": d.user_name,
            "rows": len(d.form.get("rows") or []), "date": d.form.get("date"), "supplier": d.form.get("supplier") or "",
            "received": (d.result or {}).get("received")}


def draft_detail(db: Session, d: IncomingDraft) -> dict:
    images = db.execute(select(InspectionImage.id, InspectionImage.name, InspectionImage.mime)
                        .where(InspectionImage.draft_id == d.id).order_by(InspectionImage.name, InspectionImage.id)).all()
    src = db.scalar(select(JsonSource).where(JsonSource.draft_id == d.id))
    return {**draft_summary(d), "form": {**rules.HEADER_DEFAULTS, **d.form}, "result": d.result,
            "images": [{"id": str(i.id), "name": i.name, "mime": i.mime} for i in images],
            "json_source": None if src is None else {"document_id": src.document_id, "original_total": src.original_total,
                                                     "document": src.source.get("document"), "notes": src.source.get("notes")}}


def list_drafts(db: Session, ctx: Ctx) -> list[dict]:
    rows = db.scalars(select(IncomingDraft).where(IncomingDraft.workspace_id == ctx.workspace_id, IncomingDraft.user_id == ctx.user.id)
                      .order_by(IncomingDraft.updated_at.desc()).limit(100))
    return [draft_summary(d) for d in rows]


def new_draft(db: Session, ctx: Ctx, form: dict | None = None) -> IncomingDraft:
    d = IncomingDraft(id=uuid.uuid4(), workspace_id=ctx.workspace_id, user_id=ctx.user.id, user_name=user_name(ctx), version=1,
                      state="draft",
                      form=form or {"date": eng.vn_today().isoformat(), "note": "", "rows": [], **rules.HEADER_DEFAULTS})
    db.add(d)
    db.flush()
    return d


def create_draft(db: Session, ctx: Ctx, files: list[tuple[str, bytes]]) -> IncomingDraft:
    images = parse_images(files)
    block_recorded_images(db, ctx, [i["sha256"] for i in images], None,
                          "Ảnh này đã được ghi nhận trong phiếu trước. Kiểm tra lịch sử, không nhập lại.")
    d = new_draft(db, ctx)
    add_images(db, ctx, images, draft_id=d.id)
    audit(db, ctx, "production.incoming_create", "incoming", d.id, {"images": [i["name"] for i in images]})
    return d


def _editable(d: IncomingDraft, version: int) -> None:
    if d.state != "draft":
        conflict("Phiếu đã được xác nhận; không sửa phiếu đã ghi nhận.")
    if d.version != version:
        conflict("Phiếu đã thay đổi. Mở lại phiếu trước khi tiếp tục.")


def save_draft(db: Session, ctx: Ctx, draft_id: uuid.UUID, version: int, form: dict) -> int:
    d = get_draft(db, ctx, draft_id, for_update=True)
    _editable(d, version)
    d.form, d.version = clean_form(form), d.version + 1
    return d.version


# ---------------------------------------------------------------- allocation preview

def _check_variants(db: Session, ctx: Ctx, rows: list[dict]) -> None:
    ids = {r["variant_id"] for r in rows if (r.get("qty") or 0) > 0 and r.get("variant_id") is not None}
    found = {v.id: v for v in db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.id.in_(ids)))}
    for r in rows:
        if (r.get("qty") or 0) > 0 and r.get("variant_id") is not None:
            v = found.get(r["variant_id"])
            if (v is None or v.size != r["size"] or eng.normalize_label(v.product_code) != eng.normalize_label(r["sku"])
                    or (r.get("mode") != "manual" and eng.normalize_label(v.color) != eng.normalize_label(r["color"]))):
                bad("SKU đã chọn không khớp mã–màu–size. Chọn lại danh mục hoặc nhập hàng chưa có SKU.")


def _allocate(form: dict, orders: list[dict]) -> dict:
    try:
        return rules.allocate(form, orders)
    except rules.IncomingError as e:
        bad(str(e))


def preview_allocation(db: Session, ctx: Ctx, draft_id: uuid.UUID, version: int, form: dict) -> dict:
    d = get_draft(db, ctx, draft_id, for_update=True)
    _editable(d, version)
    clean_form(form)
    _check_variants(db, ctx, form["rows"])
    orders = ords.order_rows(db, ctx.workspace_id, populate=True)
    plan = _allocate(form, orders)
    p = svc.create_preview(db, ctx, "incoming-allocation",
                           {"draft_id": str(d.id), "version": d.version, "form_hash": svc.digest(rules.without_header(form)),
                            "snapshot": svc.digest(rules.allocation_snapshot(form, orders)), "plan": plan})
    return {"id": str(p.id), **plan}


# ---------------------------------------------------------------- confirmation

def confirm_draft(db: Session, ctx: Ctx, draft_id: uuid.UUID, data: dict) -> dict:
    """One transaction: one receipt per order, the unmatched rows and remembered colours. Nothing partial."""
    if not data.get("checked"):
        bad("Cần xác nhận đã kiểm tra số lượng và phân bổ lệnh.")
    request_hash = svc.digest(data)
    d = get_draft(db, ctx, draft_id, for_update=True)
    if d.state == "confirmed":
        if d.confirm_hash != request_hash:
            conflict("Phiếu đã ghi nhận với nội dung khác.")
        return d.result
    _editable(d, data["version"])
    form = clean_form(data["form"])
    day = date.fromisoformat(form["date"])
    arrived_at, _ = standards.receiving_time(db, ctx, day, None)
    shas = list(db.scalars(select(InspectionImage.sha256).where(InspectionImage.draft_id == d.id)))
    block_recorded_images(db, ctx, shas, d.id, "Ảnh đã được ghi nhận ở phiếu khác; không ghi trùng.")
    rows = form["rows"]
    if len({r["id"] for r in rows}) != len(rows):
        bad("Trùng dòng nhập liệu.")
    if any(r.get("qty") is None for r in rows):
        bad("Còn ô số lượng chưa kiểm tra; nhập 0 nếu thực tế không có hàng.")
    supplier = (form.get("supplier") or "").strip()
    needs_auto = any(r.get("mode") in ("auto", "unmatched") and r["qty"] > 0 for r in rows)
    plan = None
    preview = None
    receipt_rows = rows
    expected = data.get("orders") or []
    if needs_auto or data.get("preview_id"):
        if not data.get("preview_id"):
            conflict("Bấm 'Tự động cộng dồn' và kiểm tra phân bổ trước khi xác nhận.")
        preview = svc.load_preview(db, ctx, uuid.UUID(str(data["preview_id"])), "incoming-allocation")
        stale = "Bảng phân bổ đã hết hạn hoặc phiếu đã đổi. Bấm 'Tự động cộng dồn' lại."
        if (preview.status != "pending" or preview.body["draft_id"] != str(d.id) or preview.body["version"] != d.version
                or preview.body["form_hash"] != svc.digest(rules.without_header(form))):
            conflict(stale)
        svc.check_fresh(preview, stale)
        # lock every order that could matter, in a stable order, then compare the whole snapshot again
        relevant = [uuid.UUID(o["id"]) for o in rules.allocation_snapshot(form, ords.order_rows(db, ctx.workspace_id, populate=True))]
        if relevant:
            db.execute(select(Order.id).where(Order.id.in_(relevant)).order_by(Order.id).with_for_update()).all()
        orders = ords.order_rows(db, ctx.workspace_id, populate=True)
        if preview.body["snapshot"] != svc.digest(rules.allocation_snapshot(form, orders)):
            conflict("Lệnh sản xuất đã thay đổi. Tải lại dữ liệu và bấm 'Tự động cộng dồn' lại.")
        plan = _allocate(form, orders)
        if any(not u["can_record_unmatched"] for u in plan["unallocated"]):
            conflict("Phân bổ bị chặn do lệnh/xưởng không rõ. Sửa lựa chọn hoặc chọn 'Chưa đối chiếu lệnh' cho dòng cần ghi riêng.")
        if plan["remaining"] and not data.get("accept_unmatched"):
            conflict("Còn hàng chưa phân bổ. Đánh dấu đồng ý ghi nhận phần chưa đối chiếu lệnh hoặc chọn lại lệnh nhận.")
        if plan["remaining"] and not supplier:
            bad("Chọn Nhà xưởng trả hàng để lưu hàng chưa đối chiếu lệnh.")
        by_row = {r["id"]: r for r in rows}
        receipt_rows = [{**by_row[a["row_id"]], "qty": a["qty"], "variant_id": a["variant_id"], "order_id": a["order_id"]}
                        for a in plan["allocations"]]
        if [(str(o["id"]), o["version"]) for o in expected] != [(o["id"], o["version"]) for o in plan["orders"]]:
            conflict("Danh sách lệnh không khớp bảng phân bổ. Xem trước lại.")
    positive = [r for r in receipt_rows if r["qty"] > 0]
    if not positive and not (plan and plan["remaining"]):
        bad("Phải có ít nhất một dòng nhận hàng.")
    if any(not r.get("order_id") for r in positive):
        bad("Chọn lệnh cho tất cả dòng có hàng.")
    order_ids = sorted({str(r["order_id"]) for r in positive})
    versions = {str(o["id"]): o["version"] for o in expected}
    if len(versions) != len(expected) or sorted(versions) != order_ids:
        bad("Danh sách phiên bản lệnh không khớp các dòng nhận.")
    results = []
    aliases: dict[tuple[str, str], str] = {}
    # lock in id order (no deadlocks), then book in first-in-first-out order: receipt numbers, and with them the frozen
    # physical order that quality results follow, then match the allocation the person checked
    locked = {oid: ords.get_order(db, ctx.workspace_id, uuid.UUID(oid), for_update=True) for oid in order_ids}
    for oid in sorted(order_ids, key=lambda i: (locked[i].ordered_at, locked[i].created_at, locked[i].code, i)):
        o = locked[oid]
        if supplier and o.supplier_name != supplier:
            conflict("Lệnh nhận khác Nhà xưởng trả hàng đã chọn.")
        quantities: dict[int, int] = {}
        for r in (r for r in positive if str(r["order_id"]) == oid):
            line = next((x for x in o.lines if x.variant_id == r.get("variant_id")), None)
            if line is None or line.size != r["size"] or eng.normalize_label(line.product_code) != eng.normalize_label(r["sku"]):
                conflict("Mã–màu–size đã chọn không khớp dòng của lệnh.")
            quantities[line.id] = quantities.get(line.id, 0) + r["qty"]
            if r.get("remember"):
                raw = eng.normalize_label(r["color"])
                if raw in rules.UNREADABLE:
                    bad("Không ghi nhớ màu chưa đọc rõ. Sửa cách viết màu trên phiếu hoặc bỏ 'Ghi nhớ'.")
                key = (line.product_code, raw)
                if aliases.get(key, line.color) != line.color:
                    bad("Cùng mã và cách viết màu đang trỏ sang hai màu khác nhau.")
                aliases[key] = line.color
        note = rules.with_header(f"Phiếu hàng về {str(d.id)[:8]}. {form.get('note') or ''}", form)
        result, _ = ords.receive(db, ctx, o.id, f"incoming-{d.id}", versions[oid], day, note,
                                 [{"line_id": k, "qty": v} for k, v in quantities.items()], draft_id=d.id)
        results.append(result)
    for (code, raw), color in sorted(aliases.items()):
        svc.lock(db, f"prd-alias:{ctx.workspace_id}:{code}:{raw}")
        old = db.scalar(select(ColorAlias).where(ColorAlias.workspace_id == ctx.workspace_id, ColorAlias.product_code == code,
                                                 ColorAlias.raw_color == raw))
        if old and old.color != color:
            conflict("Quy ước màu đã lưu khác lựa chọn này. Bỏ 'Ghi nhớ' để nhập riêng phiếu này.")
        if not old:
            db.add(ColorAlias(workspace_id=ctx.workspace_id, product_code=code, raw_color=raw, color=color, user_id=ctx.user.id))
    unmatched, unmatched_rows = [], []
    by_row = {r["id"]: r for r in rows}
    for u in (plan["unallocated"] if plan else []):
        r = by_row[u["row_id"]]
        item = UnmatchedReceipt(id=uuid.uuid4(), workspace_id=ctx.workspace_id, draft_id=d.id, source_row_id=str(r["id"])[:60],
                                received_date=day, supplier_name=supplier, product_code=eng.code_of(r["sku"]), color=r["color"].strip(),
                                size=r["size"], qty=u["qty"], bag=(r.get("bag") or "")[:80], variant_id=r.get("variant_id"),
                                reason=u["reason"][:450], note=rules.with_header(form.get("note") or "", form, 2000),
                                user_id=ctx.user.id, user_name=user_name(ctx))
        db.add(item)
        unmatched_rows.append(item)
        unmatched.append({"id": str(item.id), "sku": item.product_code, "color": item.color, "size": item.size, "qty": item.qty,
                          "bag": item.bag, "reason": item.reason})
    db.flush()
    standards.on_unmatched(db, ctx, unmatched_rows, arrived_at)
    matched_qty = sum(r["qty"] for r in positive)
    unmatched_qty = sum(x["qty"] for x in unmatched)
    result: dict[str, Any] = {"draft_id": str(d.id), "receipts": results, "matched_received": matched_qty,
                              "unmatched_received": unmatched_qty, "unmatched_items": unmatched,
                              "received": matched_qty + unmatched_qty}
    if plan:
        result["allocation"] = plan
    d.form, d.state, d.confirm_hash, d.result, d.version = form, "confirmed", request_hash, ords.jsonable(result), d.version + 1
    if preview is not None:
        preview.status = "done"
    db.flush()
    audit(db, ctx, "production.incoming_confirm", "incoming", d.id,
          {"matched": matched_qty, "unmatched": unmatched_qty, "receipts": [x["number"] for x in results]})
    return d.result


# ---------------------------------------------------------------- aliases & JSON import

def alias_rows(db: Session, ws: uuid.UUID) -> list[dict]:
    return [{"sku": a.product_code, "raw_color": a.raw_color, "color": a.color}
            for a in db.scalars(select(ColorAlias).where(ColorAlias.workspace_id == ws).order_by(ColorAlias.product_code, ColorAlias.raw_color))]


def _catalog(db: Session, ws: uuid.UUID) -> list[dict]:
    return [{"id": v.id, "sku": v.product_code, "color": v.color, "size": v.size} for v in svc.list_variants(db, ws)]


def preview_json(db: Session, ctx: Ctx, text: str) -> dict:
    try:
        parsed = rules.parse_receipt_json(text)
    except rules.IncomingError as e:
        bad(str(e))
    variants = _catalog(db, ctx.workspace_id)
    p = svc.create_preview(db, ctx, "incoming-json", parsed)
    return {"id": str(p.id), **parsed, "lines": rules.json_suggestions(parsed["lines"], variants, alias_rows(db, ctx.workspace_id)),
            "variants": variants, "suppliers": [s.name for s in svc.suppliers(db, ctx.workspace_id)]}


def create_from_json(db: Session, ctx: Ctx, preview_id: uuid.UUID, data: dict) -> dict:
    """Turns a reviewed JSON slip into an ordinary draft slip. No goods are booked here."""
    request_hash = svc.digest(data)
    p = svc.load_preview(db, ctx, preview_id, "incoming-json")
    if p.status == "done":
        if p.body["request_hash"] != request_hash:
            conflict("Bản xem trước đã tạo phiếu với nội dung khác. Mở phiếu đã lưu.")
        return {"id": p.body["draft_id"], "replayed": True}
    svc.check_fresh(p, "Bản xem trước JSON hết hạn. Đọc lại JSON trước khi tạo phiếu.")
    if not data.get("metadata_reviewed"):
        bad("Cần xác nhận đã kiểm tra thông tin chứng từ.")
    supplier = (data.get("supplier") or "").strip()
    if not 1 <= len(supplier) <= 200:
        bad("Cần nhập nhà xưởng.")
    parsed = {k: p.body[k] for k in ("source", "lines", "total")}
    source, lines = parsed["source"], parsed["lines"]
    variants = _catalog(db, ctx.workspace_id)
    suggestions = {s["key"]: s for s in rules.json_suggestions(lines, variants, alias_rows(db, ctx.workspace_id))}
    mappings = {x["key"]: x for x in data.get("mappings") or []}
    if len(data.get("mappings") or []) != len(lines) or set(mappings) != {x["key"] for x in lines}:
        bad("Ánh xạ phải có đủ từng dòng nguồn, không được trùng hoặc bỏ dòng.")
    key = rules.document_key(source["document"]["document_id"])
    svc.lock(db, f"prd-json:{ctx.workspace_id}:{key}")
    if db.scalar(select(JsonSource.id).where(JsonSource.workspace_id == ctx.workspace_id, JsonSource.document_key == key)):
        conflict("Mã chứng từ JSON này đã có phiếu trên hệ thống. Mở lại phiếu đã lưu, không nhập lần nữa.")
    bags: dict[str, str] = {}
    rows = []
    for line in lines:
        mapping, suggestion = mappings[line["key"]], suggestions[line["key"]]
        sku, color = eng.code_of(mapping["sku"]), mapping["color"]
        same = [v for v in variants if eng.code_of(v["sku"]) == sku and eng.color_key(v["color"]) == eng.color_key(color)]
        keep = mapping["keep_unmatched"]
        if not keep and not same:
            bad(f"Dòng {line['source_row']}: chọn đúng mã/màu trong danh mục hoặc chủ động giữ hàng chưa đối chiếu.")
        if rules.mapping_needs_review(suggestion, mapping) and not mapping["reviewed"]:
            bad(f"Dòng {line['source_row']}: cần xác nhận đã kiểm tra nội dung và ánh xạ.")
        bag_key = f"label:{line['bag']}" if line["bag"] else f"blank-row:{line['source_row']}"  # a blank bag never inherits
        bags.setdefault(bag_key, uuid.uuid4().hex)
        group = uuid.uuid4().hex
        for size in eng.SIZES:
            v = next((v for v in same if v["size"] == size), None)
            rows.append({"id": uuid.uuid4().hex, "sku": sku, "color": color if keep or not same else same[0]["color"], "size": size,
                         "qty": line["quantities"][size], "bag": line["bag"], "bag_group": bags[bag_key], "line_group": group,
                         "variant_id": v["id"] if v else None, "order_id": None, "remember": False,
                         "mode": "unmatched" if keep else "auto", "excess_order_id": None})
    doc = source["document"]
    note = " · ".join(x for x in [f"JSON {doc['document_id']}", f"Kiểm hàng: {doc['checker']}" if doc["checker"] else "",
                                  (data.get("note") or "").strip()] if x)[:1000]
    form = clean_form({"date": data["date"], "supplier": supplier, "note": note, "include_drafts": False, "include_paused": False,
                       "rows": rows})
    draft = new_draft(db, ctx, form)
    db.add(JsonSource(workspace_id=ctx.workspace_id, document_key=key, document_id=doc["document_id"], draft_id=draft.id,
                      source_hash=svc.digest(source), source=source, decisions=data, original_total=parsed["total"], user_id=ctx.user.id))
    p.status, p.body = "done", {**p.body, "request_hash": request_hash, "draft_id": str(draft.id)}
    db.flush()
    audit(db, ctx, "production.incoming_json", "incoming", draft.id,
          {"document_id": doc["document_id"], "total": parsed["total"], "lines": len(lines)})
    return {"id": str(draft.id), "replayed": False}


def json_slips(db: Session, ctx: Ctx) -> list[dict]:
    rows = db.execute(select(JsonSource, IncomingDraft).join(IncomingDraft, IncomingDraft.id == JsonSource.draft_id)
                      .where(JsonSource.workspace_id == ctx.workspace_id, IncomingDraft.user_id == ctx.user.id)
                      .order_by(IncomingDraft.updated_at.desc()).limit(100))
    return [{"document_id": s.document_id, "original_total": s.original_total, "document": s.source.get("document"), **draft_summary(d)}
            for s, d in rows]


def json_source(db: Session, ctx: Ctx, draft_id: uuid.UUID) -> dict:
    get_draft(db, ctx, draft_id)
    src = db.scalar(select(JsonSource).where(JsonSource.draft_id == draft_id))
    if src is None:
        raise HTTPException(404, "Phiếu không có nguồn JSON.")
    return src.source


# ---------------------------------------------------------------- receiving report

def received_entries(db: Session, ws: uuid.UUID, date_from: date | None, date_to: date | None) -> list[dict]:
    """Every received quantity once: lines of non-void receipts plus unmatched rows."""
    q = select(Receipt).where(Receipt.workspace_id == ws,
                              ~select(ReceiptVoid.receipt_id).where(ReceiptVoid.receipt_id == Receipt.id).exists())
    u = select(UnmatchedReceipt).where(UnmatchedReceipt.workspace_id == ws)
    if date_from:
        q, u = q.where(Receipt.received_date >= date_from), u.where(UnmatchedReceipt.received_date >= date_from)
    if date_to:
        q, u = q.where(Receipt.received_date <= date_to), u.where(UnmatchedReceipt.received_date <= date_to)
    out = [{"id": f"r{x.id}", "receipt_id": str(r.id), "draft_id": str(r.draft_id) if r.draft_id else None, "actor": r.user_name,
            "date": r.received_date.isoformat(), "supplier": r.supplier_name, "sku": x.product_code, "color": x.color, "size": x.size,
            "qty": x.qty, "classification": "matched", "order_id": str(r.order_id), "code": r.order_code, "bag": "", "note": r.note,
            "reason": ""} for r in db.scalars(q) for x in r.lines]
    out += [{"id": f"u{x.id}", "receipt_id": str(x.draft_id), "draft_id": str(x.draft_id), "actor": x.user_name,
             "date": x.received_date.isoformat(), "supplier": x.supplier_name, "sku": x.product_code, "color": x.color, "size": x.size,
             "qty": x.qty, "classification": "unmatched", "order_id": None, "code": "", "bag": x.bag, "note": x.note, "reason": x.reason}
            for x in db.scalars(u)]
    return out


def report(db: Session, ws: uuid.UUID, filters: dict) -> dict:
    entries = received_entries(db, ws, svc.parse_day(filters.get("date_from")), svc.parse_day(filters.get("date_to")))
    orders = ords.order_rows(db, ws)
    result = receiving_report(entries, orders, filters, eng.vn_today().isoformat())
    result["options"] = {"skus": sorted({r["sku"] for r in entries} | {i["sku"] for o in orders for i in o["items"]}),
                         "suppliers": sorted({r["supplier"] for r in entries if r["supplier"]} | {o["supplier"] for o in orders})}
    return result


def unmatched_total(db: Session, ws: uuid.UUID, date_from: date, date_to: date) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(UnmatchedReceipt.qty), 0)).where(
        UnmatchedReceipt.workspace_id == ws, UnmatchedReceipt.received_date >= date_from, UnmatchedReceipt.received_date <= date_to)))
