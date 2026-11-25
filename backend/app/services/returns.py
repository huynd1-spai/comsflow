"""DB glue of the returns module: configuration defaults, case lifecycle, inspection, restock, claims, imports.

Business rules live in ``engines/returns.py``; routers stay thin. Every mutation bumps ``ReturnCase.version`` and appends a
``ReturnEvent`` + an ``AuditLog`` row. Stock only moves through ``services.inventory.add_movement`` (reason ``return_restock``).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import returns as eng
from ..engines.common import norm
from ..engines.returns_import import clean_code
from ..models_inventory import StockMovement
from ..models_returns import ReturnCase, ReturnCondition, ReturnEvent, ReturnItem, ReturnReason
from . import inventory as inv

DEFAULT_CONDITIONS = [  # code, label, restockable, default disposition
    ("nguyen_ven", "Nguyên vẹn", True, "restock"),
    ("loi_nhe", "Lỗi nhẹ", False, "repair"),
    ("hu_hong", "Hư hỏng", False, "scrap"),
    ("thieu_hang", "Thiếu hàng", True, "restock"),
    ("sai_hang", "Sai hàng", False, "pending"),
    ("mat_kien", "Mất kiện", False, "claim"),
]
DEFAULT_REASONS = [  # code, label, side
    ("khach_doi_y", "Khách đổi ý", "customer"),
    ("sai_size", "Sai size", "customer"),
    ("khach_khong_nhan", "Khách không nhận", "customer"),
    ("khong_dung_mo_ta", "Hàng không đúng mô tả", "customer"),
    ("loi_san_xuat", "Lỗi sản xuất", "seller"),
    ("giao_sai_hang", "Giao sai hàng", "seller"),
    ("giao_that_bai", "Giao thất bại", "carrier"),
    ("hu_hong_van_chuyen", "Hư hỏng khi vận chuyển", "carrier"),
    ("that_lac", "Thất lạc / mất kiện", "carrier"),
]
DAMAGE_CODES = ("hu_hong", "mat_kien", "thieu_hang")


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(v: datetime | date | None) -> str | None:
    return v.isoformat() if v else None


# ----------------------------------------------------------------------------- configuration

def ensure_defaults(db: Session, ws: uuid.UUID) -> None:
    """Seed default conditions / reasons the first time the module is used in a workspace (never re-adds deleted ones)."""
    added = False
    if not db.scalar(select(func.count()).select_from(ReturnCondition).where(ReturnCondition.workspace_id == ws)):
        for i, (code, label, rs, disp) in enumerate(DEFAULT_CONDITIONS):
            db.add(ReturnCondition(workspace_id=ws, code=code, label=label, restockable=rs, default_disposition=disp, sort_order=i + 1))
        added = True
    if not db.scalar(select(func.count()).select_from(ReturnReason).where(ReturnReason.workspace_id == ws)):
        for i, (code, label, side) in enumerate(DEFAULT_REASONS):
            db.add(ReturnReason(workspace_id=ws, code=code, label=label, side=side, sort_order=i + 1))
        added = True
    if added:
        try:
            db.commit()  # called at the start of a request: nothing else is pending
        except IntegrityError:  # another request seeded the same workspace first
            db.rollback()


def condition_dict(c: ReturnCondition) -> dict:
    return {"id": c.id, "code": c.code, "label": c.label, "restockable": c.restockable, "default_disposition": c.default_disposition,
            "active": c.active, "sort_order": c.sort_order, "version": c.version}


def reason_dict(r: ReturnReason) -> dict:
    return {"id": r.id, "code": r.code, "label": r.label, "side": r.side, "active": r.active, "sort_order": r.sort_order, "version": r.version}


def conditions_map(db: Session, ws: uuid.UUID) -> dict[int, dict]:
    return {c.id: condition_dict(c) for c in db.scalars(select(ReturnCondition).where(ReturnCondition.workspace_id == ws))}


def reasons_map(db: Session, ws: uuid.UUID) -> dict[int, dict]:
    return {r.id: reason_dict(r) for r in db.scalars(select(ReturnReason).where(ReturnReason.workspace_id == ws))}


def match_reason(text: str, reasons: dict[int, dict]) -> int | None:
    n = norm(text)
    if not n:
        return None
    best = None
    for rid, r in reasons.items():
        if not r["active"]:
            continue
        ln, cn = norm(r["label"]), norm(r["code"].replace("_", " "))
        if n == ln or n == cn:
            return rid
        if best is None and (ln in n or n in ln):
            best = rid
    return best


# ----------------------------------------------------------------------------- serialisation

def item_dict(it: ReturnItem, conds: dict[int, dict]) -> dict:
    d = {"id": it.id, "product_code": it.product_code, "variation": it.variation, "qty_expected": it.qty_expected,
         "qty_received": it.qty_received, "qty_good": it.qty_good, "qty_damaged": it.qty_damaged, "qty_missing": it.qty_missing,
         "condition_id": it.condition_id, "disposition": it.disposition, "restocked_qty": it.restocked_qty, "note": it.note}
    c = conds.get(it.condition_id) if it.condition_id else None
    d["condition_label"] = c["label"] if c else None
    d["restockable"] = bool(c and c["restockable"])
    d["physical"] = eng.physical_qty(d)
    d["variance"] = eng.variance(d)
    d["restock_remaining"] = eng.restock_remaining(d) if (d["restockable"] and it.disposition in ("restock", "pending")) else 0
    return d


def case_age_days(c: ReturnCase, at: datetime | None = None) -> int:
    at = at or now()
    if c.status == "expected":
        return eng.days_between(c.return_date, at)
    if c.status in ("received", "inspecting"):
        return eng.days_between(c.received_at, at)
    return 0


def case_dict(c: ReturnCase, conds: dict[int, dict], reasons: dict[int, dict]) -> dict:
    items = [item_dict(i, conds) for i in c.items]
    r = reasons.get(c.reason_id) if c.reason_id else None
    return {
        "id": str(c.id), "number": c.number, "tracking_code": c.tracking_code, "order_channel": c.order_channel, "order_number": c.order_number,
        "carrier": c.carrier, "warehouse_id": c.warehouse_id, "source": c.source, "status": c.status, "status_label": eng.STATUS_LABEL.get(c.status, c.status),
        "unmatched": c.unmatched, "reason_id": c.reason_id, "reason_label": r["label"] if r else (c.reason_text or None),
        "reason_side": r["side"] if r else None, "reason_text": c.reason_text, "return_date": iso(c.return_date),
        "received_at": iso(c.received_at), "received_by": str(c.received_by) if c.received_by else None, "inspected_at": iso(c.inspected_at),
        "inspected_by": str(c.inspected_by) if c.inspected_by else None, "resolved_at": iso(c.resolved_at), "closed_at": iso(c.closed_at),
        "claim_amount": c.claim_amount, "claim_status": c.claim_status, "claim_status_label": eng.CLAIM_LABEL.get(c.claim_status, c.claim_status),
        "claim_paid_amount": c.claim_paid_amount, "claim_evidence": c.claim_evidence, "claim_note": c.claim_note, "note": c.note,
        "version": c.version, "created_at": iso(c.created_at), "updated_at": iso(c.updated_at), "age_days": case_age_days(c),
        "items": items,
        "totals": {"expected": sum(i["qty_expected"] for i in items), "received": sum(i["qty_received"] for i in items),
                   "good": sum(i["qty_good"] for i in items), "damaged": sum(i["qty_damaged"] for i in items),
                   "missing": sum(i["qty_missing"] for i in items), "restocked": sum(i["restocked_qty"] for i in items),
                   "variance": sum(i["variance"] for i in items)},
    }


def full_case(db: Session, c: ReturnCase) -> dict:
    d = case_dict(c, conditions_map(db, c.workspace_id), reasons_map(db, c.workspace_id))
    d["events"] = [event_dict(e) for e in db.scalars(select(ReturnEvent).where(ReturnEvent.case_id == c.id).order_by(ReturnEvent.id.desc()).limit(200))]
    return d


def event_dict(e: ReturnEvent) -> dict:
    return {"id": e.id, "at": iso(e.at), "user_id": str(e.user_id) if e.user_id else None, "action": e.action, "message": e.message, "data": e.data}


# ----------------------------------------------------------------------------- helpers

def log(db: Session, ctx: Ctx, c: ReturnCase, action: str, message: str, data: dict | None = None) -> None:
    db.add(ReturnEvent(workspace_id=c.workspace_id, case_id=c.id, user_id=ctx.user.id, action=action, message=message, data=data or {}))
    audit(db, ctx, f"returns.{action}", "return_case", str(c.id), {"number": c.number, **(data or {})})


def bump(c: ReturnCase) -> None:
    c.version += 1
    c.updated_at = now()


def get_case(db: Session, ctx: Ctx, case_id: uuid.UUID, *, lock: bool = False) -> ReturnCase:
    q = select(ReturnCase).where(ReturnCase.id == case_id, ReturnCase.workspace_id == ctx.workspace_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    c = db.scalar(q)
    if c is None:
        raise HTTPException(404, "Không tìm thấy hồ sơ hoàn.")
    return c


def check_version(db: Session, c: ReturnCase, version: int | None) -> None:
    if version is None:
        raise HTTPException(422, {"message": "Thiếu số phiên bản (version) của hồ sơ.", "errors": ["version là bắt buộc."]})
    if version != c.version:
        raise HTTPException(409, {"message": "Hồ sơ vừa được người khác cập nhật. Hãy tải lại rồi thao tác tiếp.", "current": full_case(db, c)})


def fail(message: str, errors: list[str] | None = None, status: int = 422):
    raise HTTPException(status, {"message": message, "errors": errors or [message]})


def require_status(c: ReturnCase, *allowed: str, action: str) -> None:
    if c.status not in allowed:
        raise HTTPException(409, {"message": f"Không thể {action} khi hồ sơ ở trạng thái “{eng.STATUS_LABEL.get(c.status, c.status)}”.",
                                  "errors": [f"Trạng thái hiện tại: {c.status}."]})


def next_number(db: Session, ws: uuid.UUID, d: date, offset: int = 0) -> str:
    prefix = f"RT-{d:%Y%m%d}-"
    n = db.scalar(select(func.count()).select_from(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.number.like(prefix + "%")))
    return f"{prefix}{(n or 0) + 1 + offset:03d}"


def check_warehouse(db: Session, ws: uuid.UUID, wid: int | None) -> None:
    if wid is not None:
        w = db.get(m.Warehouse, wid)
        if not w or w.workspace_id != ws:
            fail("Kho không tồn tại trong workspace này.")


def check_reason(db: Session, ws: uuid.UUID, rid: int | None) -> None:
    if rid is not None:
        r = db.get(ReturnReason, rid)
        if not r or r.workspace_id != ws:
            fail("Lý do không tồn tại trong workspace này.")


def check_condition(db: Session, ws: uuid.UUID, cid: int, keep: int | None = None) -> ReturnCondition:
    c = db.get(ReturnCondition, cid)
    if not c or c.workspace_id != ws:
        fail("Tình trạng không tồn tại trong workspace này.")
    if not c.active and cid != keep:
        fail(f"Tình trạng “{c.label}” đã ngừng sử dụng.")
    return c


# ----------------------------------------------------------------------------- lookup / creation

def find_existing(db: Session, ws: uuid.UUID, tracking: str, order: str, channel: str = "") -> ReturnCase | None:
    """One case per tracking code, or per order number when there is no tracking code (idempotent imports)."""
    if tracking:
        c = db.scalar(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.tracking_code == tracking))
        if c:
            return c
    if order:
        q = select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.order_number == order)
        if channel:
            q = q.where(ReturnCase.order_channel.in_(("", channel)))
        rows = list(db.scalars(q.order_by(ReturnCase.created_at)))
        if rows:
            return next((r for r in rows if r.status != "cancelled"), rows[0])
    return None


def find_by_scan(db: Session, ws: uuid.UUID, code: str) -> ReturnCase | None:
    c = db.scalar(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.tracking_code == code))
    if c:
        return c
    rows = list(db.scalars(select(ReturnCase).where(ReturnCase.workspace_id == ws, ReturnCase.order_number == code).order_by(ReturnCase.created_at)))
    return next((r for r in rows if r.status == "expected"), rows[0] if rows else None)


def new_case(db: Session, ctx: Ctx, *, tracking: str = "", order: str = "", channel: str = "", carrier: str = "", warehouse_id: int | None = None,
             source: str = "manual", status: str = "expected", reason_id: int | None = None, reason_text: str = "", return_date: date | None = None,
             note: str = "", unmatched: bool = False, items: list[dict] | None = None, number_offset: int = 0) -> ReturnCase:
    rd = return_date or date.today()
    c = ReturnCase(workspace_id=ctx.workspace_id, number=next_number(db, ctx.workspace_id, date.today(), number_offset), tracking_code=tracking,
                   order_channel=channel, order_number=order, carrier=carrier, warehouse_id=warehouse_id, source=source, status=status,
                   unmatched=unmatched, reason_id=reason_id, reason_text=reason_text, return_date=rd, note=note, version=1, created_by=ctx.user.id,
                   claim_amount=0, claim_paid_amount=0, claim_status="none", claim_evidence="", claim_note="")
    for i, it in enumerate(items or []):
        c.items.append(ReturnItem(workspace_id=ctx.workspace_id, position=i, product_code=it["product_code"].strip().upper(),
                                  variation=it.get("variation", ""), qty_expected=int(it.get("qty", it.get("qty_expected", 0)))))
    db.add(c)
    return c


# ----------------------------------------------------------------------------- import (file / orders)

def plan_groups(db: Session, ws: uuid.UUID, groups: list[dict]) -> list[dict]:
    """Decide for every group what a commit would do. outcome: new | add_items | exists."""
    out = []
    for g in groups:
        ex = find_existing(db, ws, g["tracking_code"], g["order_number"], g["order_channel"])
        p = {**g, "outcome": "new", "case_id": None, "case_number": None, "new_items": g["items"], "skipped_items": []}
        if ex:
            have = {(i.product_code.upper(), norm(i.variation)) for i in ex.items}
            fresh = [i for i in g["items"] if (i["product_code"].upper(), norm(i["variation"])) not in have]
            skipped = [i for i in g["items"] if i not in fresh]
            p.update(case_id=str(ex.id), case_number=ex.number, new_items=fresh, skipped_items=skipped,
                     outcome="add_items" if (fresh and ex.status == "expected") else "exists")
            if p["outcome"] == "exists":
                p["new_items"] = []
                p["skipped_items"] = g["items"]
        out.append(p)
    return out


def commit_groups(db: Session, ctx: Ctx, groups: list[dict], source: str) -> dict:
    ensure_defaults(db, ctx.workspace_id)
    reasons = reasons_map(db, ctx.workspace_id)
    plan = plan_groups(db, ctx.workspace_id, groups)
    created = added = skipped = 0
    case_ids: list[str] = []
    offset = 0
    for p in plan:
        if p["outcome"] == "exists":
            skipped += 1
            continue
        if p["outcome"] == "add_items":
            c = db.get(ReturnCase, uuid.UUID(p["case_id"]))
            base = len(c.items)
            for i, it in enumerate(p["new_items"]):
                c.items.append(ReturnItem(workspace_id=c.workspace_id, position=base + i, product_code=it["product_code"], variation=it["variation"],
                                          qty_expected=it["qty"]))
            bump(c)
            log(db, ctx, c, "import_items", f"Bổ sung {len(p['new_items'])} dòng hàng từ dữ liệu nhập.", {"items": p["new_items"], "source": source})
            added += len(p["new_items"])
            case_ids.append(str(c.id))
            continue
        c = new_case(db, ctx, tracking=p["tracking_code"], order=p["order_number"], channel=p["order_channel"], carrier=p["carrier"], source=source,
                     reason_id=match_reason(p["reason_text"], reasons), reason_text=p["reason_text"],
                     return_date=date.fromisoformat(p["return_date"]), items=p["items"], number_offset=offset)
        offset += 1
        db.flush()
        log(db, ctx, c, "create", f"Tạo hồ sơ hoàn dự kiến từ {'file đã nhập' if source == 'import' else 'đơn hàng'}.",
            {"source": source, "items": len(p["items"])})
        created += 1
        case_ids.append(str(c.id))
    db.flush()
    return {"created": created, "items_added": added, "skipped_existing": skipped, "case_ids": case_ids}


# ----------------------------------------------------------------------------- receiving

def scan_receive(db: Session, ctx: Ctx, raw_code: str, warehouse_id: int | None = None, carrier: str = "") -> dict:
    code = clean_code(raw_code)
    if not code:
        fail("Chưa nhập mã vận đơn.")
    check_warehouse(db, ctx.workspace_id, warehouse_id)
    c = find_by_scan(db, ctx.workspace_id, code)
    if c is not None:
        c = get_case(db, ctx, c.id, lock=True)
        if c.status == "expected":
            c.status, c.received_at, c.received_by = "received", now(), ctx.user.id
            if warehouse_id:
                c.warehouse_id = warehouse_id
            if carrier and not c.carrier:
                c.carrier = carrier
            bump(c)
            log(db, ctx, c, "receive", f"Nhận kiện theo mã {code}.", {"code": code, "result": "matched"})
            db.commit()
            return {"result": "matched", "message": f"Đã nhận kiện {code} (khớp hồ sơ {c.number}).", "case": full_case(db, c)}
        when = f" lúc {c.received_at.astimezone().strftime('%H:%M %d/%m')}" if c.received_at else ""
        db.rollback()
        return {"result": "duplicate", "message": f"Mã {code} đã quét trước đó{when}: hồ sơ {c.number} đang ở trạng thái “{eng.STATUS_LABEL[c.status]}”.",
                "case": full_case(db, c)}
    for attempt in range(3):
        try:
            with db.begin_nested():
                c = new_case(db, ctx, tracking=code, carrier=carrier, warehouse_id=warehouse_id, source="scan", status="received", unmatched=True,
                             note="Kiện nhận không có hồ sơ dự kiến (quét trực tiếp).", number_offset=attempt)
                c.received_at, c.received_by = now(), ctx.user.id
                db.flush()
            break
        except IntegrityError as e:
            if "uq_return_case_tracking" in str(e.orig):  # someone scanned the same code at the same moment
                existing = find_by_scan(db, ctx.workspace_id, code)
                if existing is not None:
                    return {"result": "duplicate", "message": f"Mã {code} vừa được quét bởi người khác (hồ sơ {existing.number}).",
                            "case": full_case(db, existing)}
            if attempt == 2:
                raise
    log(db, ctx, c, "receive", f"Nhận kiện không có hồ sơ dự kiến, mã {code}.", {"code": code, "result": "unmatched"})
    db.commit()
    return {"result": "unmatched", "message": f"Mã {code} không có trong danh sách dự kiến: đã tạo hồ sơ {c.number} (đánh dấu “không khớp”).",
            "case": full_case(db, c)}


def receive_manual(db: Session, ctx: Ctx, c: ReturnCase, warehouse_id: int | None = None) -> None:
    require_status(c, "expected", action="nhận kiện")
    check_warehouse(db, ctx.workspace_id, warehouse_id)
    c.status, c.received_at, c.received_by = "received", now(), ctx.user.id
    if warehouse_id:
        c.warehouse_id = warehouse_id
    bump(c)
    log(db, ctx, c, "receive", "Nhận kiện thủ công.", {"result": "manual"})


# ----------------------------------------------------------------------------- inspection

def _items_by_id(c: ReturnCase) -> dict[int, ReturnItem]:
    return {i.id: i for i in c.items}


def save_inspection(db: Session, ctx: Ctx, c: ReturnCase, items: list[dict], *, note: str | None = None, reason_id: int | None = None,
                    set_reason: bool = False) -> None:
    require_status(c, "received", "inspecting", action="ghi nhận kiểm đếm")
    by_id = _items_by_id(c)
    errs: list[str] = []
    for u in items:
        it = by_id.get(u["id"])
        if it is None:
            errs.append(f"Dòng #{u['id']} không thuộc hồ sơ này.")
            continue
        errs += eng.validate_counts({**u, "product_code": it.product_code, "variation": it.variation})
    if errs:
        fail("Số liệu kiểm đếm không hợp lệ.", errs)
    for u in items:
        it = by_id[u["id"]]
        cid = u.get("condition_id")
        if cid:
            check_condition(db, c.workspace_id, cid, keep=it.condition_id)
        it.qty_received, it.qty_good, it.qty_damaged, it.qty_missing = u["qty_received"], u["qty_good"], u["qty_damaged"], u["qty_missing"]
        it.condition_id = cid or None
        if u.get("note") is not None:
            it.note = u["note"]
    if note is not None:
        c.note = note
    if set_reason:
        check_reason(db, c.workspace_id, reason_id)
        c.reason_id = reason_id
    if c.status == "received":
        c.status = "inspecting"
    bump(c)
    log(db, ctx, c, "inspect_save", "Lưu tiến độ kiểm đếm.", {"items": len(items)})


def complete_inspection(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    require_status(c, "received", "inspecting", action="hoàn tất kiểm đếm")
    conds = conditions_map(db, c.workspace_id)
    plain = [{**item_dict(i, conds), "id": i.id} for i in c.items]
    errs = eng.validate_inspection(plain, conds)
    if errs:
        fail("Chưa thể hoàn tất kiểm đếm.", errs)
    for it in c.items:
        d = item_dict(it, conds)
        it.disposition = eng.apply_default_disposition(d, conds.get(it.condition_id) if it.condition_id else None)
    c.status, c.inspected_at, c.inspected_by = "inspected", now(), ctx.user.id
    bump(c)
    v = sum(eng.variance(item_dict(i, conds)) for i in c.items)
    log(db, ctx, c, "inspect_complete", "Hoàn tất kiểm đếm.", {"variance": v, "good": sum(i.qty_good for i in c.items),
                                                              "damaged": sum(i.qty_damaged for i in c.items), "missing": sum(i.qty_missing for i in c.items)})


def reopen_inspection(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    require_status(c, "inspected", action="mở lại kiểm đếm")
    if any(i.restocked_qty > 0 for i in c.items):
        fail("Không thể mở lại kiểm đếm vì đã có hàng được nhập lại kho.", status=409)
    c.status, c.inspected_at, c.inspected_by = "inspecting", None, None
    for it in c.items:
        it.disposition = "pending"
    bump(c)
    log(db, ctx, c, "inspect_reopen", "Mở lại kiểm đếm.")


def add_item(db: Session, ctx: Ctx, c: ReturnCase, code: str, variation: str, qty_expected: int) -> ReturnItem:
    require_status(c, "expected", "received", "inspecting", action="thêm dòng hàng")
    code = code.strip().upper()
    if not code:
        fail("Mã sản phẩm không được để trống.")
    if qty_expected < 0:
        fail("Số lượng dự kiến không được âm.")
    if any(i.product_code == code and norm(i.variation) == norm(variation) for i in c.items) and qty_expected > 0:
        fail(f"Dòng {code} đã có trong hồ sơ.", status=409)
    it = ReturnItem(workspace_id=c.workspace_id, position=len(c.items), product_code=code, variation=variation.strip(), qty_expected=qty_expected)
    c.items.append(it)
    bump(c)
    log(db, ctx, c, "item_add", f"Thêm dòng hàng {code}.", {"product_code": code, "variation": variation, "qty_expected": qty_expected})
    return it


def remove_item(db: Session, ctx: Ctx, c: ReturnCase, item_id: int) -> None:
    require_status(c, "expected", "received", "inspecting", action="xóa dòng hàng")
    it = _items_by_id(c).get(item_id)
    if it is None:
        raise HTTPException(404, "Không tìm thấy dòng hàng.")
    if it.qty_expected > 0:
        fail("Dòng có số lượng dự kiến không thể xóa (chỉ xóa được dòng thêm tay tại bàn kiểm). Hãy ghi nhận thực nhận = 0.", status=409)
    c.items.remove(it)
    bump(c)
    log(db, ctx, c, "item_remove", f"Xóa dòng hàng {it.product_code}.", {"product_code": it.product_code})


# ----------------------------------------------------------------------------- aftercare

def set_dispositions(db: Session, ctx: Ctx, c: ReturnCase, updates: list[dict]) -> None:
    require_status(c, "inspected", action="chọn hướng xử lý")
    conds = conditions_map(db, c.workspace_id)
    by_id = _items_by_id(c)
    errs = []
    for u in updates:
        it = by_id.get(u["id"])
        if it is None:
            errs.append(f"Dòng #{u['id']} không thuộc hồ sơ này.")
            continue
        e = eng.validate_disposition(item_dict(it, conds), u["disposition"], conds.get(it.condition_id) if it.condition_id else None)
        if e:
            errs.append(e)
    if errs:
        fail("Hướng xử lý không hợp lệ.", errs)
    for u in updates:
        it = by_id[u["id"]]
        it.disposition = u["disposition"]
        if u.get("note") is not None:
            it.note = u["note"]
    bump(c)
    log(db, ctx, c, "disposition", "Cập nhật hướng xử lý.", {"items": [{"id": u["id"], "disposition": u["disposition"]} for u in updates]})


def sku_family_map(db: Session, ws: uuid.UUID) -> dict[str, str]:
    """SKU / product code -> product family used by cost structures and sales counts (MIU25-SET -> MIU25)."""
    out: dict[str, str] = {}
    for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws)):
        fam = (p.cost_parent_code or p.code).upper()
        out[p.code.upper()] = fam
        for sk in p.skus:
            out[sk.sku_code.upper()] = fam
    return out


def _unit_cost(db: Session, ws: uuid.UUID, code: str, variation: str, fam_map: dict[str, str] | None = None) -> int | None:
    """Cost of one sale unit (same resolution as Retail); falls back to the product family when a SKU code has no cost of its own."""
    from ..routers.retail import resolve_line
    tried = []
    for c in (code, eng.code_family(code, fam_map if fam_map is not None else sku_family_map(db, ws))):
        if c in tried:
            continue
        tried.append(c)
        try:
            r = resolve_line(db, ws, c, variation, 1)
        except Exception:  # noqa: BLE001 - a cost lookup problem must never block a warehouse operation
            continue
        if r.get("status") == "ok" and r.get("unit_cost") is not None:
            return int(r["unit_cost"])
    return None


def restock_item(db: Session, ctx: Ctx, c: ReturnCase, item_id: int, qty: int | None, warehouse_id: int | None = None) -> dict:
    """Move good units of one line back into the stock ledger. Idempotent through the movement ref_key and never above qty_good."""
    require_status(c, "inspected", action="nhập lại kho")
    it = _items_by_id(c).get(item_id)
    if it is None:
        raise HTTPException(404, "Không tìm thấy dòng hàng.")
    conds = conditions_map(db, c.workspace_id)
    cond = conds.get(it.condition_id) if it.condition_id else None
    if it.disposition not in ("restock", "pending"):
        fail(f"Dòng {it.product_code} đang chọn hướng “{eng.DISPOSITION_LABEL[it.disposition]}”, hãy đổi sang “Nhập lại kho” trước.", status=409)
    e = eng.validate_disposition(item_dict(it, conds), "restock", cond)
    if e:
        fail(e)
    remaining = eng.restock_remaining({"qty_good": it.qty_good, "restocked_qty": it.restocked_qty})
    if remaining <= 0:
        fail(f"Dòng {it.product_code} đã nhập kho đủ {it.restocked_qty}/{it.qty_good}.", status=409)
    q = remaining if qty is None else int(qty)
    if q <= 0:
        fail("Số lượng nhập kho phải lớn hơn 0.")
    if q > remaining:
        fail(f"Chỉ còn {remaining} hàng tốt có thể nhập kho (đã nhập {it.restocked_qty}/{it.qty_good}).")
    check_warehouse(db, c.workspace_id, warehouse_id)
    if warehouse_id:
        c.warehouse_id = warehouse_id
    new_total = it.restocked_qty + q
    key = f"return_restock:{it.id}:{new_total}"
    already = db.scalar(select(StockMovement.id).where(StockMovement.workspace_id == c.workspace_id, StockMovement.ref_key == key))
    mv = None
    if not already:
        mv = inv.add_movement(db, c.workspace_id, it.product_code, q, "return_restock", warehouse_id=c.warehouse_id, variation=it.variation,
                              ref_type="return_case", ref_id=str(c.id), ref_key=key, unit_cost=_unit_cost(db, c.workspace_id, it.product_code, it.variation),
                              note=f"Nhập lại kho từ hồ sơ hoàn {c.number}", user_id=ctx.user.id)
    it.restocked_qty = new_total
    it.disposition = "restock"
    bump(c)
    log(db, ctx, c, "restock", f"Nhập lại kho {q} × {it.product_code}.", {"item_id": it.id, "qty": q, "restocked_total": new_total, "ref_key": key,
                                                                         "idempotent_replay": bool(already)})
    return {"qty": q, "restocked_total": new_total, "ref_key": key, "movement_id": mv.id if mv is not None and mv.id else None}


def resolve_case(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    require_status(c, "inspected", action="đánh dấu đã xử lý")
    errs = eng.validate_resolve([item_dict(i, conditions_map(db, c.workspace_id)) for i in c.items])
    if errs:
        fail("Chưa thể đánh dấu đã xử lý.", errs)
    c.status, c.resolved_at = "resolved", now()
    bump(c)
    log(db, ctx, c, "resolve", "Đánh dấu đã xử lý xong.")


def close_case(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    require_status(c, "resolved", action="đóng hồ sơ")
    if c.claim_status in ("filed", "approved"):
        fail("Khiếu nại đơn vị vận chuyển chưa kết thúc (chờ duyệt hoặc chờ bồi thường). Hoàn tất khiếu nại trước khi đóng hồ sơ.", status=409)
    c.status, c.closed_at = "closed", now()
    bump(c)
    log(db, ctx, c, "close", "Đóng hồ sơ (không thể sửa nữa).")


def reopen_case(db: Session, ctx: Ctx, c: ReturnCase) -> None:
    require_status(c, "resolved", action="mở lại hồ sơ")
    c.status, c.resolved_at = "inspected", None
    bump(c)
    log(db, ctx, c, "reopen", "Mở lại hồ sơ đã xử lý.")


def cancel_case(db: Session, ctx: Ctx, c: ReturnCase, note: str) -> None:
    require_status(c, "expected", "received", "inspecting", action="hủy hồ sơ")
    if not note or len(note.strip()) < 3:
        fail("Cần ghi lý do hủy hồ sơ.")
    if any(i.restocked_qty > 0 for i in c.items):
        fail("Hồ sơ đã có hàng nhập lại kho nên không thể hủy.", status=409)
    c.status = "cancelled"
    c.note = (c.note + "\n" if c.note else "") + f"Hủy: {note.strip()}"
    bump(c)
    log(db, ctx, c, "cancel", f"Hủy hồ sơ: {note.strip()}", {"note": note.strip()})


def update_header(db: Session, ctx: Ctx, c: ReturnCase, fields: dict[str, Any]) -> None:
    require_status(c, "expected", "received", "inspecting", "inspected", "resolved", action="sửa thông tin hồ sơ")
    if "reason_id" in fields:
        check_reason(db, c.workspace_id, fields["reason_id"])
        c.reason_id = fields["reason_id"]
    if "warehouse_id" in fields:
        check_warehouse(db, c.workspace_id, fields["warehouse_id"])
        c.warehouse_id = fields["warehouse_id"]
    for k in ("reason_text", "carrier", "note", "order_channel", "order_number"):
        if fields.get(k) is not None:
            setattr(c, k, fields[k].strip() if k != "note" else fields[k])
    if fields.get("tracking_code") is not None:
        if c.status != "expected":
            fail("Chỉ sửa được mã vận đơn khi hồ sơ còn ở trạng thái dự kiến.", status=409)
        c.tracking_code = clean_code(fields["tracking_code"])
    if fields.get("return_date"):
        c.return_date = date.fromisoformat(fields["return_date"])
    bump(c)
    log(db, ctx, c, "update", "Cập nhật thông tin hồ sơ.", {"fields": sorted(k for k, v in fields.items() if v is not None or k in ("reason_id", "warehouse_id"))})


# ----------------------------------------------------------------------------- claims

def claim_file(db: Session, ctx: Ctx, c: ReturnCase, amount: int, note: str, evidence: str) -> None:
    require_status(c, "expected", "received", "inspecting", "inspected", "resolved", action="gửi khiếu nại")
    if "filed" not in eng.CLAIM_TRANSITIONS.get(c.claim_status, set()):
        fail(f"Khiếu nại đang ở trạng thái “{eng.CLAIM_LABEL[c.claim_status]}”, không thể gửi lại.", status=409)
    errs = eng.validate_claim(amount, note)
    if errs:
        fail("Khiếu nại không hợp lệ.", errs)
    c.claim_status, c.claim_amount, c.claim_note, c.claim_evidence = "filed", amount, note.strip(), evidence.strip()
    c.claim_paid_amount = 0
    bump(c)
    log(db, ctx, c, "claim_file", f"Gửi khiếu nại đơn vị vận chuyển {amount:,} đ.".replace(",", "."), {"amount": amount, "note": note, "evidence": evidence})


def claim_decide(db: Session, ctx: Ctx, c: ReturnCase, decision: str, note: str) -> None:
    require_status(c, "expected", "received", "inspecting", "inspected", "resolved", action="ghi nhận kết quả khiếu nại")
    if decision not in eng.CLAIM_TRANSITIONS.get(c.claim_status, set()) or decision not in ("approved", "rejected"):
        fail(f"Không thể chuyển khiếu nại từ “{eng.CLAIM_LABEL[c.claim_status]}” sang “{eng.CLAIM_LABEL.get(decision, decision)}”.", status=409)
    c.claim_status = decision
    if note:
        c.claim_note = (c.claim_note + "\n" if c.claim_note else "") + note.strip()
    bump(c)
    log(db, ctx, c, f"claim_{decision}", "Đơn vị vận chuyển chấp nhận khiếu nại." if decision == "approved" else "Đơn vị vận chuyển từ chối khiếu nại.",
        {"note": note})


def claim_paid(db: Session, ctx: Ctx, c: ReturnCase, paid_amount: int | None) -> None:
    require_status(c, "expected", "received", "inspecting", "inspected", "resolved", action="ghi nhận bồi thường")
    if "paid" not in eng.CLAIM_TRANSITIONS.get(c.claim_status, set()):
        fail(f"Khiếu nại phải được chấp nhận trước khi ghi nhận bồi thường (hiện: “{eng.CLAIM_LABEL[c.claim_status]}”).", status=409)
    amt = c.claim_amount if paid_amount is None else paid_amount
    if amt <= 0:
        fail("Số tiền bồi thường phải lớn hơn 0.")
    c.claim_status, c.claim_paid_amount = "paid", amt
    bump(c)
    log(db, ctx, c, "claim_paid", f"Ghi nhận bồi thường {amt:,} đ.".replace(",", "."), {"paid_amount": amt})


# ----------------------------------------------------------------------------- listing

def list_cases(db: Session, ws: uuid.UUID, *, status: str | None = None, q: str | None = None, source: str | None = None, channel: str | None = None,
               carrier: str | None = None, date_from: str | None = None, date_to: str | None = None, unmatched: bool | None = None,
               claim_status: str | None = None, limit: int = 100, offset: int = 0, order: str = "recent") -> tuple[int, list[ReturnCase]]:
    where = [ReturnCase.workspace_id == ws]
    if status:
        sts = [s for s in status.split(",") if s]
        where.append(ReturnCase.status.in_(sts))
    if source:
        where.append(ReturnCase.source == source)
    if channel:
        where.append(ReturnCase.order_channel == channel)
    if carrier:
        where.append(ReturnCase.carrier.ilike(f"%{carrier}%"))
    if unmatched is not None:
        where.append(ReturnCase.unmatched == unmatched)
    if claim_status:
        where.append(ReturnCase.claim_status == claim_status)
    if date_from:
        where.append(ReturnCase.return_date >= date.fromisoformat(date_from))
    if date_to:
        where.append(ReturnCase.return_date <= date.fromisoformat(date_to))
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append(ReturnCase.tracking_code.ilike(like) | ReturnCase.order_number.ilike(like) | ReturnCase.number.ilike(like)
                     | exists().where(ReturnItem.case_id == ReturnCase.id, ReturnItem.product_code.ilike(like)))
    total = db.scalar(select(func.count()).select_from(ReturnCase).where(*where)) or 0
    ordering = {"recent": (ReturnCase.created_at.desc(), ReturnCase.number.desc()),
                "oldest_received": (ReturnCase.received_at.asc().nulls_last(), ReturnCase.created_at.asc()),
                "oldest": (ReturnCase.return_date.asc(), ReturnCase.created_at.asc())}[order]
    rows = list(db.scalars(select(ReturnCase).where(*where).order_by(*ordering).limit(limit).offset(offset)))
    return total, rows


def status_counts(db: Session, ws: uuid.UUID) -> dict[str, int]:
    out = {s: 0 for s in ("expected", "received", "inspecting", "inspected", "resolved", "closed", "cancelled")}
    for st, n in db.execute(select(ReturnCase.status, func.count()).where(ReturnCase.workspace_id == ws).group_by(ReturnCase.status)):
        out[st] = n
    return out
