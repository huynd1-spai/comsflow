"""Return sources: platform return exports, failed-delivery exports and warehouse receipt lists (preview, then commit
all-or-nothing), plus the two secondary ways to open a case (from the Orders module, or by hand).

A newer export updates the platform side of a case only; receipts, inspections, assignment and claims are never touched."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import returns_facts as facts
from ..engines import returns_intake as intake
from ..engines import wms as wms_eng
from ..engines import wms_carriers
from ..models_returns import ReturnCase, ReturnClaim, ReturnImport, ReturnParcel, ReturnReceipt, ReturnSourceVersion
from . import returns as svc
from . import returns_receipts as receipts_svc
from . import sheets

CHANNELS = ("tiktok", "shopee", "lazada", "retail", "wholesale", "internal", "other")
PREVIEW_ROWS = 100
MAX_ERRORS = 300


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def read_source(data: bytes, filename: str, kind: str, mapping: dict[str, str] | None, options: dict | None = None) -> tuple[str, dict]:
    """First sheet that parses. 422 when the file cannot be read at all."""
    try:
        book = sheets.read_workbook(data, filename)
    except sheets.SheetError as e:
        svc.fail(str(e))
    first = None
    for sheet in book:
        result = intake.analyze(sheet["rows"], kind, mapping, options)
        if not result["fatal"]:
            return sheet["name"], result
        first = first or result
    svc.fail(first["fatal"] if first else "File không có dữ liệu.")


def check_context(db: Session, ws: uuid.UUID, kind: str, channel: str, shop: str, warehouse_id: int | None) -> None:
    errors = []
    if kind not in intake.KINDS:
        errors.append("Chọn loại nguồn.")
    if channel not in CHANNELS:
        errors.append("Chọn sàn / kênh của file.")
    if len(shop) > 120:  # a blank shop is allowed (one shop): V25 has no shop concept
        errors.append("Tên shop tối đa 120 ký tự.")
    if warehouse_id is None:
        errors.append("Chọn kho nhận hoàn.")
    if errors:
        svc.fail("Thiếu thông tin nguồn.", errors)
    svc.check_warehouse(db, ws, warehouse_id)


def _groups(rows: list[dict], kind: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(intake.group_key(r, kind), []).append(r)
    return out


def _existing_cases(db: Session, ws: uuid.UUID, channel: str, shop: str, keys: list[str], lock: bool = False) -> dict[str, ReturnCase]:
    out: dict[str, ReturnCase] = {}
    for i in range(0, len(keys), 2000):
        q = select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.order_channel == channel, ReturnCase.shop == shop,
                                     ReturnCase.external_id.in_(keys[i:i + 2000])).order_by(ReturnCase.id)
        if lock:
            q = q.with_for_update()
        for c in db.scalars(q.execution_options(populate_existing=True)):
            out[c.external_id] = c
    return out


def _fingerprint(existing: dict[str, ReturnCase]) -> str:
    return _sha(sorted([str(c.id), c.source_hash, c.version, str(c.last_import_id)] for c in existing.values()))


def _merged(case: ReturnCase | None, lines: list[dict]) -> list[dict]:
    previous = case.source_rows if case is not None and not case.source_inactive else []
    return facts.merge_source(previous, [facts.stored_row(x) for x in lines])


def _conflicts(db: Session, ws: uuid.UUID, kind: str, shop: str, warehouse_id: int, groups: dict, existing: dict) -> list[dict]:
    """Problems that only show against stored data."""
    out: list[dict] = []
    add = lambda lines, message: out.extend({"row": x["row"], "message": message, "raw": x.get("raw", {})} for x in lines)  # noqa: E731
    if kind == "warehouse_receipt":
        for lines in groups.values():
            head = lines[0]
            q = select(ReturnReceipt).where(ReturnReceipt.workspace_id == ws, ReturnReceipt.active, ReturnReceipt.warehouse_id == warehouse_id)
            q = q.where(ReturnReceipt.tracking_code == head["tracking"]) if head["tracking"] else q.where(
                ReturnReceipt.tracking_code == "", ReturnReceipt.order_code == head["order"], ReturnReceipt.shop == shop)
            stored = db.scalar(q.limit(1))
            evidence = _evidence(lines)
            if stored and stored.sku_evidence and evidence and receipts_svc._canonical(stored.sku_evidence) != receipts_svc._canonical(evidence):
                add(lines, "Số lượng / SKU nhận khác bằng chứng đã lưu cho mã này; xác minh trước khi nhập, không cộng hai nguồn.")
        return out
    for key, lines in groups.items():
        c = existing.get(key)
        if c is None:
            continue
        if c.order_number != lines[0]["order"]:
            add(lines, "Mã yêu cầu đã tồn tại với đơn gốc khác. Không ghi đè danh tính.")
        elif c.warehouse_id is not None and c.warehouse_id != warehouse_id:
            add(lines, "Yêu cầu đã thuộc kho khác. Không tự chuyển kho.")
        else:
            stamps = [_dt((x.get("meta") or {}).get("platform_updated")) for x in lines]
            newest = max((s for s in stamps if s), default=None)
            if newest and c.platform_updated_at and newest < c.platform_updated_at:
                add(lines, "Thời gian trạng thái trong file cũ hơn nguồn đang có; không ghi lùi trạng thái.")
    return out


def _evidence(lines: list[dict]) -> list[dict]:
    return [{"sku": x["sku"], "quantity": x["quantity"]} for x in lines if x["sku"] and x["quantity"] is not None]


def _identity(kind: str, file_hash: str, channel: str, shop: str, warehouse_id: int, mapping: dict, options: dict | None = None) -> str:
    extra = [] if not options or options == {"source_mode": "standard", "logistics_group": "mixed", "logistics_confirmed": False, "include_excluded": False} else [options]
    return _sha([kind, file_hash, channel, shop, warehouse_id, mapping, *extra])  # the same file read another way is another import


def analyse_upload(db: Session, ws: uuid.UUID, data: bytes, filename: str, kind: str, channel: str, shop: str, warehouse_id: int | None,
                   mapping: dict[str, str] | None, lock: bool = False, options: dict | None = None) -> dict:
    shop = (shop or "").strip()
    check_context(db, ws, kind, channel, shop, warehouse_id)
    sheet, result = read_source(data, filename, kind, mapping, options)
    if result["tiktok"] and kind == "customer_return" and channel != "tiktok":
        svc.fail("File nhận dạng là TikTok Shop; sàn chọn không khớp.")
    if result["shopee"] and channel != "shopee":
        svc.fail("File nhận dạng là Shopee; sàn chọn không khớp.")
    groups = _groups(result["rows"], kind)
    existing = {} if kind == "warehouse_receipt" else _existing_cases(db, ws, channel, shop, list(groups), lock)
    conflicts = _conflicts(db, ws, kind, shop, warehouse_id, groups, existing)
    errors = sorted(result["errors"] + conflicts, key=lambda e: e["row"])
    bad_rows = {e["row"] for e in errors}
    identity = _identity(kind, hashlib.sha256(data).hexdigest(), channel, shop, warehouse_id, result["mapping"], result["options"])
    prior = db.scalar(select(ReturnImport).where(ReturnImport.workspace_id == ws, ReturnImport.identity_hash == identity))
    return {"sheet": sheet, "result": result, "groups": groups, "existing": existing, "errors": errors, "bad_rows": bad_rows, "options": result["options"],
            "identity": identity, "prior": prior, "shop": shop, "fingerprint": _fingerprint(existing),
            "file_hash": hashlib.sha256(data).hexdigest()}


def preview(db: Session, ws: uuid.UUID, data: bytes, filename: str, kind: str, channel: str, shop: str, warehouse_id: int | None,
            mapping: dict[str, str] | None, options: dict | None = None) -> dict:
    a = analyse_upload(db, ws, data, filename, kind, channel, shop, warehouse_id, mapping, options=options)
    result, groups, existing = a["result"], a["groups"], a["existing"]
    rows = [r for r in result["rows"] if r["row"] not in a["bad_rows"]]
    shown, changed_status, changed_money, unchanged = [], 0, 0, 0
    for key, lines in groups.items():
        c = existing.get(key)
        changes = facts.source_changes(c.source_rows, _merged(c, lines)) if c is not None else []
        if c is not None:
            changed_status += any(x["field"] in ("status", "substatus") for x in changes)
            changed_money += any(x["financial"] for x in changes)
            unchanged += not changes
        if len(shown) < PREVIEW_ROWS:
            head = lines[0]
            derived = facts.derive_facts([facts.stored_row(x) for x in lines], kind) if kind != "warehouse_receipt" else None
            shown.append({
                "key": key, "order": head["order"], "tracking": sorted({x["tracking"] for x in lines if x["tracking"]}),
                "lines": [{"sku": x.get("seller_sku") or x.get("sku") or x.get("name", ""), "variant": x.get("variant", ""), "quantity": x["quantity"]} for x in lines],
                "date": head.get("requested") or head.get("received_at"), "status": head.get("status", ""),
                "obligation": derived["obligation"] if derived else None,
                "obligation_label": facts.OBLIGATION_LABEL[derived["obligation"]] if derived else None,
                "case_number": c.number if c else None, "outcome": "update" if c and changes else "unchanged" if c else "new",
                "changes": changes[:30], "has_error": any(x["row"] in a["bad_rows"] for x in lines)})
    dates = sorted(r.get("requested") or r.get("received_at") for r in rows)
    summary = {
        "rows": result["total"], "valid": len(rows), "errors": len(a["errors"]), "duplicates": result["duplicates"],
        "requests": len(groups), "orders": len({r["order"] for r in rows if r["order"]}),
        "tracking": len({r["tracking"] for r in rows if r["tracking"]}),
        "new_requests": 0 if kind == "warehouse_receipt" else sum(1 for k in groups if k not in existing),
        "existing_requests": len(existing), "unchanged": unchanged, "status_changes": changed_status, "financial_changes": changed_money,
        "warnings": len(result["warnings"]), "from_date": dates[0] if dates else None, "to_date": dates[-1] if dates else None,
        "excluded": len(result["excluded"]),
    }
    reused = a["prior"] is not None
    return {"kind": kind, "filename": filename, "sheet": a["sheet"], "headers": result["headers"], "mapping": result["mapping"],
            "ambiguous": result["ambiguous"], "fields": {k: v[0] for k, v in intake.FIELDS.items()},
            "required": list(intake.REQUIRED[kind]), "tiktok": result["tiktok"], "shopee": result["shopee"], "options": a["options"],
            "excluded": intake.exclusion_summary(result["excluded"]), "excluded_rows": result["excluded"][:100], "summary": summary, "rows": shown,
            "errors": [{"row": e["row"], "message": e["message"], "raw": e["raw"]} for e in a["errors"][:MAX_ERRORS]],
            "warnings": result["warnings"][:100], "fingerprint": a["fingerprint"], "reused": reused,
            "can_commit": not a["errors"] and bool(rows)}


# ----------------------------------------------------------------------------- writing cases

def apply_case_source(db: Session, ctx: Ctx, c: ReturnCase | None, lines: list[dict], *, workflow: str, channel: str, shop: str,
                      warehouse_id: int, import_id: uuid.UUID, number: str, catalog: list[dict], reasons: dict) -> tuple[ReturnCase, list[dict], bool]:
    """Create or update one case from the lines of one request. Returns (case, changes, is_new)."""
    external = lines[0]["request"]
    is_new = c is None
    before = [] if c is None else list(c.source_rows or [])
    merged = _merged(c, lines)
    head = next(x for x in merged if x["item_key"] == lines[0]["item_key"])
    changes = facts.source_changes(before, merged)
    signature = lambda rows: sorted((x["item_key"], x["quantity"]) for x in rows)  # noqa: E731
    old_codes = {x["tracking"] for x in before if x.get("tracking")}
    needs_recheck = not is_new and (signature(before) != signature(merged) or any(x["tracking"] and x["tracking"] not in old_codes for x in lines))
    reactivated = c is not None and c.source_inactive
    if c is None:
        c = svc.blank_case(ctx, number=number, external_id=external, order_channel=channel, shop=shop, workflow=workflow,
                           order_number=head["order"], warehouse_id=warehouse_id, source="import")
        db.add(c)
    changed = is_new or bool(changes) or reactivated
    requested = _dt(head["requested"])
    if changed:
        c.requested_at, c.return_date = requested, requested.astimezone(wms_eng.VN_TZ).date()
        c.platform_status, c.platform_substatus = head.get("status") or "", head.get("substatus") or ""
        c.return_type = head.get("type") or ""
        c.source_rows, c.source_hash = merged, facts.source_digest(merged)
    c.source_inactive, c.last_import_id, c.workflow = False, import_id, workflow
    if c.warehouse_id is None:
        c.warehouse_id = warehouse_id
    reason = next((str((x.get("meta") or {}).get("reason")) for x in merged if (x.get("meta") or {}).get("reason")), "") or c.reason_text
    c.reason_text, c.reason_group = reason[:500], facts.classify_reason(reason)
    if c.reason_id is None:
        c.reason_id = svc.match_reason(reason, reasons)
    derived = facts.derive_facts(merged, workflow)
    if c.obligation_verified:  # a manager's verified decision survives; a contradicting source is flagged
        c.obligation_conflict = derived["obligation"] != "verify" and c.obligation != derived["obligation"]
    else:
        c.obligation, c.obligation_conflict = derived["obligation"], False
    c.shipping_state, c.refund_only, c.source_cancelled = derived["shipping_state"], derived["refund_only"], derived["source_cancelled"]
    c.ordered_at, c.cancelled_at = _dt(derived["ordered_at"]), _dt(derived["cancelled_at"])
    c.platform_updated_at, c.approved_at = _dt(derived["platform_updated_at"]), _dt(derived["approved_at"])
    c.order_amount, c.refund_amount, c.goods_value = derived["order_amount"], derived["refund_amount"], derived["goods_value"]
    c.refund_paid, c.financial_conflict = derived["refund_paid"], derived["financial_conflict"]
    if needs_recheck and c.inspection_status != "pending":
        c.inspection_stale = True
    # only the incoming lines are written: a SKU missing from a newer file keeps its warehouse work
    by_key = {i.item_key: i for i in c.items}
    incoming = {x["item_key"] for x in lines}
    for row in merged:
        if row["item_key"] not in incoming:
            continue
        meta = row.get("meta") or {}
        code = (row.get("seller_sku") or row.get("sku") or row.get("name") or "")[:100]
        item = by_key.get(row["item_key"])
        if item is None:
            item = svc.new_item(ctx, len(c.items), item_key=row["item_key"], product_code=code, qty_expected=row["quantity"])
            c.items.append(item)
        item.qty_expected, item.active = row["quantity"], True
        item.product_code = code.strip().upper() or item.product_code
        for attr, value in (("sku_id", row.get("sku")), ("seller_sku", row.get("seller_sku")), ("name", row.get("name")),
                            ("variation", row.get("variant")), ("color", meta.get("color")), ("size", meta.get("size"))):
            if value:
                setattr(item, attr, str(value)[:500 if attr == "name" else 100 if attr != "variation" else 300])
        if row.get("unit_amount") is not None:
            item.unit_amount = row["unit_amount"]
    if reactivated:
        for item in c.items:
            item.active = item.item_key in {x["item_key"] for x in merged}
    parcels = {p.tracking_code: p for p in c.parcels}
    for row in lines:
        code = row["tracking"]
        if not code:
            continue
        p = parcels.get(code)
        manual = p is not None and p.carrier_origin == "manual"
        identity = wms_carriers.identify(code, catalog, row.get("source_carrier") or (p.source_carrier if p else ""),
                                         p.carrier_id if manual else None)
        if p is None:
            p = ReturnParcel(id=uuid.uuid4(), workspace_id=ctx.workspace_id, tracking_code=code, carrier_name="", source_carrier="",
                             carrier_origin="unknown", carrier_conflict=False, active=True, excluded_manually=False)
            c.parcels.append(p)
            parcels[code] = p
        if row.get("source_carrier"):
            p.source_carrier = row["source_carrier"]
        p.carrier_conflict = identity["conflict"]
        if not manual:
            p.carrier_id, p.carrier_name, p.carrier_origin = identity["carrier_id"], identity["carrier_name"], identity["origin"]
        if not p.excluded_manually:
            p.active = True
    current = {x["tracking"] for x in merged if x.get("tracking")}
    for p in c.parcels:
        if p.active and p.carrier_origin != "manual" and p.tracking_code not in current:
            if p.received_at:
                c.verification_status = "source_conflict"
            elif reactivated:
                p.active = False
    if changed and not is_new:
        svc.bump(c)
    return c, changes, is_new


def apply_source_extras(db: Session, ctx: Ctx, c: ReturnCase, lines: list[dict]) -> None:
    """What the V25-style sources know beyond the ERP case columns (Shopee package, buyer account, "platform says returned",
    the logistics group) goes to ``ret2_case_extras``. Empty values never erase, and the delivery follow-up already done on the case
    is never overwritten."""
    from . import returns_v25_core as v25
    sources = [x["v25"] for x in lines if x.get("v25")]
    group = next((x["logistics_group"] for x in lines if x.get("logistics_group")), "")
    if not sources and not group:
        return
    e = v25.get_extras(db, c, lock=True)
    if e is None:
        e = v25.blank_extras(c.id, c.workspace_id)
        db.add(e)
    merged: dict[str, Any] = {}
    for x in sources:
        for k, v in x.items():
            if v not in ("", None) and k not in merged:
                merged[k] = v
    if group:
        merged["logistics_import_group"] = group
        if not sources:
            merged.setdefault("v25_import_source", "TikTok · Vấn đề gửi hàng và kho vận")
            if not any((x.get("meta") or {}).get("cancelled_at") for x in lines):
                merged.update(reporting_date_source="Created Time", reporting_date_fallback=True)
    if e.delivery_status:  # the follow-up already done on the case wins over the file
        merged.pop("delivery_status", None)
    if isinstance(merged.get("platform_return_reported_at"), str):
        merged["platform_return_reported_at"] = _dt(merged["platform_return_reported_at"])
    for k, v in merged.items():
        if hasattr(e, k):
            setattr(e, k, v)
    v25.touch(e, ctx)


def _supersede_placeholders(db: Session, ctx: Ctx, channel: str, orders: list[str]) -> int:
    """Cases opened from the Orders module are only placeholders: the platform's own return file replaces untouched ones."""
    n = 0
    for i in range(0, len(orders), 2000):
        for c in db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ctx.workspace_id, ReturnCase.source == "orders",
                                                     ReturnCase.order_channel == channel, ReturnCase.order_number.in_(orders[i:i + 2000]),
                                                     ~ReturnCase.source_inactive, ~ReturnCase.has_receipt,
                                                     ReturnCase.inspection_status == "pending")):
            if db.scalar(select(ReturnClaim.id).where(ReturnClaim.case_id == c.id).limit(1)):
                continue
            c.source_inactive = True
            svc.bump(c)
            svc.log(db, ctx, c, "superseded", "Thay bằng hồ sơ từ file hoàn của sàn.", audit_it=False)
            n += 1
    return n


