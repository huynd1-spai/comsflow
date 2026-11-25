"""Read-only queries over the application audit log (models.AuditLog)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session

from .. import models as m
from .bi import VN_TZ, user_names


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filters(ws: uuid.UUID, user_id: uuid.UUID | None, action: str | None, entity: str | None, entity_id: str | None,
             date_from: str | None, date_to: str | None, q: str | None):
    conds = [m.AuditLog.workspace_id == ws]
    if user_id:
        conds.append(m.AuditLog.user_id == user_id)
    if action:
        conds.append(m.AuditLog.action.like(_esc(action.strip()) + "%", escape="\\"))
    if entity:
        conds.append(m.AuditLog.entity == entity.strip())
    if entity_id:
        conds.append(m.AuditLog.entity_id == entity_id.strip())
    if date_from:  # days are Vietnam calendar days (UTC+7)
        conds.append(m.AuditLog.at >= datetime.combine(date.fromisoformat(date_from), datetime.min.time(), tzinfo=VN_TZ))
    if date_to:
        conds.append(m.AuditLog.at < datetime.combine(date.fromisoformat(date_to) + timedelta(days=1), datetime.min.time(), tzinfo=VN_TZ))
    if q and q.strip():
        like = "%" + _esc(q.strip()) + "%"
        conds.append(m.AuditLog.action.ilike(like, escape="\\") | m.AuditLog.entity.ilike(like, escape="\\")
                     | m.AuditLog.entity_id.ilike(like, escape="\\") | cast(m.AuditLog.data, Text).ilike(like, escape="\\"))
    return conds


def row_dict(r: m.AuditLog, names: dict, emails: dict | None = None) -> dict:
    return {"id": r.id, "at": r.at.isoformat() if r.at else None, "user_id": str(r.user_id) if r.user_id else None,
            "user_name": names.get(r.user_id) if r.user_id else "Hệ thống", "user_email": (emails or {}).get(r.user_id),
            "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "data": r.data or {}}


def query(db: Session, ws: uuid.UUID, *, user_id=None, action=None, entity=None, entity_id=None, date_from=None, date_to=None, q=None,
          limit: int = 50, offset: int = 0) -> dict:
    conds = _filters(ws, user_id, action, entity, entity_id, date_from, date_to, q)
    total = db.scalar(select(func.count()).select_from(m.AuditLog).where(*conds)) or 0
    rows = list(db.scalars(select(m.AuditLog).where(*conds).order_by(m.AuditLog.at.desc(), m.AuditLog.id.desc()).limit(limit).offset(offset)))
    names = user_names(db, {r.user_id for r in rows})
    return {"total": total, "limit": limit, "offset": offset, "items": [row_dict(r, names) for r in rows]}


def iter_rows(db: Session, ws: uuid.UUID, *, cap: int, **filters):
    """Rows for CSV export, newest first, fetched in chunks."""
    conds = _filters(ws, filters.get("user_id"), filters.get("action"), filters.get("entity"), filters.get("entity_id"),
                     filters.get("date_from"), filters.get("date_to"), filters.get("q"))
    stmt = select(m.AuditLog).where(*conds).order_by(m.AuditLog.at.desc(), m.AuditLog.id.desc()).limit(cap)
    users = {u.id: u for u in db.scalars(select(m.User).join(m.Member, m.Member.user_id == m.User.id).where(m.Member.workspace_id == ws))}
    names = {i: (u.full_name or u.email) for i, u in users.items()}
    emails = {i: u.email for i, u in users.items()}
    for r in db.execute(stmt.execution_options(yield_per=1000)).scalars():
        yield row_dict(r, names, emails)


def facets(db: Session, ws: uuid.UUID) -> dict:
    actions = [a for a, in db.execute(select(m.AuditLog.action).where(m.AuditLog.workspace_id == ws).distinct().order_by(m.AuditLog.action))]
    entities = [e for e, in db.execute(select(m.AuditLog.entity).where(m.AuditLog.workspace_id == ws, m.AuditLog.entity != "").distinct()
                                       .order_by(m.AuditLog.entity))]
    uids = [u for u, in db.execute(select(m.AuditLog.user_id).where(m.AuditLog.workspace_id == ws, m.AuditLog.user_id.is_not(None)).distinct())]
    names = user_names(db, set(uids))
    return {"actions": actions, "prefixes": sorted({a.split(".")[0] for a in actions}), "entities": entities,
            "users": sorted(({"id": str(u), "name": names.get(u, str(u))} for u in uids), key=lambda x: x["name"].lower())}
