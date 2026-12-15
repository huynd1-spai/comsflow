"""Production module: the workshop stock sheet (Google Sheets, refreshed by the workshop staff every evening at 22:00).

New tables only. A sync keeps the whole file as it was read (one row per code / colour / size and block), so a later change of
the sheet never rewrites history; the newest ``ok`` sync is the one the planning screen shows.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped, _uuid


class WorkshopStockSync(WorkspaceScoped, Base):
    """One read of the workshop sheet."""
    __tablename__ = "prd_workshop_syncs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    source: Mapped[str] = mapped_column(String(300))  # sheet id + tab, never a credential
    status: Mapped[str] = mapped_column(String(10))  # ok | failed
    trigger: Mapped[str] = mapped_column(String(10), default="manual")  # manual | auto
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    finished_total: Mapped[int] = mapped_column(BigInteger, default=0)
    semi_total: Mapped[int] = mapped_column(BigInteger, default=0)
    rows_count: Mapped[int] = mapped_column(Integer, default=0)
    issues: Mapped[list] = mapped_column(JSONB, default=list)  # rows the sheet got wrong (duplicates, totals, junk)
    error: Mapped[str] = mapped_column(Text, default="")
    user_name: Mapped[str] = mapped_column(String(255), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkshopStockLine(WorkspaceScoped, Base):
    """One sheet row, one size. ``kind``: finished (hàng sẵn kho xưởng) | semi (bán thành phẩm đang bên nhà may)."""
    __tablename__ = "prd_workshop_lines"
    __table_args__ = (Index("ix_prd_workshop_sync", "sync_id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sync_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_workshop_syncs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    garment: Mapped[str] = mapped_column(String(10), default="")  # "ao" | "quan" | "" taken from the written prefix
    raw_code: Mapped[str] = mapped_column(String(120))
    raw_color: Mapped[str] = mapped_column(String(200))
    product_code: Mapped[str] = mapped_column(String(90))  # normalised, upper-case
    color_key: Mapped[str] = mapped_column(String(200))  # normalised
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(BigInteger)
    sheet_row: Mapped[int] = mapped_column(Integer, default=0)


class WorkshopColorMap(WorkspaceScoped, Base):
    """Remembered "colour as the workshop writes it" -> catalogue colour, per product code (set once by a planner)."""
    __tablename__ = "prd_workshop_color_map"
    __table_args__ = (UniqueConstraint("workspace_id", "product_code", "sheet_color_key", name="uq_prd_workshop_color_map"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(90))
    sheet_color_key: Mapped[str] = mapped_column(String(200))
    color_key: Mapped[str] = mapped_column(String(200))  # the catalogue colour; "" = deliberately ignored
    user_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