def commit(db: Session, ctx: Ctx, data: bytes, filename: str, kind: str, channel: str, shop: str, warehouse_id: int | None,
           mapping: dict[str, str] | None, fingerprint: str | None, options: dict | None = None) -> dict:
    ws = ctx.workspace_id
    svc.ensure_defaults(db, ws)
    svc.lock_returns(db, ws)
    a = analyse_upload(db, ws, data, filename, kind, channel, shop, warehouse_id, mapping, lock=True, options=options)
    if a["prior"] is not None:
        db.rollback()
        return {"reused": True, "import_id": str(a["prior"].id), "created": 0, "updated": 0, "unchanged": 0, "receipts": 0,
                "matched": 0, "ambiguous": 0, "superseded": 0, "excluded": len(a["result"]["excluded"])}
    if a["errors"]:
        svc.fail("File còn dòng lỗi: không lưu một phần. Sửa hết rồi nhập lại.",
                 [f"Dòng {e['row']}: {e['message']}" for e in a["errors"][:20]])
    if not a["groups"]:
        svc.fail("File không có dòng hợp lệ để nhập.")
    if fingerprint and fingerprint != a["fingerprint"]:
        raise HTTPException(409, "Dữ liệu đổi sau khi xem trước. Đọc và đối chiếu lại file trước khi cập nhật.")
    record = ReturnImport(id=uuid.uuid4(), workspace_id=ws, kind=kind, filename=(filename or "")[:255], file_hash=a["file_hash"],
                          identity_hash=a["identity"], order_channel=channel, shop=a["shop"], warehouse_id=warehouse_id,
                          rows=a["result"]["total"], summary={}, created_by=ctx.user.id)
    db.add(record)
    db.flush()
    out = {"reused": False, "import_id": str(record.id), "created": 0, "updated": 0, "unchanged": 0, "receipts": 0, "matched": 0,
           "ambiguous": 0, "superseded": 0, "excluded": 0}
    codes = sorted({r["tracking"] for r in a["result"]["rows"] if r["tracking"]})
    orders = sorted({r["order"] for r in a["result"]["rows"] if r["order"]})
    catalog = svc.carriers_catalog(db, ws)
    if kind == "warehouse_receipt":
        for lines in a["groups"].values():
            head = lines[0]
            receipt, existed = receipts_svc.record_receipt(
                db, ctx, warehouse_id=warehouse_id, code=head["tracking"], order=head["order"], shop=a["shop"], source="warehouse_file",
                employee=head["employee"], courier=head["courier"], note=head["note"], source_carrier=head["source_carrier"],
                at=_dt(head["received_at"]), evidence=_evidence(lines), import_id=record.id)
            out["receipts"] += not existed
            if receipt.case_id:
                c = svc.get_case(db, ctx, receipt.case_id, lock=True)
                receipts_svc.apply_receipt_quantities(db, c)
                svc.refresh(db, c)
    else:
        reasons = svc.reasons_map(db, ws)
        new_keys = [k for k in a["groups"] if k not in a["existing"]]
        numbers = iter(svc.next_numbers(db, ws, len(new_keys)))
        touched: list[uuid.UUID] = []
        for key, lines in a["groups"].items():
            current = a["existing"].get(key)
            c, changes, is_new = apply_case_source(
                db, ctx, current, lines, workflow=kind, channel=channel, shop=a["shop"], warehouse_id=warehouse_id, import_id=record.id,
                number=next(numbers) if current is None else "", catalog=catalog, reasons=reasons)
            db.flush()
            db.add(ReturnSourceVersion(workspace_id=ws, case_id=c.id, import_id=record.id, rows=[x.get("raw", {}) for x in lines], changes=changes))
            apply_source_extras(db, ctx, c, lines)
            out["created" if is_new else "updated" if changes else "unchanged"] += 1
            if is_new or changes:
                svc.log(db, ctx, c, "import", "Tạo hồ sơ từ file nguồn." if is_new else f"Cập nhật nguồn ({len(changes)} thay đổi).",
                        {"import_id": str(record.id), "changes": [] if is_new else changes[:50]}, audit_it=False)
            touched.append(c.id)
        out["superseded"] = _supersede_placeholders(db, ctx, channel, orders)
        svc.refresh_sharing(db, ws, codes, touched)
    match = receipts_svc.reconcile_receipts(db, ctx, codes=codes, orders=orders, warehouse_id=warehouse_id, limit=5000)
    out["matched"], out["ambiguous"] = match["matched"], match["ambiguous"]
    out["excluded"] = len(a["result"]["excluded"])
    record.summary = {k: v for k, v in out.items() if k not in ("reused", "import_id")}
    audit(db, ctx, "returns.import_file", "return_import", record.id, {"filename": record.filename, "kind": kind, **record.summary})
    db.commit()
    return out


