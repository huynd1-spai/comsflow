"""Permissions of the production module, checked on every request.

Reading follows the shared module matrix (models.MODULE_ACCESS). Every write needs a capability
(engines.production_caps): defaults come from the workspace role, an Owner / Admin can grant a different list per person.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, UploadFile
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, module_ctx, role_ctx
from ..engines import production_caps as caps_rules
from ..services import production_base as base

_member = module_ctx("production")
# Reports are for everyone in the workspace (BUILD_PLAN §4: "Xem báo cáo trong phạm vi" is open to every role): the module's
# readers plus the read-only viewer. Every write still needs a capability, and a viewer has none.
_report_member = role_ctx(*m.MODULE_ACCESS["production"]["read"], "viewer")


def read(ctx: Ctx = Depends(_member), db: Session = Depends(get_db)) -> Ctx:
    base.caps_of(db, ctx)
    return ctx


def report_read(ctx: Ctx = Depends(_report_member), db: Session = Depends(get_db)) -> Ctx:
    """Dashboard / report reading: also open to the viewer role."""
    base.caps_of(db, ctx)
    return ctx


def need(*capabilities: str):
    """Dependency: the person holds at least one of ``capabilities``."""
    def dep(ctx: Ctx = Depends(read)) -> Ctx:
        if not set(capabilities) & ctx.caps:  # type: ignore[attr-defined]
            raise HTTPException(403, "Bạn chưa được cấp quyền: " + " hoặc ".join(caps_rules.CAPABILITIES[c] for c in capabilities) + ".")
        return ctx
    return dep


can_plan = need("plan")
can_order = need("order_edit")
can_archive = need("order_approve")
can_receive = need("receive")
admin_only = need("admin")


async def file_bytes(file: UploadFile, limit: int | None = None) -> bytes:
    data = await file.read()
    limit = limit or get_settings().max_upload_bytes
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    return data
