"""SQLAlchemy models of the production module (owned by the production agent)."""
from __future__ import annotations

import uuid  # noqa: F401
from datetime import date, datetime  # noqa: F401

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,  # noqa: F401
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID  # noqa: F401
from sqlalchemy.orm import Mapped, mapped_column, relationship  # noqa: F401

from .core.db import Base  # noqa: F401
from .models import WorkspaceScoped, _uuid  # noqa: F401


# ---------------------------------------------------------------- product settings (Thiết lập sản phẩm)

class ProductionSetting(WorkspaceScoped, Base):
    """Planning parameters of one product code. A missing row means 'use the defaults' (engines.production.DEFAULTS)."""
    __tablename__ = "production_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "product_code", name="uq_production_setting_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(60))
    lead_time_days: Mapped[int] = mapped_column(Integer, default=14)
    safety_stock_units: Mapped[int] = mapped_column(Integer, default=0)
    target_cover_days: Mapped[int] = mapped_column(Integer, default=30)
    moq: Mapped[int] = mapped_column(Integer, default=1)
    batch_size: Mapped[int] = mapped_column(Integer, default=1)
    default_supplier_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    planned_unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    auto_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ---------------------------------------------------------------- production orders (Gói lệnh sản xuất)

class ProductionOrder(WorkspaceScoped, Base):
    __tablename__ = "production_orders"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_production_order_number"),
                      Index("ix_production_order_status", "workspace_id", "status"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(40))
    supplier_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    source: Mapped[str] = mapped_column(String(12), default="manual")  # manual | forecast | auto
    note: Mapped[str] = mapped_column(Text, default="")
    issued_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    completed_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # date the order became received (or was closed short)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    lines: Mapped[list["ProductionOrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                              order_by="ProductionOrderLine.position", lazy="selectin")
    events: Mapped[list["ProductionOrderEvent"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                                order_by="ProductionOrderEvent.id", lazy="selectin")


class ProductionOrderLine(Base):
    __tablename__ = "production_order_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_orders.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    product_code: Mapped[str] = mapped_column(String(60))
    variation: Mapped[str] = mapped_column(String(300), default="")
    qty_ordered: Mapped[int] = mapped_column(Integer)
    qty_received: Mapped[int] = mapped_column(Integer, default=0)  # accepted units from posted (non-void) receipts
    qty_rejected: Mapped[int] = mapped_column(Integer, default=0)  # arrived but rejected (never enters the ledger)
    unit_cost: Mapped[int] = mapped_column(BigInteger, default=0)  # agreed cost per unit (VND)
    note: Mapped[str] = mapped_column(String(300), default="")
    order: Mapped[ProductionOrder] = relationship(back_populates="lines")


class ProductionOrderEvent(Base):
    """Append-only history of an order (status changes, amendments, receipts). Never deleted except with a draft."""
    __tablename__ = "production_order_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_orders.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(30))  # create | edit | status | amend | receipt | receipt_void
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    order: Mapped[ProductionOrder] = relationship(back_populates="events")


# ---------------------------------------------------------------- goods receipts (Nhập hàng về)

class GoodsReceipt(WorkspaceScoped, Base):
    """A posted receipt is immutable; 'void' writes reversing ledger rows and keeps the receipt for history."""
    __tablename__ = "goods_receipts"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_goods_receipt_number"),
                      UniqueConstraint("workspace_id", "client_key", name="uq_goods_receipt_client_key"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(40))
    production_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("production_orders.id", ondelete="SET NULL"), nullable=True, index=True)
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    client_key: Mapped[str | None] = mapped_column(String(80), nullable=True)  # double-submit guard supplied by the UI
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    void_reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lines: Mapped[list["GoodsReceiptLine"]] = relationship(back_populates="receipt", cascade="all, delete-orphan",
                                                           order_by="GoodsReceiptLine.position", lazy="selectin")


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("goods_receipts.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    order_line_id: Mapped[int | None] = mapped_column(ForeignKey("production_order_lines.id", ondelete="SET NULL"), nullable=True)
    product_code: Mapped[str] = mapped_column(String(60))
    variation: Mapped[str] = mapped_column(String(300), default="")
    qty_received: Mapped[int] = mapped_column(Integer)
    qty_rejected: Mapped[int] = mapped_column(Integer, default=0)
    unit_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    over_receipt: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(300), default="")
    receipt: Mapped[GoodsReceipt] = relationship(back_populates="lines")


# ---------------------------------------------------------------- auto reorder log (Nhập hàng tự động)

class ReorderRun(WorkspaceScoped, Base):
    __tablename__ = "production_reorder_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    run_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_orders: Mapped[list] = mapped_column(JSONB, default=list)  # [{id, number, supplier, lines}]
    skipped: Mapped[list] = mapped_column(JSONB, default=list)  # [{product_code, reason}]
    candidates: Mapped[int] = mapped_column(Integer, default=0)
