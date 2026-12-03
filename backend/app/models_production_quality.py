"""Production module, second schema layer: samples and locked sample versions, standards bound to order lines, delivery
schedules, closing, physical QC sources, QC batches, defect cases, capabilities, events and idempotency.

Every table here is new. No earlier ``prd_*`` table is altered (the project has no migrations: ``create_all`` only adds
missing tables), and nothing is back-filled: an order or receipt that existed before these tables simply has no row here,
which the application reads as "legacy / not assessed", never as passed.

History tables are append-only (a PostgreSQL trigger installed with the table rejects UPDATE and DELETE). Approved
sample versions and approved QC batches are frozen by their own triggers: they may be edited while draft, never after.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (DDL, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, LargeBinary,
                        Numeric, String, Text, UniqueConstraint, event, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .core.db import Base
from .models import WorkspaceScoped, _uuid


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _touched() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)


def _seq() -> Mapped[int]:
    return mapped_column(BigInteger, primary_key=True, autoincrement=True)


def _user() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("users.id"), nullable=True)


def _name() -> Mapped[str]:
    return mapped_column(String(255), default="")


def _ref(target: str, nullable: bool = False, index: bool = True):
    return mapped_column(ForeignKey(target), nullable=nullable, index=index)


# ---------------------------------------------------------------- capabilities, events, idempotency

class CapabilityGrant(Base):
    """Per-person capability list. Without a row the defaults of the workspace role apply."""
    __tablename__ = "prd_capability_grants"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    capabilities: Mapped[list] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = _user()
    updated_at: Mapped[datetime] = _touched()


class Event(WorkspaceScoped, Base):
    """Append-only business history: who, when, what, why, before/after, and the request that caused it."""
    __tablename__ = "prd_events"
    __table_args__ = (Index("ix_prd_event_entity", "workspace_id", "entity_type", "entity_id"),)
    id: Mapped[int] = _seq()
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    reason: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    ref_key: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = _created()


class Request(Base):
    """Idempotency ledger: one stored result per (workspace, action scope, key)."""
    __tablename__ = "prd_requests"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    scope: Mapped[str] = mapped_column(String(100), primary_key=True)
    key: Mapped[str] = mapped_column(String(130), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB)
    actor_id: Mapped[uuid.UUID | None] = _user()
    at: Mapped[datetime] = _created()


class FormulaVersion(WorkspaceScoped, Base):
    """Append-only versions of the reorder formula settings (supersedes the single prd_policies row once saved)."""
    __tablename__ = "prd_formula_versions"
    __table_args__ = (UniqueConstraint("workspace_id", "version", name="uq_prd_formula_version"),)
    id: Mapped[int] = _seq()
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict] = mapped_column(JSONB)
    user_id: Mapped[uuid.UUID | None] = _user()
    user_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- 01 sample production

class Sample(WorkspaceScoped, Base):
    __tablename__ = "prd_samples"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_prd_sample_code"),)
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    temp_code: Mapped[str] = mapped_column(String(90), default="")
    product_code: Mapped[str] = mapped_column(String(90), default="")
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(120), default="")
    goods_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    season: Mapped[str] = mapped_column(String(120), default="")
    owner_name: Mapped[str] = mapped_column(String(200), default="")
    workshop: Mapped[str] = mapped_column(String(200), default="")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="Ý tưởng")
    status_changed_at: Mapped[datetime] = _created()
    revision_rounds: Mapped[int] = mapped_column(Integer, default=0)
    effective_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _touched()


class SampleVersion(WorkspaceScoped, Base):
    __tablename__ = "prd_sample_versions"
    __table_args__ = (UniqueConstraint("sample_id", "seq", name="uq_prd_sample_version_seq"),)
    id: Mapped[uuid.UUID] = _pk()
    sample_id: Mapped[uuid.UUID] = _ref("prd_samples.id")
    seq: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(10), default="draft")  # draft | approved
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    # filled once, at approval; the row is frozen from then on
    snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64), default="")
    approved_by: Mapped[uuid.UUID | None] = _user()
    approved_name: Mapped[str] = _name()
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    change_reason: Mapped[str] = mapped_column(String(450), default="")
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _touched()


class SampleReview(WorkspaceScoped, Base):
    """One acceptance round event: submitted, rejected or approved. Earlier rounds are never overwritten."""
    __tablename__ = "prd_sample_reviews"
    id: Mapped[int] = _seq()
    sample_id: Mapped[uuid.UUID] = _ref("prd_samples.id")
    version_id: Mapped[uuid.UUID] = _ref("prd_sample_versions.id")
    round_no: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(12))  # submitted | rejected | approved
    failed_points: Mapped[list] = mapped_column(JSONB, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    requested_by: Mapped[str] = mapped_column(String(200), default="")
    evidence_ids: Mapped[list] = mapped_column(JSONB, default=list)
    checklist: Mapped[list] = mapped_column(JSONB, default=list)  # the prototype checklist answers of that round
    sales_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class SampleMarketNote(WorkspaceScoped, Base):
    """Market observations (competitor figures are estimates). Never read by the sales speed or the forecast."""
    __tablename__ = "prd_sample_market_notes"
    id: Mapped[int] = _seq()
    sample_id: Mapped[uuid.UUID] = _ref("prd_samples.id")
    body: Mapped[dict] = mapped_column(JSONB)
    observed_on: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(500))
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- 02 orders: standards, confirmation, schedule, closing

class OrderMeta(WorkspaceScoped, Base):
    """Present for orders created under the standard-approval gate. An order without this row is legacy data."""
    __tablename__ = "prd_order_meta"
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_orders.id", ondelete="CASCADE"), primary_key=True)
    origin: Mapped[str] = mapped_column(String(20), default="standard-gate")
    basis: Mapped[dict] = mapped_column(JSONB, default=dict)  # e.g. formula version when created from a suggestion
    actor_id: Mapped[uuid.UUID | None] = _user()
    at: Mapped[datetime] = _created()


class LineBinding(WorkspaceScoped, Base):
    """Which approved sample version an order line is produced against. Latest row per line wins; never updated."""
    __tablename__ = "prd_line_bindings"
    __table_args__ = (Index("ix_prd_binding_order", "order_id", "line_id"),)
    id: Mapped[int] = _seq()
    order_id: Mapped[uuid.UUID] = _ref("prd_orders.id")
    line_id: Mapped[int] = mapped_column(Integer)  # no FK: unreceived draft lines are rebuilt on edit
    variant_id: Mapped[int] = mapped_column(Integer)
    sample_version_id: Mapped[uuid.UUID | None] = _ref("prd_sample_versions.id", nullable=True)  # None = unbound again
    snapshot_hash: Mapped[str] = mapped_column(String(64), default="")
    approval_ref: Mapped[str] = mapped_column(String(80), default="")
    reason: Mapped[str] = mapped_column(String(450), default="")
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class OrderConfirmation(WorkspaceScoped, Base):
    """The production gate: who confirmed which quantities against which locked standards."""
    __tablename__ = "prd_order_confirmations"
    id: Mapped[uuid.UUID] = _pk()
    order_id: Mapped[uuid.UUID] = _ref("prd_orders.id")
    order_version: Mapped[int] = mapped_column(Integer)
    lines: Mapped[list] = mapped_column(JSONB)  # original commitment: line, SKU, qty, version id, hash
    reason: Mapped[str] = mapped_column(String(450), default="")
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class DeliveryBatch(WorkspaceScoped, Base):
    """One promised delivery of one order line. A change writes a whole new baseline for the line."""
    __tablename__ = "prd_delivery_batches"
    __table_args__ = (UniqueConstraint("order_id", "line_id", "baseline", "batch_no", name="uq_prd_delivery_batch"),
                      CheckConstraint("qty > 0", name="ck_prd_delivery_qty"))
    id: Mapped[uuid.UUID] = _pk()
    order_id: Mapped[uuid.UUID] = _ref("prd_orders.id")
    line_id: Mapped[int] = mapped_column(Integer)
    baseline: Mapped[int] = mapped_column(Integer)
    batch_no: Mapped[int] = mapped_column(Integer)
    qty: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    date_only: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[str] = mapped_column(String(12), default="original")  # original | replacement
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    owner: Mapped[str] = mapped_column(String(200), default="")
    reason: Mapped[str] = mapped_column(String(450), default="")
    approved_by: Mapped[uuid.UUID | None] = _user()
    approved_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class OrderClosure(WorkspaceScoped, Base):
    """"Completed with approval": the balances at closing time and the decisions about what was left over."""
    __tablename__ = "prd_order_closures"
    id: Mapped[uuid.UUID] = _pk()
    order_id: Mapped[uuid.UUID] = _ref("prd_orders.id")
    order_version: Mapped[int] = mapped_column(Integer)
    summary: Mapped[dict] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(450))
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class OrderClosureReversal(WorkspaceScoped, Base):
    __tablename__ = "prd_order_closure_reversals"
    closure_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_order_closures.id"), primary_key=True)
    reason: Mapped[str] = mapped_column(String(450))
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- 03 physical receipts and QC

class ReceiptMeta(WorkspaceScoped, Base):
    """Extra facts about receipts written under the new rules (older receipts have none)."""
    __tablename__ = "prd_receipt_meta"
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prd_receipts.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(12), default="new")  # new | replacement
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the goods physically arrived
    backdated: Mapped[bool] = mapped_column(Boolean, default=False)
    recorded_at: Mapped[datetime] = _created()


class QcSource(WorkspaceScoped, Base):
    """Bridge to exactly one physical item (a receipt line or an unmatched row) that QC manages."""
    __tablename__ = "prd_qc_sources"
    __table_args__ = (CheckConstraint("num_nonnulls(receipt_line_id, unmatched_id) = 1", name="ck_prd_source_one_origin"),
                      UniqueConstraint("receipt_line_id", name="uq_prd_source_receipt_line"),
                      UniqueConstraint("unmatched_id", name="uq_prd_source_unmatched"),
                      CheckConstraint("qty > 0", name="ck_prd_source_qty"))
    id: Mapped[uuid.UUID] = _pk()
    receipt_line_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("prd_receipt_lines.id"), nullable=True)
    unmatched_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("prd_unmatched_receipts.id"), nullable=True)
    receipt_id: Mapped[uuid.UUID | None] = _ref("prd_receipts.id", nullable=True)
    order_id: Mapped[uuid.UUID | None] = _ref("prd_orders.id", nullable=True)
    line_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    variant_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    product_code: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    supplier_name: Mapped[str] = mapped_column(String(200), default="")
    received_date: Mapped[date] = mapped_column(Date)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    origin: Mapped[str] = mapped_column(String(16), default="new")  # new | replacement | legacy
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    at: Mapped[datetime] = _created()


class Baseline(WorkspaceScoped, Base):
    """An approved exception for goods without a standard: the approver's choice, scope, reason and evidence."""
    __tablename__ = "prd_baselines"
    id: Mapped[uuid.UUID] = _pk()
    kind: Mapped[str] = mapped_column(String(16))  # sample_version | exception
    sample_version_id: Mapped[uuid.UUID | None] = _ref("prd_sample_versions.id", nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    scope: Mapped[list] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(450))
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


