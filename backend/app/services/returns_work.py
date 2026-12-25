"""Work on a return case: inspection, internal processing status, claims, parcels, assignment, evidence files, and the
ERP extras (disposition + restock into the shared stock ledger)."""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.deps import Ctx, audit
from ..engines import returns as eng
from ..engines import returns_facts as facts
from ..engines import wms as wms_eng
from ..engines import wms_carriers
from ..models_inventory import StockMovement
from ..models_returns import ReturnCase, ReturnClaim, ReturnEvent, ReturnInspection, ReturnMedia, ReturnParcel
from . import inventory as inv
from . import returns as svc
from . import returns_receipts as receipts_svc

MAX_MEDIA_BYTES = 50 * 1024 * 1024
MAX_MEDIA_PER_OWNER = 40


def _reason_text(text: str, minimum: int = 8) -> str:
    s = (text or "").strip()
    if len(s) < minimum:
        svc.fail(f"Nhập lý do / ghi chú ít nhất {minimum} ký tự.")
    return s[:2000]


def _replay(db: Session, ctx: Ctx, request_id: str, action: str, payload: dict) -> ReturnEvent | None:
    if not request_id:
        return None
    prior = db.scalar(select(ReturnEvent).where(ReturnEvent.workspace_id == ctx.workspace_id, ReturnEvent.request_id == request_id))
    if prior and (prior.user_id != ctx.user.id or prior.action != action or prior.data.get("payload") != payload):
        raise HTTPException(409, "Mã thao tác đã dùng cho nội dung khác.")
    return prior


# ----------------------------------------------------------------------------- inspection

