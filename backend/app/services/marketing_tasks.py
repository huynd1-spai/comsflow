"""Video / LIVE / follow-up work items (reference flow): deadline and owner, free status changes, no booking or metrics required."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines.marketing_costs import vn_today
from ..engines.marketing_koc import url_error
from . import marketing as svc
from .marketing_data import koc_directory

TASK_TYPES = ("video", "live", "followup")
TASK_STATUSES = ("Chưa thực hiện", "Đang thực hiện", "Đã đăng", "Hoàn thành", "Quá hạn")
DONE = ("Đã đăng", "Hoàn thành")
TYPE_LABEL = {"video": "Video TikTok", "live": "Livestream", "followup": "Follow-up"}
FIELDS = ("koc_partner_id", "booking_id", "type", "title", "deadline", "posted_date", "url", "status", "owner_name", "views", "notes")


def is_overdue(deadline: date | None, status: str, today: date) -> bool:
    """Computed on top of the manual "Quá hạn" status: a past deadline on unfinished work."""
    return status == "Quá hạn" or bool(deadline and deadline < today and status not in DONE)


def task_dict(t: mk.ContentTask, koc: dict, labels: dict[str, str], today: date) -> dict:
    k = koc.get(str(t.koc_partner_id))
    return {"id": str(t.id), "koc_partner_id": str(t.koc_partner_id) if t.koc_partner_id else None, "koc_name": k.partner.name if k else None,
            "booking_id": str(t.booking_id) if t.booking_id else None, "booking_label": labels.get(str(t.booking_id)), "type": t.type,
            "type_label": TYPE_LABEL.get(t.type, t.type), "title": t.title, "deadline": svc.iso(t.deadline), "posted_date": svc.iso(t.posted_date),
            "url": t.url, "status": t.status, "owner_name": t.owner_name, "views": t.views, "notes": t.notes, "version": t.version,
            "overdue": is_overdue(t.deadline, t.status, today)}


def list_tasks(db: Session, ws: uuid.UUID, *, koc_id: uuid.UUID | None = None, booking_id: uuid.UUID | None = None, type_: str = "",
               status: str = "", owner: str = "", overdue: bool = False, q: str = "", today: date | None = None) -> dict:
    today = today or vn_today()
    T = mk.ContentTask
    stmt = select(T).where(T.workspace_id == ws, T.archived_at.is_(None))
    if koc_id:
        stmt = stmt.where(T.koc_partner_id == koc_id)
    if booking_id:
        stmt = stmt.where(T.booking_id == booking_id)
    if type_:
        stmt = stmt.where(T.type == type_)
    if status:
        stmt = stmt.where(T.status == status)
    if owner:
        stmt = stmt.where(T.owner_name == owner)
    directory, labels = koc_directory(db, ws), svc.booking_labels(db, ws)
    items = [task_dict(t, directory, labels, today) for t in db.scalars(stmt.order_by(T.deadline.asc().nullslast(), T.created_at.desc()).limit(3000))]
    if overdue:
        items = [i for i in items if i["overdue"]]
    if q.strip():
        needle = q.strip().lower()
        items = [i for i in items if any(needle in str(i[k] or "").lower() for k in ("title", "koc_name", "url", "owner_name"))]
    return {"items": items[:1000], "total": len(items), "overdue": sum(1 for i in items if i["overdue"]),
            "counts": {s: sum(1 for i in items if i["status"] == s) for s in TASK_STATUSES}, "statuses": list(TASK_STATUSES),
            "owners": sorted({o for o in db.scalars(select(T.owner_name).where(T.workspace_id == ws, T.archived_at.is_(None))) if o})}


def _clean(db: Session, ws: uuid.UUID, d: dict) -> dict:
    out = {k: d.get(k) for k in FIELDS}
    for key, limit in (("title", 300), ("url", 700), ("owner_name", 120)):
        out[key] = str(out[key] or "").strip()[:limit]
    out["notes"], out["status"] = out["notes"] or "", out["status"] or TASK_STATUSES[0]
    errs = []
    if out["type"] not in TASK_TYPES:
        errs.append("Hình thức phải là Video, LIVE hoặc Follow-up.")
    if out["status"] not in TASK_STATUSES:
        errs.append("Trạng thái công việc không hợp lệ.")
    if out["views"] is not None and not 0 <= out["views"] <= 10**13:
        errs.append("Lượt xem phải là số nguyên không âm.")
    e = url_error(out["url"], "Link bài / video")
    if e:
        errs.append(e)
    if out["booking_id"]:
        b = svc.own(db, mk.Booking, out["booking_id"], ws, "booking")
        out["koc_partner_id"] = out["koc_partner_id"] or b.koc_partner_id
        if b.koc_partner_id != out["koc_partner_id"]:
            errs.append("Booking không thuộc KOC đã chọn.")
    if out["koc_partner_id"]:
        svc.get_partner(db, ws, out["koc_partner_id"], "koc", "KOC")
    if not out["koc_partner_id"] and not out["title"]:
        errs.append("Nhập tiêu đề công việc hoặc chọn KOC.")
    if errs:
        raise svc.fail(errs, "Công việc không hợp lệ.")
    return out


def _view(db: Session, ws: uuid.UUID, t: mk.ContentTask) -> dict:
    return task_dict(t, koc_directory(db, ws), svc.booking_labels(db, ws), vn_today())


def _log(db: Session, ctx: Ctx, action: str, t: mk.ContentTask, extra: dict | None = None) -> None:
    audit(db, ctx, f"marketing.task.{action}", "content_task", t.id,
          {"koc_id": str(t.koc_partner_id) if t.koc_partner_id else None, "title": t.title, **(extra or {})})


def create_task(db: Session, ctx: Ctx, d: dict) -> dict:
    t = mk.ContentTask(workspace_id=ctx.workspace_id, **_clean(db, ctx.workspace_id, d))
    db.add(t)
    db.flush()
    _log(db, ctx, "create", t)
    db.commit()
    return _view(db, ctx.workspace_id, t)


def _get(db: Session, ws: uuid.UUID, task_id: uuid.UUID) -> mk.ContentTask:
    t = svc.own(db, mk.ContentTask, task_id, ws, "công việc")
    if t.archived_at is not None:
        raise HTTPException(409, "Công việc đã lưu trữ.")
    return t


def update_task(db: Session, ctx: Ctx, task_id: uuid.UUID, d: dict) -> dict:
    ws = ctx.workspace_id
    t = _get(db, ws, task_id)
    svc.check_version(t, d.get("version"), _view(db, ws, t), "Công việc")
    previous = t.status
    for key, value in _clean(db, ws, d).items():
        setattr(t, key, value)
    t.version += 1
    _log(db, ctx, "update", t, {"from": previous, "to": t.status})
    db.commit()
    return _view(db, ws, t)


def archive_task(db: Session, ctx: Ctx, task_id: uuid.UUID) -> None:
    t = _get(db, ctx.workspace_id, task_id)
    t.archived_at, t.version = datetime.now(timezone.utc), t.version + 1
    _log(db, ctx, "archive", t)
    db.commit()
