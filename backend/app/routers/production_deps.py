"""Per-action permissions of the production module (engines.production.ROLE_PERMISSIONS), checked on every request.

Reading follows the shared module matrix. Writing is finer than that matrix: e.g. warehouse staff may book goods but may
not plan, so each write endpoint names the action it needs.
"""
from __future__ import annotations

from fastapi import HTTPException, UploadFile

from ..core.config import get_settings
from ..core.deps import module_ctx, role_ctx
from ..engines import production as eng

read = module_ctx("production")
can_plan = role_ctx(*eng.roles_with("plan"))
can_order = role_ctx(*eng.roles_with("order"))
can_archive = role_ctx(*eng.roles_with("archive"))
can_receive = role_ctx(*eng.roles_with("receive"))
admin_only = role_ctx(*eng.roles_with("admin"))


async def file_bytes(file: UploadFile) -> bytes:
    data = await file.read()
    limit = get_settings().max_upload_bytes
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    return data