def inspect(db: Session, ctx: Ctx, case_id: uuid.UUID, body: dict) -> dict:
    """Record what is physically in the parcel(s). Whole-case inspection needs every parcel received; a parcel can be
    inspected on its own and the case then shows "partially inspected". Re-inspecting is always allowed."""
    request_id = body.get("request_id") or ""
    payload = {k: v for k, v in body.items() if k != "request_id"}
    payload["parcel_id"] = str(payload["parcel_id"]) if payload.get("parcel_id") else None
    svc.lock_returns(db, ctx.workspace_id)
    c = svc.get_case(db, ctx, case_id, lock=True)
    svc.require_case_access(db, ctx, c)
    if _replay(db, ctx, request_id, "inspect", payload):
        db.rollback()
        return {"case": svc.case_full(db, ctx, svc.get_case(db, ctx, case_id)), "warnings": [], "replayed": True}
    if c.source_inactive:
        raise HTTPException(409, "Nguồn của hồ sơ đã bị loại bỏ; cần xác minh trước khi kiểm hàng.")
    svc.check_version(db, ctx, c, body.get("version"))
    note = _reason_text(body.get("note"), 3)
    parcels = [p for p in c.parcels if p.active]
    parcel = None
    if body.get("parcel_id"):
        parcel = next((p for p in parcels if str(p.id) == str(body["parcel_id"]) and p.received_at), None)
        if parcel is None:
            raise HTTPException(409, "Chỉ kiểm kiện đang hoạt động đã nhận thực tế.")
    elif (c.no_physical_return or (not parcels and not svc.matched_receipts(db, c)) or any(p.received_at is None for p in parcels)):
        raise HTTPException(409, "Phải nhận đủ các kiện đã khai báo trước khi kiểm toàn hồ sơ; có thể kiểm riêng kiện đã nhận.")
    items = [i for i in c.items if i.active]
    plain = [{"id": i.id, "qty_expected": i.qty_expected, "product_code": i.product_code} for i in items]
    lines = [{"id": x["id"], "quantity": x["quantity"], "condition": x.get("condition") or None, "qty_good": x.get("qty_good")}
             for x in body.get("items") or []]
    errors = eng.validate_inspection(plain, lines, body.get("condition") or "", whole=parcel is None)
    if errors:
        svc.fail("Chưa thể lưu kiểm hàng.", errors)
    condition = body["condition"]
    signature = eng.item_signature(plain)
    location = (body.get("location") or "").strip()[:200]
    record = ReturnInspection(workspace_id=ctx.workspace_id, case_id=c.id, parcel_id=parcel.id if parcel else None, user_id=ctx.user.id,
                              condition=condition, items=lines, item_signature=signature, note=note, location=location)
    db.add(record)
    db.flush()
    partial = False
    if parcel is None:
        state, results = eng.inspection_result(plain, condition, lines)
    else:
        # latest inspection of each active parcel, since the last whole-case inspection, over the same SKU list
        history = list(db.scalars(select(ReturnInspection).where(ReturnInspection.case_id == c.id).order_by(ReturnInspection.id)))
        cut = max((x.id for x in history if x.parcel_id is None), default=0)
        latest: dict[uuid.UUID, ReturnInspection] = {}
        for x in history:
            if x.parcel_id and x.id > cut and x.item_signature == signature:
                latest[x.parcel_id] = x
        partial = any(p.received_at is None or p.id not in latest for p in parcels)
        state, results = eng.aggregate_parcels(plain, [{"condition": latest[p.id].condition, "lines": latest[p.id].items}
                                                       for p in parcels if p.id in latest], partial)
    conds = svc.conditions_by_code(db, ctx.workspace_id)
    by_id = {i.id: i for i in items}
    warnings: list[str] = []
    for r in results:
        it = by_id[r["id"]]
        quality = r["condition"]
        cond = conds.get(quality or (state if state != "pending" else condition))
        good, damaged, missing = eng.stock_split(r["quantity"], it.qty_expected, bool(cond and cond["restockable"]), r["qty_good"], partial)
        it.qty_received, it.qty_good, it.qty_damaged, it.qty_missing, it.condition_code = r["quantity"], good, damaged, missing, quality or ""
        if it.restocked_qty > good:
            warnings.append(f"Dòng {it.product_code}: đã nhập kho {it.restocked_qty} nhưng lần kiểm mới chỉ có {good} hàng tốt — "
                            "cần điều chỉnh tồn kho.")
        if not it.restocked_qty:
            default = (cond or {}).get("default_disposition") or "pending"
            if default == "restock" and (not cond["restockable"] or good <= 0):
                default = "pending"
            it.disposition = default if not partial else "pending"
    c.inspection_status, c.inspection_partial, c.inspection_stale = state, partial, False
    c.inspected_at, c.inspected_by, c.location = svc.now(), ctx.user.id, location
    svc.bump(c)
    svc.log(db, ctx, c, "inspect", f"Kiểm hàng: {eng.CONDITION_LABEL.get(condition, condition)}. {note}",
            {"payload": payload, "status": state, "partial": partial}, parcel_id=parcel.id if parcel else None, request_id=request_id)
    svc.refresh(db, c)
    db.commit()
    return {"case": svc.case_full(db, ctx, svc.get_case(db, ctx, case_id)), "warnings": warnings, "replayed": False}


# ----------------------------------------------------------------------------- internal processing

