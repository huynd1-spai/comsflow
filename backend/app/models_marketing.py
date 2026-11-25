"""SQLAlchemy models of the marketing / KOC module (owned by the marketing agent).

KOCs and agencies are Master Data partners (``Partner.type`` = koc / agency); this module only adds their TikTok accounts, campaigns,
bookings, content, payments and the link to internal sample orders. All money is BigInteger VND.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import (BigInteger, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, event, func,
                        select)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from . import models as _core
from .core.db import Base
from .models import WorkspaceScoped, _uuid


class KocAccount(WorkspaceScoped, Base):
    """A TikTok account (handle) of a KOC partner. Handle is stored lower-case without '@'."""
    __tablename__ = "mkt_koc_accounts"
    __table_args__ = (UniqueConstraint("workspace_id", "handle", name="uq_mkt_account_handle"),
                      Index("ix_mkt_account_partner", "workspace_id", "partner_id"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"))
    platform: Mapped[str] = mapped_column(String(20), default="tiktok")
    handle: Mapped[str] = mapped_column(String(100))
    followers: Mapped[int] = mapped_column(BigInteger, default=0)
    category: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | inactive
    note: Mapped[str] = mapped_column(Text, default="")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Campaign(WorkspaceScoped, Base):
    __tablename__ = "mkt_campaigns"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_mkt_campaign_code"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    budget: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft | active | closed
    goal: Mapped[str] = mapped_column(Text, default="")
    product_codes: Mapped[list] = mapped_column(JSONB, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Booking(WorkspaceScoped, Base):
    """A KOC booked into a campaign. ``fee_committed`` = ``fixed_fee``; commission is computed from verified content."""
    __tablename__ = "mkt_bookings"
    __table_args__ = (Index("ix_mkt_booking_campaign", "workspace_id", "campaign_id"),
                      Index("ix_mkt_booking_koc", "workspace_id", "koc_partner_id"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_campaigns.id", ondelete="RESTRICT"))
    koc_partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"))
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mkt_koc_accounts.id", ondelete="RESTRICT"), nullable=True)
    agency_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    deliverables: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"videos": n, "lives": n, "followups": n}
    fixed_fee: Mapped[int] = mapped_column(BigInteger, default=0)
    commission_percent: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    booked_at: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivered_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    settled_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(String(300), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ContentItem(WorkspaceScoped, Base):
    """A video / LIVE / follow-up of a booking. Metrics come from manual entry or an imported file (never from a TikTok API)."""
    __tablename__ = "mkt_content"
    __table_args__ = (UniqueConstraint("workspace_id", "type", "external_id", name="uq_mkt_content_external"),
                      Index("ix_mkt_content_booking", "workspace_id", "booking_id"),
                      Index("ix_mkt_content_date", "workspace_id", "post_date"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="RESTRICT"))
    type: Mapped[str] = mapped_column(String(10))  # video | live | followup
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    url: Mapped[str] = mapped_column(String(500), default="")
    title: Mapped[str] = mapped_column(String(300), default="")
    post_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    views: Mapped[int] = mapped_column(BigInteger, default=0)
    likes: Mapped[int] = mapped_column(BigInteger, default=0)
    comments: Mapped[int] = mapped_column(BigInteger, default=0)
    shares: Mapped[int] = mapped_column(BigInteger, default=0)
    orders: Mapped[int] = mapped_column(BigInteger, default=0)
    gmv: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(10), default="planned")  # planned | posted | verified
    source: Mapped[str] = mapped_column(String(10), default="manual")  # manual | import
    note: Mapped[str] = mapped_column(Text, default="")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class KocPayment(WorkspaceScoped, Base):
    """Money owed to / returned by a KOC. Paid payments are immutable; undo = a reversing ``refund`` record."""
    __tablename__ = "mkt_payments"
    __table_args__ = (Index("ix_mkt_payment_booking", "workspace_id", "booking_id"),
                      Index("ix_mkt_payment_paid", "workspace_id", "paid_date"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="RESTRICT"))
    amount: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(12))  # fee | commission | bonus | refund
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    method: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | paid | cancelled
    reference: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mkt_payments.id", ondelete="RESTRICT"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SampleLink(WorkspaceScoped, Base):
    """Links a booking to an internal (sample / KOC) SalesOrder so the shipment is tracked. Removing the order removes the link only."""
    __tablename__ = "mkt_sample_links"
    __table_args__ = (UniqueConstraint("workspace_id", "order_id", name="uq_mkt_sample_order"),
                      Index("ix_mkt_sample_booking", "workspace_id", "booking_id"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="RESTRICT"))
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sales_orders.id", ondelete="CASCADE"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportRun(WorkspaceScoped, Base):
    """History of TikTok Data Center file imports (the data comes from exported files, there is no API)."""
    __tablename__ = "mkt_import_runs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    filename: Mapped[str] = mapped_column(String(300))
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# A KOC / agency partner that is used by marketing must not be deleted from Master Data (it would otherwise be an FK error / 500).
@event.listens_for(_core.Partner, "before_delete")
def _guard_partner_delete(mapper, connection, target):  # noqa: ANN001
    used = connection.scalar(select(func.count()).select_from(Booking.__table__).where(
        (Booking.__table__.c.koc_partner_id == target.id) | (Booking.__table__.c.agency_partner_id == target.id)))
    accounts = connection.scalar(select(func.count()).select_from(KocAccount.__table__).where(KocAccount.__table__.c.partner_id == target.id))
    if used or accounts:
        raise HTTPException(409, f"Đối tác đang dùng trong Marketing/KOC ({used} booking, {accounts} tài khoản TikTok). "
                                 "Hãy chuyển sang Ngừng dùng thay vì xóa.")
