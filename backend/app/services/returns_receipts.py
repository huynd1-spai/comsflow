"""Physical receipt of returned parcels: scan station, receipt ledger ("sổ nhận thực tế"), matching with sources,
hand-over sessions and undo.

A receipt is evidence that something arrived. It never creates a case, never means the goods were counted or checked."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import wms as wms_eng
from ..engines import wms_carriers
from ..models_returns import ReturnCase, ReturnEvent, ReturnMedia, ReturnParcel, ReturnReceipt, ReturnSession
from . import returns as svc
from . import wms_shifts

UNDO_MINUTES = 10
PASSIVE_ACTIONS = ("duplicate", "unknown", "ambiguous", "duplicate_receipt", "physical_receipt")
OUTCOME_MESSAGE = {
    "received": "ĐÃ NHẬN KIỆN — chờ kiểm hàng",
    "duplicate": "MÃ ĐÃ ĐƯỢC NHẬN TRƯỚC ĐÓ",
    "unknown": "ĐÃ LƯU NHẬN THỰC TẾ — CHỜ ĐỐI CHIẾU NGUỒN",
    "ambiguous": "ĐÃ LƯU NHẬN THỰC TẾ — MÃ KHỚP NHIỀU HỒ SƠ, CẦN XÁC MINH",
    "needs_confirmation": "MÃ KHỚP NHIỀU HỒ SƠ — XÁC NHẬN DANH SÁCH TRƯỚC KHI NHẬN",
}


def _canonical(evidence: list[dict]) -> list[dict]:
    return sorted(({"sku": e["sku"], "quantity": e["quantity"]} for e in evidence), key=lambda e: e["sku"])


def record_receipt(db: Session, ctx: Ctx, *, warehouse_id: int, code: str, order: str = "", shop: str = "", source: str = "scan",
                   case: ReturnCase | None = None, parcel: ReturnParcel | None = None, ambiguous: bool = False, employee: str = "",
                   courier: str = "", note: str = "", carrier_id: uuid.UUID | None = None, source_carrier: str = "",
                   at: datetime | None = None, session: ReturnSession | None = None, shift_name: str = "",
                   evidence: list[dict] | None = None, import_id: uuid.UUID | None = None) -> tuple[ReturnReceipt, bool]:
    """One active ledger row per (warehouse, tracking code). Returns (row, already_existed). Caller holds lock_returns."""
    ws = ctx.workspace_id
    q = select(ReturnReceipt).where(ReturnReceipt.workspace_id == ws, ReturnReceipt.active, ReturnReceipt.warehouse_id == warehouse_id)
    q = q.where(ReturnReceipt.tracking_code == code) if code else q.where(
        ReturnReceipt.tracking_code == "", ReturnReceipt.order_code == order, ReturnReceipt.shop == shop)
    existing = db.scalar(q.order_by(ReturnReceipt.received_at).limit(1).with_for_update())
    if existing and existing.case_id and case and existing.case_id != case.id:
        raise HTTPException(409, "Mã này đã được ghi nhận cho hồ sơ khác. Quản lý cần xác minh liên kết; không nhận trùng sang hồ sơ thứ hai.")
    catalog = svc.carriers_catalog(db, ws)
    identity = wms_carriers.identify(code, catalog, source_carrier, carrier_id or (parcel.carrier_id if parcel else None))
    evidence = _canonical(evidence or [])
    receipt = existing
    if receipt is None:
        receipt = ReturnReceipt(
            id=uuid.uuid4(), workspace_id=ws, warehouse_id=warehouse_id, shop=shop, tracking_code=code, order_code=order,
            carrier_id=identity["carrier_id"], carrier_name=identity["carrier_name"],
            carrier_origin="manual" if carrier_id else identity["origin"], case_id=case.id if case else None,
            parcel_id=parcel.id if parcel else None, received_at=at or svc.now(), recorded_by=ctx.user.id, employee_source=employee,
            courier_name=courier, note=note, source=source, session_id=session.id if session else None, shift_name=shift_name,
            sku_evidence=evidence, match_state="matched" if case else ("ambiguous" if ambiguous else "unmatched"), active=True, version=1)
        db.add(receipt)
    else:
        if case and not receipt.case_id:
            receipt.case_id, receipt.parcel_id, receipt.match_state = case.id, parcel.id if parcel else None, "matched"
            receipt.version += 1
        if evidence:
            if not receipt.sku_evidence:
                receipt.sku_evidence, receipt.version = evidence, receipt.version + 1
            elif _canonical(receipt.sku_evidence) != evidence:
                raise HTTPException(409, f"Số lượng nhận của mã {code or order} khác bằng chứng đã lưu; mở kiểm hàng để xác minh, "
                                         "không cộng hai nguồn trùng.")
    db.flush()
    svc.log(db, ctx, None, "duplicate_receipt" if existing else "physical_receipt",
            "Ghi lại bằng chứng nhận đã có." if existing else "Ghi vào sổ nhận thực tế.",
            {"source": source, "import_id": str(import_id) if import_id else None, "session_id": str(session.id) if session else None},
            audit_it=False, receipt_id=receipt.id, code=code or order)
    return receipt, existing is not None


def apply_receipt_quantities(db: Session, c: ReturnCase) -> None:
    """SKU evidence from the warehouse file fills "received quantity" while nothing has been inspected. It never completes
    a quality inspection."""
    if c.inspection_status != "pending" or c.inspection_partial:
        return
    items = [i for i in c.items if i.active]
    totals: dict[int, int] = {}
    uncertain = False
    for receipt in svc.matched_receipts(db, c):
        for e in receipt.sku_evidence or []:
            found = [i for i in items if e["sku"] in (i.seller_sku, i.sku_id)]
            if len(found) > 1 and receipt.tracking_code:
                keys = {r["item_key"] for r in c.source_rows or [] if r.get("tracking") == receipt.tracking_code}
                found = [i for i in found if i.item_key in keys]
            if len(found) != 1:
                uncertain = True
                continue
            totals[found[0].id] = totals.get(found[0].id, 0) + int(e["quantity"])
    for i in items:
        i.qty_received = totals.get(i.id)
    if uncertain or any(totals.get(i.id, 0) > i.qty_expected for i in items):
        c.verification_status = "source_conflict"


# ----------------------------------------------------------------------------- matching

def reconcile_receipts(db: Session, ctx: Ctx, codes: list[str] | None = None, orders: list[str] | None = None,
                       warehouse_id: int | None = None, limit: int = 2000) -> dict:
    """Link waiting receipts to sources: exact code, same warehouse (and shop when known), exactly one free candidate.
    The original receiver and time are kept. Caller holds lock_returns."""
    ws = ctx.workspace_id
    q = select(ReturnReceipt).where(ReturnReceipt.workspace_id == ws, ReturnReceipt.active,
                                    ReturnReceipt.match_state.in_(("unmatched", "ambiguous")))
    if warehouse_id:
        q = q.where(ReturnReceipt.warehouse_id == warehouse_id)
    if codes is not None or orders is not None:
        q = q.where(or_(ReturnReceipt.tracking_code.in_([c for c in codes or [] if c]),
                        (ReturnReceipt.tracking_code == "") & ReturnReceipt.order_code.in_([o for o in orders or [] if o])))
    receipts = list(db.scalars(q.order_by(ReturnReceipt.received_at, ReturnReceipt.id).limit(limit).with_for_update()))
    matched = ambiguous = 0
    touched: dict[uuid.UUID, ReturnCase] = {}
    for r in receipts:
        base = (ReturnCase.workspace_id == ws, ~ReturnCase.no_physical_return, ~ReturnCase.source_inactive,
                ReturnCase.obligation == "required",
                or_(ReturnCase.warehouse_id.is_(None), ReturnCase.warehouse_id == r.warehouse_id),
                *([ReturnCase.shop == r.shop] if r.shop else []))
        if r.tracking_code:
            found = [(c, p) for p, c in db.execute(select(ReturnParcel, ReturnCase).join(ReturnCase, ReturnCase.id == ReturnParcel.case_id)
                                                   .where(*base, ReturnParcel.active, ReturnParcel.tracking_code == r.tracking_code))]
        else:
            found = []
            for c in db.scalars(select(ReturnCase).where(*base, ReturnCase.order_number == r.order_code)):
                parcels = [p for p in c.parcels if p.active]
                found += [(c, p) for p in parcels] or [(c, None)]
            if len(found) == 1:  # an order code alone is not enough: every SKU must identify exactly one line
                items = [i for i in found[0][0].items if i.active]
                if not r.sku_evidence or any(sum(e["sku"] in (i.sku_id, i.seller_sku) for i in items) != 1 for e in r.sku_evidence):
                    found = []
        occupied = False
        if len(found) == 1:
            c, p = found[0]
            slot = ReturnReceipt.parcel_id == p.id if p is not None else (ReturnReceipt.case_id == c.id) & ReturnReceipt.parcel_id.is_(None)
            occupied = db.scalar(select(ReturnReceipt.id).where(ReturnReceipt.workspace_id == ws, ReturnReceipt.active,
                                                                ReturnReceipt.match_state == "matched", ReturnReceipt.id != r.id, slot).limit(1)) is not None
        clash = (len(found) == 1 and found[0][1] is not None and r.carrier_origin in ("manual", "file") and r.carrier_name
                 and found[0][1].carrier_name and wms_carriers.carrier_key(r.carrier_name) != wms_carriers.carrier_key(found[0][1].carrier_name))
        if len(found) == 1 and not occupied and not clash:
            c, p = found[0]
            r.case_id, r.parcel_id, r.match_state, r.version = c.id, p.id if p else None, "matched", r.version + 1
            if p is not None and p.received_at is None:
                p.received_at, p.received_by = r.received_at, r.recorded_by
            if c.warehouse_id is None:
                c.warehouse_id = r.warehouse_id
            svc.log(db, ctx, c, "source_reconcile", "Ghép bản ghi nhận thực tế với nguồn (giữ người và giờ nhận gốc).",
                    {"receipt_id": str(r.id)}, receipt_id=r.id, code=r.tracking_code or r.order_code)
            db.flush()
            touched[c.id] = c
            matched += 1
        elif found or not r.tracking_code:
            if r.match_state != "ambiguous":
                r.match_state, r.version = "ambiguous", r.version + 1
            ambiguous += 1
    for c in touched.values():
        apply_receipt_quantities(db, c)
        svc.bump(c)
        svc.refresh(db, c)
    db.flush()
    return {"matched": matched, "ambiguous": ambiguous, "checked": len(receipts), "more": len(receipts) == limit}


def verify_receipt(db: Session, ctx: Ctx, receipt_id: uuid.UUID, version: int, case_id: uuid.UUID, parcel_id: uuid.UUID | None, reason: str) -> dict:
    """A manager links one waiting receipt by hand (never by name, date or value)."""
    svc.require_manager(ctx)
    if len(reason.strip()) < 8:
        svc.fail("Nhập lý do xác minh ít nhất 8 ký tự.")
    svc.lock_returns(db, ctx.workspace_id)
    r = db.get(ReturnReceipt, receipt_id, with_for_update=True)
    if not r or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy bản ghi nhận.")
    if r.version != version:
        raise HTTPException(409, "Bản ghi nhận đã đổi; tải lại trước khi ghép.")
    if not r.active or r.match_state == "matched":
        raise HTTPException(409, "Bản ghi đã được ghép; không tự chuyển bằng chứng sang đơn khác.")
    c = svc.get_case(db, ctx, case_id, lock=True)
    if (c.warehouse_id and c.warehouse_id != r.warehouse_id) or c.source_inactive or c.no_physical_return or c.obligation == "not_required":
        raise HTTPException(409, "Hồ sơ không khớp kho hoặc không cần trả hàng.")
    parcels = [p for p in c.parcels if p.active and (not r.tracking_code or p.tracking_code == r.tracking_code)
               and (not parcel_id or p.id == parcel_id)]
    order_only = not r.tracking_code and r.order_code == c.order_number and (not r.shop or r.shop == c.shop)
    if (order_only and len(parcels) > 1) or (not order_only and (len(parcels) != 1 or parcels[0].tracking_code != r.tracking_code)):
        raise HTTPException(409, "Cần chọn đúng kiện (cùng mã vận đơn) hoặc hồ sơ mã đơn duy nhất.")
    p = parcels[0] if parcels else None
    if p is not None:
        if db.scalar(select(ReturnReceipt.id).where(ReturnReceipt.parcel_id == p.id, ReturnReceipt.active).limit(1)):
            raise HTTPException(409, "Kiện đã có bằng chứng nhận khác, cần xác minh.")
        if p.received_at is None:
            p.received_at, p.received_by = r.received_at, r.recorded_by
    r.case_id, r.parcel_id, r.match_state, r.version = c.id, p.id if p else None, "matched", r.version + 1
    if c.warehouse_id is None:
        c.warehouse_id = r.warehouse_id
    svc.log(db, ctx, c, "manual_link", f"Ghép tay bản ghi nhận: {reason.strip()}", {"receipt_id": str(r.id), "reason": reason.strip()},
            receipt_id=r.id, code=r.tracking_code or r.order_code)
    db.flush()
    apply_receipt_quantities(db, c)
    svc.bump(c)
    svc.refresh(db, c)
    db.commit()
    return {"ok": True, "case_id": str(c.id)}


# ----------------------------------------------------------------------------- scan station

def _candidate(p: ReturnParcel | None, c: ReturnCase, pending: list[ReturnParcel] | None = None) -> dict:
    return {"parcel_id": str(p.id) if p else None, "case_id": str(c.id), "number": c.number, "external_id": c.external_id,
            "order_number": c.order_number, "order_channel": c.order_channel, "shop": c.shop,
            "pending_parcel_ids": [str(x.id) for x in pending or []]}


def get_session(db: Session, ctx: Ctx, session_id: uuid.UUID) -> ReturnSession:
    s = db.get(ReturnSession, session_id)
    if not s or s.workspace_id != ctx.workspace_id or (svc.is_staff(ctx) and s.created_by != ctx.user.id):
        raise HTTPException(404, "Không tìm thấy phiên bàn giao.")
    return s


NO_RETURN_REASON = {"redelivered": "Đã phát lại thành công cho khách, không nhận hoàn kho",
                    "rejected": "Yêu cầu bị sàn từ chối",
                    "refund_only": "Chỉ hoàn tiền, không yêu cầu trả hàng",
                    "no_return": "Hồ sơ không cần trả hàng"}


def refusal(c: ReturnCase, redelivered: bool) -> str | None:
    """Why a case must not be received (V25 receiptExclusionReason): None when a parcel is expected."""
    if redelivered:
        return "redelivered"
    if "reject" in (c.platform_status or "").lower():
        return "rejected"
    if c.refund_only:
        return "refund_only"
    if c.no_physical_return or c.obligation == "not_required":
        return "no_return"
    return None


def find_cases(db: Session, ws: uuid.UUID, code: str, warehouse_id: int | None) -> list[tuple[ReturnCase, str]]:
    """Every case a scanned code identifies: a return tracking code, the original tracking code, the order code or the return
    request id (V25 scan-engine). -> [(case, matched_by)] ordered by case number."""
    from ..models_returns_v25 import ReturnCaseExtras as X
    found: dict[uuid.UUID, str] = {}
    base = [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive]
    if warehouse_id is not None:
        base.append(or_(ReturnCase.warehouse_id.is_(None), ReturnCase.warehouse_id == warehouse_id))
    for cid in db.scalars(select(ReturnParcel.case_id).join(ReturnCase, ReturnCase.id == ReturnParcel.case_id)
                          .where(*base, ReturnParcel.tracking_code == code, ReturnParcel.active)):
        found[cid] = "tracking"
    for cid in db.scalars(select(X.case_id).join(ReturnCase, ReturnCase.id == X.case_id)
                          .where(*base, or_(X.v25_tracking_id == code, X.v25_return_tracking_id == code))):
        found.setdefault(cid, "tracking")
    for cid in db.scalars(select(ReturnCase.id).where(*base, ReturnCase.source_rows.contains([{"meta": {"original_tracking": code}}]))):
        found.setdefault(cid, "tracking")  # the outbound code printed on the parcel's first label (V25 Tracking_ID)
    for cid in db.scalars(select(ReturnCase.id).where(*base, func.upper(ReturnCase.order_number) == code)):
        found.setdefault(cid, "order")
    for cid in db.scalars(select(ReturnCase.id).where(*base, func.upper(ReturnCase.external_id) == code)):
        found.setdefault(cid, "request")
    if not found:
        return []
    rows = list(db.scalars(select(ReturnCase).where(ReturnCase.id.in_(found)).order_by(ReturnCase.number)))
    return [(c, found[c.id]) for c in rows]


def _targets(c: ReturnCase, code: str, by: str, receipts_by_parcel: set) -> tuple[list[ReturnParcel | None], list[ReturnParcel | None]]:
    """(pending, done) parcels of a case for this scan. A tracking code selects that parcel; an order or request code selects every
    parcel still waiting. A case without any parcel is received as a whole (an order-level receipt)."""
    parcels = [p for p in c.parcels if p.active]
    if not parcels:
        return ([] if c.has_receipt else [None]), ([None] if c.has_receipt else [])
    chosen = [p for p in parcels if p.tracking_code == code] if by == "tracking" else parcels
    chosen = chosen or parcels  # the code is the case's original / extras tracking code: the case's own parcels
    pending = [p for p in chosen if p.received_at is None and p.id not in receipts_by_parcel]
    return pending, [p for p in chosen if p not in pending]


def receive(db: Session, ctx: Ctx, body: dict) -> dict:
    """Receive a returned parcel by scanning a tracking code, an order code or a return request id (V25 rules).

    No shift or hand-over session is needed. One scan receives every parcel (SKU line) still waiting for the case(s) the code
    identifies. An unknown code is an error that writes nothing. Several cases behind one code need an explicit confirmation
    (``confirm_case_ids``); a manager can alternatively pick one parcel (``parcel_id`` + a verification note). Cases that need no
    physical return (refund only, rejected, redelivered, a manager's decision) are refused."""
    ws = ctx.workspace_id
    code = wms_eng.normalize_code(body["code"])
    if wms_eng.valid_code(code):
        svc.fail(wms_eng.INVALID_CODE_MESSAGE)
    request_id = body.get("request_id") or ""
    payload = {k: (str(v) if v is not None else None) for k, v in body.items() if k != "request_id"}
    svc.lock_returns(db, ws)
    if request_id:
        prior = db.scalar(select(ReturnEvent).where(ReturnEvent.workspace_id == ws, ReturnEvent.request_id == request_id))
        if prior:
            if prior.user_id != ctx.user.id or prior.data.get("payload") != payload:
                raise HTTPException(409, "Mã thao tác đã dùng cho nội dung khác.")
            db.rollback()
            return {**prior.data["response"], "event_id": prior.id, "replayed": True}
    note = (body.get("note") or "").strip()
    session = None
    carrier_id = body.get("carrier_id")
    courier = (body.get("courier") or "").strip()
    warehouse_id = body.get("warehouse_id")
    if body.get("session_id"):
        session = get_session(db, ctx, uuid.UUID(str(body["session_id"])))
        if session.closed_at or (warehouse_id and session.warehouse_id != warehouse_id) or session.created_by != ctx.user.id:
            raise HTTPException(409, "Phiên bàn giao đã đóng hoặc không đúng kho / người nhận.")
        if session.carrier_id and carrier_id and session.carrier_id != carrier_id:
            raise HTTPException(409, "Hãng không khớp phiên bàn giao.")
        warehouse_id = session.warehouse_id
        carrier_id = session.carrier_id or carrier_id
        courier = courier or session.courier_name
    if warehouse_id is not None:
        svc.check_warehouse(db, ws, warehouse_id)
    if carrier_id:
        from .wms import get_carrier
        get_carrier(db, ws, carrier_id)

    matched = find_cases(db, ws, code, warehouse_id)
    if body.get("parcel_id"):  # the manager's own pick between cases that share a code (kept from the previous flow)
        picked = db.get(ReturnParcel, uuid.UUID(str(body["parcel_id"])))
        if picked is None or picked.workspace_id != ws or picked.case_id not in {c.id for c, _ in matched}:
            raise HTTPException(409, "Kiện đã chọn không khớp mã / kho.")
        if len(matched) > 1:
            svc.require_manager(ctx)
            if len(note) < 8:
                svc.fail("Nhập ghi chú xác minh ít nhất 8 ký tự trước khi chọn hồ sơ trùng mã.")
        matched = [(c, by) for c, by in matched if c.id == picked.case_id]
        code_for_parcel = picked.tracking_code
    else:
        code_for_parcel = code
    if not matched:
        raise HTTPException(404, {"message": "Mã không tồn tại. Nhập dữ liệu nguồn hoặc quét lại mã.", "errors": ["Mã không tồn tại."],
                                  "code": "UNKNOWN_CODE"})
    from ..models_returns_v25 import ReturnCaseExtras as X
    flags = dict(db.execute(select(X.case_id, X.redelivery_confirmed).where(X.case_id.in_([c.id for c, _ in matched]))).all())
    considered, skipped = [], []
    for c, by in matched:
        why = refusal(c, bool(flags.get(c.id)) and not c.has_receipt)
        if why and not c.has_receipt:
            skipped.append({"case_id": str(c.id), "number": c.number, "external_id": c.external_id, "reason": why, "message": NO_RETURN_REASON[why]})
        else:
            considered.append((c, by))
    if not considered:
        reasons = "; ".join(sorted({s["message"] for s in skipped}))
        raise HTTPException(409, {"message": f"Mã chỉ khớp hồ sơ không cần nhận kho ({reasons}). Không có kiện nào cần nhận.",
                                  "errors": [reasons], "code": "NO_RECEIPT_CANDIDATES", "skipped": skipped})
    plan = []  # (case, by, pending parcels, done parcels)
    for c, by in considered:
        pending, done = _targets(c, code_for_parcel, by, set())
        plan.append((c, by, pending, done))
    waiting = [x for x in plan if x[2]]
    if len(waiting) > 1:
        ids = {str(c.id) for c, *_ in waiting}
        confirmed = body.get("confirm_case_ids")
        if confirmed is None and not body.get("parcel_id"):
            return {"outcome": "needs_confirmation", "requires_confirmation": True, "message": OUTCOME_MESSAGE["needs_confirmation"], "code": code,
                    "case_id": None, "parcel_id": None, "receipt_id": None, "match_state": None, "at": None, "employee": "", "carrier_name": "",
                    "candidates": [_candidate(next((p for p in pend if p), None), c, [p for p in pend if p]) for c, _, pend, _ in waiting],
                    "skipped": skipped, "cases": [], "case_number": None, "items": [], "event_id": None, "replayed": False}
        if confirmed is not None and {str(x) for x in confirmed} != ids:
            raise HTTPException(409, "Danh sách hồ sơ khớp mã đã thay đổi. Quét lại để kiểm tra trước khi xác nhận.")
    shift_name = ""
    for sh in wms_shifts.active_shifts(db, ws, ctx.user.id):
        if warehouse_id is None or sh["warehouse_id"] == warehouse_id:
            shift_name = sh["name"]
            break
    default_wh = db.scalar(select(m.Warehouse.id).where(m.Warehouse.workspace_id == ws).order_by(m.Warehouse.id).limit(1))
    batch = uuid.uuid4().hex
    received: list[dict] = []  # one entry per parcel (or order-level receipt) recorded by this scan
    ledger: dict[str, ReturnReceipt] = {}  # a code shared by several cases is one ledger row, held by the first case
    for c, by, pending, done in waiting:
        c = svc.get_case(db, ctx, c.id, lock=True)
        wid = warehouse_id or c.warehouse_id or default_wh
        if wid is None:
            svc.fail("Chưa có kho nào trong workspace để ghi nhận kiện.")
        before = len(received)
        for p in pending:
            p = db.get(ReturnParcel, p.id, populate_existing=True) if p is not None else None
            if p is not None and carrier_id and p.carrier_id and p.carrier_id != carrier_id:
                raise HTTPException(409, "Hãng bàn giao không khớp nguồn của vận đơn; cần quản lý xác minh trước.")
            at = svc.now()
            if p is not None:
                p.received_at, p.received_by = at, ctx.user.id
            if c.warehouse_id is None:
                c.warehouse_id = wid
            key = p.tracking_code if p is not None else ""
            if key and key in ledger:
                receipt = ledger[key]
                if "dùng chung" not in receipt.note:
                    receipt.note = f"{receipt.note} · dùng chung cho {len(waiting)} hồ sơ".strip(" ·")
            else:
                receipt, existed = record_receipt(
                    db, ctx, warehouse_id=wid, code=key, order="" if key else c.order_number, shop="" if key else c.shop, case=c, parcel=p,
                    courier=courier, note=note, carrier_id=carrier_id, session=session, shift_name=shift_name, at=at)
                if key:
                    ledger[key] = receipt
                if existed and p is not None:  # an earlier unresolved receipt keeps its receiver and time
                    p.received_at, p.received_by = receipt.received_at, receipt.recorded_by
            received.append({"case_id": str(c.id), "case_number": c.number, "parcel_id": str(p.id) if p else None, "tracking_code": key,
                             "receipt_id": str(receipt.id), "at": svc.iso(receipt.received_at), "_case": c, "_receipt": receipt, "_parcel": p})
        if len(received) > before:
            apply_receipt_quantities(db, c)
            svc.bump(c)
            svc.refresh(db, c)
    names = svc.user_names(db, [ctx.user.id])
    outcome = "received" if received else "duplicate"
    if received:
        head = received[0]
        first_case, first_parcel, first_receipt = head["_case"], head["_parcel"], head["_receipt"]
    else:  # everything the code identifies was received before: say when and by whom, change nothing
        first_case = plan[0][0]
        first_parcel = next((p for _, _, _, done in plan for p in done if p is not None), None)
        first_receipt = db.scalar(select(ReturnReceipt).where(ReturnReceipt.case_id == first_case.id, ReturnReceipt.active)
                                  .order_by(ReturnReceipt.received_at).limit(1))
    when = (first_receipt.received_at if first_receipt else first_parcel.received_at if first_parcel is not None else first_case.received_at)
    if first_parcel is not None and first_parcel.received_at:
        when = first_parcel.received_at
    response = {
        "outcome": outcome, "requires_confirmation": False, "message": OUTCOME_MESSAGE[outcome], "code": code,
        "case_id": str(first_case.id), "parcel_id": str(first_parcel.id) if first_parcel is not None else None,
        "receipt_id": str(first_receipt.id) if first_receipt else None, "match_state": first_receipt.match_state if first_receipt else None,
        "at": svc.iso(when), "carrier_name": first_receipt.carrier_name if first_receipt else "", "candidates": [],
        "employee": (first_receipt.employee_source or names.get(first_receipt.recorded_by, "")) if first_receipt else names.get(ctx.user.id, ""),
        "case_number": first_case.number, "received_count": len(received),
        "cases": [{"case_id": str(c.id), "case_number": c.number, "matched_by": by, "received": any(r["case_id"] == str(c.id) for r in received)}
                  for c, by, _, _ in plan],
        "received": [{k: v for k, v in r.items() if not k.startswith("_")} for r in received], "skipped": skipped,
        "items": [{"product_code": i.product_code, "variation": i.variation, "qty": i.qty_expected} for i in first_case.items if i.active],
    }
    events: list[ReturnEvent] = []
    if received:
        for n, r in enumerate(received):
            events.append(svc.log(db, ctx, r["_case"], "received", f"{OUTCOME_MESSAGE['received']} ({code}).", {"batch": batch},
                                  receipt_id=r["_receipt"].id, parcel_id=r["_parcel"].id if r["_parcel"] is not None else None,
                                  request_id=request_id if n == 0 else "", code=code))
    else:
        events.append(svc.log(db, ctx, first_case, "duplicate", f"{OUTCOME_MESSAGE['duplicate']} ({code}).", {"batch": batch},
                              receipt_id=first_receipt.id if first_receipt else None, parcel_id=first_parcel.id if first_parcel is not None else None,
                              request_id=request_id, code=code, audit_it=False))
    db.flush()
    response["event_ids"] = [e.id for e in events]
    events[0].data = {"batch": batch, "payload": payload, "response": response}
    db.commit()
    return {**response, "event_id": events[0].id, "replayed": False}


def undo(db: Session, ctx: Ctx, event_id: int, reason: str) -> dict:
    ws = ctx.workspace_id
    if len(reason.strip()) < 8:
        svc.fail("Lý do hoàn tác cần ít nhất 8 ký tự.")
    svc.lock_returns(db, ws)
    event = db.scalar(select(ReturnEvent).where(ReturnEvent.id == event_id, ReturnEvent.workspace_id == ws, ReturnEvent.action == "received"))
    if not event or not event.case_id:
        raise HTTPException(404, "Không có lượt nhận hợp lệ để hoàn tác.")
    if svc.is_staff(ctx) and (event.user_id != ctx.user.id or svc.now() - event.at > timedelta(minutes=UNDO_MINUTES)):
        raise HTTPException(403, f"Nhân viên chỉ hoàn tác lượt của mình trong {UNDO_MINUTES} phút.")
    c = svc.get_case(db, ctx, event.case_id, lock=True)
    batch = (event.data or {}).get("batch")
    later = db.scalars(select(ReturnEvent).where(ReturnEvent.case_id == c.id, ReturnEvent.id > event.id,
                                                 ReturnEvent.action.not_in(PASSIVE_ACTIONS)))
    if any(not (batch and (e.data or {}).get("batch") == batch) for e in later):  # parcels received by the same scan do not block each other
        raise HTTPException(409, "Đã có kiểm nhận / cập nhật sau lượt này; không hoàn tác để tránh mất lịch sử.")
    parcel = db.get(ReturnParcel, event.parcel_id) if event.parcel_id else None
    if parcel is not None and parcel.received_at is None:
        raise HTTPException(409, "Lượt nhận này đã được hoàn tác.")
    if parcel is None:  # an order-level receipt (the case has no parcel)
        receipt = db.get(ReturnReceipt, event.receipt_id, with_for_update=True) if event.receipt_id else None
        if receipt is None or not receipt.active or receipt.case_id != c.id:
            raise HTTPException(409, "Lượt nhận này đã được hoàn tác.")
        rows = [receipt]
    else:
        rows = list(db.scalars(select(ReturnReceipt).where(ReturnReceipt.parcel_id == parcel.id, ReturnReceipt.active).with_for_update()))
    for r in rows:
        independent = any(e.data.get("source") == "warehouse_file" or e.data.get("session_id")
                          for e in db.scalars(select(ReturnEvent).where(ReturnEvent.receipt_id == r.id, ReturnEvent.action == "duplicate_receipt")))
        if r.source == "warehouse_file" or independent:
            raise HTTPException(409, "Có bằng chứng nhận độc lập (file kho hoặc phiên bàn giao); không hoàn tác lượt quét.")
        r.active, r.parcel_id, r.match_state, r.version = False, None, "unmatched", r.version + 1
    if parcel is not None:
        parcel.received_at, parcel.received_by = None, None
    db.flush()
    apply_receipt_quantities(db, c)
    svc.bump(c)
    svc.log(db, ctx, c, "undo_receive", f"Hoàn tác lượt nhận: {reason.strip()}", {"event_id": event_id, "reason": reason.strip()},
            parcel_id=parcel.id if parcel is not None else None, code=event.code)
    svc.refresh(db, c)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- ledger & sessions

def receipt_dict(r: ReturnReceipt, names: dict, numbers: dict) -> dict:
    return {"id": str(r.id), "warehouse_id": r.warehouse_id, "tracking_code": r.tracking_code, "order_code": r.order_code, "shop": r.shop,
            "carrier_name": r.carrier_name, "received_at": svc.iso(r.received_at), "by": names.get(r.recorded_by, ""),
            "employee_source": r.employee_source, "courier_name": r.courier_name, "note": r.note, "source": r.source,
            "shift_name": r.shift_name, "match_state": r.match_state, "active": r.active, "case_id": str(r.case_id) if r.case_id else None,
            "case_number": numbers.get(r.case_id), "sku_evidence": r.sku_evidence, "version": r.version}


def ledger(db: Session, ctx: Ctx, *, match_state: str = "", q: str = "", warehouse_id: int | None = None, limit: int = 50,
           offset: int = 0) -> dict:
    where = [ReturnReceipt.workspace_id == ctx.workspace_id]
    if svc.is_staff(ctx):
        where.append(ReturnReceipt.recorded_by == ctx.user.id)
    if match_state == "waiting":
        where += [ReturnReceipt.active, ReturnReceipt.match_state.in_(("unmatched", "ambiguous"))]
    elif match_state:
        where.append(ReturnReceipt.match_state == match_state)
    if warehouse_id:
        where.append(ReturnReceipt.warehouse_id == warehouse_id)
    if q.strip():
        like = f"%{q.strip()}%"
        where.append(or_(ReturnReceipt.tracking_code.ilike(like), ReturnReceipt.order_code.ilike(like)))
    total = db.scalar(select(func.count()).select_from(ReturnReceipt).where(*where)) or 0
    rows = list(db.scalars(select(ReturnReceipt).where(*where).order_by(ReturnReceipt.received_at.desc(), ReturnReceipt.id).limit(limit).offset(offset)))
    return {"total": total, "items": _receipt_rows(db, rows)}


def _receipt_rows(db: Session, rows: list[ReturnReceipt]) -> list[dict]:
    names = svc.user_names(db, [r.recorded_by for r in rows])
    ids = {r.case_id for r in rows if r.case_id}
    numbers = dict(db.execute(select(ReturnCase.id, ReturnCase.number).where(ReturnCase.id.in_(ids))).all()) if ids else {}
    return [receipt_dict(r, names, numbers) for r in rows]


def session_dict(db: Session, s: ReturnSession, names: dict, parcels: int) -> dict:
    return {"id": str(s.id), "warehouse_id": s.warehouse_id, "carrier_id": str(s.carrier_id) if s.carrier_id else None,
            "carrier_name": s.carrier_name, "courier_name": s.courier_name, "note": s.note, "created_by": str(s.created_by) if s.created_by else None,
            "created_by_name": names.get(s.created_by, ""), "started_at": svc.iso(s.started_at), "closed_at": svc.iso(s.closed_at), "parcels": parcels}


def _session_counts(db: Session, ids: list) -> dict:
    return dict(db.execute(select(ReturnReceipt.session_id, func.count()).where(ReturnReceipt.session_id.in_(ids), ReturnReceipt.active)
                           .group_by(ReturnReceipt.session_id)).all()) if ids else {}


def list_sessions(db: Session, ctx: Ctx, open_only: bool = False) -> list[dict]:
    where = [ReturnSession.workspace_id == ctx.workspace_id]
    if svc.is_staff(ctx):
        where.append(ReturnSession.created_by == ctx.user.id)
    if open_only:
        where.append(ReturnSession.closed_at.is_(None))
    rows = list(db.scalars(select(ReturnSession).where(*where).order_by(ReturnSession.started_at.desc()).limit(100)))
    names, counts = svc.user_names(db, [s.created_by for s in rows]), _session_counts(db, [s.id for s in rows])
    return [session_dict(db, s, names, counts.get(s.id, 0)) for s in rows]


def session_detail(db: Session, ctx: Ctx, s: ReturnSession) -> dict:
    rows = list(db.scalars(select(ReturnReceipt).where(ReturnReceipt.session_id == s.id, ReturnReceipt.active).order_by(ReturnReceipt.received_at).limit(500)))
    media = list(db.scalars(select(ReturnMedia).where(ReturnMedia.session_id == s.id).order_by(ReturnMedia.created_at)))
    out = session_dict(db, s, svc.user_names(db, [s.created_by]), len(rows))
    out["receipts"] = _receipt_rows(db, rows)
    out["media"] = [{"id": str(x.id), "filename": x.filename, "mime": x.mime, "size": x.size} for x in media]
    return out


def open_session(db: Session, ctx: Ctx, warehouse_id: int, carrier_id: uuid.UUID | None, courier: str, note: str) -> ReturnSession:
    svc.check_warehouse(db, ctx.workspace_id, warehouse_id)  # no shift is needed: V25 has none
    name = ""
    if carrier_id:
        from .wms import get_carrier
        name = get_carrier(db, ctx.workspace_id, carrier_id).name
    s = ReturnSession(id=uuid.uuid4(), workspace_id=ctx.workspace_id, warehouse_id=warehouse_id, carrier_id=carrier_id, carrier_name=name,
                      courier_name=courier.strip()[:200], note=note.strip(), created_by=ctx.user.id)
    db.add(s)
    db.flush()
    audit(db, ctx, "returns.session_open", "return_session", s.id, {"carrier": name, "courier": s.courier_name})
    db.commit()
    return s


def close_session(db: Session, ctx: Ctx, s: ReturnSession) -> ReturnSession:
    if s.closed_at is None:
        s.closed_at, s.closed_by = datetime.now(timezone.utc), ctx.user.id
        audit(db, ctx, "returns.session_close", "return_session", s.id)
        db.commit()
    return s