class SourceStandard(WorkspaceScoped, Base):
    """The standard a physical source is inspected against. Latest row wins; frozen once the source has QC results."""
    __tablename__ = "prd_source_standards"
    __table_args__ = (CheckConstraint("num_nonnulls(sample_version_id, baseline_id) = 1", name="ck_prd_source_standard_one"),)
    id: Mapped[int] = _seq()
    source_id: Mapped[uuid.UUID] = _ref("prd_qc_sources.id")
    sample_version_id: Mapped[uuid.UUID | None] = _ref("prd_sample_versions.id", nullable=True)
    baseline_id: Mapped[uuid.UUID | None] = _ref("prd_baselines.id", nullable=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16))  # binding | baseline | replacement
    actor_id: Mapped[uuid.UUID | None] = _user()
    at: Mapped[datetime] = _created()


class QcBatch(WorkspaceScoped, Base):
    __tablename__ = "prd_qc_batches"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_prd_qc_code"),)
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(10), default="draft")  # draft | submitted | approved
    round: Mapped[str] = mapped_column(String(8), default="first")  # first | re_qc
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    product_code: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    supplier_name: Mapped[str] = mapped_column(String(200), default="")
    standard_type: Mapped[str] = mapped_column(String(16))
    standard_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    standard_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict] = mapped_column(JSONB)  # measurements, checklist, dispositions, overrides, note
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # computed snapshot, filled at approval
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_name: Mapped[str] = _name()
    created_at: Mapped[datetime] = _created()
    submitted_by: Mapped[uuid.UUID | None] = _user()
    submitted_name: Mapped[str] = _name()
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = _user()
    approved_name: Mapped[str] = _name()
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QcDisposition(WorkspaceScoped, Base):
    """An approved slice of one source: so many units accepted, to rework, or rejected (with their defect codes)."""
    __tablename__ = "prd_qc_dispositions"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_prd_disposition_qty"),)
    id: Mapped[uuid.UUID] = _pk()
    batch_id: Mapped[uuid.UUID] = _ref("prd_qc_batches.id")
    source_id: Mapped[uuid.UUID] = _ref("prd_qc_sources.id")
    disposition: Mapped[str] = mapped_column(String(8))  # accept | rework | reject
    qty: Mapped[int] = mapped_column(Integer)
    defect_codes: Mapped[list] = mapped_column(JSONB, default=list)
    severity: Mapped[str] = mapped_column(String(40), default="")
    note: Mapped[str] = mapped_column(String(1000), default="")


