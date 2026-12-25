"""SQLAlchemy models of the returns module (owned by the returns agent).

All reshaped tables use the ``ret2_`` prefix (with new constraint / index names, which are schema-global in PostgreSQL) so
that ``create_all`` can add them next to the previous ``return_*`` tables of an existing database. Nothing is altered or
dropped; the old tables simply stay unused. ``return_reasons`` is unchanged and still used.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base
from .models import WorkspaceScoped, _uuid

WORKFLOWS = ("customer_return", "delivery_failed")
CASE_SOURCES = ("manual", "import", "orders")
OBLIGATIONS = ("required", "not_required", "verify")
DISPOSITIONS = ("pending", "restock", "repair", "scrap", "supplier", "claim")
REASON_SIDES = ("customer", "seller", "carrier")
MATCH_STATES = ("unmatched", "matched", "ambiguous", "conflict")


def _pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)


def _user(**kw):
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, **kw)


def _warehouse():
    return mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)


def _time(**kw):
    return mapped_column(DateTime(timezone=True), nullable=True, **kw)


class ReturnCondition(WorkspaceScoped, Base):
    """Tình trạng kiểm hàng: the codes are fixed (reference app); label / restock behaviour are configurable."""
    __tablename__ = "ret2_conditions"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_ret2_condition_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30))
    label: Mapped[str] = mapped_column(String(120))
    restockable: Mapped[bool] = mapped_column(Boolean, default=False)
    default_disposition: Mapped[str] = mapped_column(String(12), default="pending")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)


class ReturnReason(WorkspaceScoped, Base):
    """Lý do hoàn / hủy do kho chọn, theo bên chịu trách nhiệm (khách / shop / đơn vị vận chuyển)."""
    __tablename__ = "return_reasons"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_return_reason_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(160))
    side: Mapped[str] = mapped_column(String(10), default="customer")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)


class ReturnCase(WorkspaceScoped, Base):
    """One return request. Identity = (channel, shop, request id); an order may have several requests and a tracking
    code may appear in several cases (that is "ambiguous" and needs a person)."""
    __tablename__ = "ret2_cases"
    __table_args__ = (
        UniqueConstraint("workspace_id", "order_channel", "shop", "external_id", name="uq_ret2_case_identity"),
        UniqueConstraint("workspace_id", "number", name="uq_ret2_case_number"),
        Index("ix_ret2_case_state", "workspace_id", "primary_state"),
        Index("ix_ret2_case_order", "workspace_id", "order_number"),
        Index("ix_ret2_case_date", "workspace_id", "return_date"),
    )
    id: Mapped[uuid.UUID] = _pk()
    number: Mapped[str] = mapped_column(String(30))
    order_channel: Mapped[str] = mapped_column(String(20), default="")
    shop: Mapped[str] = mapped_column(String(120), default="")
    external_id: Mapped[str] = mapped_column(String(120))
    workflow: Mapped[str] = mapped_column(String(20), default="customer_return")
    order_number: Mapped[str] = mapped_column(String(100), default="")
    carrier: Mapped[str] = mapped_column(String(150), default="")  # derived from the parcels
    warehouse_id: Mapped[int | None] = _warehouse()
    source: Mapped[str] = mapped_column(String(10), default="manual")
    # platform source
    platform_status: Mapped[str] = mapped_column(String(150), default="")
    platform_substatus: Mapped[str] = mapped_column(String(150), default="")
    return_type: Mapped[str] = mapped_column(String(150), default="")
    reason_id: Mapped[int | None] = mapped_column(ForeignKey("return_reasons.id", ondelete="SET NULL"), nullable=True)
    reason_text: Mapped[str] = mapped_column(String(500), default="")  # original reason, verbatim
    reason_group: Mapped[str] = mapped_column(String(20), default="other")
    return_date: Mapped[date] = mapped_column(Date)
    requested_at: Mapped[datetime | None] = _time()
    ordered_at: Mapped[datetime | None] = _time()
    cancelled_at: Mapped[datetime | None] = _time()
    platform_updated_at: Mapped[datetime | None] = _time()
    approved_at: Mapped[datetime | None] = _time()
    obligation: Mapped[str] = mapped_column(String(15), default="verify")
    obligation_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    obligation_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    shipping_state: Mapped[str] = mapped_column(String(30), default="unknown")
    order_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    refund_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    goods_value: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    refund_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    refund_only: Mapped[bool] = mapped_column(Boolean, default=False)
    source_cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    financial_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    source_rows: Mapped[list] = mapped_column(JSONB, default=list)
    source_hash: Mapped[str] = mapped_column(String(64), default="")
    source_inactive: Mapped[bool] = mapped_column(Boolean, default=False)
    last_import_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # internal handling (never overwritten by a source file)
    processing_status: Mapped[str] = mapped_column(String(25), default="pending")
    no_physical_return: Mapped[bool] = mapped_column(Boolean, default=False)
    assigned_to: Mapped[uuid.UUID | None] = _user()
    expected_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    location: Mapped[str] = mapped_column(String(200), default="")
    verification_status: Mapped[str] = mapped_column(String(20), default="pending")
    verification_result: Mapped[str] = mapped_column(Text, default="")
    inspection_status: Mapped[str] = mapped_column(String(20), default="pending")
    inspection_partial: Mapped[bool] = mapped_column(Boolean, default=False)
    inspection_stale: Mapped[bool] = mapped_column(Boolean, default=False)
    inspected_at: Mapped[datetime | None] = _time()
    inspected_by: Mapped[uuid.UUID | None] = _user()
    # derived, recomputed by services.returns.refresh() after every change
    primary_state: Mapped[str] = mapped_column(String(20), default="verify")
    has_receipt: Mapped[bool] = mapped_column(Boolean, default=False)
    data_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    quantity_known: Mapped[bool] = mapped_column(Boolean, default=False)
    received_full: Mapped[bool] = mapped_column(Boolean, default=False)
    goods_problem: Mapped[bool] = mapped_column(Boolean, default=False)
    expected_qty: Mapped[int] = mapped_column(Integer, default=0)
    received_qty: Mapped[int] = mapped_column(Integer, default=0)
    parcel_count: Mapped[int] = mapped_column(Integer, default=0)
    received_parcels: Mapped[int] = mapped_column(Integer, default=0)
    received_at: Mapped[datetime | None] = _time()  # first physical receipt
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    items: Mapped[list["ReturnItem"]] = relationship(back_populates="case", cascade="all, delete-orphan",
                                                     order_by="ReturnItem.position, ReturnItem.id", lazy="selectin")
    parcels: Mapped[list["ReturnParcel"]] = relationship(back_populates="case", cascade="all, delete-orphan",
                                                         order_by="ReturnParcel.tracking_code", lazy="selectin")


class ReturnItem(WorkspaceScoped, Base):
    __tablename__ = "ret2_items"
    __table_args__ = (UniqueConstraint("case_id", "item_key", name="uq_ret2_item_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    item_key: Mapped[str] = mapped_column(String(80))
    sku_id: Mapped[str] = mapped_column(String(100), default="")
    seller_sku: Mapped[str] = mapped_column(String(100), default="")
    product_code: Mapped[str] = mapped_column(String(100))  # code used for stock / cost (seller SKU first)
    name: Mapped[str] = mapped_column(String(500), default="")
    variation: Mapped[str] = mapped_column(String(300), default="")
    color: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[str] = mapped_column(String(100), default="")
    unit_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    qty_expected: Mapped[int] = mapped_column(Integer, default=0)
    qty_received: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = not counted yet
    qty_good: Mapped[int] = mapped_column(Integer, default=0)
    qty_damaged: Mapped[int] = mapped_column(Integer, default=0)
    qty_missing: Mapped[int] = mapped_column(Integer, default=0)
    condition_code: Mapped[str] = mapped_column(String(30), default="")
    disposition: Mapped[str] = mapped_column(String(12), default="pending")
    restocked_qty: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(Text, default="")
    case: Mapped[ReturnCase] = relationship(back_populates="items")


class ReturnParcel(WorkspaceScoped, Base):
    __tablename__ = "ret2_parcels"
    __table_args__ = (UniqueConstraint("case_id", "tracking_code", name="uq_ret2_parcel"),
                      Index("ix_ret2_parcel_code", "workspace_id", "tracking_code"))  # deliberately NOT unique
    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), index=True)
    tracking_code: Mapped[str] = mapped_column(String(80))
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    source_carrier: Mapped[str] = mapped_column(String(150), default="")
    carrier_origin: Mapped[str] = mapped_column(String(10), default="unknown")  # manual|verified|file|prefix|format|unknown
    carrier_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    excluded_manually: Mapped[bool] = mapped_column(Boolean, default=False)
    received_at: Mapped[datetime | None] = _time()
    received_by: Mapped[uuid.UUID | None] = _user()
    case: Mapped[ReturnCase] = relationship(back_populates="parcels")


class ReturnInspection(WorkspaceScoped, Base):
    """One inspection (whole case, or one parcel). Append-only: re-inspecting adds a row."""
    __tablename__ = "ret2_inspections"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), index=True)
    parcel_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_parcels.id", ondelete="SET NULL"), nullable=True)
    user_id: Mapped[uuid.UUID | None] = _user()
    condition: Mapped[str] = mapped_column(String(30))
    items: Mapped[list] = mapped_column(JSONB, default=list)
    item_signature: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())


class ReturnSession(WorkspaceScoped, Base):
    """Phiên bàn giao hàng hoàn: one drop by one courier."""
    __tablename__ = "ret2_sessions"
    id: Mapped[uuid.UUID] = _pk()
    warehouse_id: Mapped[int | None] = _warehouse()
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    courier_name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = _user()
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = _time()
    closed_by: Mapped[uuid.UUID | None] = _user()


class ReturnReceipt(WorkspaceScoped, Base):
    """Sổ nhận thực tế: every parcel physically received, matched to a case or still waiting for a source."""
    __tablename__ = "ret2_receipts"
    __table_args__ = (
        Index("uq_ret2_receipt_code", "workspace_id", "warehouse_id", "tracking_code", unique=True,
              postgresql_where=text("active AND tracking_code <> ''")),
        Index("uq_ret2_receipt_parcel", "parcel_id", unique=True, postgresql_where=text("active AND parcel_id IS NOT NULL")),
        Index("ix_ret2_receipt_state", "workspace_id", "match_state"),
        Index("ix_ret2_receipt_order", "workspace_id", "order_code"),
    )
    id: Mapped[uuid.UUID] = _pk()
    warehouse_id: Mapped[int | None] = _warehouse()
    shop: Mapped[str] = mapped_column(String(120), default="")
    tracking_code: Mapped[str] = mapped_column(String(80), default="")
    order_code: Mapped[str] = mapped_column(String(100), default="")
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    carrier_origin: Mapped[str] = mapped_column(String(10), default="unknown")
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_cases.id", ondelete="SET NULL"), nullable=True, index=True)
    parcel_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_parcels.id", ondelete="SET NULL"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_by: Mapped[uuid.UUID | None] = _user()
    employee_source: Mapped[str] = mapped_column(String(150), default="")
    courier_name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="scan")  # scan | warehouse_file
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    shift_name: Mapped[str] = mapped_column(String(120), default="")
    sku_evidence: Mapped[list] = mapped_column(JSONB, default=list)  # quantity evidence only, never an inspection
    match_state: Mapped[str] = mapped_column(String(10), default="unmatched")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReturnClaim(WorkspaceScoped, Base):
    """Khiếu nại: several per case; requested / approved / actually received money are three different numbers."""
    __tablename__ = "ret2_claims"
    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), index=True)
    parcel_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_parcels.id", ondelete="SET NULL"), nullable=True)
    claim_type: Mapped[str] = mapped_column(String(50), default="other")
    responsible_party: Mapped[str] = mapped_column(String(20), default="carrier")
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    assigned_to: Mapped[uuid.UUID | None] = _user()
    status: Mapped[str] = mapped_column(String(12), default="open")
    reason: Mapped[str] = mapped_column(Text, default="")
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    requested: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approved: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    received: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = _time()
    created_by: Mapped[uuid.UUID | None] = _user()
    version: Mapped[int] = mapped_column(Integer, default=1)


class ReturnEvent(WorkspaceScoped, Base):
    """Append-only history of cases and receipts. ``request_id`` makes a retried request return the first answer."""
    __tablename__ = "ret2_events"
    __table_args__ = (Index("ix_ret2_event_case", "case_id", "id"),
                      Index("uq_ret2_event_request", "workspace_id", "request_id", unique=True,
                            postgresql_where=text("request_id <> ''")))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), nullable=True)
    receipt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_receipts.id", ondelete="SET NULL"), nullable=True, index=True)
    parcel_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    request_id: Mapped[str] = mapped_column(String(64), default="")
    user_id: Mapped[uuid.UUID | None] = _user()
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    action: Mapped[str] = mapped_column(String(40))
    code: Mapped[str] = mapped_column(String(120), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)


class ReturnMedia(WorkspaceScoped, Base):
    __tablename__ = "ret2_media"
    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), nullable=True, index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ret2_sessions.id", ondelete="CASCADE"), nullable=True, index=True)
    filename: Mapped[str] = mapped_column(String(240))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(String(300))  # relative to the upload directory
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReturnImport(WorkspaceScoped, Base):
    __tablename__ = "ret2_imports"
    __table_args__ = (Index("ix_ret2_import_identity", "workspace_id", "identity_hash"),)
    id: Mapped[uuid.UUID] = _pk()
    kind: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(255), default="")
    file_hash: Mapped[str] = mapped_column(String(64))
    identity_hash: Mapped[str] = mapped_column(String(64))
    order_channel: Mapped[str] = mapped_column(String(20), default="")
    shop: Mapped[str] = mapped_column(String(120), default="")
    warehouse_id: Mapped[int | None] = _warehouse()
    rows: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReturnSourceVersion(WorkspaceScoped, Base):
    """The verbatim lines of one case in one imported file, plus what changed."""
    __tablename__ = "ret2_source_versions"
    __table_args__ = (UniqueConstraint("case_id", "import_id", name="uq_ret2_source_version"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_cases.id", ondelete="CASCADE"), index=True)
    import_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ret2_imports.id", ondelete="CASCADE"), index=True)
    rows: Mapped[list] = mapped_column(JSONB, default=list)
    changes: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
