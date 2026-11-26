"""SQLAlchemy models of the wms module (owned by the wms agent).

All reshaped tables use the ``wms2_`` prefix (with new constraint / index names, which are schema-global in PostgreSQL) so
that ``create_all`` can add them next to the previous ``wms_*`` tables of an existing database. Nothing is altered or
dropped; the old tables simply stay unused. Staff, shift templates and the schedule are unchanged and still used.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, Time,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped, _uuid

SHIPMENT_STATUSES = ("created", "scanned", "handed_over", "cancelled")
HOLDS = ("", "blocked", "review")
HANDOVER_STATUSES = ("open", "confirmed", "cancelled")


def _pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)


def _fk(target: str, **kw):
    return mapped_column(ForeignKey(target, ondelete="SET NULL"), nullable=True, **kw)


def _stamp(**kw):
    return mapped_column(DateTime(timezone=True), server_default=func.now(), **kw)


class Shipment(WorkspaceScoped, Base):
    """A parcel / tracking code. created (waiting) -> scanned (left the warehouse) -> handed_over, or cancelled.
    ``hold`` marks a parcel that is blocked or needs checking. "Waiting for hand-over" = scanned + handover_id."""
    __tablename__ = "wms2_shipments"
    __table_args__ = (UniqueConstraint("workspace_id", "tracking_code", name="uq_wms2_shipment_code"),
                      Index("ix_wms2_shipment_status", "workspace_id", "status"),
                      Index("ix_wms2_shipment_order", "workspace_id", "order_ref"),
                      Index("ix_wms2_shipment_due", "workspace_id", "ship_date"),
                      Index("ix_wms2_shipment_handover", "handover_id"))
    id: Mapped[uuid.UUID] = _pk()
    tracking_code: Mapped[str] = mapped_column(String(80))  # normalised: trimmed, upper-case, no whitespace
    carrier_id: Mapped[uuid.UUID | None] = _fk("partners.id")
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    order_channel: Mapped[str] = mapped_column(String(20), default="")  # tiktok|shopee|retail|wholesale|internal|...|""
    shop: Mapped[str] = mapped_column(String(120), default="")
    order_ref: Mapped[str] = mapped_column(String(120), default="")  # marketplace order id, or id of a native order
    order_number: Mapped[str] = mapped_column(String(120), default="")  # human order number
    warehouse_id: Mapped[int | None] = _fk("warehouses.id")
    status: Mapped[str] = mapped_column(String(12), default="created")
    hold: Mapped[str] = mapped_column(String(10), default="")
    hold_reason: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(10), default="manual")  # manual | import | pdf | file
    ship_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # "Ngày cần xuất"
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scanned_by: Mapped[uuid.UUID | None] = _fk("users.id")
    scanned_staff_id: Mapped[uuid.UUID | None] = _fk("wms_staff.id")
    scanned_shift_id: Mapped[uuid.UUID | None] = _fk("wms_shifts.id")
    handover_id: Mapped[uuid.UUID | None] = _fk("wms2_handovers.id")
    handed_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    handed_over_by: Mapped[uuid.UUID | None] = _fk("users.id")
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp(onupdate=func.now())


class OrderItem(WorkspaceScoped, Base):
    """Products of an order (snapshot from the full order file); shared by all parcels of that order."""
    __tablename__ = "wms2_order_items"
    __table_args__ = (Index("ix_wms2_item_order", "workspace_id", "order_ref"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_channel: Mapped[str] = mapped_column(String(20), default="")
    shop: Mapped[str] = mapped_column(String(120), default="")
    order_ref: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(300), default="")
    color: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[str] = mapped_column(String(100), default="")
    quantity: Mapped[int] = mapped_column(Integer)


class ScanLog(WorkspaceScoped, Base):
    """Every outbound scan attempt. Append-only: a later match of a "pending" scan is a separate reconciliation row.
    ``request_id`` makes a retried request return the first answer."""
    __tablename__ = "wms2_scan_logs"
    __table_args__ = (Index("ix_wms2_scan_at", "workspace_id", "at"),
                      Index("ix_wms2_scan_code", "workspace_id", "code"),
                      Index("uq_wms2_scan_request", "workspace_id", "request_id", unique=True, postgresql_where=text("request_id <> ''")),
                      Index("uq_wms2_scan_success", "shipment_id", unique=True, postgresql_where=text("result = 'ok'")))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), default="")
    request_payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    response: Mapped[dict] = mapped_column(JSONB, default=dict)
    code: Mapped[str] = mapped_column(String(120))
    result: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(8), default="manual")  # hid | camera | manual
    shipment_id: Mapped[uuid.UUID | None] = _fk("wms2_shipments.id", index=True)
    user_id: Mapped[uuid.UUID | None] = _fk("users.id")
    staff_id: Mapped[uuid.UUID | None] = _fk("wms_staff.id")
    shift_id: Mapped[uuid.UUID | None] = _fk("wms_shifts.id")
    warehouse_id: Mapped[int | None] = _fk("warehouses.id")
    message: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[datetime] = _stamp()


class ScanReconciliation(WorkspaceScoped, Base):
    """A "pending" scan matched later by a source: ok (first one) or duplicate. The original scan is not modified."""
    __tablename__ = "wms2_scan_reconciliations"
    __table_args__ = (Index("uq_wms2_reconciled_success", "shipment_id", unique=True, postgresql_where=text("result = 'ok'")),)
    scan_id: Mapped[int] = mapped_column(ForeignKey("wms2_scan_logs.id", ondelete="CASCADE"), primary_key=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms2_shipments.id", ondelete="CASCADE"), index=True)
    result: Mapped[str] = mapped_column(String(10))
    reconciled_by: Mapped[uuid.UUID | None] = _fk("users.id")
    at: Mapped[datetime] = _stamp()


class ScanException(WorkspaceScoped, Base):
    """Hàng đợi ngoại lệ. Closing one records the outcome of a check; it never ships or hands over anything."""
    __tablename__ = "wms2_exceptions"
    __table_args__ = (Index("ix_wms2_exception_status", "workspace_id", "status"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scan_id: Mapped[int] = mapped_column(ForeignKey("wms2_scan_logs.id", ondelete="CASCADE"), index=True)
    shipment_id: Mapped[uuid.UUID | None] = _fk("wms2_shipments.id")
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | resolved
    reason: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[uuid.UUID | None] = _fk("users.id")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _stamp()


class Handover(WorkspaceScoped, Base):
    """Bàn giao vận chuyển: a batch of scanned parcels given to a carrier. open -> confirmed (immutable) | cancelled."""
    __tablename__ = "wms2_handovers"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_wms2_handover_number"),
                      Index("ix_wms2_handover_status", "workspace_id", "status"))
    id: Mapped[uuid.UUID] = _pk()
    number: Mapped[str] = mapped_column(String(30))  # BG-YYYYMMDD-###
    carrier_id: Mapped[uuid.UUID | None] = _fk("partners.id")
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    warehouse_id: Mapped[int | None] = _fk("warehouses.id")
    status: Mapped[str] = mapped_column(String(10), default="open")
    expected_count: Mapped[int] = mapped_column(Integer, default=0)
    carrier_count: Mapped[int | None] = mapped_column(Integer, nullable=True)  # optional carrier-side count
    discrepancy: Mapped[int | None] = mapped_column(Integer, nullable=True)  # carrier_count - expected_count
    note: Mapped[str] = mapped_column(Text, default="")
    confirm_note: Mapped[str] = mapped_column(Text, default="")
    cancel_reason: Mapped[str] = mapped_column(Text, default="")
    confirmed_by: Mapped[uuid.UUID | None] = _fk("users.id")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp(onupdate=func.now())


class HandoverItem(WorkspaceScoped, Base):
    """Membership history of a hand-over: kept after a parcel is removed or the sheet is cancelled."""
    __tablename__ = "wms2_handover_items"
    __table_args__ = (Index("uq_wms2_active_handover", "shipment_id", unique=True, postgresql_where=text("released_at IS NULL")),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    handover_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms2_handovers.id", ondelete="CASCADE"), index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms2_shipments.id", ondelete="CASCADE"))
    added_at: Mapped[datetime] = _stamp()
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Manifest(WorkspaceScoped, Base):
    """One saved label PDF: the expected parcel list of that file. Archiving hides the source only."""
    __tablename__ = "wms2_manifests"
    __table_args__ = (UniqueConstraint("workspace_id", "file_hash", name="uq_wms2_manifest_hash"),)
    id: Mapped[uuid.UUID] = _pk()
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64))
    warehouse_id: Mapped[int | None] = _fk("warehouses.id")
    carrier_id: Mapped[uuid.UUID | None] = _fk("partners.id")
    carrier_name: Mapped[str] = mapped_column(String(150))
    order_channel: Mapped[str] = mapped_column(String(20))
    shop: Mapped[str] = mapped_column(String(120))
    due_date: Mapped[date] = mapped_column(Date)
    page_count: Mapped[int] = mapped_column(Integer)
    duplicate_pages: Mapped[int] = mapped_column(Integer, default=0)
    continuation_pages: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = _stamp()
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = _fk("users.id")
    archive_reason: Mapped[str] = mapped_column(Text, default="")


class ManifestItem(WorkspaceScoped, Base):
    __tablename__ = "wms2_manifest_items"
    __table_args__ = (UniqueConstraint("manifest_id", "tracking_code", name="uq_wms2_manifest_code"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    manifest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms2_manifests.id", ondelete="CASCADE"), index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms2_shipments.id", ondelete="CASCADE"), index=True)
    tracking_code: Mapped[str] = mapped_column(String(80))
    order_id: Mapped[str] = mapped_column(String(120))
    pages: Mapped[list] = mapped_column(JSONB, default=list)
    scanned_before_import: Mapped[bool] = mapped_column(Boolean, default=False)
    handed_before_import: Mapped[bool] = mapped_column(Boolean, default=False)


class ImportTemplate(WorkspaceScoped, Base):
    """Saved column mapping of the full order file."""
    __tablename__ = "wms2_import_templates"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_wms2_template_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100))
    mapping: Mapped[dict] = mapped_column(JSONB, default=dict)


class WmsStaff(WorkspaceScoped, Base):
    __tablename__ = "wms_staff"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_wms_staff_code"),)
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str] = mapped_column(String(40), default="")
    user_id: Mapped[uuid.UUID | None] = _fk("users.id")
    status: Mapped[str] = mapped_column(String(10), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _stamp()


class WmsShift(WorkspaceScoped, Base):
    __tablename__ = "wms_shifts"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_wms_shift_name"),)
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str] = mapped_column(String(80))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)  # may be earlier than start_time (night shift crossing midnight)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | inactive | quick (hidden, "Mở ca cho tôi")
    version: Mapped[int] = mapped_column(Integer, default=1)


class ShiftAssignment(WorkspaceScoped, Base):
    __tablename__ = "wms_shift_assignments"
    __table_args__ = (UniqueConstraint("workspace_id", "date", "staff_id", "shift_id", name="uq_wms_assignment"),
                      Index("ix_wms_assignment_date", "workspace_id", "date"))
    id: Mapped[uuid.UUID] = _pk()
    date: Mapped[date] = mapped_column(Date)
    staff_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms_staff.id", ondelete="CASCADE"))
    shift_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms_shifts.id", ondelete="CASCADE"))
    warehouse_id: Mapped[int | None] = _fk("warehouses.id")
    created_at: Mapped[datetime] = _stamp()
