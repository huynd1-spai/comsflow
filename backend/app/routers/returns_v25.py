"""Load the V25 returns app data (Lark Base ``.base`` export) into the returns module. Mounted under /api/returns.

    POST /api/returns/v25-import/preview   multipart: file, [warehouse_id], [shop]   -> report, writes nothing
    POST /api/returns/v25-import/apply     same fields (+ optional expected_sha256)  -> report, writes

Owner / admin / manager only; the file may be up to 25 MiB. The report holds counts and ids only, never personal data.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..core.db import get_db
from ..core.deps import Ctx, role_ctx
from ..services import returns_v25_import as imp

router = APIRouter(prefix="/returns/v25-import", tags=["returns-v25-import"])
manager_ctx = role_ctx("owner", "admin", "manager")
MAX_BYTES = 25 * 1024 * 1024


async def _read(file: UploadFile) -> bytes:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"File vượt giới hạn {MAX_BYTES // (1024 * 1024)} MiB.")
    return data


def _parse(data: bytes) -> dict:
    try:
        return imp.parse_base(data)
    except imp.V25ImportError as e:
        raise HTTPException(422, {"message": str(e), "errors": [str(e)]}) from e


@router.post("/preview")
async def preview(file: UploadFile = File(...), warehouse_id: int | None = Form(None), shop: str = Form(""),
                  ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    data = await _read(file)

    def work() -> dict:
        snapshot = _parse(data)
        try:
            return imp.plan(db, ctx.workspace_id, snapshot, warehouse_id, shop)
        except imp.V25ImportError as e:
            raise HTTPException(422, {"message": str(e), "errors": [str(e)]}) from e
        finally:
            db.rollback()  # a preview never writes

    return await run_in_threadpool(work)


@router.post("/apply")
async def apply(file: UploadFile = File(...), warehouse_id: int | None = Form(None), shop: str = Form(""),
                expected_sha256: str = Form(""), ctx: Ctx = Depends(manager_ctx), db: Session = Depends(get_db)):
    data = await _read(file)

    def work() -> dict:
        snapshot = _parse(data)
        if expected_sha256 and expected_sha256.lower() != snapshot["file_hash"]:
            raise HTTPException(409, "File khác với file đã xem trước (sha256 không khớp).")
        try:
            return imp.apply(db, ctx, snapshot, warehouse_id, shop)
        except imp.V25ImportError as e:
            raise HTTPException(422, {"message": str(e), "errors": [str(e)]}) from e

    return await run_in_threadpool(work)