def update_processing(db: Session, ctx: Ctx, c: ReturnCase, body: dict, fields: set[str]) -> None:
    note = _reason_text(body.get("note"))
    manager_fields = fields & {"processing_status", "assigned_to", "expected_at", "no_physical_return", "obligation_override",
                               "verification_status", "verification_result", "reason_id", "warehouse_id"}
    if manager_fields:
        svc.require_manager(ctx)
    no_return = body["no_physical_return"] if "no_physical_return" in manager_fields else c.no_physical_return
    override = body.get("obligation_override") if "obligation_override" in manager_fields else None
    parcels = [p for p in c.parcels if p.active]
    received = any(p.received_at for p in parcels) or bool(svc.matched_receipts(db, c))
    if override is not None and override not in ("source", "required", "not_required"):
        svc.fail("Nghĩa vụ nhận hàng không hợp lệ.")
    if received and (("no_physical_return" in manager_fields and no_return) or override == "not_required"):
        raise HTTPException(409, "Đã nhận kiện, không thể đổi thành không cần trả hàng.")
    if override == "required" and no_return:
        raise HTTPException(409, "Bỏ xác nhận không yêu cầu trả vật lý trước khi xác minh cần nhận hàng.")
    status = body.get("processing_status") if "processing_status" in manager_fields else None
    if status and status != c.processing_status:
        claims = list(db.scalars(select(ReturnClaim).where(ReturnClaim.case_id == c.id)))
        error = eng.processing_errors(
            status, has_paid_claim=any((x.received or 0) > 0 and x.received_on for x in claims),
            has_open_claim=any(x.status in eng.OPEN_CLAIMS for x in claims), no_physical_return=no_return,
            inspection_status=c.inspection_status, inspection_partial=c.inspection_partial, inspection_stale=c.inspection_stale,
            parcels_total=len(parcels), parcels_received=sum(1 for p in parcels if p.received_at), has_receipt=received)
        if error:
            raise HTTPException(409, error)
        c.processing_status = status
    if "no_physical_return" in manager_fields:
        c.no_physical_return = bool(no_return)
    if override is not None:
        source = facts.derive_facts(c.source_rows, c.workflow)["obligation"] if c.source_rows else "verify"
        c.obligation = source if override == "source" else override
        c.obligation_verified, c.obligation_conflict = override != "source", False
    if "assigned_to" in manager_fields:
        svc.check_member(db, ctx.workspace_id, body.get("assigned_to"))
        c.assigned_to = body.get("assigned_to")
    if "expected_at" in manager_fields:
        c.expected_at = body.get("expected_at")
    if "verification_status" in manager_fields and body.get("verification_status"):
        if body["verification_status"] not in eng.VERIFICATION:
            svc.fail("Tình trạng tra soát không hợp lệ.")
        c.verification_status = body["verification_status"]
    if "verification_result" in manager_fields:
        c.verification_result = (body.get("verification_result") or "").strip()[:4000]
    if "reason_id" in manager_fields:
        svc.check_reason(db, ctx.workspace_id, body.get("reason_id"))
        c.reason_id = body.get("reason_id")
    if "warehouse_id" in manager_fields:
        if received:
            raise HTTPException(409, "Đã có kiện nhận thực tế: không đổi kho của hồ sơ.")
        svc.check_warehouse(db, ctx.workspace_id, body.get("warehouse_id"))
        c.warehouse_id = body.get("warehouse_id")
    svc.bump(c)
    svc.log(db, ctx, c, "update", note, {"reason": note, "status": c.processing_status,
                                         "fields": sorted(manager_fields)})
    svc.refresh(db, c)


def assign(db: Session, ctx: Ctx, items: list[dict], user_id: uuid.UUID | None, reason: str) -> int:
    svc.require_manager(ctx)
    note = _reason_text(reason)
    if not 1 <= len(items) <= 50 or len({x["id"] for x in items}) != len(items):
        svc.fail("Chọn từ 1 đến 50 hồ sơ, không lặp.")
    svc.check_member(db, ctx.workspace_id, user_id)
    cases = [svc.get_case(db, ctx, x["id"], lock=True) for x in sorted(items, key=lambda x: str(x["id"]))]
    versions = {x["id"]: x["version"] for x in items}
    if any(c.version != versions[c.id] for c in cases):
        raise HTTPException(409, "Có hồ sơ đã thay đổi. Chưa phân công; tải lại để chọn đúng phiên bản.")
    for c in cases:
        previous = str(c.assigned_to) if c.assigned_to else None
        c.assigned_to = user_id
        svc.bump(c)
        svc.log(db, ctx, c, "assign", note, {"reason": note, "previous": previous, "assigned_to": str(user_id) if user_id else None})
    db.commit()
    return len(cases)


# ----------------------------------------------------------------------------- claims

