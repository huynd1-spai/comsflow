"""TikTok Shops linked through TikToday. The server has one TikToday account for every workspace, so each shop is owned by
exactly one workspace and only that workspace reads it."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, PrimaryKeyConstraint, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped


class TikTokShop(WorkspaceScoped, Base):
    __tablename__ = "tiktok_shops"
    shop_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # TikToday's id
    name: Mapped[str] = mapped_column(String(200), default="")
    region: Mapped[str] = mapped_column(String(10), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # off: the app reads nothing from it
    linked: Mapped[bool] = mapped_column(Boolean, default=True)  # still on the TikToday account at the last check
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)  # kept, so it stays this workspace's


class TikTokLink(WorkspaceScoped, Base):
    """An authorisation link this workspace asked for. A shop that authorises inside its window is this workspace's."""
    __tablename__ = "tiktok_links"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TikTokProductCode(WorkspaceScoped, Base):
    """Which internal product a TikTok product is, chosen once: TikTok only knows its own ids and titles."""
    __tablename__ = "tiktok_product_codes"
    __table_args__ = (PrimaryKeyConstraint("workspace_id", "product_id"),)
    product_id: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(String(90))


class TikTokSalesShop(WorkspaceScoped, Base):
    """A shop whose orders count as sales. Off unless chosen, so a test shop never reaches the forecast."""
    __tablename__ = "tiktok_sales_shops"
    shop_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
