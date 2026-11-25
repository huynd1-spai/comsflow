"""SQLAlchemy models of the bi module (owned by the bi agent)."""
from __future__ import annotations

import uuid  # noqa: F401
from datetime import date, datetime  # noqa: F401

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,  # noqa: F401
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID  # noqa: F401
from sqlalchemy.orm import Mapped, mapped_column, relationship  # noqa: F401

from .core.db import Base  # noqa: F401
from .models import WorkspaceScoped, _uuid  # noqa: F401

KPI_DIRECTIONS = ("up", "down", "range")
API_SCOPES = ("read:orders", "read:products", "read:stock", "read:kpis")


class KpiTarget(WorkspaceScoped, Base):
    """Monthly target of one KPI for one department. ``direction``: up = higher is better, down = lower is better,
    range = actual must stay between ``target`` (low) and ``target_max`` (high)."""
    __tablename__ = "bi_kpi_targets"
    __table_args__ = (UniqueConstraint("workspace_id", "department", "kpi_key", "month", name="uq_bi_target"),
                      Index("ix_bi_target_month", "workspace_id", "month"))
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    department: Mapped[str] = mapped_column(String(60))
    kpi_key: Mapped[str] = mapped_column(String(80))
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    target: Mapped[float] = mapped_column(Numeric(20, 4))
    target_max: Mapped[float | None] = mapped_column(Numeric(20, 4), nullable=True)
    direction: Mapped[str] = mapped_column(String(6), default="up")
    weight: Mapped[float] = mapped_column(Numeric(8, 2), default=1)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BiSetting(WorkspaceScoped, Base):
    """Key/value settings of the BI module (RAG thresholds)."""
    __tablename__ = "bi_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_bi_setting"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[dict] = mapped_column(JSONB, default=dict)


class AlertRule(WorkspaceScoped, Base):
    """Rule-based anomaly detection over a KPI.

    mode ``change_pct``: x = % change vs previous period; mode ``absolute``: x = KPI value.
    operator ``lt``: breach when x < threshold (danger threshold must be <= warn); ``gt``: breach when x > threshold.
    """
    __tablename__ = "bi_alert_rules"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(150))
    kpi_key: Mapped[str] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(12), default="change_pct")  # change_pct | absolute
    operator: Mapped[str] = mapped_column(String(2), default="lt")  # lt | gt
    warn_threshold: Mapped[float | None] = mapped_column(Numeric(20, 4), nullable=True)
    danger_threshold: Mapped[float | None] = mapped_column(Numeric(20, 4), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AlertAck(WorkspaceScoped, Base):
    """Acknowledgement / snooze of an alert. Rows are never deleted: undoing sets ``revoked_at`` (history is kept).
    The alert is hidden while its fingerprint (the condition) is unchanged and, if set, ``snooze_until`` is not over."""
    __tablename__ = "bi_alert_acks"
    __table_args__ = (Index("ix_bi_ack_lookup", "workspace_id", "module", "code", "fingerprint"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    module: Mapped[str] = mapped_column(String(40))
    code: Mapped[str] = mapped_column(String(120))
    fingerprint: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(10), default="info")
    message: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    requires: Mapped[str | None] = mapped_column(String(30), nullable=True)  # module access needed to see the alert (e.g. finance)
    snooze_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ApiKey(WorkspaceScoped, Base):
    """Key of the read-only public API. Only the sha256 of the secret is stored; the secret is shown once at creation."""
    __tablename__ = "bi_api_keys"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list] = mapped_column(JSONB, default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
