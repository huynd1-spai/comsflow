"""Auth dependencies. The server re-checks membership on every call; no role is trusted from the client."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from .db import get_db
from .security import decode_token

_bearer = HTTPBearer(auto_error=False)


@dataclass
class Ctx:
    user: m.User
    workspace_id: uuid.UUID
    role: str


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)) -> m.User:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Chưa đăng nhập.")
    uid = decode_token(cred.credentials)
    user = db.get(m.User, uuid.UUID(uid)) if uid else None
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
    return user


def finance_ctx(
    x_workspace_id: str | None = Header(default=None),
    user: m.User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Ctx:
    """Owner / Admin of the workspace only (FR-AUTH-01)."""
    if not x_workspace_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu header X-Workspace-Id.")
    try:
        ws = uuid.UUID(x_workspace_id)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "X-Workspace-Id không hợp lệ.")
    member = db.scalar(select(m.Member).where(m.Member.workspace_id == ws, m.Member.user_id == user.id))
    if member is None or member.role not in m.FINANCE_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Tài khoản không có quyền Owner/Admin trên workspace này.")
    return Ctx(user=user, workspace_id=ws, role=member.role)


def audit(db: Session, ctx: Ctx, action: str, entity: str = "", entity_id: str = "", data: dict | None = None) -> None:
    db.add(m.AuditLog(workspace_id=ctx.workspace_id, user_id=ctx.user.id, action=action, entity=entity,
                      entity_id=str(entity_id), data=data or {}))


def role_ctx(*roles: str):
    """Dependency factory: any workspace member whose role is in ``roles`` (checked against the DB every call)."""
    def dep(x_workspace_id: str | None = Header(default=None), user: m.User = Depends(current_user),
            db: Session = Depends(get_db)) -> Ctx:
        if not x_workspace_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu header X-Workspace-Id.")
        try:
            ws = uuid.UUID(x_workspace_id)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "X-Workspace-Id không hợp lệ.")
        member = db.scalar(select(m.Member).where(m.Member.workspace_id == ws, m.Member.user_id == user.id))
        if member is None or (roles and member.role not in roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Tài khoản không có quyền thực hiện thao tác này.")
        return Ctx(user=user, workspace_id=ws, role=member.role)
    return dep


master_read = role_ctx()  # any member of the workspace
master_write = role_ctx(*m.MASTER_WRITE_ROLES)
orders_read = role_ctx(*m.ORDERS_READ_ROLES)
orders_write = role_ctx(*m.ORDERS_WRITE_ROLES)


def module_ctx(module: str, write: bool = False):
    """Access guard driven by models.MODULE_ACCESS, e.g. Depends(module_ctx("wms", write=True))."""
    return role_ctx(*m.MODULE_ACCESS[module]["write" if write else "read"])