def history(db: Session, ws: uuid.UUID, limit: int = 100) -> list[dict]:
    rows = list(db.scalars(select(ReturnImport).where(ReturnImport.workspace_id == ws).order_by(ReturnImport.created_at.desc()).limit(limit)))
    names = svc.user_names(db, [r.created_by for r in rows])
    return [{"id": str(r.id), "kind": r.kind, "kind_label": intake.KINDS.get(r.kind, r.kind), "filename": r.filename,
             "order_channel": r.order_channel, "shop": r.shop, "warehouse_id": r.warehouse_id, "rows": r.rows, "summary": r.summary,
             "by": names.get(r.created_by, ""), "at": svc.iso(r.created_at)} for r in rows]


def import_changes(db: Session, ws: uuid.UUID, import_id: uuid.UUID) -> list[dict]:
    record = db.get(ReturnImport, import_id)
    if not record or record.workspace_id != ws:
        raise HTTPException(404, "Không tìm thấy lần nhập.")
    q = (select(ReturnSourceVersion, ReturnCase).join(ReturnCase, ReturnCase.id == ReturnSourceVersion.case_id)
         .where(ReturnSourceVersion.import_id == import_id).order_by(ReturnCase.number).limit(1000))
    return [{"case_id": str(c.id), "number": c.number, "external_id": c.external_id, "changes": v.changes} for v, c in db.execute(q)]


