"""SQLAlchemy models. Finance data is workspace-scoped (workspace_id on every table)."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base

ROLES = ("owner", "admin", "manager", "accountant", "warehouse", "viewer")
FINANCE_ROLES = ("owner", "admin")  # migration 002: finance UI is limited to Owner / Admin
MASTER_WRITE_ROLES = ("owner", "admin", "manager")
ORDERS_READ_ROLES = ("owner", "admin", "manager", "accountant")
ORDERS_WRITE_ROLES = MASTER_WRITE_ROLES

# Per-module access matrix (single source of truth; the UI receives it through /auth/me -> can.modules).
_ALL = ROLES
_OPS_READ = ("owner", "admin", "manager", "accountant", "warehouse")
MODULE_ACCESS: dict[str, dict[str, tuple[str, ...]]] = {
    "finance": {"read": FINANCE_ROLES, "write": FINANCE_ROLES},
    "master": {"read": _ALL, "write": MASTER_WRITE_ROLES},
    "orders": {"read": ORDERS_READ_ROLES, "write": ORDERS_WRITE_ROLES},
    "wms": {"read": _OPS_READ, "write": ("owner", "admin", "manager", "warehouse")},
    "marketing": {"read": ORDERS_READ_ROLES, "write": MASTER_WRITE_ROLES},
    "returns": {"read": _OPS_READ, "write": ("owner", "admin", "manager", "warehouse")},
    "production": {"read": _OPS_READ, "write": MASTER_WRITE_ROLES},
    "bi": {"read": ORDERS_READ_ROLES, "write": FINANCE_ROLES},
}


def module_can(role: str) -> dict[str, dict[str, bool]]:
    return {mod: {"read": role in acc["read"], "write": role in acc["write"]} for mod, acc in MODULE_ACCESS.items()}


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(150))
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Member(Base):
    __tablename__ = "members"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkspaceScoped:
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)


class FactRow(WorkspaceScoped, Base):
    """Imported platform rows (JSONB payload), the equivalent of the baseline finance_records."""
    __tablename__ = "fact_rows"
    __table_args__ = (UniqueConstraint("workspace_id", "channel", "kind", "key", name="uq_fact_natural_key"),
                      Index("ix_fact_scope", "workspace_id", "kind", "row_date"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20))  # tiktok | shopee | global
    kind: Mapped[str] = mapped_column(String(40))
    key: Mapped[str] = mapped_column(String(500))
    row_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    upload_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ImportRecord(WorkspaceScoped, Base):
    __tablename__ = "imports"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    channel: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(300))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    sheet: Mapped[str] = mapped_column(String(200), default="")
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_new: Mapped[int] = mapped_column(Integer, default=0)
    rows_updated: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportDeletion(Base):
    """Tombstone: stops stale clients from re-creating facts of a deleted upload (FR-DEL-02)."""
    __tablename__ = "import_deletions"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    upload_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    storage_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class UnitCost(WorkspaceScoped, Base):
    """Flat per-shirt cost table (legacy 'Cost Master': MIU88 -> 32.400)."""
    __tablename__ = "unit_costs"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_unit_cost_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100))
    cost: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str] = mapped_column(String(300), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CostStructure(WorkspaceScoped, Base):
    __tablename__ = "cost_structures"
    __table_args__ = (UniqueConstraint("workspace_id", "parent_code", name="uq_cost_structure_parent"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200), default="")
    structure: Mapped[dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class RetailOrder(WorkspaceScoped, Base):
    __tablename__ = "retail_orders"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_retail_number"),
                      Index("ix_retail_date", "workspace_id", "date"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(40))
    date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    customer_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str] = mapped_column(String(40), default="")  # string: keeps the leading 0
    address: Mapped[str] = mapped_column(String(400), default="")
    source: Mapped[str] = mapped_column(String(100), default="")
    payment_method: Mapped[str] = mapped_column(String(60), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    discount_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    shipping_charged: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    other_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    paid_amount: Mapped[int] = mapped_column(BigInteger, default=0)
    calculation_version: Mapped[str] = mapped_column(String(20), default="retail-1")
    version: Mapped[int] = mapped_column(Integer, default=1)  # compare-and-swap token (AC-12)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    lines: Mapped[list["RetailOrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                          order_by="RetailOrderLine.position", lazy="selectin")


class RetailOrderLine(Base):
    __tablename__ = "retail_order_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("retail_orders.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    product_code: Mapped[str] = mapped_column(String(60))
    product_name: Mapped[str] = mapped_column(String(300), default="")
    variation: Mapped[str] = mapped_column(String(300), default="")
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(BigInteger)
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    discount_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_mode: Mapped[str] = mapped_column(String(10), default="auto")  # auto | manual
    unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # whole sale unit, frozen at save (AC-09)
    cost_key: Mapped[str] = mapped_column(String(100), default="")
    cost_origin: Mapped[str] = mapped_column(String(40), default="")
    cost_note: Mapped[str] = mapped_column(String(300), default="")
    shirts_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    pants_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    other_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    order: Mapped[RetailOrder] = relationship(back_populates="lines")


class Expense(WorkspaceScoped, Base):
    """Fixed or variable additional expense. Only status 'approved' is deducted from P&L."""
    __tablename__ = "expenses"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(10), default="fixed")  # fixed | variable
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100), default="")
    budget_purpose: Mapped[str] = mapped_column(String(100), default="")
    channel: Mapped[str] = mapped_column(String(10), default="all")  # legacy single channel / 'all'
    channels: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # variable costs
    allocation_shares: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # fixed costs, must total 100
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    status: Mapped[str] = mapped_column(String(10), default="draft")
    allocation_basis: Mapped[str] = mapped_column(String(10), default="days")  # days|once|gmv|orders|shirts
    driver: Mapped[str | None] = mapped_column(String(10), nullable=True)  # revenue | order (variable)
    rate_percent: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    unit_amount: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    vat_rate: Mapped[float] = mapped_column(Numeric(6, 2), default=0)
    vat_included: Mapped[bool] = mapped_column(Boolean, default=False)
    deduct_vat: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ManualPnlDay(WorkspaceScoped, Base):
    """TikTok day typed by hand to backfill a missing export; replaces the automatic data of that day."""
    __tablename__ = "manual_pnl_days"
    __table_args__ = (UniqueConstraint("workspace_id", "channel", "date", name="uq_manual_day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20), default="tiktok")
    date: Mapped[date] = mapped_column(Date)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source_note: Mapped[str] = mapped_column(Text, default="")
    gmv: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    settle: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    cogs: Mapped[float] = mapped_column(Numeric(18, 2), default=0)  # TOTAL for the day, not a unit price
    ads: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    shirts: Mapped[int] = mapped_column(Integer, default=0)
    orders: Mapped[int] = mapped_column(Integer, default=0)
    fee_base: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    ads_in_file_total: Mapped[float] = mapped_column(Numeric(18, 2), default=0)
    assumptions: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Snapshot(WorkspaceScoped, Base):
    """Saved report version. Closed snapshots are immutable (PostgreSQL trigger)."""
    __tablename__ = "snapshots"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    channel: Mapped[str] = mapped_column(String(20))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(15), default="saved")  # saved|provisional|closed|verified
    title: Mapped[str] = mapped_column(String(200), default="")
    data: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class CashEntry(WorkspaceScoped, Base):
    """Cash book (sổ thu chi). Never auto-created from orders or expenses (FR-FIN-01)."""
    __tablename__ = "cash_entries"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    date: Mapped[date] = mapped_column(Date)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    amount: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(String(500), default="")
    channel: Mapped[str] = mapped_column(String(10), default="all")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Budget(WorkspaceScoped, Base):
    __tablename__ = "budgets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    category: Mapped[str] = mapped_column(String(100))
    channel: Mapped[str] = mapped_column(String(10), default="all")
    amount: Mapped[int] = mapped_column(BigInteger)


class GoalPlan(WorkspaceScoped, Base):
    __tablename__ = "goal_plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    month: Mapped[str] = mapped_column(String(7))
    metric: Mapped[str] = mapped_column(String(30))  # revenue | profit | ads_ratio ...
    channel: Mapped[str] = mapped_column(String(10), default="all")
    target: Mapped[float] = mapped_column(Numeric(18, 2))
    source: Mapped[str] = mapped_column(String(10), default="live")  # live | snapshot | manual
    manual_value: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)


class Setting(WorkspaceScoped, Base):
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_setting_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[dict] = mapped_column(JSONB)


class AuditLog(WorkspaceScoped, Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(60), default="")
    entity_id: Mapped[str] = mapped_column(String(80), default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ================================================================== Master Data

class Product(WorkspaceScoped, Base):
    """Sellable product family (e.g. MIU25). ``cost_parent_code`` links it to the finance cost structure."""
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_product_code"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(100), default="")
    unit: Mapped[str] = mapped_column(String(30), default="cái")
    status: Mapped[str] = mapped_column(String(10), default="active")
    cost_parent_code: Mapped[str] = mapped_column(String(60), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    skus: Mapped[list["ProductSku"]] = relationship(back_populates="product", cascade="all, delete-orphan",
                                                    order_by="ProductSku.sku_code", lazy="selectin")


class ProductSku(WorkspaceScoped, Base):
    __tablename__ = "product_skus"
    __table_args__ = (UniqueConstraint("workspace_id", "sku_code", name="uq_sku_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    sku_code: Mapped[str] = mapped_column(String(100))
    variation: Mapped[str] = mapped_column(String(300), default="")
    list_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # reference selling price
    barcode: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(10), default="active")
    product: Mapped[Product] = relationship(back_populates="skus")


class Shop(WorkspaceScoped, Base):
    """Sales channel / shop / marketplace store."""
    __tablename__ = "shops"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_shop_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20))  # tiktok|shopee|retail|wholesale|internal|other
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="active")
    note: Mapped[str] = mapped_column(Text, default="")


class Warehouse(WorkspaceScoped, Base):
    __tablename__ = "warehouses"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_warehouse_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str] = mapped_column(String(400), default="")
    status: Mapped[str] = mapped_column(String(10), default="active")
    note: Mapped[str] = mapped_column(Text, default="")
    locations: Mapped[list["WarehouseLocation"]] = relationship(back_populates="warehouse", cascade="all, delete-orphan",
                                                                order_by="WarehouseLocation.code", lazy="selectin")


class WarehouseLocation(WorkspaceScoped, Base):
    __tablename__ = "warehouse_locations"
    __table_args__ = (UniqueConstraint("warehouse_id", "code", name="uq_location_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(String(300), default="")
    warehouse: Mapped[Warehouse] = relationship(back_populates="locations")


PARTNER_TYPES = ("koc", "agency", "supplier", "carrier", "customer")


class Partner(WorkspaceScoped, Base):
    """KOC / Agency / NCC (supplier) / DVVC (carrier) / wholesale customer."""
    __tablename__ = "partners"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_partner_code"),
                      Index("ix_partner_type", "workspace_id", "type"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    type: Mapped[str] = mapped_column(String(15))
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(40), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    tax_code: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    status: Mapped[str] = mapped_column(String(10), default="active")
    note: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)  # e.g. {"tiktok_handle": "...", "commission_percent": 10}
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ================================================================== Orders (wholesale / internal)

SALES_ORDER_TYPES = ("wholesale", "internal")
SALES_ORDER_STATUSES = ("draft", "confirmed", "completed", "cancelled")


class SalesOrder(WorkspaceScoped, Base):
    """Wholesale (đơn sỉ) and internal (đơn nội bộ: mẫu, gửi KOC, quà tặng) orders. Not part of Finance P&L in V1."""
    __tablename__ = "sales_orders"
    __table_args__ = (UniqueConstraint("workspace_id", "number", name="uq_sales_number"),
                      Index("ix_sales_date", "workspace_id", "date"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    number: Mapped[str] = mapped_column(String(40))
    order_type: Mapped[str] = mapped_column(String(12))
    date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True)
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    customer_name: Mapped[str] = mapped_column(String(150), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    purpose: Mapped[str] = mapped_column(String(100), default="")  # internal: sample / koc / gift / ...
    note: Mapped[str] = mapped_column(Text, default="")
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    discount_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    shipping_charged: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    other_cost: Mapped[int] = mapped_column(BigInteger, default=0)
    paid_amount: Mapped[int] = mapped_column(BigInteger, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    lines: Mapped[list["SalesOrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                         order_by="SalesOrderLine.position", lazy="selectin")


class SalesOrderLine(Base):
    __tablename__ = "sales_order_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sales_orders.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    product_code: Mapped[str] = mapped_column(String(60))
    product_name: Mapped[str] = mapped_column(String(300), default="")
    variation: Mapped[str] = mapped_column(String(300), default="")
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(BigInteger)
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    discount_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_mode: Mapped[str] = mapped_column(String(10), default="auto")
    unit_cost: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cost_key: Mapped[str] = mapped_column(String(100), default="")
    cost_origin: Mapped[str] = mapped_column(String(40), default="")
    cost_note: Mapped[str] = mapped_column(String(300), default="")
    shirts_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    pants_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    other_per_unit: Mapped[int] = mapped_column(Integer, default=0)
    order: Mapped[SalesOrder] = relationship(back_populates="lines")