class QcMeasurement(WorkspaceScoped, Base):
    """One measured value with the bounds of the standard it was compared with. The computed result is never replaced."""
    __tablename__ = "prd_qc_measurements"
    id: Mapped[int] = _seq()
    batch_id: Mapped[uuid.UUID] = _ref("prd_qc_batches.id")
    sample_no: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(40))
    size: Mapped[str] = mapped_column(String(4))
    value: Mapped[Decimal] = mapped_column(Numeric(10, 3))
    unit: Mapped[str] = mapped_column(String(4))
    lower: Mapped[Decimal] = mapped_column(Numeric(10, 3))
    upper: Mapped[Decimal] = mapped_column(Numeric(10, 3))
    passed: Mapped[bool] = mapped_column(Boolean)
    override: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class Acceptance(WorkspaceScoped, Base):
    """Unique accepted quantity per source and approval event (re-inspection adds only newly accepted units)."""
    __tablename__ = "prd_acceptances"
    __table_args__ = (UniqueConstraint("batch_id", "source_id", name="uq_prd_acceptance_event"),
                      CheckConstraint("qty > 0", name="ck_prd_acceptance_qty"))
    id: Mapped[int] = _seq()
    batch_id: Mapped[uuid.UUID] = _ref("prd_qc_batches.id")
    source_id: Mapped[uuid.UUID] = _ref("prd_qc_sources.id")
    order_id: Mapped[uuid.UUID | None] = _ref("prd_orders.id", nullable=True)
    line_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    qty: Mapped[int] = mapped_column(Integer)
    round: Mapped[str] = mapped_column(String(8))
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- 04 defect cases