def save_claim(db: Session, ctx: Ctx, c: ReturnCase, claim_id: uuid.UUID | None, body: dict) -> ReturnClaim:
    svc.require_manager(ctx)
    errors = eng.claim_errors(body["status"], body["reason"], body.get("requested"), body.get("approved"), body.get("received"),
                              body.get("received_on"))
    if errors:
        svc.fail("Khiếu nại không hợp lệ.", errors)
    if body.get("responsible_party") and body["responsible_party"] not in eng.PARTIES:
        svc.fail("Bên chịu trách nhiệm không hợp lệ.")
    if body.get("parcel_id") and not any(p.id == body["parcel_id"] for p in c.parcels):
        svc.fail("Kiện khiếu nại không thuộc hồ sơ.")
    svc.check_member(db, ctx.workspace_id, body.get("assigned_to"))
    if claim_id:
        claim = db.get(ReturnClaim, claim_id)
        if not claim or claim.case_id != c.id:
            raise HTTPException(404, "Không tìm thấy hồ sơ khiếu nại.")
        claim.version += 1
    else:
        claim = ReturnClaim(id=uuid.uuid4(), workspace_id=ctx.workspace_id, case_id=c.id, created_by=ctx.user.id, version=1)
        db.add(claim)
    claim.status, claim.reason = body["status"], body["reason"].strip()
    claim.requested, claim.approved, claim.received = body.get("requested"), body.get("approved"), body.get("received")
    claim.received_on, claim.deadline = body.get("received_on"), body.get("deadline")
    claim.claim_type = (body.get("claim_type") or "other").strip()[:50]
    claim.responsible_party = body.get("responsible_party") or "carrier"
    claim.carrier_name = (body.get("carrier_name") or "").strip()[:150]
    claim.parcel_id, claim.assigned_to = body.get("parcel_id"), body.get("assigned_to")
    claim.closed_at = (claim.closed_at or svc.now()) if claim.status in eng.ENDED_CLAIMS else None
    svc.bump(c)
    db.flush()
    svc.log(db, ctx, c, "claim", f"Khiếu nại “{eng.CLAIM_STATUS[claim.status]}”: {claim.reason}",
            {"claim_id": str(claim.id), "status": claim.status, "amount": claim.requested, "reason": claim.reason})
    svc.refresh(db, c)
    return claim


# ----------------------------------------------------------------------------- parcels & lines

def edit_parcel(db: Session, ctx: Ctx, c: ReturnCase, body: dict) -> None:
    svc.require_manager(ctx)
    reason = _reason_text(body.get("reason"))
    catalog = svc.carriers_catalog(db, ctx.workspace_id)
    carrier = None
    if body.get("carrier_id"):
        from .wms import get_carrier
        carrier = get_carrier(db, ctx.workspace_id, body["carrier_id"])
    old_codes: list[str] = []
    if body.get("parcel_id"):
        p = next((x for x in c.parcels if x.id == body["parcel_id"]), None)
        if p is None:
            raise HTTPException(404, "Không tìm thấy kiện.")
        if body.get("exclude") and p.received_at:
            raise HTTPException(409, "Không loại bỏ kiện đã nhận.")
        if body.get("exclude") is not None:
            p.active, p.excluded_manually = not body["exclude"], bool(body["exclude"])
        if "carrier_id" in body.get("_fields", ()):
            p.carrier_id, p.carrier_name = (carrier.id, carrier.name) if carrier else (None, "")
            p.carrier_origin, p.carrier_conflict = "manual", False
        old_codes = [p.tracking_code]
    else:
        code = wms_eng.normalize_code(body.get("tracking_code") or "")
        if wms_eng.valid_code(code):
            svc.fail(wms_eng.INVALID_CODE_MESSAGE)
        if any(x.tracking_code == code for x in c.parcels):
            raise HTTPException(409, f"Mã {code} đã có trong hồ sơ.")
        identity = wms_carriers.identify(code, catalog, known_id=carrier.id if carrier else None)
        p = ReturnParcel(id=uuid.uuid4(), workspace_id=ctx.workspace_id, tracking_code=code, carrier_id=identity["carrier_id"],
                         carrier_name=identity["carrier_name"], source_carrier="",
                         carrier_origin="manual" if carrier else identity["origin"], carrier_conflict=False, active=True,
                         excluded_manually=False)
        c.parcels.append(p)
        old_codes = [code]
    c.inspection_stale = c.inspection_stale or c.inspection_status != "pending"
    svc.bump(c)
    db.flush()
    svc.log(db, ctx, c, "parcel", f"Cập nhật kiện {p.tracking_code}: {reason}", {"reason": reason}, parcel_id=p.id, code=p.tracking_code)
    svc.refresh(db, c)
    svc.refresh_sharing(db, ctx.workspace_id, old_codes)
    receipts_svc.reconcile_receipts(db, ctx, codes=old_codes, orders=[])


