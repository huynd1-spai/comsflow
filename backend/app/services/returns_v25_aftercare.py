"""Xử lý hậu mãi = phiếu hoàn tiền cho khách (V25 "After_Sales_*"), rules ported from the team's V25 app
(src/aftercare-domain.mjs + server/aftercare.mjs). Tables: ret2_aftersales_tickets / _config / _history (models_returns_v25).

Rules kept exactly:
  * code ``HM-YYYYMMDD-<16 hex>`` (Vietnam day), creation is idempotent by ``request_key``;
  * statuses Mới tiếp nhận / Đang xác minh / Chờ hoàn tiền / Đã hoàn tiền / Đã hủy, any move allowed;
  * refund amount: whole VND, 1 .. 1e12; quantity 1 .. 10 000; account 4-34 digits or an IBAN (kept as text);
  * "Đã hoàn tiền" needs bank name + account + holder; ``completed_at`` keeps the first completion;
  * categories / reasons: unique name per kind, soft-locked (active = false) once a ticket uses them, deletable only unused;
  * optimistic concurrency by ``revision`` (409 REVISION_CONFLICT); every change writes a history row (same transaction);
  * list date filters are Vietnam days, the end day included.
Personal data (customer, phone, bank, notes) is returned only to owner / admin / manager (``returns_v25_access``)."""
from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..models_returns import ReturnCase
from ..models_returns_v25 import AftersalesConfig, AftersalesHistory, AftersalesTicket
from . import returns as svc
from .returns_v25_access import audit_dict, can_see_personal, ticket_dict
from .returns_v25_core import actor_name

T, CFG, H = AftersalesTicket, AftersalesConfig, AftersalesHistory
VN = timezone(timedelta(hours=7))
STATUSES = ("Mới tiếp nhận", "Đang xác minh", "Chờ hoàn tiền", "Đã hoàn tiền", "Đã hủy")
PAID, CANCELLED = "Đã hoàn tiền", "Đã hủy"
KINDS = {"category": "Phân loại", "reason": "Lý do"}
MAX_AMOUNT = 10 ** 12
OPEN_FILTER = "__open"
# Fields only owner / admin / manager may write when they edit an existing ticket (a masked role cannot see them, so it must not overwrite them).
PERSONAL_WRITE = ("customer_name", "customer_phone", "bank_name", "bank_account", "account_holder", "notes")
EDITABLE = ("order_id", "customer_name", "customer_phone", "product_code", "product_name", "quantity", "refund_amount", "category_id", "reason_id",
            "status", "bank_name", "bank_account", "account_holder", "assigned_to_name", "payment_reference", "notes")
# V25 field name of every editable field (history snapshots keep the V25 names, so imported and new history read the same).
V25_KEY = {"order_id": "Order_ID", "customer_name": "Customer_Name", "customer_phone": "Customer_Phone", "product_code": "Product_Code",
           "product_name": "Product_Name", "quantity": "Quantity", "refund_amount": "Refund_Amount", "category_id": "Category_ID",
           "reason_id": "Reason_ID", "status": "Status", "bank_name": "Bank_Name", "bank_account": "Bank_Account", "account_holder": "Account_Holder",
           "assigned_to_name": "Assigned_To", "payment_reference": "Payment_Reference", "notes": "Notes"}
SNAPSHOT_EXTRA = ("Category_Name", "Reason_Name")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
REQUEST_KEY = re.compile(r"^[-a-fA-F0-9]{36}$")
ACCOUNT = re.compile(r"^(?:\d{4,34}|[A-Z]{2}\d{2}[A-Z0-9]{10,30})$")
OBJECT_ID_MESSAGE = "Mã đơn/mã sản phẩm phải giữ dạng chữ, không đổi thành số."


def fail(message: str, status: int = 422, code: str | None = None) -> HTTPException:
    return HTTPException(status, {"message": message, "errors": [message], **({"code": code} if code else {})})