# ----------------------------------------------------------------------------- secondary sources

def plan_orders(db: Session, ws: uuid.UUID, groups: list[dict]) -> list[dict]:
    numbers = sorted({g["order_number"] for g in groups})
    have: dict[str, list[ReturnCase]] = {}
    for i in range(0, len(numbers), 2000):
        for c in db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.order_number.in_(numbers[i:i + 2000]),
                                                     ~ReturnCase.source_inactive)):
            have.setdefault(c.order_number, []).append(c)
    out = []
    for g in groups:
        match = next((c for c in have.get(g["order_number"], []) if c.order_channel in ("", g["order_channel"])), None)
        out.append({**g, "outcome": "exists" if match else "new", "case_number": match.number if match else None})
    return out


def commit_orders(db: Session, ctx: Ctx, groups: list[dict], warehouse_id: int | None) -> dict:
    """Cases from the Orders module. They are placeholders to verify: an order marked refunded may need no goods back."""
    ws = ctx.workspace_id
    svc.ensure_defaults(db, ws)
    svc.check_warehouse(db, ws, warehouse_id)
    svc.lock_returns(db, ws)
    plan = plan_orders(db, ws, groups)
    fresh = [g for g in plan if g["outcome"] == "new"]
    stale = _existing_cases_by_external(db, ws, [f"ORD:{g['order_number']}" for g in fresh])
    fresh = [g for g in fresh if f"ORD:{g['order_number']}" not in stale]
    numbers = svc.next_numbers(db, ws, len(fresh))
    reasons = svc.reasons_map(db, ws)
    catalog = svc.carriers_catalog(db, ws)
    ids = []
    for number, g in zip(numbers, fresh):
        reason = g.get("reason_text", "")
        c = svc.blank_case(ctx, number=number, external_id=f"ORD:{g['order_number']}", order_channel=g["order_channel"], shop="",
                           order_number=g["order_number"], warehouse_id=warehouse_id, source="orders",
                           return_date=date.fromisoformat(g["return_date"]), reason_text=reason, reason_group=facts.classify_reason(reason),
                           reason_id=svc.match_reason(reason, reasons), platform_status=g.get("order_status") or "", obligation="verify")
        db.add(c)
        for i, it in enumerate(g["items"]):
            c.items.append(svc.new_item(ctx, i, item_key=f"orders:{i}:{it['product_code']}"[:80], product_code=it["product_code"],
                                        qty_expected=it["qty"], name=it["product_code"], variation=it.get("variation", "")[:300]))
        code = wms_eng.normalize_code(g.get("tracking_code", ""))
        if code and not wms_eng.valid_code(code):
            identity = wms_carriers.identify(code, catalog, g.get("carrier", ""))
            c.parcels.append(ReturnParcel(id=uuid.uuid4(), workspace_id=ws, tracking_code=code, carrier_id=identity["carrier_id"],
                                          carrier_name=identity["carrier_name"], source_carrier=g.get("carrier", ""),
                                          carrier_origin=identity["origin"], carrier_conflict=identity["conflict"], active=True,
                                          excluded_manually=False))
        db.flush()
        svc.log(db, ctx, c, "create", "Tạo từ đơn hoàn/hủy của module Đơn hàng (cần xác minh nghĩa vụ hoàn).", audit_it=False)
        ids.append(c.id)
    codes = [wms_eng.normalize_code(g.get("tracking_code", "")) for g in fresh]
    svc.refresh_sharing(db, ws, codes, ids)
    return {"created": len(ids), "skipped_existing": len(plan) - len(ids), "case_ids": [str(i) for i in ids]}


