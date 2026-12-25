"""SQLAlchemy models of the marketing / KOC module (owned by the marketing agent).

KOCs and agencies are Master Data partners (``Partner.type`` = koc / agency). This module adds their CRM profile and TikTok accounts,
bookings, sample shipments, content tasks, the imported TikTok Shop affiliate reports and (optional extras) campaigns, per-video
metrics and payments. All money is BigInteger VND.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, event, func,
                        select, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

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


# ================================================================== reference flow (COMS-FLOW KOC HUB)
# New tables only (side tables / new names): ``create_all`` adds them to an existing database without altering anything.


class KocProfile(WorkspaceScoped, Base):
    """CRM profile of a KOC partner. ``channel_*`` are the MANUALLY ENTERED 30-day sales of the KOC's whole TikTok channel; they are
    never mixed with the imported affiliate GMV. NULL means "not entered", which is different from 0."""
    __tablename__ = "mkt_koc_profiles"
    __table_args__ = (UniqueConstraint("partner_id", name="uq_mkt_profile_partner"), Index("ix_mkt_profile_ws", "workspace_id", "source_type"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(10), default="ORGANIC")  # SHOP | AGENCY | ORGANIC
    agency_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"), nullable=True)
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    crm_status: Mapped[str] = mapped_column(String(30), default="Mới")
    followers: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    city: Mapped[str] = mapped_column(String(100), default="")
    contact_name: Mapped[str] = mapped_column(String(180), default="")
    tiktok_url: Mapped[str] = mapped_column(String(700), default="")
    primary_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mkt_koc_accounts.id", ondelete="SET NULL"), nullable=True)
    channel_gmv_30d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_orders_30d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_live_gmv_30d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_video_gmv_30d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_card_gmv_30d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel_metrics_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    channel_metrics_source_url: Mapped[str] = mapped_column(String(2048), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AgencyProfile(WorkspaceScoped, Base):
    __tablename__ = "mkt_agency_profiles"
    __table_args__ = (UniqueConstraint("partner_id", name="uq_mkt_agency_profile_partner"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"))
    contact_name: Mapped[str] = mapped_column(String(180), default="")
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    coop_status: Mapped[str] = mapped_column(String(30), default="Đang hợp tác")
    reference_fee: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # informational, never part of a cost formula
    contract: Mapped[str] = mapped_column(String(500), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)


class BookingTerms(WorkspaceScoped, Base):
    """Reference booking fields of a ``mkt_bookings`` row (side table, so the existing table is not altered)."""
    __tablename__ = "mkt_booking_terms"
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="CASCADE"), primary_key=True)
    booking_type: Mapped[str] = mapped_column(String(10), default="SHOP")  # SHOP | AGENCY
    agency_fee: Mapped[int] = mapped_column(BigInteger, default=0)  # recorded cost only, never part of the KOC's payable
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    attribution_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    campaign_label: Mapped[str] = mapped_column(String(200), default="")  # free-text campaign of the reference app


class AffiliateBatch(WorkspaceScoped, Base):
    """One imported TikTok Shop Creator List report (shop + period). Rows are immutable; a newer file of the same period supersedes."""
    __tablename__ = "mkt_aff_batches"
    __table_args__ = (Index("ix_mkt_aff_batch_period", "workspace_id", "shop_key", "report_type", "start_date", "end_date"),
                      Index("uq_mkt_aff_batch_active", "workspace_id", "shop_key", "report_type", "start_date", "end_date", unique=True,
                            postgresql_where=text("status = 'active'")))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    filename: Mapped[str] = mapped_column(String(300))
    file_hash: Mapped[str] = mapped_column(String(64))
    shop_id: Mapped[int | None] = mapped_column(ForeignKey("shops.id", ondelete="SET NULL"), nullable=True)
    shop_name: Mapped[str] = mapped_column(String(200))
    shop_key: Mapped[str] = mapped_column(String(200))
    report_type: Mapped[str] = mapped_column(String(30), default="creator_period")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | superseded | rolled_back
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    totals: Mapped[dict] = mapped_column(JSONB, default=dict)
    headers: Mapped[list] = mapped_column(JSONB, default=list)
    mapping: Mapped[dict] = mapped_column(JSONB, default=dict)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class AffiliateSnapshot(WorkspaceScoped, Base):
    __tablename__ = "mkt_aff_snapshots"
    __table_args__ = (UniqueConstraint("batch_id", "username_norm", name="uq_mkt_aff_snapshot_user"),
                      Index("ix_mkt_aff_snapshot_gmv", "batch_id", "gmv"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_aff_batches.id", ondelete="CASCADE"))
    row_no: Mapped[int] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(String(150))
    username_norm: Mapped[str] = mapped_column(String(150))
    gmv: Mapped[int] = mapped_column(BigInteger, default=0)
    live_gmv: Mapped[int] = mapped_column(BigInteger, default=0)
    video_gmv: Mapped[int] = mapped_column(BigInteger, default=0)
    card_gmv: Mapped[int] = mapped_column(BigInteger, default=0)
    refund: Mapped[int] = mapped_column(BigInteger, default=0)
    aov: Mapped[int] = mapped_column(BigInteger, default=0)
    commission: Mapped[int] = mapped_column(BigInteger, default=0)  # TikTok's ESTIMATED commission: never a cost
    orders: Mapped[int] = mapped_column(BigInteger, default=0)
    units: Mapped[int] = mapped_column(BigInteger, default=0)
    refunded_units: Mapped[int] = mapped_column(BigInteger, default=0)
    live_count: Mapped[int] = mapped_column(BigInteger, default=0)
    video_count: Mapped[int] = mapped_column(BigInteger, default=0)
    sample_content_count: Mapped[int] = mapped_column(BigInteger, default=0)
    platform_samples: Mapped[int] = mapped_column(BigInteger, default=0)
    showcase_products: Mapped[int] = mapped_column(BigInteger, default=0)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    video_views: Mapped[int] = mapped_column(BigInteger, default=0)
    customers: Mapped[int] = mapped_column(BigInteger, default=0)
    distinct_products: Mapped[int] = mapped_column(BigInteger, default=0)
    ctor: Mapped[float] = mapped_column(Numeric(18, 8), default=0)
    ctr: Mapped[float] = mapped_column(Numeric(18, 8), default=0)
    raw: Mapped[dict] = mapped_column(JSONB, default=dict)


class MatchDecision(WorkspaceScoped, Base):
    """Manual link of an affiliate username to a KOC. ``koc_partner_id`` NULL = explicitly NOT one of our KOCs."""
    __tablename__ = "mkt_match_decisions"
    __table_args__ = (UniqueConstraint("workspace_id", "username_norm", "shop_key", name="uq_mkt_match"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    username_norm: Mapped[str] = mapped_column(String(150))
    shop_key: Mapped[str] = mapped_column(String(200), default="*")
    koc_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class Sample(WorkspaceScoped, Base):
    """A sample shipment to a KOC (reference "đơn hàng mẫu"). The booking is optional. An internal SalesOrder may be linked so the
    goods leave stock through the Orders module; shipping / packing / other costs live ONLY here."""
    __tablename__ = "mkt_samples"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_mkt_sample_code"),
                      UniqueConstraint("workspace_id", "order_id", name="uq_mkt_samples_order"),
                      Index("ix_mkt_samples_koc", "workspace_id", "koc_partner_id"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(60))
    koc_partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"))
    booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="RESTRICT"), nullable=True)
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sales_orders.id", ondelete="SET NULL"), nullable=True)
    origin: Mapped[str] = mapped_column(String(10), default="manual")  # manual (no order) | created | linked | adopted
    source_type: Mapped[str] = mapped_column(String(10), default="ORGANIC")
    agency_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="Chờ duyệt")
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    carrier: Mapped[str] = mapped_column(String(120), default="")
    tracking: Mapped[str] = mapped_column(String(80), default="")
    created_date: Mapped[date] = mapped_column(Date)
    ship_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivered_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ship_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    packing_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    other_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    phone: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    items: Mapped[list["SampleItem"]] = relationship(cascade="all, delete-orphan", order_by="SampleItem.position", lazy="selectin")


class SampleItem(Base):
    """SKU line of a sample; ``unit_cost`` is a snapshot taken when the line is saved (later catalogue changes do not rewrite it)."""
    __tablename__ = "mkt_sample_items"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mkt_samples.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    sku_code: Mapped[str] = mapped_column(String(100), default="")
    product_code: Mapped[str] = mapped_column(String(60), default="")
    color: Mapped[str] = mapped_column(String(80), default="")
    size: Mapped[str] = mapped_column(String(30), default="")
    qty: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # NULL = cost unknown (flagged, counted as 0)
    cost_origin: Mapped[str] = mapped_column(String(20), default="")  # sku | structure | unit-cost | manual | order | ""


class ContentTask(WorkspaceScoped, Base):
    """Video / LIVE / follow-up work item with deadline and owner. Neither a booking nor metrics are required."""
    __tablename__ = "mkt_content_tasks"
    __table_args__ = (Index("ix_mkt_task_koc", "workspace_id", "koc_partner_id"), Index("ix_mkt_task_deadline", "workspace_id", "deadline"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    koc_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="RESTRICT"), nullable=True)
    booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mkt_bookings.id", ondelete="RESTRICT"), nullable=True)
    type: Mapped[str] = mapped_column(String(10), default="video")  # video | live | followup
    title: Mapped[str] = mapped_column(String(300), default="")
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    posted_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    url: Mapped[str] = mapped_column(String(700), default="")
    status: Mapped[str] = mapped_column(String(30), default="Chưa thực hiện")
    owner_name: Mapped[str] = mapped_column(String(120), default="")
    views: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SkuAttribute(WorkspaceScoped, Base):
    """Colour / size / sample cost / lifecycle of a Master Data SKU, keyed by ``sku_code`` (Master Data re-creates SKU rows on edit,
    so the numeric id is not stable)."""
    __tablename__ = "mkt_sku_attributes"
    __table_args__ = (UniqueConstraint("workspace_id", "sku_code", name="uq_mkt_sku_attr"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    sku_code: Mapped[str] = mapped_column(String(100))
    color: Mapped[str] = mapped_column(String(80), default="")
    size: Mapped[str] = mapped_column(String(30), default="")
    unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # per-SKU override of the cost structure
    lifecycle: Mapped[str] = mapped_column(String(30), default="Mở bán")
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# A KOC / agency partner that is used by marketing must not be deleted from Master Data (it would otherwise be an FK error / 500).
@event.listens_for(_core.Partner, "before_delete")
def _guard_partner_delete(mapper, connection, target):  # noqa: ANN001
    def count(table, *columns) -> int:
        cond = columns[0] == target.id
        for col in columns[1:]:
            cond = cond | (col == target.id)
        return int(connection.scalar(select(func.count()).select_from(table).where(cond)) or 0)

    b, a = Booking.__table__, KocAccount.__table__
    used = count(b, b.c.koc_partner_id, b.c.agency_partner_id)
    accounts = count(a, a.c.partner_id)
    s, t, p = Sample.__table__, ContentTask.__table__, KocProfile.__table__
    samples = count(s, s.c.koc_partner_id, s.c.agency_partner_id)
    tasks = count(t, t.c.koc_partner_id)
    agency_of = count(p, p.c.agency_partner_id)
    if used or accounts or samples or tasks or agency_of:
        extra = "".join(f", {n} {label}" for n, label in ((samples, "đơn mẫu"), (tasks, "việc nội dung"), (agency_of, "hồ sơ KOC thuộc agency")) if n)
        raise HTTPException(409, f"Đối tác đang dùng trong Marketing/KOC ({used} booking, {accounts} tài khoản TikTok{extra}). "
                                 "Hãy chuyển sang Ngừng dùng thay vì xóa.")