def conflict(message: str) -> HTTPException:
    return fail(message, 409, "REVISION_CONFLICT")


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v is not None else None


def option_key(name: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", name or "").strip()).lower()


def mask_account(value: str) -> str | None:
    """V25 maskedBankAccount: bullets plus the last four characters."""
    if not value:
        return None
    return "•" * len(value) if len(value) <= 4 else "•" * min(8, len(value) - 4) + value[-4:]


def created_at_expr():
    return func.coalesce(T.v25_created_at, T.created_at)


def created_at_of(t: AftersalesTicket) -> datetime | None:
    return t.v25_created_at or t.created_at


# ----------------------------------------------------------------------------- configuration (categories / reasons)

def _configs(db: Session, ws: uuid.UUID, kind: str = "") -> list[AftersalesConfig]:
    q = select(CFG).where(CFG.workspace_id == ws)
    if kind:
        q = q.where(CFG.kind == kind)
    return list(db.scalars(q.order_by(CFG.kind, CFG.sort_order, CFG.name)))


def _usage(db: Session, ws: uuid.UUID) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for col, kind in ((T.category_id, "category"), (T.reason_id, "reason")):
        for cid, n in db.execute(select(col, func.count()).where(T.workspace_id == ws, col != "").group_by(col)):
            out[(kind, cid)] = n
    return out


def config_dict(c: AftersalesConfig, used: int) -> dict:
    return {"id": c.config_id, "kind": c.kind, "name": c.name, "active": c.active, "sort_order": c.sort_order, "revision": c.revision,
            "used": used, "updated_by_name": c.updated_by_name, "updated_at": _iso(c.v25_updated_at)}


def config_list(db: Session, ctx: Ctx) -> dict:
    usage = _usage(db, ctx.workspace_id)
    items = [config_dict(c, usage.get((c.kind, c.config_id), 0)) for c in _configs(db, ctx.workspace_id) if c.kind in KINDS]
    return {"items": items, "kinds": KINDS, "can_manage": can_see_personal(ctx)}


def _clean_name(raw: Any) -> str:
    name = re.sub(r"\s+", " ", str(raw if raw is not None else "").strip())
    if not name or len(name) > 150:
        raise fail("Tên mục cần từ 1 đến 150 ký tự.")
    if CONTROL.search(name):
        raise fail("Nội dung có ký tự không hợp lệ.")
    return name


def _check_sort(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 100000:
        raise fail("Thứ tự cần là số nguyên từ 0 đến 100.000.")
    return v


def _unique_name(db: Session, ws: uuid.UUID, kind: str, name: str, except_id: str = "") -> None:
    key = option_key(name)
    for c in _configs(db, ws, kind):
        if c.config_id != except_id and option_key(c.name) == key:
            raise fail("Tên mục đã tồn tại, kể cả trong danh sách ngừng dùng. Chọn tên khác hoặc khôi phục mục cũ.", 409)


def _config_row(db: Session, ctx: Ctx, config_id: str) -> AftersalesConfig:
    c = db.scalar(select(CFG).where(CFG.workspace_id == ctx.workspace_id, CFG.config_id == config_id).with_for_update())
    if c is None:
        raise fail("Mục đã bị xóa hoặc không còn tồn tại. Tải lại danh sách.", 404)
    return c


def config_create(db: Session, ctx: Ctx, body: dict) -> dict:
    kind = body.get("kind")
    if kind not in KINDS:
        raise fail("Chọn lý do hoặc phân loại.")
    svc.lock_returns(db, ctx.workspace_id)
    name = _clean_name(body.get("name"))
    _unique_name(db, ctx.workspace_id, kind, name)
    sort = body.get("sort_order")
    sort = _check_sort(sort) if sort is not None else max([0, *[c.sort_order for c in _configs(db, ctx.workspace_id, kind)]]) + 10
    row = CFG(workspace_id=ctx.workspace_id, config_id=str(uuid.uuid4()), kind=kind, name=name, active=True, sort_order=sort, revision=1,
              updated_by_name=actor_name(ctx), v25_updated_at=svc.now(), v25_record_id="")
    db.add(row)
    db.commit()
    return config_dict(row, 0)


def config_update(db: Session, ctx: Ctx, config_id: str, body: dict) -> dict:
    svc.lock_returns(db, ctx.workspace_id)
    c = _config_row(db, ctx, config_id)
    if int(body.get("revision") or 0) != c.revision:
        raise conflict("Mục này đã được người khác sửa. Tải lại danh sách.")
    if body.get("name") is not None:
        name = _clean_name(body["name"])
        _unique_name(db, ctx.workspace_id, c.kind, name, c.config_id)
        c.name = name
    if body.get("sort_order") is not None:
        c.sort_order = _check_sort(body["sort_order"])
    if body.get("restore"):
        c.active = True
    c.revision += 1
    c.updated_by_name, c.v25_updated_at = actor_name(ctx), svc.now()
    db.flush()
    used = _usage(db, ctx.workspace_id).get((c.kind, c.config_id), 0)
    out = config_dict(c, used)
    db.commit()
    return out


def config_delete(db: Session, ctx: Ctx, config_id: str, revision: int) -> dict:
    """Unused: removed. Used by tickets: kept (active = false) so old tickets keep their label, filters and history."""
    svc.lock_returns(db, ctx.workspace_id)
    c = _config_row(db, ctx, config_id)
    if revision != c.revision:
        raise conflict("Mục này đã được người khác sửa. Tải lại danh sách.")
    col = T.category_id if c.kind == "category" else T.reason_id
    used = db.scalar(select(func.count()).select_from(T).where(T.workspace_id == ctx.workspace_id, col == c.config_id)) or 0
    if not used:
        db.delete(c)
        db.commit()
        return {"deleted": True, "id": config_id}
    c.active = False
    c.revision += 1
    c.updated_by_name, c.v25_updated_at = actor_name(ctx), svc.now()
    out = {"archived": True, "used": used, "item": config_dict(c, used)}
    db.commit()
    return out


# ----------------------------------------------------------------------------- ticket validation

def _text(body: dict, key: str, label: str, limit: int, *, required: str = "", ident: bool = False) -> str:
    v = body.get(key)
    if ident and v is not None and not isinstance(v, str):
        raise fail("Số tài khoản phải nhập dạng chữ để giữ nguyên số 0 đầu." if key == "bank_account" else OBJECT_ID_MESSAGE)
    s = "" if v is None else str(v).strip()
    if required and not s:
        raise fail(required)
    if len(s) > limit:
        raise fail(f"Nội dung {label} vượt {limit} ký tự.")
    if CONTROL.search(s):
        raise fail("Nội dung có ký tự không hợp lệ.")
    return s


def _resolve_option(options: list[AftersalesConfig], kind: str, cid: Any, old: AftersalesTicket | None) -> tuple[str, str]:
    if not cid or not isinstance(cid, str):
        raise fail(f"Chọn {KINDS[kind].lower()}.")
    opt = next((o for o in options if o.kind == kind and o.config_id == cid), None)
    if opt is not None and opt.active:
        return opt.config_id, opt.name
    if old is not None:
        snap_id, snap_name = (old.category_id, old.category_name) if kind == "category" else (old.reason_id, old.reason_name)
        if snap_id == cid:  # a retired option stays valid on the tickets that already carry it
            return cid, (opt.name if opt else snap_name) or "Mục cũ"
    raise fail(f"{KINDS[kind]} đã ngừng dùng hoặc bị xóa. Chọn lại mục đang dùng.")


def prepare(body: dict, options: list[AftersalesConfig], old: AftersalesTicket | None, now: datetime) -> dict:
    """Validate the (merged) editable fields and return the column values of the ticket."""
    cat_id, cat_name = _resolve_option(options, "category", body.get("category_id"), old)
    rea_id, rea_name = _resolve_option(options, "reason", body.get("reason_id"), old)
    status = body.get("status") or STATUSES[0]
    if status not in STATUSES:
        raise fail("Trạng thái hậu mãi không hợp lệ.")
    amount = body.get("refund_amount")
    if isinstance(amount, float) and amount.is_integer():
        amount = int(amount)
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0 or amount > MAX_AMOUNT:
        raise fail("Số tiền hoàn phải là số nguyên VND lớn hơn 0, tối đa 1.000 tỷ.")
    qty = body.get("quantity")
    qty = 1 if qty is None else qty
    if isinstance(qty, float) and qty.is_integer():
        qty = int(qty)
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > 10000:
        raise fail("Số lượng phải là số nguyên từ 1 đến 10.000.")
    out = {
        "order_id": _text(body, "order_id", "mã đơn", 100, ident=True),
        "customer_name": _text(body, "customer_name", "tên khách", 200, required="Nhập tên hoặc tài khoản khách hàng."),
        "customer_phone": _text(body, "customer_phone", "điện thoại", 40),
        "product_code": _text(body, "product_code", "mã sản phẩm", 100, ident=True),
        "product_name": _text(body, "product_name", "tên sản phẩm", 500),
        "quantity": qty, "refund_amount": amount, "category_id": cat_id, "category_name": cat_name, "reason_id": rea_id, "reason_name": rea_name,
        "status": status, "bank_name": _text(body, "bank_name", "ngân hàng", 150),
        "bank_account": re.sub(r"\s", "", _text(body, "bank_account", "số tài khoản", 100, ident=True)).upper(),
        "account_holder": _text(body, "account_holder", "chủ tài khoản", 150), "assigned_to_name": _text(body, "assigned_to_name", "người phụ trách", 200),
        "payment_reference": _text(body, "payment_reference", "mã giao dịch", 200, ident=True), "notes": _text(body, "notes", "ghi chú", 5000),
    }
    if not out["product_code"] and not out["product_name"]:
        raise fail("Nhập mã hoặc tên sản phẩm.")
    if out["bank_account"] and not ACCOUNT.match(out["bank_account"]):
        raise fail("Số tài khoản cần 4–34 chữ số hoặc mã IBAN hợp lệ về định dạng; giữ nguyên số 0 đầu.")
    if status == PAID and not (out["bank_name"] and out["bank_account"] and out["account_holder"]):
        raise fail("Điền ngân hàng, số tài khoản và chủ tài khoản trước khi ghi nhận đã hoàn tiền.")
    out["completed_at"] = (old.completed_at if old is not None and old.status == PAID and old.completed_at else now) if status == PAID else None
    return out


# ----------------------------------------------------------------------------- serialisation

def snapshot(t: AftersalesTicket) -> dict:
    """The ticket as V25 stored it in history (V25 field names)."""
    return {"Ticket_ID": t.ticket_id, "Request_Key": t.request_key, "Order_ID": t.order_id, "Customer_Name": t.customer_name,
            "Customer_Phone": t.customer_phone, "Product_Code": t.product_code, "Product_Name": t.product_name, "Quantity": t.quantity,
            "Refund_Amount": t.refund_amount, "Category_ID": t.category_id, "Category_Name": t.category_name, "Reason_ID": t.reason_id,
            "Reason_Name": t.reason_name, "Status": t.status, "Bank_Name": t.bank_name, "Bank_Account": t.bank_account,
            "Account_Holder": t.account_holder, "Assigned_To": t.assigned_to_name, "Payment_Reference": t.payment_reference, "Notes": t.notes,
            "Created_At": _iso(created_at_of(t)), "Created_By": t.created_by_name, "Updated_At": _iso(t.v25_updated_at), "Updated_By": t.updated_by_name,
            "Revision": t.revision, "Completed_At": _iso(t.completed_at)}


def _labels(db: Session, ws: uuid.UUID) -> dict[tuple[str, str], str]:
    return {(c.kind, c.config_id): c.name for c in _configs(db, ws)}


def _case_numbers(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return dict(db.execute(select(ReturnCase.id, ReturnCase.number).where(ReturnCase.id.in_(ids))).all())


def ticket_out(t: AftersalesTicket, ctx: Ctx, labels: dict, cases: dict, *, full: bool = False) -> dict:
    d = ticket_dict(t, ctx)  # masks customer / phone / bank / notes for roles that cannot see personal data
    personal = not d["personal_masked"]
    d.update({"category_id": t.category_id, "reason_id": t.reason_id,
              "category_name": labels.get(("category", t.category_id)) or t.category_name or "Chưa phân loại",
              "reason_name": labels.get(("reason", t.reason_id)) or t.reason_name or "Chưa phân loại",
              "created_at": _iso(created_at_of(t)), "updated_at": _iso(t.v25_updated_at), "updated_by_name": t.updated_by_name,
              "case_number": cases.get(t.case_id) if t.case_id else None,
              "bank_account_masked": mask_account(t.bank_account) if personal else None})
    if not full:
        d["bank_account"] = None  # the list and previews never carry the full account number
    return d


def _find_case(db: Session, ws: uuid.UUID, order_id: str) -> uuid.UUID | None:
    """The ERP return case of an order, only when there is exactly one."""
    if not order_id:
        return None
    ids = db.scalars(select(ReturnCase.id).where(ReturnCase.workspace_id == ws, ReturnCase.order_number == order_id).limit(2)).all()
    return ids[0] if len(ids) == 1 else None


# ----------------------------------------------------------------------------- save

def _get_ticket(db: Session, ctx: Ctx, ticket_id: uuid.UUID, *, lock: bool = False) -> AftersalesTicket:
    q = select(T).where(T.workspace_id == ctx.workspace_id, T.id == ticket_id)
    t = db.scalar((q.with_for_update() if lock else q).execution_options(populate_existing=True))
    if t is None:
        raise fail("Phiếu đã bị xóa hoặc không còn tồn tại. Tải lại danh sách.", 404)
    return t


def ticket_detail(db: Session, ctx: Ctx, ticket_id: uuid.UUID) -> dict:
    t = _get_ticket(db, ctx, ticket_id)
    return ticket_out(t, ctx, _labels(db, ctx.workspace_id), _case_numbers(db, {t.case_id} if t.case_id else set()), full=True)


def _ticket_code(now: datetime) -> str:
    return f"HM-{now.astimezone(VN):%Y%m%d}-{uuid.uuid4().hex[:16].upper()}"


def save_ticket(db: Session, ctx: Ctx, ticket_id: uuid.UUID | None, body: dict, provided: set[str], request_key: str | None,
                revision: int | None) -> tuple[dict, bool, bool]:
    """Create (``ticket_id`` None) or update. Returns (ticket, created, already_created). ``body`` holds the editable fields;
    ``provided`` the ones the client sent (an update keeps the stored value of every field that was not sent)."""
    ws, personal = ctx.workspace_id, can_see_personal(ctx)
    svc.lock_returns(db, ws)  # serialises writers like V25's write queue: no duplicate create, no lost update
    old = _get_ticket(db, ctx, ticket_id, lock=True) if ticket_id else None
    if old is None:
        if not isinstance(request_key, str) or not REQUEST_KEY.match(request_key):
            raise fail("Phiên tạo phiếu không hợp lệ. Mở lại biểu mẫu.")
        existing = db.scalars(select(T).where(T.workspace_id == ws, T.request_key == request_key)).all()
        if len(existing) > 1:
            raise fail("Có phiếu trùng mã gửi. Kiểm tra dữ liệu trước khi tạo lại.", 409)
        if existing:
            t = existing[0]
            return ticket_out(t, ctx, _labels(db, ws), _case_numbers(db, {t.case_id} if t.case_id else set()), full=True), False, True
    elif int(revision if revision is not None else -1) != old.revision:
        raise conflict("Phiếu đã được người khác cập nhật. Tải lại bản mới trước khi lưu.")
    options = _configs(db, ws)
    now = svc.now()
    merged: dict[str, Any] = {}
    for f in EDITABLE:
        use_new = f in provided and (old is None or personal or f not in PERSONAL_WRITE)
        merged[f] = body.get(f) if use_new or old is None else _stored(old, f)
    values = prepare(merged, options, old, now)
    before = snapshot(old) if old is not None else {}
    actor = actor_name(ctx)
    if old is None:
        t = T(workspace_id=ws, ticket_id=_ticket_code(now), request_key=request_key, created_by_name=actor, v25_created_at=now, revision=1,
              v25_record_id="", case_id=_find_case(db, ws, values["order_id"]), **values)
        db.add(t)
    else:
        t = old
        if values["order_id"] != t.order_id or t.case_id is None:
            t.case_id = _find_case(db, ws, values["order_id"]) or (t.case_id if values["order_id"] == t.order_id else None)
        for k, v in values.items():
            setattr(t, k, v)
        t.revision += 1
    t.updated_by_name, t.v25_updated_at = actor, now
    db.flush()
    db.add(H(workspace_id=ws, event_id=str(uuid.uuid4()), ticket_id=t.ticket_id, action="updated" if old else "created", state="completed",
             performed_by_name=actor, performed_at=now, before=before, after=snapshot(t), v25_record_id=""))
    out = ticket_out(t, ctx, _labels(db, ws), _case_numbers(db, {t.case_id} if t.case_id else set()), full=True)
    db.commit()
    return out, old is None, False


def _stored(t: AftersalesTicket, f: str) -> Any:
    return getattr(t, f)


# ----------------------------------------------------------------------------- history

def _scrub_notes(d: dict) -> dict:
    for side in ("before", "after"):
        if isinstance(d.get(side), dict) and d[side].get("Notes"):
            d[side] = {**d[side], "Notes": None}
    return d


def history(db: Session, ctx: Ctx, ticket_id: uuid.UUID) -> dict:
    t = _get_ticket(db, ctx, ticket_id)
    rows = db.scalars(select(H).where(H.workspace_id == ctx.workspace_id, H.ticket_id == t.ticket_id)
                      .order_by(H.performed_at.desc().nulls_last(), H.id.desc()).limit(100)).all()
    personal = can_see_personal(ctx)
    events = []
    for r in rows:
        b = r.before if isinstance(r.before, dict) else {}
        a = r.after if isinstance(r.after, dict) else {}
        keys = [v for v in V25_KEY.values() if str(b.get(v) if b.get(v) is not None else "") != str(a.get(v) if a.get(v) is not None else "")]
        d = audit_dict(r, ctx)
        if not personal:
            _scrub_notes(d)
        d.update({"ticket_id": r.ticket_id, "changed": keys if r.action != "created" else [],
                  "summary": {"status": a.get("Status"), "refund_amount": a.get("Refund_Amount"), "category_name": a.get("Category_Name"),
                              "reason_name": a.get("Reason_Name")}})
        events.append(d)
    return {"events": events, "personal_masked": not personal}


def duplicates(db: Session, ctx: Ctx, order_id: str, exclude: uuid.UUID | None) -> dict:
    order_id = (order_id or "").strip()
    if not order_id:
        return {"items": []}
    q = select(T).where(T.workspace_id == ctx.workspace_id, T.order_id == order_id, T.status != CANCELLED)
    if exclude:
        q = q.where(T.id != exclude)
    return {"items": [{"id": str(t.id), "ticket_id": t.ticket_id, "status": t.status} for t in db.scalars(q.order_by(T.created_at.desc()).limit(5))]}


# ----------------------------------------------------------------------------- list, filters, KPIs

def _day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=VN)


def _parse_day(s: str, label: str) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise fail(f"{label} không hợp lệ (cần dạng năm-tháng-ngày).") from None


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def conditions(db: Session, ctx: Ctx, f: dict, *, with_status: bool = True) -> list:
    """SQL conditions of a list filter. Roles without personal access cannot search or filter by personal values."""
    personal = can_see_personal(ctx)
    ws = ctx.workspace_id
    conds: list = [T.workspace_id == ws]
    start, end = _parse_day(f.get("date_from") or "", "Ngày bắt đầu"), _parse_day(f.get("date_to") or "", "Ngày kết thúc")
    if start and end and start > end:
        raise fail("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
    if start and end and (end - start).days > 36525:
        raise fail("Khoảng ngày quá dài.")
    created = created_at_expr()
    if start:
        conds.append(created >= _day_start(start))
    if end:
        conds.append(created < _day_start(end) + timedelta(days=1))  # the end day counts in full (Vietnam time)
    mn, mx = f.get("min_amount"), f.get("max_amount")
    if mn is not None and mx is not None and mn > mx:
        raise fail("Số tiền từ phải nhỏ hơn hoặc bằng số tiền đến.")
    if mn is not None:
        conds.append(T.refund_amount >= mn)
    if mx is not None:
        conds.append(T.refund_amount <= mx)
    for key, col in (("category", T.category_id), ("reason", T.reason_id), ("product", T.product_code), ("assigned", T.assigned_to_name)):
        if f.get(key):
            conds.append(col == f[key])
    if f.get("bank") and personal:
        conds.append(T.bank_name == f["bank"])
    status = f.get("status") or ""
    if with_status and status:
        if status == OPEN_FILTER:
            conds.append(T.status.notin_([PAID, CANCELLED]))
        elif status in STATUSES:
            conds.append(T.status == status)
        else:
            raise fail("Trạng thái hậu mãi không hợp lệ.")
    q = (f.get("search") or "").strip()
    if q:
        pat = _like(q)
        cols = [T.ticket_id, T.order_id, T.product_code, T.product_name, T.assigned_to_name, T.payment_reference]
        if personal:
            cols += [T.customer_name, T.customer_phone, T.bank_name, T.bank_account, T.account_holder, T.notes]
        match = [c.ilike(pat, escape="\\") for c in cols]
        names = [c.config_id for c in _configs(db, ws) if q.lower() in c.name.lower()]
        if names:
            match += [T.category_id.in_(names), T.reason_id.in_(names)]
        conds.append(or_(*match))
    return conds


def kpis(db: Session, conds: list) -> dict:
    is_open = T.status.notin_([PAID, CANCELLED])
    amount = func.coalesce(T.refund_amount, 0)
    r = db.execute(select(
        func.count(), func.count().filter(is_open), func.count().filter(T.status == PAID), func.count().filter(T.status == CANCELLED),
        func.coalesce(func.sum(case((is_open, amount), else_=0)), 0), func.coalesce(func.sum(case((T.status == PAID, amount), else_=0)), 0),
    ).where(*conds)).one()
    return {"total": r[0], "open": r[1], "paid": r[2], "cancelled": r[3], "open_amount": int(r[4]), "paid_amount": int(r[5])}


def _facets(db: Session, ctx: Ctx) -> dict:
    ws, personal = ctx.workspace_id, can_see_personal(ctx)

    def distinct(col) -> list[str]:
        return sorted(v for v in db.scalars(select(col).where(T.workspace_id == ws, col != "").distinct()))

    def choices(kind: str, id_col, name_col) -> list[dict]:
        out = {c.config_id: {"id": c.config_id, "name": c.name, "active": c.active} for c in _configs(db, ws, kind)}
        for cid, name in db.execute(select(id_col, func.max(name_col)).where(T.workspace_id == ws, id_col != "").group_by(id_col)):
            out.setdefault(cid, {"id": cid, "name": name or "Mục cũ", "active": False})  # deleted long ago but still on tickets
        return sorted(out.values(), key=lambda o: (not o["active"], o["name"].lower()))

    return {"categories": choices("category", T.category_id, T.category_name), "reasons": choices("reason", T.reason_id, T.reason_name),
            "products": distinct(T.product_code), "banks": distinct(T.bank_name) if personal else [], "assignees": distinct(T.assigned_to_name),
            "statuses": list(STATUSES)}


def data(db: Session, ctx: Ctx, f: dict, page: int, page_size: int) -> dict:
    base = conditions(db, ctx, f, with_status=False)
    conds = conditions(db, ctx, f)
    total = db.scalar(select(func.count()).select_from(T).where(*conds)) or 0
    rows = db.scalars(select(T).where(*conds).order_by(created_at_expr().desc(), T.ticket_id).offset((page - 1) * page_size).limit(page_size)).all()
    labels, cases = _labels(db, ctx.workspace_id), _case_numbers(db, {t.case_id for t in rows if t.case_id})
    return {"items": [ticket_out(t, ctx, labels, cases) for t in rows], "total": total, "page": page, "page_size": page_size,
            "kpis": kpis(db, base), "filters": _facets(db, ctx), "personal_masked": not can_see_personal(ctx)}


# ----------------------------------------------------------------------------- CSV

CSV_HEAD = ["Mã phiếu", "Ngày tạo", "Mã đơn", "Khách hàng", "Điện thoại", "Mã sản phẩm", "Tên sản phẩm", "Số lượng", "Số tiền hoàn VND", "Phân loại",
            "Lý do", "Trạng thái", "Ngân hàng", "Số tài khoản", "Chủ tài khoản", "Người phụ trách", "Mã giao dịch", "Ghi chú", "Người tạo",
            "Cập nhật lần cuối"]


def csv_cell(value: Any) -> str:
    s = "" if value is None else str(value)
    if re.match(r"^[\s\x00-\x1f]*[=+@-]", s) or re.fullmatch(r"\d{15,}|0\d+", s):
        s = "'" + s  # no spreadsheet formula, and long ids / leading zeros stay text
    return '"' + s.replace('"', '""') + '"'


def _local(v: datetime | None) -> str:
    return v.astimezone(VN).strftime("%Y-%m-%d %H:%M:%S") if v else ""


def export_csv(db: Session, ctx: Ctx, f: dict) -> tuple[str, int]:
    """Every ticket of the filter, full bank details (the caller must be owner / admin / manager)."""
    conds = conditions(db, ctx, f)
    rows = db.scalars(select(T).where(*conds).order_by(created_at_expr().desc(), T.ticket_id)).all()
    labels = _labels(db, ctx.workspace_id)
    lines = [CSV_HEAD] + [[t.ticket_id, _local(created_at_of(t)), t.order_id, t.customer_name, t.customer_phone, t.product_code, t.product_name,
                           t.quantity, t.refund_amount, labels.get(("category", t.category_id)) or t.category_name,
                           labels.get(("reason", t.reason_id)) or t.reason_name, t.status, t.bank_name, t.bank_account, t.account_holder,
                           t.assigned_to_name, t.payment_reference, t.notes, t.created_by_name, _local(t.v25_updated_at)] for t in rows]
    audit(db, ctx, "returns.aftersales.export", "aftersales_tickets", "", {"rows": len(rows), "filters": {k: v for k, v in f.items() if v not in (None, "")}})
    db.commit()
    return "﻿" + "\r\n".join(",".join(csv_cell(c) for c in line) for line in lines), len(rows)