def _existing_cases_by_external(db: Session, ws: uuid.UUID, externals: list[str]) -> set[str]:
    if not externals:
        return set()
    return set(db.scalars(select(ReturnCase.external_id).where(ReturnCase.workspace_id == ws, ReturnCase.external_id.in_(externals))))


def create_manual(db: Session, ctx: Ctx, body: dict) -> ReturnCase:
    ws = ctx.workspace_id
    svc.ensure_defaults(db, ws)
    svc.lock_returns(db, ws)
    code = wms_eng.normalize_code(body.get("tracking_code") or "")
    order = (body.get("order_number") or "").strip().upper()
    if code and wms_eng.valid_code(code):
        svc.fail(wms_eng.INVALID_CODE_MESSAGE)
    if not code and not order:
        svc.fail("Cần nhập mã vận đơn hoặc mã đơn hàng.")
    channel = body.get("order_channel") or ""
    if channel and channel not in CHANNELS:
        svc.fail("Kênh không hợp lệ.")
    svc.check_warehouse(db, ws, body.get("warehouse_id"))
    svc.check_reason(db, ws, body.get("reason_id"))
    if code:
        clash = db.scalar(select(ReturnCase.number).join(ReturnParcel, ReturnParcel.case_id == ReturnCase.id).where(
            ReturnParcel.workspace_id == ws, ReturnParcel.tracking_code == code, ReturnParcel.active, ~ReturnCase.source_inactive).limit(1))
        if clash:
            raise HTTPException(409, f"Mã vận đơn đã có trong hồ sơ {clash}. Bổ sung vào hồ sơ đó thay vì tạo mới.")
    seen: set[tuple[str, str]] = set()
    for it in body.get("items") or []:
        key = (it["product_code"].strip().upper(), it.get("variation", "").strip().upper())
        if key in seen:
            svc.fail(f"Dòng {it['product_code']} bị lặp trong hồ sơ.")
        seen.add(key)
    number = svc.next_numbers(db, ws, 1)[0]
    c = svc.blank_case(ctx, number=number, external_id=f"MAN:{number}", order_channel=channel, shop=(body.get("shop") or "").strip(),
                       order_number=order, warehouse_id=body.get("warehouse_id"), source="manual",
                       return_date=body.get("return_date") or svc.today_local(), reason_id=body.get("reason_id"),
                       note=(body.get("note") or "").strip(), obligation="required", obligation_verified=True)
    db.add(c)
    for i, it in enumerate(body.get("items") or []):
        pc = it["product_code"].strip().upper()
        c.items.append(svc.new_item(ctx, i, item_key=f"manual:{uuid.uuid4().hex}", product_code=pc, seller_sku=pc, name=pc,
                                    variation=it.get("variation", "").strip(), qty_expected=it["qty_expected"]))
    if code:
        identity = wms_carriers.identify(code, svc.carriers_catalog(db, ws), body.get("carrier") or "")
        c.parcels.append(ReturnParcel(id=uuid.uuid4(), workspace_id=ws, tracking_code=code, carrier_id=identity["carrier_id"],
                                      carrier_name=identity["carrier_name"], source_carrier=body.get("carrier") or "",
                                      carrier_origin=identity["origin"], carrier_conflict=identity["conflict"], active=True,
                                      excluded_manually=False))
    db.flush()
    svc.log(db, ctx, c, "create", "Tạo hồ sơ hoàn thủ công.", {"source": "manual"})
    svc.refresh_sharing(db, ws, [code], [c.id])
    receipts_svc.reconcile_receipts(db, ctx, codes=[code] if code else [], orders=[order] if order else [])
    db.commit()
    return c
