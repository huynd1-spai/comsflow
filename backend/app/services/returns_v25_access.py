"""Who may see the personal data that came with the V25 import (customer name, buyer username, phones, bank fields).

Rule: owner / admin / manager see it; every other role (accountant, warehouse, viewer) gets it masked. The serialisers here
are the only way the new V25 tables should be sent to a client; the next work packages add ``extras`` to the case
endpoints through ``extras_dict`` so the rule is applied in one place.
"""
from __future__ import annotations

from typing import Any

from ..core.deps import Ctx
from ..models_returns_v25 import (AftersalesHistory, AftersalesTicket, ReturnCaseExtras, ReturnDeliveryContact, V25Audit)

PERSONAL_ROLES = ("owner", "admin", "manager")
PERSONAL_EXTRAS = ("customer_name", "buyer_username", "delivery_courier_phone", "delivery_branch_phone")
PERSONAL_CONTACT = ("courier_phone", "branch_phone")
PERSONAL_TICKET = ("customer_name", "customer_phone", "bank_name", "bank_account", "account_holder")
PERSONAL_JSON_KEYS = ("Delivery_Courier_Phone", "Delivery_Branch_Phone", "Customer_Name", "Buyer_Username", "Customer_Phone",
                      "Bank_Account", "Bank_Name", "Account_Holder", "courier_phone", "branch_phone", "customer_phone",
                      "bank_account", "bank_name", "account_holder", "customer_name", "buyer_username")
MASK = None  # what a non-manager gets in place of a personal value


def can_see_personal(ctx: Ctx) -> bool:
    return ctx.role in PERSONAL_ROLES


def _iso(v) -> str | None:
    return v.isoformat() if v is not None else None


def _scrub(value: Any) -> Any:
    """Remove personal keys from nested JSON (before / after snapshots of V25 events)."""
    if isinstance(value, dict):
        return {k: (MASK if k in PERSONAL_JSON_KEYS and v not in (None, "") else _scrub(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _flag(d: dict, personal: bool) -> dict:
    d["personal_masked"] = not personal
    return d


def extras_dict(e: ReturnCaseExtras, ctx: Ctx) -> dict:
    personal = can_see_personal(ctx)
    d = {
        "case_id": str(e.case_id), "v25_category": e.v25_category, "v25_import_source": e.v25_import_source,
        "v25_warehouse_status": e.v25_warehouse_status, "v25_processing_stage": e.v25_processing_stage,
        "package_id": e.package_id, "product_code_source": e.product_code_source, "tracking_source": e.tracking_source,
        "logistics_import_group": e.logistics_import_group, "reporting_date_source": e.reporting_date_source,
        "reporting_date_fallback": e.reporting_date_fallback, "v25_event_at": _iso(e.v25_event_at),
        "platform_return_status": e.platform_return_status, "source_return_logistics_status": e.source_return_logistics_status,
        "platform_return_reported": e.platform_return_reported, "platform_return_reported_at": _iso(e.platform_return_reported_at),
        "condition_class": e.condition_class, "quality_status": e.quality_status, "inspection_result": e.inspection_result,
        "inspection_revision": e.inspection_revision, "inspection_photos_count": e.inspection_photos_count,
        "receipt_batch_id": e.receipt_batch_id, "last_batch_id": e.last_batch_id, "import_origin_batch": e.import_origin_batch,
        "warehouse_note": e.warehouse_note, "processed_by_name": e.processed_by_name, "inspected_by_name": e.inspected_by_name,
        "extra_units": e.extra_units, "missing_units": e.missing_units, "linked_existing": e.linked_existing,
        "delivery": {
            "status": e.delivery_status, "carrier": e.delivery_carrier, "courier_name": e.delivery_courier_name,
            "branch_name": e.delivery_branch_name, "followup_at": _iso(e.delivery_followup_at), "claim_no": e.delivery_claim_no,
            "evidence_url": e.delivery_evidence_url, "note": e.delivery_note, "contact_id": e.delivery_contact_id,
            "revision": e.delivery_revision, "updated_at": _iso(e.delivery_updated_at), "updated_by_name": e.delivery_updated_by_name,
            "courier_phone": e.delivery_courier_phone if personal else MASK, "branch_phone": e.delivery_branch_phone if personal else MASK},
        "redelivery": {
            "confirmed": e.redelivery_confirmed, "confirmed_at": _iso(e.redelivery_confirmed_at),
            "confirmed_by_name": e.redelivery_confirmed_by_name, "delivered_at": _iso(e.redelivery_delivered_at),
            "source": e.redelivery_source},
        "refund": {
            "check_status": e.refund_check_status, "manual_group": e.refund_manual_group, "manual_reason": e.refund_manual_reason,
            "reason_code": e.refund_reason_code, "operation_id": e.refund_operation_id, "revision": e.refund_revision,
            "updated_at": _iso(e.refund_updated_at), "updated_by_name": e.refund_updated_by_name},
        "lines": e.v25_lines,
        "customer_name": e.customer_name if personal else MASK, "buyer_username": e.buyer_username if personal else MASK,
    }
    return _flag(d, personal)


def contact_dict(c: ReturnDeliveryContact, ctx: Ctx) -> dict:
    personal = can_see_personal(ctx)
    return _flag({"id": str(c.id), "contact_id": c.contact_id, "carrier": c.carrier, "branch_name": c.branch_name,
                  "courier_name": c.courier_name if personal else MASK, "contact_note": c.contact_note, "active": c.active,
                  "revision": c.revision, "updated_by_name": c.updated_by_name,
                  **{k: (getattr(c, k) if personal else MASK) for k in PERSONAL_CONTACT}}, personal)


def ticket_dict(t: AftersalesTicket, ctx: Ctx) -> dict:
    personal = can_see_personal(ctx)
    d = {"id": str(t.id), "ticket_id": t.ticket_id, "order_id": t.order_id, "case_id": str(t.case_id) if t.case_id else None,
         "status": t.status, "category_name": t.category_name, "reason_name": t.reason_name, "product_code": t.product_code,
         "product_name": t.product_name, "quantity": t.quantity, "refund_amount": t.refund_amount,
         "payment_reference": t.payment_reference, "notes": t.notes if personal else MASK,
         "assigned_to_name": t.assigned_to_name, "created_by_name": t.created_by_name, "revision": t.revision,
         "v25_created_at": _iso(t.v25_created_at), "completed_at": _iso(t.completed_at),
         **{k: (getattr(t, k) if personal else MASK) for k in PERSONAL_TICKET}}
    return _flag(d, personal)


def audit_dict(a: V25Audit | AftersalesHistory, ctx: Ctx) -> dict:
    personal = can_see_personal(ctx)
    d = {"id": a.id, "event_id": a.event_id, "action": getattr(a, "event_type", None) or getattr(a, "action", ""),
         "state": a.state, "performed_by_name": a.performed_by_name, "performed_at": _iso(a.performed_at),
         "case_id": str(a.case_id) if getattr(a, "case_id", None) else None,
         "before": a.before if personal else _scrub(a.before), "after": a.after if personal else _scrub(a.after)}
    return _flag(d, personal)