def add_item(db: Session, ctx: Ctx, c: ReturnCase, product_code: str, variation: str, qty: int, reason: str) -> None:
    """Add a SKU line the source does not have (hand-made or incomplete cases)."""
    svc.require_manager(ctx)
    note = _reason_text(reason)
    code = (product_code or "").strip().upper()
    if not code:
        svc.fail("Mã sản phẩm không được để trống.")
    if any(i.active and i.product_code == code and i.variation == variation.strip() for i in c.items):
        raise HTTPException(409, f"Dòng {code} đã có trong hồ sơ.")
    c.items.append(svc.new_item(ctx, len(c.items), item_key=f"manual:{uuid.uuid4().hex}", product_code=code, qty_expected=qty,
                                seller_sku=code, name=code, variation=variation.strip()))
    c.inspection_stale = c.inspection_stale or c.inspection_status != "pending"
    svc.bump(c)
    svc.log(db, ctx, c, "item_add", f"Thêm dòng hàng {code} × {qty}: {note}", {"reason": note, "qty": qty})
    svc.refresh(db, c)


# ----------------------------------------------------------------------------- extras: disposition & restock

def set_dispositions(db: Session, ctx: Ctx, c: ReturnCase, updates: list[dict]) -> None:
    if c.inspection_status == "pending":
        raise HTTPException(409, "Cần kiểm hàng trước khi chọn hướng xử lý.")
    conds = svc.conditions_by_code(db, ctx.workspace_id)
    by_id = {i.id: i for i in c.items if i.active}
    errors = []
    for u in updates:
        it = by_id.get(u["id"])
        if it is None:
            errors.append(f"Dòng #{u['id']} không thuộc hồ sơ này.")
            continue
        d = svc.item_dict(it, conds)
        e = eng.validate_disposition(d, u["disposition"], d["restockable"])
        if e:
            errors.append(e)
    if errors:
        svc.fail("Hướng xử lý không hợp lệ.", errors)
    for u in updates:
        by_id[u["id"]].disposition = u["disposition"]
    svc.bump(c)
    svc.log(db, ctx, c, "disposition", "Cập nhật hướng xử lý.", {"items": updates})


def restock(db: Session, ctx: Ctx, c: ReturnCase, item_id: int, qty: int | None, warehouse_id: int | None) -> dict:
    """Move good units of one line into the shared stock ledger. Idempotent through the movement ref_key, never above the
    number of good units."""
    if c.inspection_status == "pending" or c.inspection_partial:
        raise HTTPException(409, "Cần kiểm hàng xong trước khi nhập lại kho.")
    it = next((i for i in c.items if i.id == item_id and i.active), None)
    if it is None:
        raise HTTPException(404, "Không tìm thấy dòng hàng.")
    conds = svc.conditions_by_code(db, ctx.workspace_id)
    if it.disposition not in ("restock", "pending"):
        raise HTTPException(409, f"Dòng {it.product_code} đang chọn hướng “{eng.DISPOSITION_LABEL[it.disposition]}”, hãy đổi sang “Nhập lại kho” trước.")
    d = svc.item_dict(it, conds)
    error = eng.validate_disposition(d, "restock", d["restockable"])
    if error:
        svc.fail(error)
    remaining = eng.restock_remaining(d)
    if remaining <= 0:
        raise HTTPException(409, f"Dòng {it.product_code} đã nhập kho đủ {it.restocked_qty}/{it.qty_good}.")
    q = remaining if qty is None else int(qty)
    if q <= 0:
        svc.fail("Số lượng nhập kho phải lớn hơn 0.")
    if q > remaining:
        svc.fail(f"Chỉ còn {remaining} hàng tốt có thể nhập kho (đã nhập {it.restocked_qty}/{it.qty_good}).")
    svc.check_warehouse(db, c.workspace_id, warehouse_id)
    target = warehouse_id or c.warehouse_id
    total = it.restocked_qty + q
    # "restock2": line ids restarted with the ret2_ tables, old ledger keys must never be mistaken for these
    key = f"return_restock2:{c.id}:{it.id}:{total}"
    already = db.scalar(select(StockMovement.id).where(StockMovement.workspace_id == c.workspace_id, StockMovement.ref_key == key))
    movement = None
    if not already:
        movement = inv.add_movement(db, c.workspace_id, it.product_code, q, "return_restock", warehouse_id=target, variation=it.variation,
                                    ref_type="return_case", ref_id=str(c.id), ref_key=key,
                                    unit_cost=svc.unit_cost(db, c.workspace_id, it.product_code, it.variation),
                                    note=f"Nhập lại kho từ hồ sơ hoàn {c.number}", user_id=ctx.user.id)
    it.restocked_qty, it.disposition = total, "restock"
    svc.bump(c)
    db.flush()
    svc.log(db, ctx, c, "restock", f"Nhập lại kho {q} × {it.product_code}.", {"item_id": it.id, "qty": q, "restocked_total": total, "ref_key": key})
    return {"qty": q, "restocked_total": total, "ref_key": key, "movement_id": movement.id if movement is not None else None}


