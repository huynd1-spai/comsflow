"""Refund-only classification (V25 server/refund-classification.mjs, src/refund-classification.mjs).

A refund-only request sends no goods back; a manager decides whether it is a refundable sample or an ordinary refund and why.
The decision replaces the platform's reason in reports (the "effective reason"). Every save is idempotent by ``operation_id`` and
leaves one row in ``ret2_v25_audit`` (source table ``Refund_Classification_History``)."""
from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import returns_v25 as rules
from ..models_returns_v25 import V25Audit
from . import returns as svc
from . import returns_v25_core as core
from . import returns_v25_delivery as delivery

SOURCE_TABLE = "Refund_Classification_History"
UUID_RE = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


def _draft(body: dict) -> dict:
    """The V25 ``draft()``: what the request means (action, code, reason)."""
    group, check, manual = body.get("group") or "", body.get("check_status") or "", body.get("manual_reason") or ""
    if group == "return_refund":
        svc.fail("Yêu cầu chỉ hoàn tiền không đổi thành trả hàng & hoàn tiền: nghĩa vụ trả hàng theo file nguồn, V25 không có thao tác này.")
    if group and group not in rules.GROUPS:
        svc.fail("Chọn phân loại hàng mẫu hoặc lý do hoàn tiền.")
    if check and check not in {o["code"] for o in rules.REFUND_REVIEW_OPTIONS}:
        svc.fail("Chọn trạng thái xác minh Inhouse hợp lệ.")
    if not group and not check:
        svc.fail("Chọn phân loại hàng mẫu hoặc lý do hoàn tiền.")
    if not group:
        option = next(o for o in rules.REFUND_REVIEW_OPTIONS if o["code"] == check)
        return {"action": "review", "code": option["code"], "reason": option["label"], "group": ""}
    if group == "sample":
        return {"action": "sample", "code": "sample", "reason": rules.SAMPLE_MANUAL_REASON, "group": "sample", "check": check}
    if group == "source":
        return {"action": "source", "code": "", "reason": "", "group": "", "check": check}
    option = next((o for o in rules.REFUND_REASON_OPTIONS if o["code"] == manual), None)
    if option is None:
        svc.fail("Chọn lý do hoàn tiền trong danh sách.")
    reason = option["label"]
    if option["code"] == "other":
        custom = body.get("custom_reason")
        if not isinstance(custom, str) or not 3 <= len(custom.strip()) <= 1000:
            svc.fail("Nhập lý do khác từ 3 đến 1.000 ký tự.")
        reason = custom.strip()
    return {"action": "ordinary", "code": option["code"], "reason": reason, "group": "ordinary", "check": check}


def _snapshot(e) -> dict:
    return {"refund_manual_group": e.refund_manual_group, "refund_reason_code": e.refund_reason_code,
            "refund_manual_reason": e.refund_manual_reason, "refund_check_status": e.refund_check_status,
            "refund_revision": e.refund_revision, "refund_operation_id": e.refund_operation_id}


def classify(db: Session, ctx: Ctx, case_id: uuid.UUID, body: dict) -> dict:
    """PUT /v25/cases/{id}/refund-classification."""
    import re
    op = body.get("operation_id") or ""
    if not isinstance(op, str) or not re.fullmatch(UUID_RE, op, re.I):
        svc.fail("Mã lần xác minh không hợp lệ. Mở lại yêu cầu.")
    op = op.lower()
    draft = _draft(body)
    svc.lock_returns(db, ctx.workspace_id)
    c = svc.get_case(db, ctx, case_id, lock=True)
    e = core.ensure_extras(db, c)
    view = delivery.refund_view(c, e)
    if not view["applicable"]:
        raise HTTPException(409, {"message": "Chỉ xác minh phân loại cho yêu cầu chỉ hoàn tiền, không trả hàng. Không đổi nghĩa vụ trả hàng của "
                                             "hồ sơ khác.", "code": "NOT_REFUND_ONLY"})
    request = {"action": draft["action"], "code": draft["code"], "reason": draft["reason"], "check": draft.get("check", "")}
    event_id = "refund-" + op
    prior = db.scalar(select(V25Audit).where(V25Audit.workspace_id == ctx.workspace_id, V25Audit.source_table == SOURCE_TABLE,
                                             V25Audit.event_id == event_id))
    if prior is not None:
        if prior.case_id != c.id or (prior.after or {}).get("request") != request:
            raise HTTPException(409, {"message": "Mã lần xác minh đã dùng cho nội dung khác. Mở lại hồ sơ để tạo lần lưu mới."})
        if e.refund_operation_id != op:
            raise HTTPException(409, {"message": "Phân loại đã được cập nhật sau lần lưu này. Mở lại hồ sơ để xem mới nhất.",
                                      "current": delivery.hub_item(c, e, ctx)})
        return {**delivery.case_detail(db, ctx, c.id), "replayed": True, "operation_id": op}
    if body.get("revision") is None or int(body["revision"]) != (e.refund_revision or 0):
        raise core.conflict("Phân loại đã được người khác cập nhật. Mở lại yêu cầu trước khi lưu.", delivery.hub_item(c, e, ctx))
    before = _snapshot(e)
    if draft["action"] != "review":
        e.refund_manual_group, e.refund_reason_code, e.refund_manual_reason = draft["group"], draft["code"] if draft["group"] else "", \
            draft["reason"] if draft["group"] else ""
        e.refund_check_status = draft.get("check") or ("" if draft["action"] == "source" else draft["code"])
    else:
        e.refund_check_status = draft["code"]
    e.refund_operation_id, e.refund_revision = op, (e.refund_revision or 0) + 1
    e.refund_updated_at, e.refund_updated_by_name = svc.now(), core.actor_name(ctx)
    core.touch(e, ctx)
    db.flush()
    core.add_audit(db, ctx, c, SOURCE_TABLE, draft["action"], before, {"request": request, **_snapshot(e)}, event_id=event_id)  # idempotency key
    svc.log(db, ctx, c, "refund_classification", f"Phân loại chỉ hoàn tiền: {draft['reason'] or 'theo nguồn'}.",
            {"action": draft["action"], "code": draft["code"]}, audit_it=False)
    db.commit()
    return {**delivery.case_detail(db, ctx, c.id), "replayed": False, "operation_id": op}
