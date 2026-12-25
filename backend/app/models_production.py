"""SQLAlchemy models of the production module.

All tables use the ``prd_`` prefix. The schema was reshaped to follow the production app the team already uses, and the
project has no migrations (``create_all`` only creates missing tables), so new names were chosen instead of altering the
earlier ``production_*`` / ``goods_receipt*`` tables. Those old tables are no longer read or written.

History tables are append-only: a PostgreSQL trigger (installed when the table is created) rejects UPDATE and DELETE.
They therefore have no ``ON DELETE SET NULL`` foreign keys; names are stored as snapshots instead.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (DDL, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String,
                        Text, UniqueConstraint, event, func, text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base
from .models import WorkspaceScoped, _uuid


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _pk_uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)


def _user() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("users.id"), nullable=True)


# ---------------------------------------------------------------- planning policy & catalogue (code x colour x size)

class PlanningPolicy(Base):
    """One planning policy per workspace (a missing row means the defaults)."""
    __tablename__ = "prd_policies"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    body: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = _user()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Variant(WorkspaceScoped, Base):
    """One production SKU: product code + colour + size. ``stock`` NULL means "not entered yet", which is not zero."""
    __tablename__ = "prd_variants"
    __table_args__ = (UniqueConstraint("workspace_id", "product_code", "color_key", "size", name="uq_prd_variant"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(90))
    name: Mapped[str] = mapped_column(String(300), default="")
    color: Mapped[str] = mapped_column(String(200))
    color_key: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    health: Mapped[str] = mapped_column(String(20), default="Mở bán")
    day1: Mapped[float] = mapped_column(Float, default=0)
    day2: Mapped[float] = mapped_column(Float, default=0)
    abnormal: Mapped[bool] = mapped_column(Boolean, default=False)
    abnormal_by_sync: Mapped[bool] = mapped_column(Boolean, default=False)  # True: set by "copy 7-day sales", not by a person
    manual_rate: Mapped[float] = mapped_column(Float, default=0)
    pilot_qty: Mapped[int] = mapped_column(Integer, default=0)
    stock: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    inbound: Mapped[int] = mapped_column(BigInteger, default=0)
    inventory_source: Mapped[str] = mapped_column(String(300), default="Nhập thủ công")
    inventory_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # stock-count date of ``stock``
    sales_source: Mapped[str] = mapped_column(String(300), default="Nhập thủ công")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class VariantSnapshot(WorkspaceScoped, Base):
    """History of declared stock / incoming quantities."""
    __tablename__ = "prd_variant_snapshots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("prd_variants.id", ondelete="CASCADE"), index=True)
    stock: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    inbound: Mapped[int] = mapped_column(BigInteger, default=0)
    source: Mapped[str] = mapped_column(String(300), default="")
    user_id: Mapped[uuid.UUID | None] = _user()
    at: Mapped[datetime] = _created()


class Preview(WorkspaceScoped, Base):
    """Server-side staging of every "preview, check, confirm" flow. A preview belongs to the person who made it."""
    __tablename__ = "prd_previews"
    id: Mapped[uuid.UUID] = _pk_uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    body: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- production orders

class Order(WorkspaceScoped, Base):
    __tablename__ = "prd_orders"
    __table_args__ = (Index("ix_prd_order_ws", "workspace_id", "ordered_at"),)
    id: Mapped[uuid.UUID] = _pk_uuid()
    code: Mapped[str] = mapped_column(String(90))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    supplier_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(200))
    delivery: Mapped[date | None] = mapped_column(Date, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="Nháp")  # internal status; delivery status is derived
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)  # "cancel the part still pending"
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # soft delete
    deleted_by_name: Mapped[str] = mapped_column(String(200), default="")
    deleted_reason: Mapped[str] = mapped_column(String(450), default="")
    pending_at_deletion: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    lines: Mapped[list["OrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                    order_by="OrderLine.id", lazy="selectin")


class OrderCode(Base):
    """Every order code ever used stays reserved (also after a rename or a soft delete)."""
    __tablename__ = "prd_order_codes"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    code_key: Mapped[str] = mapped_column(String(90), primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_orders.id", ondelete="CASCADE"))


class OrderLine(Base):
    __tablename__ = "prd_order_lines"
    __table_args__ = (UniqueConstraint("order_id", "variant_id", name="uq_prd_order_line_variant"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_orders.id", ondelete="CASCADE"), index=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("prd_variants.id"), index=True)
    product_code: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    received: Mapped[int] = mapped_column(Integer, default=0)  # sum of non-void receipts; may exceed qty
    priority: Mapped[str] = mapped_column(String(12), default="THƯỜNG")
    goods_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    unit_cost: Mapped[int] = mapped_column(BigInteger, default=0)  # optional extension, hidden from the main flow
    order: Mapped[Order] = relationship(back_populates="lines")


class OrderRevision(WorkspaceScoped, Base):
    """Append-only: who did what to an order, why, and the full before/after state."""
    __tablename__ = "prd_order_revisions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_orders.id"), index=True)
    at: Mapped[datetime] = _created()
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(20))  # create | edit | bulk_status | cancel | reopen | delete | restore | receipt | receipt_void
    reason: Mapped[str] = mapped_column(String(1000), default="")
    before: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    batch_id: Mapped[str] = mapped_column(String(40), default="")


# ---------------------------------------------------------------- goods receipts (never touch the stock ledger)

class Receipt(WorkspaceScoped, Base):
    __tablename__ = "prd_receipts"
    __table_args__ = (UniqueConstraint("order_id", "idempotency_key", name="uq_prd_receipt_key"),
                      UniqueConstraint("workspace_id", "number", name="uq_prd_receipt_number"),
                      Index("ix_prd_receipt_date", "workspace_id", "received_date"))
    id: Mapped[uuid.UUID] = _pk_uuid()
    number: Mapped[str] = mapped_column(String(40))
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_orders.id"), index=True)
    order_code: Mapped[str] = mapped_column(String(90))
    supplier_name: Mapped[str] = mapped_column(String(200), default="")  # snapshot at receiving time
    received_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, default="")
    idempotency_key: Mapped[str] = mapped_column(String(130))
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB)
    draft_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)  # incoming slip, if any
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = _created()
    lines: Mapped[list["ReceiptLine"]] = relationship(order_by="ReceiptLine.id", lazy="selectin", cascade="save-update, merge")
    void: Mapped["ReceiptVoid | None"] = relationship(uselist=False, lazy="selectin", viewonly=True)


class ReceiptLine(Base):
    __tablename__ = "prd_receipt_lines"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_receipts.id"), index=True)
    order_line_id: Mapped[int] = mapped_column(Integer)  # no FK: an unreceived line may later be removed after a void
    variant_id: Mapped[int] = mapped_column(Integer)
    product_code: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[int] = mapped_column(BigInteger, default=0)


class ReceiptVoid(WorkspaceScoped, Base):
    """Admin-only reversal (an extension over the reference app). The receipt itself is never modified."""
    __tablename__ = "prd_receipt_voids"
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_receipts.id"), primary_key=True)
    reason: Mapped[str] = mapped_column(String(450))
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- TikTok Shop order-export sales

class SalesImport(WorkspaceScoped, Base):
    __tablename__ = "prd_sales_imports"
    id: Mapped[uuid.UUID] = _pk_uuid()
    filename: Mapped[str] = mapped_column(String(300))
    file_hash: Mapped[str] = mapped_column(String(64))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    exported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(10))  # replace | append
    rows_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    imported_at: Mapped[datetime] = _created()


class SalesLine(WorkspaceScoped, Base):
    """Normalised order lines. No buyer name, address or phone number is ever stored."""
    __tablename__ = "prd_sales_lines"
    __table_args__ = (Index("uq_prd_sales_active_key", "workspace_id", "line_key", unique=True, postgresql_where=text("active")),
                      Index("ix_prd_sales_date", "workspace_id", "sale_date"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    import_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_sales_imports.id", ondelete="CASCADE"), index=True)
    line_key: Mapped[str] = mapped_column(String(64))
    sale_date: Mapped[date] = mapped_column(Date)
    product_code: Mapped[str] = mapped_column(String(90))
    product_name: Mapped[str] = mapped_column(String(300), default="")
    color: Mapped[str] = mapped_column(String(300))
    size: Mapped[str] = mapped_column(String(20))
    qty: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))  # single | combo | unknown | excluded
    variation: Mapped[str] = mapped_column(String(500), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------- incoming goods (bags), unmatched ledger, JSON slips

class IncomingDraft(WorkspaceScoped, Base):
    __tablename__ = "prd_incoming_drafts"
    id: Mapped[uuid.UUID] = _pk_uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    user_name: Mapped[str] = mapped_column(String(255), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(10), default="draft")  # draft | confirmed
    form: Mapped[dict] = mapped_column(JSONB)
    confirm_hash: Mapped[str] = mapped_column(String(64), default="")
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class UnmatchedReceipt(WorkspaceScoped, Base):
    """Goods that physically arrived but belong to no known order. They reduce no order and create no SKU."""
    __tablename__ = "prd_unmatched_receipts"
    __table_args__ = (UniqueConstraint("draft_id", "source_row_id", name="uq_prd_unmatched_row"),
                      Index("ix_prd_unmatched_date", "workspace_id", "received_date"))
    id: Mapped[uuid.UUID] = _pk_uuid()
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_incoming_drafts.id"))
    source_row_id: Mapped[str] = mapped_column(String(60))
    received_date: Mapped[date] = mapped_column(Date)
    supplier_name: Mapped[str] = mapped_column(String(200))
    product_code: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    bag: Mapped[str] = mapped_column(String(80), default="")
    variant_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(String(450), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = _created()


class ColorAlias(WorkspaceScoped, Base):
    """Remembered mapping "colour as written on the slip" -> catalogue colour, per product code."""
    __tablename__ = "prd_color_aliases"
    __table_args__ = (UniqueConstraint("workspace_id", "product_code", "raw_color", name="uq_prd_color_alias"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(90))
    raw_color: Mapped[str] = mapped_column(String(200))
    color: Mapped[str] = mapped_column(String(200))
    user_id: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class JsonSource(WorkspaceScoped, Base):
    """Original JSON of an imported warehouse slip; ``document_key`` blocks importing the same document twice."""
    __tablename__ = "prd_json_sources"
    __table_args__ = (UniqueConstraint("workspace_id", "document_key", name="uq_prd_json_document"),
                      UniqueConstraint("draft_id", name="uq_prd_json_draft"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_key: Mapped[str] = mapped_column(String(300))
    document_id: Mapped[str] = mapped_column(String(150))
    draft_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_incoming_drafts.id"))
    source_hash: Mapped[str] = mapped_column(String(64))
    source: Mapped[dict] = mapped_column(JSONB)
    decisions: Mapped[dict] = mapped_column(JSONB)
    original_total: Mapped[int] = mapped_column(BigInteger)
    user_id: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- photos: inspection slips and products

class InspectionImage(WorkspaceScoped, Base):
    """Original bytes of an inspection-slip photo (append-only evidence). Belongs to a slip or to a direct receipt."""
    __tablename__ = "prd_images"
    __table_args__ = (UniqueConstraint("draft_id", "sha256", name="uq_prd_image_draft"),
                      UniqueConstraint("receipt_id", "sha256", name="uq_prd_image_receipt"),
                      Index("ix_prd_image_sha", "workspace_id", "sha256"))
    id: Mapped[uuid.UUID] = _pk_uuid()
    draft_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("prd_incoming_drafts.id"), nullable=True, index=True)
    receipt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("prd_receipts.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(250))
    mime: Mapped[str] = mapped_column(String(20))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = mapped_column(String(255), default="")
    uploaded_at: Mapped[datetime] = _created()


class ImageMeta(WorkspaceScoped, Base):
    """Correctable classification of an inspection photo."""
    __tablename__ = "prd_image_meta"
    image_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_images.id"), primary_key=True)
    inspection_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    category: Mapped[str] = mapped_column(String(40), default="Phiếu kiểm hàng")
    note: Mapped[str] = mapped_column(String(1000), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = _user()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ProductPhoto(WorkspaceScoped, Base):
    """Per product code (``color_key`` = "": default goods type + shared photo) or per code + colour (own photo)."""
    __tablename__ = "prd_product_photos"
    __table_args__ = (UniqueConstraint("workspace_id", "product_code", "color_key", name="uq_prd_product_photo"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(90))
    color_key: Mapped[str] = mapped_column(String(200), default="")
    color_label: Mapped[str] = mapped_column(String(200), default="")
    goods_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    image: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    image_mime: Mapped[str] = mapped_column(String(20), default="")
    image_name: Mapped[str] = mapped_column(String(250), default="")
    image_hash: Mapped[str] = mapped_column(String(64), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = _user()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ---------------------------------------------------------------- append-only guards

_APPEND_ONLY_FN = DDL("""
CREATE OR REPLACE FUNCTION prd_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Lich su san xuat chi duoc ghi them, khong sua hoac xoa'; END; $$
""")

for _model in (OrderRevision, Receipt, ReceiptLine, ReceiptVoid, UnmatchedReceipt, JsonSource, InspectionImage):
    _table = _model.__table__
    event.listen(_table, "after_create", _APPEND_ONLY_FN)
    event.listen(_table, "after_create", DDL(
        f"CREATE TRIGGER trg_{_table.name}_append_only BEFORE UPDATE OR DELETE ON {_table.name} "
        "FOR EACH ROW EXECUTE FUNCTION prd_append_only()"))


# the second schema layer (samples, QC, defects) registers its tables together with these
from . import models_production_quality, models_production_workshop  # noqa: E402,F401