# ----------------------------------------------------------------------------- evidence files

def sniff(mime: str, data: bytes) -> bool:
    head = data[:32]
    return {
        "image/jpeg": head[:3] == b"\xff\xd8\xff", "image/png": head[:8] == b"\x89PNG\r\n\x1a\n",
        "image/webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP", "application/pdf": head[:5] == b"%PDF-",
        "video/mp4": head[4:8] == b"ftyp", "video/webm": head[:4] == b"\x1a\x45\xdf\xa3",
    }.get(mime, False)


def media_root() -> Path:
    return Path(get_settings().upload_dir).resolve()


def save_media(db: Session, ctx: Ctx, data: bytes, filename: str, mime: str, case_id: uuid.UUID | None, session_id: uuid.UUID | None) -> ReturnMedia:
    if bool(case_id) == bool(session_id):
        svc.fail("Chọn một hồ sơ hoặc một phiên bàn giao.")
    if case_id:
        c = svc.get_case(db, ctx, case_id, lock=True)
        svc.require_case_access(db, ctx, c)
        count_filter = ReturnMedia.case_id == case_id
    else:
        c = None
        receipts_svc.get_session(db, ctx, session_id)
        count_filter = ReturnMedia.session_id == session_id
    if not data or len(data) > MAX_MEDIA_BYTES:
        raise HTTPException(413, "Tệp bằng chứng phải từ 1 byte đến 50 MB.")
    if not sniff(mime, data):
        svc.fail("Chỉ nhận ảnh JPEG/PNG/WEBP, PDF hoặc video MP4/WEBM có nội dung đúng định dạng.")
    if len(list(db.scalars(select(ReturnMedia.id).where(count_filter)))) >= MAX_MEDIA_PER_OWNER:
        svc.fail(f"Tối đa {MAX_MEDIA_PER_OWNER} bằng chứng cho một hồ sơ / phiên.")
    mid = uuid.uuid4()
    relative = f"returns/{ctx.workspace_id}/{mid}"  # the stored name never comes from the client
    target = media_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    name = (filename or "bang-chung").replace("\\", "/").split("/")[-1][:240]
    media = ReturnMedia(id=mid, workspace_id=ctx.workspace_id, case_id=case_id, session_id=session_id, filename=name, mime=mime,
                        size=len(data), sha256=hashlib.sha256(data).hexdigest(), path=relative, created_by=ctx.user.id)
    db.add(media)
    if c is not None:
        svc.log(db, ctx, c, "evidence", f"Thêm bằng chứng {name}.", {"media_id": str(mid)})
    else:
        audit(db, ctx, "returns.session_evidence", "return_session", session_id, {"media_id": str(mid)})
    db.commit()
    return media


def get_media(db: Session, ctx: Ctx, media_id: uuid.UUID) -> tuple[ReturnMedia, Path]:
    x = db.get(ReturnMedia, media_id)
    if not x or x.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy bằng chứng.")
    if x.case_id:
        svc.require_case_access(db, ctx, svc.get_case(db, ctx, x.case_id))
    else:
        receipts_svc.get_session(db, ctx, x.session_id)
    path = (media_root() / x.path).resolve()
    if media_root() not in path.parents or not path.is_file():
        raise HTTPException(404, "Tệp bằng chứng không còn trên máy chủ.")
    return x, path

