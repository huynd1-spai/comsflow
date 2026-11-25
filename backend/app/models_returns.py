"""SQLAlchemy models of the returns module (owned by the returns agent)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base
from .models import WorkspaceScoped, _uuid

CASE_STATUSES = ("expected", "received", "inspecting", "inspected", "resolved", "closed", "cancelled")
CASE_SOURCES = ("manual", "import", "expected", "orders", "scan")
CLAIM_STATUSES = ("none", "filed", "approved", "rejected", "paid")
DISPOSITIONS = ("pending", "restock", "repair", "scrap", "supplier", "claim")
REASON_SIDES = ("customer", "seller", "carrier")


class ReturnCondition(WorkspaceScoped, Base):
    """Cấu hình tình trạng hàng hoàn (nguyên vẹn, lỗi nhẹ, hư hỏng...)."""
    __tablename__ = "return_conditions"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_return_condition_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(120))
    restockable: Mapped[bool] = mapped_column(Boolean, default=False)
    default_disposition: Mapped[str] = mapped_column(String(12), default="pending")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)


class ReturnReason(WorkspaceScoped, Base):
    """Lý do hoàn / hủy, theo bên chịu trách nhiệm (khách / shop / đơn vị vận chuyển)."""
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
    __tablename__ = "return_cases"
    __table_args__ = (
        UniqueConstraint("workspace_id", "number", name="uq_return_case_number"),
        # one case per tracking code (a scan can never create two cases for the same parcel)
        Index("uq_return_case_tracking", "workspace_id", "tracking_code", unique=True, postgresql_where=text("tracking_code <> ''")),
        Index("ix_return_case_status", "workspace_id", "status"),
        Index("ix_return_case_order", "workspace_id", "order_number"),
        Index("ix_return_case_date", "workspace_id", "return_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(30))
    tracking_code: Mapped[str] = mapped_column(String(80), default="")
    order_channel: Mapped[str] = mapped_column(String(20), default="")
    order_number: Mapped[str] = mapped_column(String(80), default="")
    carrier: Mapped[str] = mapped_column(String(120), default="")
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(12), default="manual")
    status: Mapped[str] = mapped_column(String(12), default="expected")
    unmatched: Mapped[bool] = mapped_column(Boolean, default=False)  # received by scan without an expected record
    reason_id: Mapped[int | None] = mapped_column(ForeignKey("return_reasons.id", ondelete="SET NULL"), nullable=True)
    reason_text: Mapped[str] = mapped_column(String(300), default="")  # raw reason from an imported file
    return_date: Mapped[date] = mapped_column(Date)  # date of the return / cancel (file or order date), used for reports and ageing
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    inspected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_amount: Mapped[int] = mapped_column(BigInteger, default=0)
    claim_status: Mapped[str] = mapped_column(String(10), default="none")
    claim_paid_amount: Mapped[int] = mapped_column(BigInteger, default=0)
    claim_evidence: Mapped[str] = mapped_column(Text, default="")
    claim_note: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    items: Mapped[list["ReturnItem"]] = relationship(back_populates="case", cascade="all, delete-orphan", order_by="ReturnItem.position, ReturnItem.id",
                                                     lazy="selectin")


class ReturnItem(WorkspaceScoped, Base):
    __tablename__ = "return_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("return_cases.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    product_code: Mapped[str] = mapped_column(String(100))
    variation: Mapped[str] = mapped_column(String(300), default="")
    qty_expected: Mapped[int] = mapped_column(Integer, default=0)
    qty_received: Mapped[int] = mapped_column(Integer, default=0)
    qty_good: Mapped[int] = mapped_column(Integer, default=0)
    qty_damaged: Mapped[int] = mapped_column(Integer, default=0)
    qty_missing: Mapped[int] = mapped_column(Integer, default=0)
    condition_id: Mapped[int | None] = mapped_column(ForeignKey("return_conditions.id", ondelete="SET NULL"), nullable=True)
    disposition: Mapped[str] = mapped_column(String(12), default="pending")
    restocked_qty: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    case: Mapped[ReturnCase] = relationship(back_populates="items")


class ReturnEvent(WorkspaceScoped, Base):
    """Append-only history of a case (who did what, when)."""
    __tablename__ = "return_events"
    __table_args__ = (Index("ix_return_event_case", "case_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("return_cases.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
