"""Shared plumbing of the production module: capabilities, the append-only event history, idempotent writes and files."""
from __future__ import annotations

import json
import re
import uuid
from datetime import date
from typing import Any, Callable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..engines import production_caps as caps_rules
from ..models_production_quality import CapabilityGrant, Event, ProductionFile, Request
from .production import bad, conflict, digest, lock, user_name

KEY_RE = re.compile(r"[A-Za-z0-9_-]{8,120}")


def jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


# ---------------------------------------------------------------- capabilities

def _granted(row: CapabilityGrant | None) -> list[str] | None:
    """The personal list of a grant row; None (no row, or a row reset to default) means "follow the role"."""
    return None if row is None or row.capabilities is None else list(row.capabilities)


def caps_for(db: Session, ws: uuid.UUID, user_id: uuid.UUID, role: str) -> set[str]:
    row = db.get(CapabilityGrant, (ws, user_id), populate_existing=True)
    return caps_rules.effective(role, _granted(row))


def caps_of(db: Session, ctx: Ctx) -> set[str]:
    have = getattr(ctx, "caps", None)
    if have is None:
        have = ctx.caps = caps_for(db, ctx.workspace_id, ctx.user.id, ctx.role)  # type: ignore[attr-defined]
    return have


def drop_grant(db: Session, ws: uuid.UUID, user_id: uuid.UUID) -> None:
    """A personal capability list belongs to the role it was made for: forget it when the role changes or the member leaves."""
    row = db.get(CapabilityGrant, (ws, user_id))
    if row is not None:
        db.delete(row)


def has(db: Session, ctx: Ctx, cap: str) -> bool:
    return cap in caps_of(db, ctx)


def require(db: Session, ctx: Ctx, cap: str, why: str = "") -> None:
    if not has(db, ctx, cap):
        raise HTTPException(403, why or f"Bạn chưa được cấp quyền: {caps_rules.CAPABILITIES[cap]}.")


def member_capabilities(db: Session, ws: uuid.UUID) -> list[dict]:
    grants = {g.user_id: g for g in db.scalars(select(CapabilityGrant).where(CapabilityGrant.workspace_id == ws))}
    out = []
    for member, user in db.execute(select(m.Member, m.User).join(m.User, m.User.id == m.Member.user_id)
                                   .where(m.Member.workspace_id == ws).order_by(m.User.email)):
        grant = grants.get(user.id)
        out.append({"user_id": str(user.id), "email": user.email, "name": user.full_name or user.email, "role": member.role,
                    "can_read": member.role in m.MODULE_ACCESS["production"]["read"], "custom": _granted(grant) is not None,
                    "version": grant.version if grant else 0,
                    "capabilities": sorted(caps_rules.effective(member.role, _granted(grant)),
                                           key=caps_rules.ALL.index),
                    "defaults": list(caps_rules.defaults_for(member.role))})
    return out


def set_grant(db: Session, ctx: Ctx, user_id: uuid.UUID, capabilities: list[str] | None, version: int, reason: str) -> None:
    """``capabilities`` None: back to the role defaults. Only Owner / Admin workspace roles may call this."""
    if ctx.role not in ("owner", "admin"):
        raise HTTPException(403, "Chỉ Owner / Admin được phân quyền.")
    if not eng.valid_reason(reason):
        bad("Nhập lý do thay đổi quyền (3–450 ký tự).")
    lock(db, f"prd-caps:{ctx.workspace_id}:{user_id}")
    member = db.get(m.Member, (ctx.workspace_id, user_id))
    if member is None:
        raise HTTPException(404, "Người này không thuộc workspace.")
    if member.role == "owner":
        conflict("Owner luôn có đủ quyền; không chỉnh được.")
    if capabilities is not None:
        unknown = [c for c in capabilities if c not in caps_rules.CAPABILITIES]
        if unknown:
            bad("Quyền không tồn tại: " + ", ".join(unknown))
        if caps_rules.ADMIN_ONLY_CAPABILITY in capabilities and member.role != "admin":
            bad("Quyền quản trị chỉ đi kèm vai trò Owner / Admin của workspace.")
        if capabilities and member.role not in m.MODULE_ACCESS["production"]["read"]:
            bad("Vai trò này không vào được phân hệ Sản xuất; đổi vai trò ở Master Data trước.")
    row = db.get(CapabilityGrant, (ctx.workspace_id, user_id), populate_existing=True)
    if (row.version if row else 0) != version:
        conflict("Quyền của người này vừa được thay đổi. Hãy tải lại.")
    before = sorted(caps_rules.effective(member.role, _granted(row)))
    # going back to defaults keeps the row (so the version keeps counting) with a JSON null: the role decides again
    value = None if capabilities is None else sorted(set(capabilities))
    if row is None:
        db.add(CapabilityGrant(workspace_id=ctx.workspace_id, user_id=user_id, capabilities=value, version=1, updated_by=ctx.user.id))
    else:
        row.capabilities, row.version, row.updated_by = value, row.version + 1, ctx.user.id
    db.flush()
    record(db, ctx, "permission", str(user_id), "capabilities", reason,
           {"before": before, "after": sorted(caps_rules.effective(member.role, value)), "self": user_id == ctx.user.id})


