"""Delivery hub ("Đối soát giao hoàn"), contact book and redelivery, following V25 (src/delivery-domain.mjs, server/delivery.mjs,
src/redelivery-domain.mjs). Personal data goes out only through ``returns_v25_access``.

One V25 "delivery case" = one ERP case. V25 kept the revision per SKU line; the ERP keeps ``ret2_case_extras.delivery_revision``
per case, which is what the client sends back (``revision``)."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import returns_v25 as rules
from ..engines import wms as wms_eng
from ..engines import wms_carriers
from ..models_returns import ReturnCase, ReturnItem, ReturnParcel
from ..models_returns_v25 import ReturnCaseExtras, ReturnDeliveryContact, V25Audit
from . import returns as svc
from . import returns_receipts as receipts_svc
from . import returns_v25_core as core
from .returns_v25_access import audit_dict, can_see_personal, contact_dict, extras_dict

C, E = ReturnCase, ReturnCaseExtras
MAX_PAGE = 200
FOLLOWUP_FILTERS = ("due", "overdue", "none", "needed")


# ----------------------------------------------------------------------------- payloads

def refund_view(c: ReturnCase, e: ReturnCaseExtras) -> dict:
    """Refund-only classification of one case, V25 style (see engines/returns_v25.py)."""
    refund_only = bool(c.workflow == "customer_return" and (c.refund_only or rules.is_refund_only_type(e.v25_return_sub_type)
                                                              or rules.is_refund_only_type(c.return_type)))
    group, code, reason = e.refund_manual_group or "", e.refund_reason_code or "", e.refund_manual_reason or ""
    valid = rules.manual_is_valid(group, code, reason)
    kind = rules.refund_kind(refund_only=refund_only, manual_group=group, manual_valid=valid, reason=c.reason_text)
    check_code = e.refund_check_status or ("sample" if group == "sample" else code if valid else "")
    return {
        "applicable": refund_only, "kind": kind, "kind_label": rules.GROUP_LABEL[kind],
        "group": {rules.RETURN_WITH_GOODS: "return_refund", rules.REGULAR_REFUND: "refund_only", rules.SAMPLE_REFUND: "sample"}[kind],
        "manual": {"group": group, "reason_code": code, "reason_text": reason, "valid": valid},
        "source_reason": c.reason_text,
        "effective_reason": rules.effective_reason(refund_only=refund_only, manual_group=group, manual_code=code, manual_reason=reason,
                                                   source_reason=c.reason_text),
        "check": rules.check_state(check_code) if refund_only else {"code": "", "checked": False, "label": "—", "status_label": ""},
        "revision": e.refund_revision or 0, "operation_id": e.refund_operation_id or "",
        "updated_at": svc.iso(e.refund_updated_at), "updated_by_name": e.refund_updated_by_name or ""}


def date_view(c: ReturnCase, e: ReturnCaseExtras) -> dict:
    info = rules.event_date_info(workflow=c.workflow, requested_at=c.requested_at, cancelled_at=c.cancelled_at, ordered_at=c.ordered_at,
                                 date_source=e.reporting_date_source or "", logistics_group=e.logistics_import_group or "",
                                 sub_type=e.v25_return_sub_type or "")
    return {**info, "label": rules.DATE_SOURCE_LABEL[info["source"]], "return_date": svc.iso(c.return_date)}


def case_core(c: ReturnCase) -> dict:
    items = [i for i in c.items if i.active]
    return {
        "id": str(c.id), "number": c.number, "order_channel": c.order_channel, "shop": c.shop, "external_id": c.external_id,
        "order_number": c.order_number, "workflow": c.workflow, "workflow_label": svc.WORKFLOW_LABEL.get(c.workflow, c.workflow),
        "carrier": c.carrier, "tracking_codes": [p.tracking_code for p in c.parcels if p.active], "platform_status": c.platform_status,
        "return_type": c.return_type, "reason_text": c.reason_text, "primary_state": c.primary_state,
        "state_label": svc.facts.PRIMARY_STATE_LABEL.get(c.primary_state, c.primary_state), "has_receipt": c.has_receipt,
        "received_at": svc.iso(c.received_at), "parcel_count": c.parcel_count, "received_parcels": c.received_parcels,
        "inspection_status": c.inspection_status, "refund_only": c.refund_only, "no_physical_return": c.no_physical_return,
        "obligation": c.obligation, "source_inactive": c.source_inactive, "version": c.version, "expected_qty": c.expected_qty,
        "items": [{"id": i.id, "product_code": i.product_code, "variation": i.variation, "qty_expected": i.qty_expected} for i in items]}


def hub_item(c: ReturnCase, e: ReturnCaseExtras | None, ctx: Ctx, *, full: bool = False) -> dict:
    e = e or core.blank_extras(c.id, c.workspace_id)
    x = extras_dict(e, ctx)
    if not full:
        x.pop("lines", None)
    return {**case_core(c), "extras": x, "hub": core.hub_flags(c, e), "refund": refund_view(c, e), "report_date": date_view(c, e)}


# ----------------------------------------------------------------------------- listing

def _filters(ctx: Ctx, *, q: str = "", carrier: str = "", channel: str = "", stage: str = "", followup: str = "", include_all: bool = False,
             with_followup: bool = True) -> list:
    where = [C.workspace_id == ctx.workspace_id, ~C.source_inactive]
    if not include_all:
        where.append(core.eligible_sql())
    if carrier:
        where.append(func.coalesce(func.nullif(E.delivery_carrier, ""), C.carrier) == carrier)
    if channel:
        where.append(C.order_channel == channel)
    if stage:
        if stage not in rules.STAGES:
            svc.fail("Giai đoạn không hợp lệ.")
        where.append(core.stage_sql() == stage)
    q = (q or "").strip()
    if q:
        like = f"%{q}%"
        conds = [C.external_id.ilike(like), C.order_number.ilike(like), C.number.ilike(like), E.v25_tracking_id.ilike(like),
                 E.v25_return_tracking_id.ilike(like), exists().where(ReturnParcel.case_id == C.id, ReturnParcel.tracking_code.ilike(like)),
                 exists().where(ReturnItem.case_id == C.id, or_(ReturnItem.product_code.ilike(like), ReturnItem.seller_sku.ilike(like)))]
        if can_see_personal(ctx):  # searching by a name would leak it to a role that may not see it
            conds += [E.customer_name.ilike(like), E.buyer_username.ilike(like)]
        where.append(or_(*conds))
    if followup and with_followup:
        if followup not in FOLLOWUP_FILTERS:
            svc.fail("Bộ lọc hẹn theo dõi không hợp lệ.")
        now = svc.now()
        start, end = core.day_bounds(now)
        where.append(core.needs_followup_sql())
        if followup == "overdue":
            where.append(and_(E.delivery_followup_at.is_not(None), E.delivery_followup_at <= now))
        elif followup == "due":
            where.append(and_(E.delivery_followup_at >= start, E.delivery_followup_at < end))
        elif followup == "none":
            where.append(E.delivery_followup_at.is_(None))
    return where


def _from():
    return select(C, E).outerjoin(E, E.case_id == C.id)


def hub_counts(db: Session, ctx: Ctx, where: list) -> dict:
    """Counts per effective delivery status (all 11 values + received at the warehouse) and the V25 header metrics."""
    status = core.status_sql()
    rows = db.execute(select(status, func.count()).select_from(C).outerjoin(E, E.case_id == C.id).where(*where).group_by(status)).all()
    by_status = {s: 0 for s in (*rules.DELIVERY_STATUSES, rules.RECEIVED_DELIVERY)}
    by_status.update({s: n for s, n in rows})
    now = svc.now()
    follow = core.needs_followup_sql()
    cols = [func.count(), func.count().filter(and_(core.mismatch_sql(), ~core.closed_sql())), func.count().filter(follow),
            func.count().filter(and_(follow, core.unassigned_sql())),
            func.count().filter(and_(follow, E.delivery_followup_at.is_not(None), E.delivery_followup_at <= now)),
            func.count().filter(core.received_sql()), func.count().filter(core.redelivered_sql()),
            func.count().filter(and_(~C.has_receipt, ~core.redelivered_sql(), ~core.no_return_sql()))]
    total, mismatch, followup, unassigned, overdue, received, redelivered, awaiting = db.execute(
        select(*cols).select_from(C).outerjoin(E, E.case_id == C.id).where(*where)).one()
    return {"by_status": by_status, "metrics": {"total": total, "mismatch": mismatch, "followup": followup, "unassigned": unassigned,
                                                 "overdue": overdue, "received": received, "redelivered": redelivered},
            "awaiting_receipt": awaiting}


def list_hub(db: Session, ctx: Ctx, *, delivery_status: str = "", carrier: str = "", q: str = "", followup: str = "", stage: str = "",
             channel: str = "", include_all: bool = False, page: int = 1, page_size: int = 50) -> dict:
    if delivery_status and delivery_status not in (*rules.DELIVERY_STATUSES, rules.RECEIVED_DELIVERY):
        svc.fail("Trạng thái đối soát không hợp lệ.")
    page, page_size = max(1, page), max(1, min(MAX_PAGE, page_size))
    base = _filters(ctx, q=q, carrier=carrier, channel=channel, stage=stage, followup=followup, include_all=include_all)
    where = [*base, core.status_sql() == delivery_status] if delivery_status else base
    # tab counts ignore the status filter, so every tab keeps its number while one is selected
    counts = hub_counts(db, ctx, base)
    total = db.scalar(select(func.count()).select_from(C).outerjoin(E, E.case_id == C.id).where(*where)) or 0
    follow = core.needs_followup_sql()
    order = (follow.desc(), E.delivery_followup_at.asc().nulls_last(), C.return_date.desc(), C.number)
    rows = db.execute(_from().where(*where).order_by(*order).limit(page_size).offset((page - 1) * page_size)).all()
    carriers = [r[0] for r in db.execute(select(func.coalesce(func.nullif(E.delivery_carrier, ""), C.carrier).label("k")).select_from(C)
                                         .outerjoin(E, E.case_id == C.id).where(C.workspace_id == ctx.workspace_id, core.eligible_sql())
                                         .group_by("k").order_by("k")) if r[0]]
    return {"total": total, "page": page, "page_size": page_size, "items": [hub_item(c, e, ctx) for c, e in rows],
            "counts": counts["by_status"], "metrics": counts["metrics"], "awaiting_receipt": counts["awaiting_receipt"],
            "carriers": carriers, "statuses": list(rules.DELIVERY_STATUSES), "stages": [{"value": k, "label": v} for k, v in rules.STAGE_LABEL.items()],
            "personal_masked": not can_see_personal(ctx)}


def case_detail(db: Session, ctx: Ctx, case_id: uuid.UUID) -> dict:
    c = svc.get_case(db, ctx, case_id)
    e = core.get_extras(db, c)
    audit = list(db.scalars(select(V25Audit).where(V25Audit.case_id == c.id).order_by(V25Audit.performed_at.desc().nulls_last(), V25Audit.id.desc())
                            .limit(300)))
    item = hub_item(c, e, ctx, full=True)
    return {**item, "case": {"id": str(c.id), "number": c.number, "state": c.primary_state, "state_label": item["state_label"],
                             "version": c.version},
            "audit": [audit_dict(a, ctx) for a in audit], "personal_masked": not can_see_personal(ctx)}


# ----------------------------------------------------------------------------- contacts

def contact_list(db: Session, ctx: Ctx, *, active: bool | None = None, carrier: str = "", q: str = "") -> list[dict]:
    where = [ReturnDeliveryContact.workspace_id == ctx.workspace_id]
    if active is not None:
        where.append(ReturnDeliveryContact.active == active)
    if carrier:
        where.append(ReturnDeliveryContact.carrier == carrier)
    if q.strip():
        like = f"%{q.strip()}%"
        where.append(or_(ReturnDeliveryContact.carrier.ilike(like), ReturnDeliveryContact.branch_name.ilike(like),
                         *([ReturnDeliveryContact.courier_name.ilike(like), ReturnDeliveryContact.courier_phone.ilike(like)]
                           if can_see_personal(ctx) else [])))
    rows = db.scalars(select(ReturnDeliveryContact).where(*where).order_by(ReturnDeliveryContact.carrier, ReturnDeliveryContact.branch_name,
                                                                          ReturnDeliveryContact.created_at).limit(2000))
    return [contact_dict(r, ctx) for r in rows]


def _contact_values(body: dict) -> dict:
    try:
        v = {"carrier": rules.text(body.get("carrier"), "ĐVVC", 100), "courier_name": rules.text(body.get("courier_name"), "Nhân viên giao hoàn"),
             "courier_phone": rules.phone(body.get("courier_phone"), "SĐT nhân viên"), "branch_name": rules.text(body.get("branch_name"), "Bưu cục"),
             "branch_phone": rules.phone(body.get("branch_phone"), "SĐT bưu cục"),
             "contact_note": rules.text(body.get("contact_note"), "Ghi chú liên hệ", 2000)}
    except rules.RuleError as e:
        raise core.http_error(e) from e
    if not v["carrier"] or not v["courier_name"]:
        svc.fail("Điền đơn vị vận chuyển và tên nhân viên giao hoàn. Bưu cục có thể bổ sung sau khi xác minh.")
    return v


def _key(v: Any) -> str:
    g = (lambda k: v[k] if isinstance(v, dict) else getattr(v, k))  # noqa: E731
    return rules.contact_key(g("carrier"), g("courier_name"), g("branch_name"), g("courier_phone"))


def _duplicate(db: Session, ws: uuid.UUID, values: dict, ignore: uuid.UUID | None = None) -> ReturnDeliveryContact | None:
    key = _key(values)
    for r in db.scalars(select(ReturnDeliveryContact).where(ReturnDeliveryContact.workspace_id == ws,
                                                            func.lower(ReturnDeliveryContact.carrier) == values["carrier"].lower())):
        if r.id != ignore and _key(r) == key:
            return r
    return None


def contact_create(db: Session, ctx: Ctx, body: dict) -> dict:
    v = _contact_values(body)
    svc.lock_returns(db, ctx.workspace_id)
    if _duplicate(db, ctx.workspace_id, v):
        raise HTTPException(409, {"message": "Liên hệ này đã có trong danh bạ."})
    r = ReturnDeliveryContact(workspace_id=ctx.workspace_id, contact_id=str(uuid.uuid4()), **v, active=body.get("active") is not False,
                              revision=1, updated_by_name=core.actor_name(ctx), v25_updated_at=svc.now())
    db.add(r)
    db.flush()
    core.add_audit(db, ctx, None, "Return_Delivery_Contacts", "contact_create", {}, {"contact_id": r.contact_id, **v, "active": r.active},
                   subject_key=r.contact_id)
    db.commit()
    return contact_dict(r, ctx)


def _get_contact(db: Session, ctx: Ctx, ident: str) -> ReturnDeliveryContact:
    r = None
    try:
        r = db.get(ReturnDeliveryContact, uuid.UUID(ident))
    except ValueError:
        pass
    if r is None:
        r = db.scalar(select(ReturnDeliveryContact).where(ReturnDeliveryContact.workspace_id == ctx.workspace_id,
                                                          ReturnDeliveryContact.contact_id == ident))
    if r is None or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Liên hệ không còn tồn tại. Tải lại danh bạ.")
    return r


def contact_update(db: Session, ctx: Ctx, ident: str, body: dict) -> dict:
    svc.lock_returns(db, ctx.workspace_id)
    r = _get_contact(db, ctx, ident)
    if body.get("revision") is None or int(body["revision"]) != r.revision:
        raise HTTPException(409, {"message": "Liên hệ đã được người khác cập nhật. Mở lại danh bạ.", "current": contact_dict(r, ctx)})
    merged = {k: body.get(k) if k in body else getattr(r, k) for k in ("carrier", "courier_name", "courier_phone", "branch_name", "branch_phone",
                                                                       "contact_note")}
    v = _contact_values(merged)
    if _duplicate(db, ctx.workspace_id, v, ignore=r.id):
        raise HTTPException(409, {"message": "Liên hệ này đã có trong danh bạ."})
    before = {k: getattr(r, k) for k in (*v, "active")}
    for k, val in v.items():
        setattr(r, k, val)
    if body.get("active") is not None:
        r.active = bool(body["active"])
    r.revision, r.updated_by_name, r.v25_updated_at = r.revision + 1, core.actor_name(ctx), svc.now()
    core.add_audit(db, ctx, None, "Return_Delivery_Contacts", "contact_update", before, {**v, "active": r.active}, subject_key=r.contact_id)
    db.commit()
    return contact_dict(r, ctx)


# ----------------------------------------------------------------------------- delivery update

_ASSIGN = ("carrier", "courier_name", "courier_phone", "branch_name", "branch_phone")


def _snapshot(e: ReturnCaseExtras) -> dict:
    return {"delivery_status": e.delivery_status, "platform_return_reported": e.platform_return_reported,
            "platform_return_reported_at": svc.iso(e.platform_return_reported_at), "delivery_contact_id": e.delivery_contact_id,
            "Delivery_Carrier": e.delivery_carrier, "Delivery_Courier_Name": e.delivery_courier_name,
            "Delivery_Courier_Phone": e.delivery_courier_phone, "Delivery_Branch_Name": e.delivery_branch_name,
            "Delivery_Branch_Phone": e.delivery_branch_phone, "delivery_followup_at": svc.iso(e.delivery_followup_at),
            "delivery_claim_no": e.delivery_claim_no, "delivery_evidence_url": e.delivery_evidence_url, "delivery_note": e.delivery_note,
            "delivery_revision": e.delivery_revision, "v25_return_tracking_id": e.v25_return_tracking_id,
            "redelivery_confirmed": e.redelivery_confirmed, "redelivery_confirmed_at": svc.iso(e.redelivery_confirmed_at),
            "redelivery_confirmed_by_name": e.redelivery_confirmed_by_name, "redelivery_source": e.redelivery_source,
            "redelivery_delivered_at": svc.iso(e.redelivery_delivered_at)}


def _resolve_contact(db: Session, ctx: Ctx, e: ReturnCaseExtras, body: dict, fields: set[str]) -> dict | None:
    """The assignment (contact id + the copied carrier / courier / branch values), or None to leave it unchanged.

    V25: the case copies the contact's values when it is linked to a different contact or ``refresh_contact`` is true, so a
    later edit of the directory never rewrites an old case silently. An empty ``contact_id`` clears the assignment. The
    ERP also accepts the values themselves (carrier, courier, branch, phones): the contact book entry with the same key
    (carrier|courier|branch|phone) is linked, or created when it does not exist."""
    ws = ctx.workspace_id
    has_values = any(body.get(k) not in (None, "") for k in _ASSIGN)
    if "contact_id" in fields and not body.get("contact_id") and not has_values:
        return {"contact_id": "", "carrier": "", "courier_name": "", "courier_phone": "", "branch_name": "", "branch_phone": ""}
    contact = None
    if body.get("contact_id"):
        contact = db.scalar(select(ReturnDeliveryContact).where(ReturnDeliveryContact.workspace_id == ws,
                                                                ReturnDeliveryContact.contact_id == str(body["contact_id"])))
        if contact is None or (not contact.active and e.delivery_contact_id != contact.contact_id):
            raise HTTPException(409, {"message": "Liên hệ không tồn tại hoặc đã ngừng dùng. Chọn lại nhân viên giao hoàn."})
    elif has_values:
        values = _contact_values({**{k: body.get(k) for k in _ASSIGN}, "contact_note": ""})
        contact = _duplicate(db, ws, values)
        if contact is None:
            contact = ReturnDeliveryContact(workspace_id=ws, contact_id=str(uuid.uuid4()), **values, active=True, revision=1,
                                            updated_by_name=core.actor_name(ctx), v25_updated_at=svc.now())
            db.add(contact)
            db.flush()
            core.add_audit(db, ctx, None, "Return_Delivery_Contacts", "contact_create", {}, {"contact_id": contact.contact_id, **values},
                           subject_key=contact.contact_id)
        elif not contact.active and e.delivery_contact_id != contact.contact_id:
            raise HTTPException(409, {"message": "Liên hệ này đã ngừng dùng. Bật lại trong danh bạ hoặc chọn người khác."})
    if contact is None:
        return None
    refresh = e.delivery_contact_id != contact.contact_id or bool(body.get("refresh_contact"))
    if not refresh:
        return None
    return {"contact_id": contact.contact_id, "carrier": contact.carrier, "courier_name": contact.courier_name,
            "courier_phone": contact.courier_phone or "", "branch_name": contact.branch_name or "", "branch_phone": contact.branch_phone or ""}


def update_delivery(db: Session, ctx: Ctx, case_id: uuid.UUID, body: dict, fields: set[str]) -> dict:
    """PUT /v25/cases/{id}/delivery (V25 server/delivery.mjs, one case = one ERP case)."""
    svc.lock_returns(db, ctx.workspace_id)
    c = svc.get_case(db, ctx, case_id, lock=True)
    e = core.ensure_extras(db, c)
    try:
        return _update_delivery(db, ctx, c, e, body, fields)
    except rules.RuleError as err:
        db.rollback()
        raise core.http_error(err) from err


def _update_delivery(db: Session, ctx: Ctx, c: ReturnCase, e: ReturnCaseExtras, body: dict, fields: set[str]) -> dict:
    now = svc.now()
    if body.get("revision") is None or int(body["revision"]) != (e.delivery_revision or 0):
        raise core.conflict("Hồ sơ đã thay đổi. Tải lại để tránh ghi đè kết quả của nhân viên khác.", hub_item(c, e, ctx))
    flags = core.hub_flags(c, e, now)
    redeliv_marked = bool(e.redelivery_confirmed or e.delivery_status == rules.REDELIVERED)
    if core.no_return(c) and not redeliv_marked and not c.has_receipt:
        raise rules.RuleError("Hồ sơ không có nghĩa vụ nhận kiện hoàn. Không đưa vào danh sách đòi đơn.")
    status = rules.text(body.get("status"), "Trạng thái đối soát", 100)
    confirming = status == rules.REDELIVERED
    had = bool(e.redelivery_confirmed)
    reopening = had and not confirming
    if confirming:
        if c.workflow != "delivery_failed" or c.refund_only or core.is_rejected(c):
            raise rules.RuleError("Chỉ đơn hủy/bom hoặc giao thất bại mới được xác nhận phát lại thành công cho khách.", 422, "REDELIVERY_NOT_ALLOWED")
        if core.has_warehouse_receipt(c, e):
            raise rules.RuleError("Hồ sơ đã có lần nhận hoặc kiểm tại kho. Chủ ứng dụng cần sửa nhận kho nhầm trước khi xác nhận khách đã "
                                  "nhận hàng phát lại.", 409, "REDELIVERY_WAREHOUSE_CONFLICT")
        if body.get("redelivery_confirmed") is not True:
            raise rules.RuleError("Xác nhận rõ khách đã nhận hàng trong lần phát lại, không phải hàng đã trả về shop.", 422,
                                  "REDELIVERY_CONFIRM_REQUIRED")
    options = flags["status_options"]
    if status not in options:
        raise rules.RuleError("Kiện đã có lần nhận thực tế. Giữ trạng thái Đã nhận tại kho." if flags["received"]
                              else "Chọn trạng thái đối soát hợp lệ. Chỉ luồng nhận kiện mới xác nhận hàng đã về.")
    reported = body.get("reported")
    if reported is not None and not isinstance(reported, bool):
        raise rules.RuleError("Xác nhận thông tin sàn/ĐVVC báo đã giao hoàn.")
    if status == rules.PLATFORM_UNRECEIVED:
        if reported is False:
            raise rules.RuleError("Đánh dấu thông tin sàn/ĐVVC báo đã giao hoàn trước khi lưu trạng thái này.")
        reported = True
    if reported is None:
        reported = e.platform_return_reported
    note = rules.text(body.get("note"), "Ghi chú đối soát", 5000)
    if (status == "Đã xác minh chưa nhận" or status in rules.TERMINAL_DELIVERY) and not note:
        raise rules.RuleError("Ghi rõ căn cứ xác minh hoặc kết quả xử lý trước khi lưu trạng thái này.")
    if reopening and (body.get("reopen_redelivery") is not True or not note):
        raise rules.RuleError("Xác nhận mở lại theo dõi và ghi lý do thay đổi kết quả phát lại thành công.", 422, "REDELIVERY_REOPEN_REQUIRED")
    if body.get("redelivery_date_changed") is not None and not isinstance(body["redelivery_date_changed"], bool):
        raise rules.RuleError("Lựa chọn cập nhật ngày khách nhận hàng không hợp lệ.")
    delivered_at = None
    if confirming and body.get("redelivery_delivered_at") not in (None, ""):
        delivered_at = rules.parse_instant(body["redelivery_delivered_at"], "Ngày khách nhận hàng phát lại")
        if delivered_at > now:
            raise rules.RuleError("Ngày khách nhận hàng phát lại không được ở tương lai.")
    evidence = rules.https_url(body.get("evidence_url"))
    followup = rules.parse_instant(body.get("followup_at"), "Hẹn theo dõi")
    reported_at = rules.parse_instant(body.get("reported_at"), "Ngày sàn báo trả") if reported else None
    claim_no = rules.text(body.get("claim_no"), "Mã khiếu nại", 120)
    return_tracking = wms_eng.normalize_code(body.get("return_tracking") or "") if body.get("return_tracking") else ""
    if return_tracking and wms_eng.valid_code(return_tracking):
        raise rules.RuleError(wms_eng.INVALID_CODE_MESSAGE)
    assignment = _resolve_contact(db, ctx, e, body, fields)

    before = _snapshot(e)
    if assignment is not None:
        e.delivery_contact_id, e.delivery_carrier = assignment["contact_id"], assignment["carrier"]
        e.delivery_courier_name, e.delivery_courier_phone = assignment["courier_name"], assignment["courier_phone"]
        e.delivery_branch_name, e.delivery_branch_phone = assignment["branch_name"], assignment["branch_phone"]
    e.delivery_status, e.platform_return_reported = status, reported
    e.platform_return_reported_at = reported_at
    e.delivery_followup_at, e.delivery_note, e.delivery_evidence_url, e.delivery_claim_no = followup, note, evidence, claim_no
    if return_tracking:
        e.v25_return_tracking_id = return_tracking[:80]
    if confirming:
        if not had:
            e.redelivery_confirmed, e.redelivery_confirmed_at, e.redelivery_confirmed_by_name = True, now, core.actor_name(ctx)
            e.redelivery_source, e.redelivery_delivered_at = rules.MANUAL_REDELIVERY_SOURCE, delivered_at
        elif body.get("redelivery_date_changed") is True:
            e.redelivery_delivered_at = delivered_at
    elif reopening:
        e.redelivery_confirmed, e.redelivery_confirmed_at, e.redelivery_confirmed_by_name = False, None, ""
        e.redelivery_source, e.redelivery_delivered_at = rules.MANUAL_REDELIVERY_SOURCE, None
    e.delivery_revision = (e.delivery_revision or 0) + 1
    e.delivery_updated_at, e.delivery_updated_by_name = now, core.actor_name(ctx)
    core.touch(e, ctx)
    event_type = "redelivery_confirmed" if confirming and not had else "redelivery_reopened" if reopening else "delivery_update"
    c_changed = _apply_redelivery_effect(db, c, e, confirming and not had, reopening)
    if return_tracking:
        c_changed |= _add_return_parcel(db, ctx, c, return_tracking)
    db.flush()
    core.add_audit(db, ctx, c, "Return_Delivery_History", event_type, before, _snapshot(e))
    svc.log(db, ctx, c, event_type, {"delivery_update": f"Cập nhật đối soát giao hoàn: {status}.",
                                     "redelivery_confirmed": "Xác nhận phát lại hàng thành công cho khách (không nhận hoàn kho).",
                                     "redelivery_reopened": "Mở lại theo dõi: kết quả phát lại thành công bị rút."}[event_type],
            {"status": status, "note": note[:500]}, audit_it=False)
    if c_changed:
        svc.bump(c)
        svc.refresh(db, c)
    db.commit()
    return case_detail(db, ctx, c.id)


def _apply_redelivery_effect(db: Session, c: ReturnCase, e: ReturnCaseExtras, confirmed: bool, reopened: bool) -> bool:
    """A redelivered case needs no physical return (WP1 does the same on import); reopening undoes only what the confirmation set."""
    extra = dict(e.v25_extra or {})
    if confirmed and not c.no_physical_return:
        c.no_physical_return = True
        extra["redelivery_set_no_return"] = True
        e.v25_extra = extra
        return True
    if reopened and extra.pop("redelivery_set_no_return", False):
        c.no_physical_return = False
        e.v25_extra = extra
        return True
    return False


def _add_return_parcel(db: Session, ctx: Ctx, c: ReturnCase, code: str) -> bool:
    """The return tracking code entered by the delivery follow-up becomes a parcel, so the warehouse scan can find it."""
    if any(p.tracking_code == code for p in c.parcels):
        return False
    catalog = svc.carriers_catalog(db, ctx.workspace_id)
    identity = wms_carriers.identify(code, catalog)
    c.parcels.append(ReturnParcel(id=uuid.uuid4(), workspace_id=ctx.workspace_id, tracking_code=code, carrier_id=identity["carrier_id"],
                                  carrier_name=identity["carrier_name"], source_carrier="", carrier_origin=identity["origin"],
                                  carrier_conflict=False, active=True, excluded_manually=False))
    db.flush()
    svc.refresh_sharing(db, ctx.workspace_id, [code], [c.id])
    receipts_svc.reconcile_receipts(db, ctx, codes=[code], orders=[])
    return True


def redelivery_action(db: Session, ctx: Ctx, case_id: uuid.UUID, body: dict) -> dict:
    """POST /v25/cases/{id}/redelivery {action: confirm | reopen, delivered_at, note}: the same V25 rules as the delivery update,
    with the revision taken from the case."""
    c = svc.get_case(db, ctx, case_id)
    e = core.get_extras(db, c)
    revision = body.get("revision", e.delivery_revision if e else 0)
    action = body.get("action")
    if action not in ("confirm", "reopen"):
        svc.fail("Chọn hành động confirm hoặc reopen.")
    if action == "confirm":
        payload = {"revision": revision, "status": rules.REDELIVERED, "note": body.get("note", ""), "redelivery_confirmed": True,
                   "redelivery_delivered_at": body.get("delivered_at"), "redelivery_date_changed": body.get("date_changed"),
                   "reported": e.platform_return_reported if e else None, "evidence_url": e.delivery_evidence_url if e else "",
                   "claim_no": e.delivery_claim_no if e else "", "followup_at": svc.iso(e.delivery_followup_at) if e else None}
        if e and e.redelivery_confirmed:
            payload["note"] = payload["note"] or e.delivery_note
    else:
        if not e or not e.redelivery_confirmed:
            raise HTTPException(409, {"message": "Hồ sơ chưa được xác nhận phát lại thành công; không có gì để mở lại.", "code": "REDELIVERY_NOT_CONFIRMED"})
        payload = {"revision": revision, "status": body.get("status") or "Cần xác minh kho vận", "note": body.get("note", ""),
                   "reopen_redelivery": True, "reported": e.platform_return_reported, "evidence_url": e.delivery_evidence_url,
                   "claim_no": e.delivery_claim_no, "followup_at": svc.iso(e.delivery_followup_at)}
    if action == "reopen" and payload["status"] == rules.REDELIVERED:
        svc.fail("Mở lại theo dõi cần một trạng thái đối soát khác “Phát lại hàng thành công”.")
    return update_delivery(db, ctx, case_id, payload, set(payload))
