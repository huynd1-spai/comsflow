"""SQLAlchemy models of the wms module (owned by the wms agent)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, Time,  # noqa: F401
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped, _uuid

SHIPMENT_STATUSES = ("created", "scanned", "handed_over", "cancelled")
SCAN_RESULTS = ("ok", "ok_new", "duplicate", "rejected", "not_found")
HANDOVER_STATUSES = ("open", "confirmed", "cancelled")


class Shipment(WorkspaceScoped, Base):
    """A parcel / tracking code. created -> scanned (left the warehouse) -> handed_over (carrier accepted), or cancelled."""
    __tablename__ = "wms_shipments"
    __table_args__ = (UniqueConstraint("workspace_id", "tracking_code", name="uq_wms_shipment_code"),
                      Index("ix_wms_shipment_status", "workspace_id", "status"),
                      Index("ix_wms_shipment_order", "workspace_id", "order_ref"),
                      Index("ix_wms_shipment_handover", "handover_id"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tracking_code: Mapped[str] = mapped_column(String(80))  # normalised: trimmed, upper-case, no whitespace
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    order_channel: Mapped[str] = mapped_column(String(20), default="")  # tiktok|shopee|retail|wholesale|internal|"" (unknown)
    order_ref: Mapped[str] = mapped_column(String(120), default="")  # marketplace order id, or id of a native order
    order_number: Mapped[str] = mapped_column(String(120), default="")  # human order number
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="created")
    source: Mapped[str] = mapped_column(String(10), default="manual")  # manual | import | scan
    unmatched: Mapped[bool] = mapped_column(Boolean, default=False)  # created by a scan with no known order
    ship_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # "Ngày" column of an import
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scanned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    scanned_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_staff.id", ondelete="SET NULL"), nullable=True)
    scanned_shift_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_shifts.id", ondelete="SET NULL"), nullable=True)
    handover_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_handovers.id", ondelete="SET NULL"), nullable=True)
    handed_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ScanLog(WorkspaceScoped, Base):
    """Every outbound scan attempt (also duplicates / rejections). Append-only: never edited or deleted."""
    __tablename__ = "wms_scan_logs"
    __table_args__ = (Index("ix_wms_scan_at", "workspace_id", "at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(120))
    result: Mapped[str] = mapped_column(String(10))
    shipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_shipments.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_staff.id", ondelete="SET NULL"), nullable=True)
    shift_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("wms_shifts.id", ondelete="SET NULL"), nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    message: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Handover(WorkspaceScoped, Base):
    """Bàn giao vận chuyển: a batch of scanned parcels given to a carrier. open -> confirmed (immutable) | cancelled."""
    __tablename__ = "wms_handovers"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_wms_handover_number"),
                      Index("ix_wms_handover_status", "workspace_id", "status"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(30))  # BG-YYYYMMDD-###
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    carrier_name: Mapped[str] = mapped_column(String(150), default="")
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="open")
    expected_count: Mapped[int] = mapped_column(Integer, default=0)
    carrier_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discrepancy: Mapped[int | None] = mapped_column(Integer, nullable=True)  # carrier_count - expected_count
    note: Mapped[str] = mapped_column(Text, default="")
    confirm_note: Mapped[str] = mapped_column(Text, default="")  # required when carrier_count != expected_count
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WmsStaff(WorkspaceScoped, Base):
    __tablename__ = "wms_staff"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_wms_staff_code"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str] = mapped_column(String(40), default="")
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WmsShift(WorkspaceScoped, Base):
    __tablename__ = "wms_shifts"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_wms_shift_name"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(80))
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)  # may be earlier than start_time (night shift crossing midnight)
    status: Mapped[str] = mapped_column(String(10), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)


class ShiftAssignment(WorkspaceScoped, Base):
    __tablename__ = "wms_shift_assignments"
    __table_args__ = (UniqueConstraint("workspace_id", "date", "staff_id", "shift_id", name="uq_wms_assignment"),
                      Index("ix_wms_assignment_date", "workspace_id", "date"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    date: Mapped[date] = mapped_column(Date)
    staff_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms_staff.id", ondelete="CASCADE"))
    shift_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wms_shifts.id", ondelete="CASCADE"))
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