# ---------------------------------------------------------------- events & idempotency

def record(db: Session, ctx: Ctx, entity_type: str, entity_id: Any, action: str, reason: str = "", data: dict | None = None,
           ref_key: str = "") -> None:
    payload = jsonable(data or {})
    db.add(Event(workspace_id=ctx.workspace_id, entity_type=entity_type, entity_id=str(entity_id), action=action,
                 actor_id=ctx.user.id, actor_name=user_name(ctx), reason=reason or "", data=payload, ref_key=ref_key[:200]))
    audit(db, ctx, f"production_{entity_type}.{action}", f"production_{entity_type}", entity_id,
          {**({"reason": reason} if reason else {}), **({"ref": ref_key} if ref_key else {})})


def events_of(db: Session, ws: uuid.UUID, entity_type: str, entity_id: Any) -> list[dict]:
    rows = db.scalars(select(Event).where(Event.workspace_id == ws, Event.entity_type == entity_type,
                                          Event.entity_id == str(entity_id)).order_by(Event.id.desc()))
    return [{"id": e.id, "action": e.action, "actor": e.actor_name, "reason": e.reason, "data": e.data, "at": e.at.isoformat()}
            for e in rows]


def idempotent(db: Session, ctx: Ctx, scope: str, key: str, payload: Any, work: Callable[[], dict]) -> tuple[dict, bool]:
    """Run ``work`` at most once per (scope, key). Same key + same content replays the stored result; other content: 409.

    The advisory lock makes two concurrent requests with one key run one after the other, so the second one replays.
    """
    if not KEY_RE.fullmatch(key or ""):
        bad("Cần Idempotency-Key hợp lệ (8–120 ký tự chữ, số, gạch).")
    request_hash = digest({"actor": str(ctx.user.id), "payload": jsonable(payload)})
    lock(db, f"prd-req:{ctx.workspace_id}:{scope}:{key}")
    prior = db.get(Request, (ctx.workspace_id, scope, key))
    if prior is not None:
        if prior.request_hash != request_hash:
            conflict("Khóa gửi lặp đã dùng với nội dung khác. Tải lại dữ liệu rồi thao tác lại.")
        return prior.response, True
    result = jsonable(work())
    db.add(Request(workspace_id=ctx.workspace_id, scope=scope, key=key, request_hash=request_hash, response=result,
                   actor_id=ctx.user.id))
    db.flush()
    return result, False


# ---------------------------------------------------------------- documents and photos

FILE_BYTES, REQUEST_BYTES, REQUEST_FILES = 8 * 1024 * 1024, 24 * 1024 * 1024, 4


def sniff(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return None


def store_files(db: Session, ctx: Ctx, files: list[tuple[str, bytes]], parent: dict, kind: str, color: str = "", note: str = "",
                business_date: date | None = None, allow_pdf: bool = False) -> list[ProductionFile]:
    """``parent``: exactly one of sample_version_id / qc_batch_id / case_id / baseline_id."""
    if not 1 <= len(files) <= REQUEST_FILES or sum(len(d) for _, d in files) > REQUEST_BYTES:
        bad("Mỗi lần tải 1–4 tệp, tổng tối đa 24 MB.")
    out = []
    for name, data in files:
        mime = sniff(data)
        if mime is None or (mime == "application/pdf" and not allow_pdf) or not 0 < len(data) <= FILE_BYTES:
            bad(f"{name}: chỉ nhận ảnh JPEG/PNG/WebP" + (" hoặc PDF" if allow_pdf else "") + ", tối đa 8 MB mỗi tệp.")
        row = ProductionFile(id=uuid.uuid4(), workspace_id=ctx.workspace_id, kind=kind, color=color[:200], note=note[:500],
                             business_date=business_date or eng.vn_today(), name=(name or "tep")[:250], mime=mime,
                             sha256=digest(data), size_bytes=len(data), data=data, actor_id=ctx.user.id,
                             actor_name=user_name(ctx), **parent)
        db.add(row)
        out.append(row)
    db.flush()
    return out


def file_dict(f: ProductionFile) -> dict:
    return {"id": str(f.id), "kind": f.kind, "color": f.color, "note": f.note, "name": f.name, "mime": f.mime, "sha256": f.sha256,
            "size": f.size_bytes, "business_date": f.business_date.isoformat(), "by": f.actor_name,
            "at": f.at.isoformat() if f.at else None, "url": f"/production/files/{f.id}/data"}


def files_for(db: Session, ws: uuid.UUID, **parent: Any) -> list[ProductionFile]:
    q = select(ProductionFile).where(ProductionFile.workspace_id == ws)
    for k, v in parent.items():
        q = q.where(getattr(ProductionFile, k) == v)
    return list(db.scalars(q.order_by(ProductionFile.at, ProductionFile.name)))


def get_file(db: Session, ws: uuid.UUID, file_id: uuid.UUID) -> ProductionFile:
    f = db.scalar(select(ProductionFile).where(ProductionFile.id == file_id, ProductionFile.workspace_id == ws))
    if f is None:
        raise HTTPException(404, "Không tìm thấy tệp.")
    return f
