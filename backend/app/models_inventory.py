"""Shared stock ledger used by Production (receipts), Returns (restock), WMS/Orders (sale sync) and BI."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped

MOVEMENT_REASONS = ("receipt", "production_in", "return_restock", "sale", "adjust", "transfer_in", "transfer_out", "scrap")


class StockMovement(WorkspaceScoped, Base):
    """Signed quantity movement (+ in / - out) per product code. Current stock = SUM(qty)."""
    __tablename__ = "stock_movements"
    __table_args__ = (UniqueConstraint("workspace_id", "ref_key", name="uq_movement_ref_key"),
                      Index("ix_movement_product", "workspace_id", "product_code"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(60))
    variation: Mapped[str] = mapped_column(String(300), default="")
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    qty: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(20))
    ref_type: Mapped[str] = mapped_column(String(30), default="")  # production_receipt | return_case | order_sync | manual ...
    ref_id: Mapped[str] = mapped_column(String(80), default="")
    ref_key: Mapped[str | None] = mapped_column(String(200), nullable=True)  # idempotency key (unique per workspace when set)
    unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