class DefectCase(WorkspaceScoped, Base):
    """The work file of one defective slice. Quantities are never stored here: they come from the action ledger."""
    __tablename__ = "prd_defect_cases"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_prd_defect_code"),
                      CheckConstraint("qty > 0", name="ck_prd_defect_qty"))
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[uuid.UUID] = _ref("prd_qc_sources.id")
    qc_batch_id: Mapped[uuid.UUID] = _ref("prd_qc_batches.id")
    disposition_id: Mapped[uuid.UUID] = _ref("prd_qc_dispositions.id")
    parent_case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("prd_defect_cases.id"), nullable=True, index=True)
    qty: Mapped[int] = mapped_column(Integer)
    origin: Mapped[str] = mapped_column(String(8))  # rework | reject
    defect_codes: Mapped[list] = mapped_column(JSONB, default=list)
    severity: Mapped[str] = mapped_column(String(40), default="")
    plan: Mapped[str] = mapped_column(String(10), default="")  # "" | REPAIR | RETURN | SCRAP
    location: Mapped[str] = mapped_column(String(200), default="")
    assignee: Mapped[str] = mapped_column(String(200), default="")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    opened_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _touched()


class DefectAction(WorkspaceScoped, Base):
    """Append-only quantity moves and approvals of a case."""
    __tablename__ = "prd_defect_actions"
    id: Mapped[int] = _seq()
    case_id: Mapped[uuid.UUID] = _ref("prd_defect_cases.id")
    action: Mapped[str] = mapped_column(String(24))
    qty: Mapped[int] = mapped_column(Integer, default=0)
    moves: Mapped[list] = mapped_column(JSONB, default=list)  # [[from bucket, to bucket, qty]]
    reason: Mapped[str] = mapped_column(String(1000), default="")
    document_ref: Mapped[str] = mapped_column(String(200), default="")
    business_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    qc_batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    receipt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    file_ids: Mapped[list] = mapped_column(JSONB, default=list)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- 05 settings, action executors, hand-over records

class ProductionSetting(Base):
    """One JSON setting of the production module per workspace and key (e.g. the warehouse QC-accepted goods go into)."""
    __tablename__ = "prd_settings"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = _user()
    updated_at: Mapped[datetime] = _touched()


class ActionExecutor(WorkspaceScoped, Base):
    """Who carried out a send-repair / return / scrap action: a supplier partner of Master Data (name kept as a snapshot)."""
    __tablename__ = "prd_action_executors"
    action_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("prd_defect_actions.id"), primary_key=True)
    partner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)  # no FK: the snapshot survives partner changes
    partner_name: Mapped[str] = _name()


