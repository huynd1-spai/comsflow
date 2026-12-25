"""Tables that keep what the team's standalone returns app ("V25", Lark Base) knew and the ERP returns module does not.

Rule of this file: only NEW tables, all ``ret2_*``; no existing table or column is touched. Every table is workspace
scoped. Personal data (customer name, buyer username, phones, bank fields) lives here in plain columns; it is shown only
through ``services.returns_v25_access`` (owner / admin / manager see it, everybody else gets it masked).

Append-only: ``ret2_v25_audit`` and ``ret2_aftersales_history`` (events are never edited). Everything else is mutable and
carries a ``revision`` / ``version`` counter like the rest of the returns module.
V25 actors are free text ("Quốc (ou_...)") with no ERP user behind them, so every ``*_name`` column is text and no column
here points at ``users``.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped, _uuid

DELIVERY_STATUSES = ("Chưa xác minh", "Đang giao hoàn", "Cần xác minh kho vận", "Sàn báo đã trả nhưng ĐVVC chưa trả",
                     "Đã xác minh chưa nhận", "Đang đòi đơn", "Hẹn giao lại", "Đang khiếu nại", "Phát lại hàng thành công",
                     "Đã bồi thường", "Đã đóng đối soát")  # the 11 V25 values (+ "Đã nhận tại kho" for received parcels)
DELIVERY_RECEIVED = "Đã nhận tại kho"


def _time(**kw):
    return mapped_column(DateTime(timezone=True), nullable=True, **kw)


def _text(n: int, **kw):
    return mapped_column(String(n), default="", **kw)


class ReturnCaseExtras(WorkspaceScoped, Base):
    """One row per ``ret2_cases`` row that came from (or was linked to) V25: everything V25 knew about the case."""
    __tablename__ = "ret2_case_extras"
    __table_args__ = (
        Index("ix_ret2_extras_delivery", "workspace_id", "delivery_status"),
        Index("ix_ret2_extras_followup", "workspace_id", "delivery_followup_at"),
        Index("ix_ret2_extras_refund_group", "workspace_id", "refund_manual_group"),
        Index("ix_ret2_extras_redelivery", "workspace_id", "redelivery_confirmed"),
        Index("ix_ret2_extras_customer", "workspace_id", "customer_name"),
    )
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), primary_key=True)
    # --- provenance
    v25_import_keys: Mapped[list] = mapped_column(JSONB, default=list)  # Import_Key of every line (== item), verbatim
    v25_source: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"tables": {name: [record ids]}, "lines": n}
    v25_hash: Mapped[str] = _text(64)  # sha256 of the V25 lines: same hash on a re-import = nothing to do
    v25_category: Mapped[str] = _text(40)  # Category_Type
    v25_import_source: Mapped[str] = _text(120)
    v25_return_sub_type: Mapped[str] = _text(120)
    import_origin_batch: Mapped[str] = _text(64)
    last_batch_id: Mapped[str] = _text(64)
    receipt_batch_id: Mapped[str] = _text(64)
    linked_existing: Mapped[bool] = mapped_column(Boolean, default=False)  # the ERP case existed before the V25 import
    # --- personal data (managers only through the API)
    customer_name: Mapped[str] = _text(250)
    buyer_username: Mapped[str] = _text(150)
    # --- source facts
    package_id: Mapped[str] = _text(120)
    product_code_source: Mapped[str] = _text(60)
    tracking_source: Mapped[str] = _text(200)
    v25_tracking_id: Mapped[str] = _text(80)
    v25_return_tracking_id: Mapped[str] = _text(80)
    logistics_import_group: Mapped[str] = _text(150)
    reporting_date_source: Mapped[str] = _text(40)
    reporting_date_fallback: Mapped[bool] = mapped_column(Boolean, default=False)  # the date is not the platform's own request time
    v25_event_at: Mapped[datetime | None] = _time()  # V25 Created_At: the EVENT date (request / cancel), not a record time
    platform_return_status: Mapped[str] = _text(150)
    source_return_logistics_status: Mapped[str] = _text(200)
    platform_return_reported: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    platform_return_reported_at: Mapped[datetime | None] = _time()
    # --- warehouse side as V25 labelled it
    v25_warehouse_status: Mapped[str] = _text(80)
    v25_processing_stage: Mapped[str] = _text(40)
    receipt_confirmed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    condition_class: Mapped[str] = _text(12)  # intact | rework | damaged | ''
    quality_status: Mapped[str] = _text(80)
    inspection_result: Mapped[str] = _text(40)
    inspection_revision: Mapped[int] = mapped_column(Integer, default=0)
    inspection_photos_count: Mapped[int] = mapped_column(Integer, default=0)  # attachments are NOT in the export: count only
    warehouse_note: Mapped[str] = mapped_column(Text, default="")
    processed_by_name: Mapped[str] = _text(200)
    inspected_by_name: Mapped[str] = _text(200)
    extra_units: Mapped[int] = mapped_column(Integer, default=0)
    missing_units: Mapped[int] = mapped_column(Integer, default=0)
    v25_lines: Mapped[list] = mapped_column(JSONB, default=list)  # per line: units, quality, record id (no personal data)
    # --- delivery block (Đối soát giao hoàn)
    delivery_status: Mapped[str] = _text(60)
    delivery_carrier: Mapped[str] = _text(150)
    delivery_courier_name: Mapped[str] = _text(200)
    delivery_courier_phone: Mapped[str] = _text(60)  # personal
    delivery_branch_name: Mapped[str] = _text(200)
    delivery_branch_phone: Mapped[str] = _text(60)  # personal
    delivery_followup_at: Mapped[datetime | None] = _time()
    delivery_claim_no: Mapped[str] = _text(120)
    delivery_evidence_url: Mapped[str] = mapped_column(Text, default="")
    delivery_note: Mapped[str] = mapped_column(Text, default="")
    delivery_contact_id: Mapped[str] = _text(64)
    delivery_revision: Mapped[int] = mapped_column(Integer, default=0)
    delivery_updated_at: Mapped[datetime | None] = _time()
    delivery_updated_by_name: Mapped[str] = _text(200)
    # --- redelivery block (phát lại thành công cho khách)
    redelivery_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    redelivery_confirmed_at: Mapped[datetime | None] = _time()
    redelivery_confirmed_by_name: Mapped[str] = _text(200)
    redelivery_delivered_at: Mapped[datetime | None] = _time()
    redelivery_source: Mapped[str] = _text(120)
    # --- refund-only classification block
    refund_check_status: Mapped[str] = _text(40)
    refund_manual_group: Mapped[str] = _text(60)
    refund_manual_reason: Mapped[str] = mapped_column(Text, default="")
    refund_reason_code: Mapped[str] = _text(60)
    refund_operation_id: Mapped[str] = _text(80)
    refund_revision: Mapped[int] = mapped_column(Integer, default=0)
    refund_updated_at: Mapped[datetime | None] = _time()
    refund_updated_by_name: Mapped[str] = _text(200)
    # --- everything else V25 stored on the lines, without personal data
    v25_extra: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ReturnDeliveryContact(WorkspaceScoped, Base):
    """Danh bạ nhân viên giao hoàn / bưu cục (V25 Return_Delivery_Contacts). Personal: names and phones."""
    __tablename__ = "ret2_delivery_contacts"
    __table_args__ = (UniqueConstraint("workspace_id", "contact_id", name="uq_ret2_delivery_contact"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    contact_id: Mapped[str] = mapped_column(String(64))  # V25 Contact_ID (a uuid in text form)
    carrier: Mapped[str] = _text(150)
    branch_name: Mapped[str] = _text(200)
    branch_phone: Mapped[str] = _text(60)
    courier_name: Mapped[str] = _text(200)
    courier_phone: Mapped[str] = _text(60)
    contact_note: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_by_name: Mapped[str] = _text(200)
    v25_updated_at: Mapped[datetime | None] = _time()
    v25_record_id: Mapped[str] = _text(40)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReturnDenominator(WorkspaceScoped, Base):
    """Mẫu số cho tỷ lệ hoàn (V25 Reporting_Denominators): orders sold in a scope and period."""
    __tablename__ = "ret2_denominators"
    __table_args__ = (UniqueConstraint("workspace_id", "scope_key", name="uq_ret2_denominator_scope"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    scope_key: Mapped[str] = mapped_column(String(300))
    scope_type: Mapped[str] = _text(60)
    sales_channel: Mapped[str] = _text(40)
    customer_key: Mapped[str] = _text(200)
    start_date: Mapped[str] = _text(10)  # yyyy-mm-dd as V25 wrote it
    end_date: Mapped[str] = _text(10)
    total_orders: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_by_name: Mapped[str] = _text(200)
    v25_updated_at: Mapped[datetime | None] = _time()
    v25_record_id: Mapped[str] = _text(40)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AftersalesTicket(WorkspaceScoped, Base):
    """Phiếu hậu mãi / hoàn tiền (V25 After_Sales_Tickets), kept faithfully including bank fields (personal)."""
    __tablename__ = "ret2_aftersales_tickets"
    __table_args__ = (UniqueConstraint("workspace_id", "ticket_id", name="uq_ret2_aftersales_ticket"),
                      Index("ix_ret2_aftersales_order", "workspace_id", "order_id"),
                      Index("ix_ret2_aftersales_status", "workspace_id", "status"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    ticket_id: Mapped[str] = mapped_column(String(80))
    request_key: Mapped[str] = _text(80)
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_cases.id", ondelete="SET NULL"), nullable=True, index=True)
    order_id: Mapped[str] = _text(100)
    status: Mapped[str] = _text(60)
    category_id: Mapped[str] = _text(64)
    category_name: Mapped[str] = _text(200)
    reason_id: Mapped[str] = _text(64)
    reason_name: Mapped[str] = _text(200)
    product_code: Mapped[str] = _text(100)
    product_name: Mapped[str] = _text(500)
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    refund_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    customer_name: Mapped[str] = _text(250)  # personal
    customer_phone: Mapped[str] = _text(60)  # personal
    bank_name: Mapped[str] = _text(200)  # personal
    bank_account: Mapped[str] = _text(80)  # personal
    account_holder: Mapped[str] = _text(250)  # personal
    payment_reference: Mapped[str] = _text(200)
    notes: Mapped[str] = mapped_column(Text, default="")
    assigned_to_name: Mapped[str] = _text(200)
    created_by_name: Mapped[str] = _text(200)
    updated_by_name: Mapped[str] = _text(200)
    v25_created_at: Mapped[datetime | None] = _time()
    v25_updated_at: Mapped[datetime | None] = _time()
    completed_at: Mapped[datetime | None] = _time()
    revision: Mapped[int] = mapped_column(Integer, default=1)
    v25_record_id: Mapped[str] = _text(40)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AftersalesConfig(WorkspaceScoped, Base):
    """Danh mục hậu mãi: loại yêu cầu (category) và lý do (reason)."""
    __tablename__ = "ret2_aftersales_config"
    __table_args__ = (UniqueConstraint("workspace_id", "config_id", name="uq_ret2_aftersales_config"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    config_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = _text(20)  # category | reason
    name: Mapped[str] = _text(200)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_by_name: Mapped[str] = _text(200)
    v25_updated_at: Mapped[datetime | None] = _time()
    v25_record_id: Mapped[str] = _text(40)


class AftersalesHistory(WorkspaceScoped, Base):
    """Append-only history of a ticket (V25 After_Sales_History). ``before`` / ``after`` hold personal data."""
    __tablename__ = "ret2_aftersales_history"
    __table_args__ = (UniqueConstraint("workspace_id", "event_id", name="uq_ret2_aftersales_event"),
                      Index("ix_ret2_aftersales_hist_ticket", "workspace_id", "ticket_id"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(80))
    ticket_id: Mapped[str] = _text(80)
    action: Mapped[str] = _text(60)
    state: Mapped[str] = _text(30)
    performed_by_name: Mapped[str] = _text(200)
    performed_at: Mapped[datetime | None] = _time()
    before: Mapped[dict | list] = mapped_column(JSONB, default=dict)
    after: Mapped[dict | list] = mapped_column(JSONB, default=dict)
    v25_record_id: Mapped[str] = _text(40)


class V25Audit(WorkspaceScoped, Base):
    """Append-only: the V25 event tables (delivery history, refund classification history, employee history) as rows with
    before / after JSON and, when it can be resolved, the ERP case they are about."""
    __tablename__ = "ret2_v25_audit"
    __table_args__ = (UniqueConstraint("workspace_id", "source_table", "event_id", name="uq_ret2_v25_audit_event"),
                      Index("ix_ret2_v25_audit_case", "case_id", "performed_at"),
                      Index("ix_ret2_v25_audit_type", "workspace_id", "event_type"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_table: Mapped[str] = mapped_column(String(60))  # Return_Delivery_History | Refund_Classification_History | ...
    event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = _text(60)
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_cases.id", ondelete="SET NULL"), nullable=True)
    case_key: Mapped[str] = mapped_column(Text, default="")  # V25 Case_Key (a JSON array in text form)
    subject_key: Mapped[str] = _text(120)  # ticket id / member key when the event is not about a case
    order_id: Mapped[str] = _text(100)
    return_order_id: Mapped[str] = _text(100)
    tracking_id: Mapped[str] = _text(80)
    sales_channel: Mapped[str] = _text(40)
    state: Mapped[str] = _text(30)
    performed_by_name: Mapped[str] = _text(250)
    performed_at: Mapped[datetime | None] = _time()
    before: Mapped[dict | list] = mapped_column(JSONB, default=dict)  # may hold courier phones: managers only
    after: Mapped[dict | list] = mapped_column(JSONB, default=dict)
    v25_record_id: Mapped[str] = _text(40)


class V25Staff(WorkspaceScoped, Base):
    """V25 employee accounts, as a reference list only. No ERP user is created from it."""
    __tablename__ = "ret2_v25_staff"
    __table_args__ = (UniqueConstraint("workspace_id", "member_key", name="uq_ret2_v25_staff"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    member_key: Mapped[str] = mapped_column(String(200))
    open_id: Mapped[str] = _text(100)
    display_name: Mapped[str] = _text(250)
    role: Mapped[str] = _text(30)
    state: Mapped[str] = _text(30)
    tenant_key: Mapped[str] = _text(64)
    department_names: Mapped[str] = mapped_column(Text, default="")
    department_ids: Mapped[list] = mapped_column(JSONB, default=list)
    join_source: Mapped[str] = _text(60)
    notes: Mapped[str] = mapped_column(Text, default="")
    last_login_at: Mapped[datetime | None] = _time()
    v25_created_at: Mapped[datetime | None] = _time()
    v25_updated_at: Mapped[datetime | None] = _time()
    revision: Mapped[int] = mapped_column(Integer, default=1)
    v25_record_id: Mapped[str] = _text(40)


class V25Batch(WorkspaceScoped, Base):
    """V25 Import_Logs: uploaded source files and warehouse shifts ("Mở ca"). Cases refer to them by batch id."""
    __tablename__ = "ret2_v25_batches"
    __table_args__ = (UniqueConstraint("workspace_id", "batch_id", name="uq_ret2_v25_batch"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    batch_id: Mapped[str] = mapped_column(String(100))
    file_name: Mapped[str] = _text(300)
    detected_type: Mapped[str] = _text(30)  # returns | failed | logistics | receiving
    sales_channel: Mapped[str] = _text(40)
    state: Mapped[str] = _text(30)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    new_inserted: Mapped[int] = mapped_column(Integer, default=0)
    updated_rows: Mapped[int] = mapped_column(Integer, default=0)
    data_date_from: Mapped[str] = _text(10)
    data_date_to: Mapped[str] = _text(10)
    data_date_basis: Mapped[str] = _text(40)
    date_coverage_origin: Mapped[str] = _text(40)
    date_coverage: Mapped[dict | list] = mapped_column(JSONB, default=dict)
    checksum: Mapped[str] = _text(100)
    upload_by_name: Mapped[str] = _text(250)
    uploaded_at: Mapped[datetime | None] = _time()
    closed_at: Mapped[datetime | None] = _time()
    v25_record_id: Mapped[str] = _text(40)


class V25Config(WorkspaceScoped, Base):
    """V25 Warehouse_Status_Config: the labels V25 used for warehouse status and quality (reference only)."""
    __tablename__ = "ret2_v25_config"
    __table_args__ = (UniqueConstraint("workspace_id", "kind", "name", name="uq_ret2_v25_config"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(20))  # warehouse | quality
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_received_counted: Mapped[bool] = mapped_column(Boolean, default=False)
    quality_class: Mapped[str] = _text(12)
    badge_color: Mapped[str] = _text(20)
    v25_record_id: Mapped[str] = _text(40)
