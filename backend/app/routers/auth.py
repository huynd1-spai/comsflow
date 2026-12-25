import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import current_user
from ..core.security import create_token, hash_password, verify_password
from ..services.production_base import drop_grant

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    full_name: str = Field(default="", max_length=150)
    workspace_name: str = Field(default="ComsFlow", max_length=150)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


def _me(db: Session, user: m.User) -> dict:
    rows = db.execute(select(m.Workspace, m.Member.role).join(m.Member, m.Member.workspace_id == m.Workspace.id)
                      .where(m.Member.user_id == user.id)).all()
    return {"id": str(user.id), "email": user.email, "full_name": user.full_name,
            "workspaces": [{"id": str(w.id), "name": w.name, "role": role, "finance_access": role in m.FINANCE_ROLES,
                            "can": {"finance": role in m.FINANCE_ROLES, "master_write": role in m.MASTER_WRITE_ROLES,
                                    "orders_read": role in m.ORDERS_READ_ROLES, "orders_write": role in m.ORDERS_WRITE_ROLES,
                                    "modules": m.module_can(role)}}
                           for w, role in rows]}


@router.post("/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if not get_settings().allow_register:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Đăng ký đang bị tắt.")
    email = body.email.lower()
    if db.scalar(select(m.User).where(m.User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email đã được sử dụng.")
    user = m.User(email=email, full_name=body.full_name, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    ws = m.Workspace(name=body.workspace_name, owner_id=user.id)
    db.add(ws)
    db.flush()
    db.add(m.Member(workspace_id=ws.id, user_id=user.id, role="owner"))
    db.commit()
    return {"token": create_token(str(user.id)), "me": _me(db, user)}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(m.User).where(m.User.email == body.email.lower()))
    if not user or not user.is_active or not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sai email hoặc mật khẩu.")
    return {"token": create_token(str(user.id)), "me": _me(db, user)}


@router.get("/me")
def me(user: m.User = Depends(current_user), db: Session = Depends(get_db)):
    return _me(db, user)


class MemberIn(BaseModel):
    email: EmailStr
    role: str


@router.post("/workspaces/{workspace_id}/members", status_code=201)
def add_member(workspace_id: uuid.UUID, body: MemberIn, user: m.User = Depends(current_user), db: Session = Depends(get_db)):
    if body.role not in m.ROLES:
        raise HTTPException(422, "Vai trò không hợp lệ.")
    mine = db.scalar(select(m.Member).where(m.Member.workspace_id == workspace_id, m.Member.user_id == user.id))
    if not mine or mine.role not in m.FINANCE_ROLES:
        raise HTTPException(403, "Chỉ Owner/Admin được cấp quyền.")
    target = db.scalar(select(m.User).where(m.User.email == body.email.lower()))
    if not target:
        raise HTTPException(404, "Chưa có tài khoản với email này; hãy tạo tài khoản trước.")
    existing = db.get(m.Member, (workspace_id, target.id))
    if (body.role == "owner" or (existing and existing.role == "owner")) and mine.role != "owner":
        raise HTTPException(403, "Chỉ Owner được cấp hoặc thay đổi vai trò Owner.")
    if existing and existing.role == "owner" and body.role != "owner":
        owners = db.scalar(select(func.count()).select_from(m.Member).where(m.Member.workspace_id == workspace_id, m.Member.role == "owner"))
        if owners <= 1:
            raise HTTPException(409, "Workspace phải còn ít nhất một Owner.")
    if not existing or existing.role != body.role:
        drop_grant(db, workspace_id, target.id)
    if existing:
        existing.role = body.role
    else:
        db.add(m.Member(workspace_id=workspace_id, user_id=target.id, role=body.role))
    db.commit()
    return {"ok": True}