class DefectHandover(WorkspaceScoped, Base):
    """"Biên bản bàn giao hàng lỗi": a printable record of defective goods handed back to a workshop. Documents only."""
    __tablename__ = "prd_defect_handovers"
    __table_args__ = (UniqueConstraint("workspace_id", "code", name="uq_prd_handover_code"),
                      Index("ix_prd_handover_date", "workspace_id", "handed_date"))
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    supplier: Mapped[str] = mapped_column(String(200))
    handed_date: Mapped[date] = mapped_column(Date)
    handed_by: Mapped[str] = mapped_column(String(200), default="")
    received_by: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[uuid.UUID | None] = _user()
    created_name: Mapped[str] = _name()
    created_at: Mapped[datetime] = _created()


class DefectHandoverLine(WorkspaceScoped, Base):
    """A snapshot of one case at the time of the record: later changes of the case never alter the printed document."""
    __tablename__ = "prd_defect_handover_lines"
    __table_args__ = (UniqueConstraint("handover_id", "case_id", name="uq_prd_handover_case"),
                      CheckConstraint("qty > 0", name="ck_prd_handover_qty"))
    id: Mapped[int] = _seq()
    handover_id: Mapped[uuid.UUID] = _ref("prd_defect_handovers.id")
    case_id: Mapped[uuid.UUID] = _ref("prd_defect_cases.id")
    case_code: Mapped[str] = mapped_column(String(40))
    sku: Mapped[str] = mapped_column(String(90))
    color: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    reasons: Mapped[str] = mapped_column(Text, default="")  # defect names joined
    severity: Mapped[str] = mapped_column(String(40), default="")
    order_code: Mapped[str] = mapped_column(String(90), default="")
    receipt_number: Mapped[str] = mapped_column(String(40), default="")
    standard: Mapped[str] = mapped_column(String(300), default="")
    sort: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- documents and photos of the new objects

class ProductionFile(WorkspaceScoped, Base):
    """Original bytes of a document or photo, attached to exactly one object. Never modified."""
    __tablename__ = "prd_files"
    __table_args__ = (CheckConstraint("num_nonnulls(sample_version_id, qc_batch_id, case_id, baseline_id) = 1",
                                      name="ck_prd_file_one_parent"),)
    id: Mapped[uuid.UUID] = _pk()
    sample_version_id: Mapped[uuid.UUID | None] = _ref("prd_sample_versions.id", nullable=True)
    qc_batch_id: Mapped[uuid.UUID | None] = _ref("prd_qc_batches.id", nullable=True)
    case_id: Mapped[uuid.UUID | None] = _ref("prd_defect_cases.id", nullable=True)
    baseline_id: Mapped[uuid.UUID | None] = _ref("prd_baselines.id", nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    color: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    business_date: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(250))
    mime: Mapped[str] = mapped_column(String(40))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    actor_id: Mapped[uuid.UUID | None] = _user()
    actor_name: Mapped[str] = _name()
    at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- guards (new tables only)

_APPEND_ONLY_FN = DDL("""
CREATE OR REPLACE FUNCTION prd_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Lich su san xuat chi duoc ghi them, khong sua hoac xoa'; END; $$
""")

for _model in (Event, Request, FormulaVersion, SampleReview, SampleMarketNote, OrderMeta, LineBinding, OrderConfirmation,
               DeliveryBatch, OrderClosure, OrderClosureReversal, ReceiptMeta, QcSource, Baseline, SourceStandard,
               QcDisposition, QcMeasurement, Acceptance, DefectAction, ProductionFile, ActionExecutor, DefectHandover,
               DefectHandoverLine):
    _table = _model.__table__
    event.listen(_table, "after_create", _APPEND_ONLY_FN)
    event.listen(_table, "after_create", DDL(
        f"CREATE TRIGGER trg_{_table.name}_append_only BEFORE UPDATE OR DELETE ON {_table.name} "
        "FOR EACH ROW EXECUTE FUNCTION prd_append_only()"))

# A row that reached its approved state is frozen; drafts stay editable.
_FROZEN_FN = DDL("""
CREATE OR REPLACE FUNCTION prd_frozen_when_approved() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'approved' THEN RAISE EXCEPTION 'Ban da duyet la bat bien, khong sua hoac xoa'; END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END; $$
""")

for _model in (SampleVersion, QcBatch):
    _table = _model.__table__
    event.listen(_table, "after_create", _FROZEN_FN)
    event.listen(_table, "after_create", DDL(
        f"CREATE TRIGGER trg_{_table.name}_frozen BEFORE UPDATE OR DELETE ON {_table.name} "
        "FOR EACH ROW EXECUTE FUNCTION prd_frozen_when_approved()"))
