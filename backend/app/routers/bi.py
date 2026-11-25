"""HTTP API of the bi module (owned by the bi agent). Mounted under /api/bi.

Public read-only API (API key, not JWT) lives in ``public_router`` and is included below at /api/bi/public/v1/*.
"""
from __future__ import annotations

import uuid
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit, module_ctx, role_ctx
from ..engines import bi as eng
from ..engines import bi_import as imp_eng
from ..models_bi import API_SCOPES, AlertAck, AlertRule, ApiKey, KpiTarget
from ..services import bi as svc
from ..services import bi_apikeys as keys_svc
from ..services import bi_audit as audit_svc
from ..services import bi_export as export_svc
from ..services import bi_import as import_svc
from ..services import inventory as inv
from ..services import orders as orders_svc
from ..services.sheets import SheetError
from .pnl import _period

router = APIRouter(prefix="/bi", tags=["bi"])
public_router = APIRouter(prefix="/public/v1", tags=["bi-public-api"])

bi_read = module_ctx("bi")
bi_write = module_ctx("bi", write=True)                              # Owner / Admin
import_ctx = role_ctx(*m.MASTER_WRITE_ROLES)                         # Owner / Admin / Manager
ack_ctx = role_ctx(*m.MASTER_WRITE_ROLES)


def _bad(message: str, errors: list[str] | None = None, status: int = 422):
    return HTTPException(status, {"message": message, "errors": errors or []})


def _conflict(message: str, current: dict):
    return HTTPException(409, {"message": message, "current": current})


def _current_month() -> str:
    return svc.vn_today().strftime("%Y-%m")


def _month(month: str | None) -> str:
    month = month or _current_month()
    if not eng.valid_month(month):
        raise _bad("Tháng không hợp lệ (định dạng YYYY-MM).")
    return month


def _file_response(f, filename: str, media: str, headers: dict | None = None) -> StreamingResponse:
    def gen():
        try:
            while chunk := f.read(64 * 1024):
                yield chunk
        finally:
            f.close()
    return StreamingResponse(gen(), media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"', **(headers or {})})


# ================================================================== dashboard

@router.get("/dashboard")
def dashboard(date_from: str, date_to: str, ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    return svc.dashboard(db, ctx.workspace_id, ctx.role, a, b)


# ================================================================== KPI by department

@router.get("/kpi")
def kpi_scorecard(month: str | None = None, ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    return svc.scorecard(db, ctx.workspace_id, ctx.role, _month(month))


@router.get("/kpi/catalog")
def kpi_catalog(month: str | None = None, ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    a, b = eng.month_bounds(_month(month))
    return {"kpis": svc.catalog(db, ctx.workspace_id, ctx.role, a, b), "departments": eng.DEPARTMENTS}


class RagIn(BaseModel):
    green_min: float = Field(gt=0, le=1000)
    amber_min: float = Field(gt=0, le=1000)
    cap: float = Field(gt=0, le=1000)


@router.get("/kpi/settings")
def get_rag(ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    return {**svc.get_thresholds(db, ctx.workspace_id), "defaults": eng.DEFAULT_RAG}


@router.put("/kpi/settings")
def put_rag(body: RagIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    errs = eng.validate_thresholds(body.green_min, body.amber_min, body.cap)
    if errs:
        raise _bad("Ngưỡng không hợp lệ.", errs)
    t = svc.save_thresholds(db, ctx.workspace_id, body.model_dump())
    audit(db, ctx, "bi.kpi_settings.update", "bi_setting", "rag", t)
    db.commit()
    return {**t, "defaults": eng.DEFAULT_RAG}


class TargetIn(BaseModel):
    department: str = Field(min_length=1, max_length=60)
    kpi_key: str = Field(min_length=1, max_length=80)
    month: str
    target: float
    target_max: float | None = None
    direction: Literal["up", "down", "range"] = "up"
    weight: float = Field(default=1, gt=0, le=100)
    owner_user_id: uuid.UUID | None = None
    note: str = Field(default="", max_length=300)
    version: int | None = None


def _validate_target(db: Session, ctx: Ctx, b: TargetIn) -> None:
    errs = []
    if not eng.valid_month(b.month):
        errs.append("Tháng không hợp lệ (YYYY-MM).")
    if b.direction == "up" and b.target <= 0:
        errs.append("Mục tiêu 'càng cao càng tốt' phải lớn hơn 0.")
    if b.direction == "down" and b.target < 0:
        errs.append("Mục tiêu trần ('càng thấp càng tốt') không được âm.")
    if b.direction == "range":
        if b.target_max is None:
            errs.append("Mục tiêu dạng khoảng cần cả giá trị tối thiểu và tối đa.")
        elif b.target_max < b.target:
            errs.append("Giá trị tối đa của khoảng phải ≥ giá trị tối thiểu.")
        if b.target < 0:
            errs.append("Khoảng mục tiêu không được âm.")
    elif b.target_max is not None:
        errs.append("Chỉ dùng 'tối đa' với kiểu khoảng.")
    if b.owner_user_id and db.get(m.Member, (ctx.workspace_id, b.owner_user_id)) is None:
        errs.append("Người phụ trách không phải thành viên của workspace.")
    if errs:
        raise _bad("Mục tiêu KPI không hợp lệ.", errs)


def _owner_names(db: Session, t: KpiTarget) -> dict:
    return svc.user_names(db, {t.owner_user_id})


@router.get("/kpi/targets")
def list_targets(month: str | None = None, ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    month = _month(month)
    rows = list(db.scalars(select(KpiTarget).where(KpiTarget.workspace_id == ctx.workspace_id, KpiTarget.month == month)
                           .order_by(KpiTarget.department, KpiTarget.kpi_key)))
    names = svc.user_names(db, {r.owner_user_id for r in rows})
    out = []
    for t in rows:
        # finance KPIs: a role without finance access must not even learn the targets of finance KPIs exist
        out.append(svc.target_dict(t, names))
    if ctx.role not in m.FINANCE_ROLES:
        out = [t for t in out if t["department"] != "Tài chính"]
    return out


@router.post("/kpi/targets", status_code=201)
def create_target(body: TargetIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    _validate_target(db, ctx, body)
    dept = eng.normalize_department(body.department)
    t = KpiTarget(workspace_id=ctx.workspace_id, department=dept, kpi_key=body.kpi_key.strip(), month=body.month, target=body.target,
                  target_max=body.target_max, direction=body.direction, weight=body.weight, owner_user_id=body.owner_user_id,
                  note=body.note, created_by=ctx.user.id)
    db.add(t)
    try:
        db.flush()
        audit(db, ctx, "bi.target.create", "kpi_target", t.id, {"department": dept, "kpi_key": t.kpi_key, "month": t.month,
                                                                "target": body.target, "direction": body.direction})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Đã có mục tiêu cho chỉ số này của phòng ban trong tháng; hãy sửa mục tiêu đó.")
    db.refresh(t)
    return svc.target_dict(t, _owner_names(db, t))


def _get_target(db: Session, ctx: Ctx, tid: uuid.UUID) -> KpiTarget:
    t = db.get(KpiTarget, tid)
    if t is None or t.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy mục tiêu KPI.")
    return t


@router.put("/kpi/targets/{tid}")
def update_target(tid: uuid.UUID, body: TargetIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    t = _get_target(db, ctx, tid)
    if body.version is None or body.version != t.version:
        raise _conflict("Mục tiêu đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", svc.target_dict(t, _owner_names(db, t)))
    _validate_target(db, ctx, body)
    dept = eng.normalize_department(body.department)
    t.department, t.kpi_key, t.month = dept, body.kpi_key.strip(), body.month
    t.target, t.target_max, t.direction, t.weight = body.target, body.target_max, body.direction, body.weight
    t.owner_user_id, t.note = body.owner_user_id, body.note
    t.version += 1
    audit(db, ctx, "bi.target.update", "kpi_target", t.id, {"target": body.target, "direction": body.direction})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Đã có mục tiêu cho chỉ số này của phòng ban trong tháng.")
    db.refresh(t)
    return svc.target_dict(t, _owner_names(db, t))


@router.delete("/kpi/targets/{tid}", status_code=204)
def delete_target(tid: uuid.UUID, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    t = _get_target(db, ctx, tid)
    audit(db, ctx, "bi.target.delete", "kpi_target", t.id, {"department": t.department, "kpi_key": t.kpi_key, "month": t.month})
    db.delete(t)
    db.commit()


class CopyIn(BaseModel):
    from_month: str
    to_month: str


@router.post("/kpi/targets/copy")
def copy_targets(body: CopyIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    if not (eng.valid_month(body.from_month) and eng.valid_month(body.to_month)) or body.from_month == body.to_month:
        raise _bad("Cần hai tháng hợp lệ và khác nhau (YYYY-MM).")
    ws = ctx.workspace_id
    src = list(db.scalars(select(KpiTarget).where(KpiTarget.workspace_id == ws, KpiTarget.month == body.from_month)))
    have = {(t.department, t.kpi_key) for t in db.scalars(select(KpiTarget).where(KpiTarget.workspace_id == ws, KpiTarget.month == body.to_month))}
    created = skipped = 0
    for t in src:
        if (t.department, t.kpi_key) in have:
            skipped += 1
            continue
        db.add(KpiTarget(workspace_id=ws, department=t.department, kpi_key=t.kpi_key, month=body.to_month, target=t.target,
                         target_max=t.target_max, direction=t.direction, weight=t.weight, owner_user_id=t.owner_user_id, note=t.note,
                         created_by=ctx.user.id))
        created += 1
    audit(db, ctx, "bi.target.copy", "kpi_target", "", {"from": body.from_month, "to": body.to_month, "created": created, "skipped": skipped})
    db.commit()
    return {"created": created, "skipped_existing": skipped}


# ================================================================== alerts (anomalies)

@router.get("/alerts")
def alerts(date_from: str, date_to: str, show: Literal["active", "all"] = "active", ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    res = svc.list_alerts(db, ctx.workspace_id, ctx.role, a, b)
    items = res["alerts"]
    hidden = sum(1 for x in items if x["status"] != "active")
    if show == "active":
        items = [x for x in items if x["status"] == "active"]
    return {"from": a, "to": b, "alerts": items, "hidden_count": hidden if show == "active" else 0, "rules": res["rules"],
            "modules": res["modules"],
            "counts": {s: sum(1 for x in res["alerts"] if x["severity"] == s and x["status"] == "active") for s in eng.SEVERITIES}}


class AckIn(BaseModel):
    module: str
    code: str
    fingerprint: str
    date_from: str
    date_to: str
    note: str = Field(default="", max_length=500)
    snooze_days: int | None = Field(default=None, ge=1, le=90)


@router.post("/alerts/ack", status_code=201)
def acknowledge(body: AckIn, ctx: Ctx = Depends(ack_ctx), db: Session = Depends(get_db)):
    a, b = _period(body.date_from, body.date_to)
    res = svc.list_alerts(db, ctx.workspace_id, ctx.role, a, b)
    alert = next((x for x in res["alerts"] if (x["module"], x["code"], x["fingerprint"]) == (body.module, body.code, body.fingerprint)), None)
    if alert is None:
        raise HTTPException(404, "Cảnh báo không còn tồn tại (điều kiện đã thay đổi) hoặc bạn không có quyền xem. Hãy tải lại danh sách.")
    snooze = svc.vn_today() + timedelta(days=body.snooze_days) if body.snooze_days else None
    row = AlertAck(workspace_id=ctx.workspace_id, module=alert["module"], code=alert["code"], fingerprint=alert["fingerprint"],
                   severity=alert["severity"], message=alert["message"], requires=alert.get("requires"), note=body.note.strip(), snooze_until=snooze, acknowledged_by=ctx.user.id)
    db.add(row)
    db.flush()
    audit(db, ctx, "bi.alert.ack", "alert", f"{row.module}/{row.code}"[:80], {"ack_id": row.id, "snooze_until": snooze.isoformat() if snooze else None,
                                                                        "note": row.note})
    db.commit()
    db.refresh(row)
    return svc._ack_dict(row, {ctx.user.id: ctx.user.full_name or ctx.user.email}, svc.vn_today())


@router.delete("/alerts/ack/{ack_id}")
def undo_ack(ack_id: int, ctx: Ctx = Depends(ack_ctx), db: Session = Depends(get_db)):
    row = db.get(AlertAck, ack_id)
    if row is None or row.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy bản ghi xác nhận.")
    if row.revoked_at is None:
        row.revoked_at, row.revoked_by = datetime.now(timezone.utc), ctx.user.id
        audit(db, ctx, "bi.alert.unack", "alert", f"{row.module}/{row.code}"[:80], {"ack_id": row.id})
        db.commit()
    return svc._ack_dict(row, svc.user_names(db, {row.acknowledged_by}), svc.vn_today())


@router.get("/alerts/acks")
def ack_history(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    res = svc.ack_history(db, ctx.workspace_id, limit, offset)
    if ctx.role not in m.FINANCE_ROLES:  # finance alerts' history is not for roles without finance access
        res["items"] = [i for i in res["items"] if not i.get("requires")]
    return res


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    kpi_key: str = Field(min_length=1, max_length=80)
    mode: Literal["change_pct", "absolute"] = "change_pct"
    operator: Literal["lt", "gt"] = "lt"
    warn_threshold: float | None = None
    danger_threshold: float | None = None
    enabled: bool = True
    note: str = Field(default="", max_length=300)
    version: int | None = None


def _check_rule(b: RuleIn) -> None:
    errs = eng.validate_rule(b.mode, b.operator, b.warn_threshold, b.danger_threshold)
    if errs:
        raise _bad("Quy tắc cảnh báo không hợp lệ.", errs)


@router.get("/alerts/rules")
def list_rules(ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    return [svc.rule_dict(r) for r in db.scalars(select(AlertRule).where(AlertRule.workspace_id == ctx.workspace_id).order_by(AlertRule.created_at))]


@router.post("/alerts/rules", status_code=201)
def create_rule(body: RuleIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    _check_rule(body)
    r = AlertRule(workspace_id=ctx.workspace_id, name=body.name.strip(), kpi_key=body.kpi_key.strip(), mode=body.mode, operator=body.operator,
                  warn_threshold=body.warn_threshold, danger_threshold=body.danger_threshold, enabled=body.enabled, note=body.note,
                  created_by=ctx.user.id)
    db.add(r)
    db.flush()
    audit(db, ctx, "bi.rule.create", "alert_rule", r.id, {"kpi_key": r.kpi_key, "mode": r.mode})
    db.commit()
    db.refresh(r)
    return svc.rule_dict(r)


def _get_rule(db: Session, ctx: Ctx, rid: uuid.UUID) -> AlertRule:
    r = db.get(AlertRule, rid)
    if r is None or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy quy tắc cảnh báo.")
    return r


@router.put("/alerts/rules/{rid}")
def update_rule(rid: uuid.UUID, body: RuleIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    r = _get_rule(db, ctx, rid)
    if body.version is None or body.version != r.version:
        raise _conflict("Quy tắc đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", svc.rule_dict(r))
    _check_rule(body)
    r.name, r.kpi_key, r.mode, r.operator = body.name.strip(), body.kpi_key.strip(), body.mode, body.operator
    r.warn_threshold, r.danger_threshold, r.enabled, r.note = body.warn_threshold, body.danger_threshold, body.enabled, body.note
    r.version += 1
    audit(db, ctx, "bi.rule.update", "alert_rule", r.id, {"enabled": r.enabled})
    db.commit()
    db.refresh(r)
    return svc.rule_dict(r)


@router.delete("/alerts/rules/{rid}", status_code=204)
def delete_rule(rid: uuid.UUID, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    r = _get_rule(db, ctx, rid)
    audit(db, ctx, "bi.rule.delete", "alert_rule", r.id, {"name": r.name, "kpi_key": r.kpi_key})
    db.delete(r)
    db.commit()


# ================================================================== audit log (Owner / Admin, read-only)

def _audit_filters(user_id: uuid.UUID | None, action: str | None, entity: str | None, entity_id: str | None, date_from: str | None,
                   date_to: str | None, q: str | None) -> dict:
    for d in (date_from, date_to):
        if d:
            try:
                date_cls.fromisoformat(d)
            except ValueError:
                raise _bad("Ngày không hợp lệ (YYYY-MM-DD).")
    if date_from and date_to and date_from > date_to:
        raise _bad("Ngày bắt đầu phải trước ngày kết thúc.")
    return {"user_id": user_id, "action": action, "entity": entity, "entity_id": entity_id, "date_from": date_from, "date_to": date_to, "q": q}


@router.get("/audit")
def audit_list(user_id: uuid.UUID | None = None, action: str | None = None, entity: str | None = None, entity_id: str | None = None,
               date_from: str | None = None, date_to: str | None = None, q: str | None = None, limit: int = Query(50, ge=1, le=200),
               offset: int = Query(0, ge=0), ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    f = _audit_filters(user_id, action, entity, entity_id, date_from, date_to, q)
    res = audit_svc.query(db, ctx.workspace_id, limit=limit, offset=offset, **f)
    res["notice"] = ("Nhật ký ở mức ứng dụng: do chính ứng dụng ghi khi người dùng thao tác. Không phải bằng chứng chống sửa đổi "
                     "(người có quyền truy cập trực tiếp cơ sở dữ liệu vẫn có thể thay đổi) và không ghi mọi thao tác đọc.")
    return res


@router.get("/audit/facets")
def audit_facets(ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    return audit_svc.facets(db, ctx.workspace_id)


AUDIT_EXPORT_CAP = 100_000
AUDIT_COLUMNS = ["id", "at", "user_name", "user_email", "action", "entity", "entity_id", "data"]


@router.get("/audit/export")
def audit_export(user_id: uuid.UUID | None = None, action: str | None = None, entity: str | None = None, entity_id: str | None = None,
                 date_from: str | None = None, date_to: str | None = None, q: str | None = None, ctx: Ctx = Depends(bi_write),
                 db: Session = Depends(get_db)):
    f = _audit_filters(user_id, action, entity, entity_id, date_from, date_to, q)
    fh, n = export_svc.rows_to_csv(AUDIT_COLUMNS, audit_svc.iter_rows(db, ctx.workspace_id, cap=AUDIT_EXPORT_CAP, **f))
    audit(db, ctx, "bi.audit.export", "audit_log", "", {"rows": n, "filters": {k: str(v) for k, v in f.items() if v}})
    db.commit()
    return _file_response(fh, f"audit-log-{svc.vn_today().isoformat()}.csv", "text/csv; charset=utf-8",
                          {"X-Row-Count": str(n), "X-Truncated": "1" if n >= AUDIT_EXPORT_CAP else "0"})


@router.get("/audit/{audit_id}")
def audit_detail(audit_id: int, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    r = db.get(m.AuditLog, audit_id)
    if r is None or r.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy bản ghi nhật ký.")
    u = db.get(m.User, r.user_id) if r.user_id else None
    return audit_svc.row_dict(r, {r.user_id: (u.full_name or u.email) if u else None}, {r.user_id: u.email if u else None})


# ================================================================== export

@router.get("/export")
def export_catalog(ctx: Ctx = Depends(bi_read)):
    ok = export_svc.allowed_entities(ctx.role)
    return {"entities": [{"entity": k, "label": v["label"], "access": v["access"], "columns": v["columns"], "allowed": k in ok}
                         for k, v in export_svc.ENTITIES.items()],
            "backup_allowed": ctx.role in m.FINANCE_ROLES, "backup_version": export_svc.BACKUP_VERSION}


@router.get("/export/backup")
def export_backup(include_audit: bool = False, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    ws = db.get(m.Workspace, ctx.workspace_id)
    fh, counts = export_svc.export_backup(db, ctx.workspace_id, ws.name if ws else "", include_audit)
    audit(db, ctx, "bi.backup", "workspace", ctx.workspace_id, {"tables": len(counts), "rows": sum(counts.values()), "include_audit": include_audit})
    db.commit()
    return _file_response(fh, f"comsflow-backup-{svc.vn_today().isoformat()}.json", "application/json")


@router.get("/export/{entity}")
def export_entity(entity: str, format: Literal["csv", "json"] = "csv", ctx: Ctx = Depends(bi_read), db: Session = Depends(get_db)):
    if entity not in export_svc.ENTITIES:
        raise HTTPException(404, "Không có dữ liệu xuất với tên này.")
    if entity not in export_svc.allowed_entities(ctx.role):
        raise HTTPException(403, "Dữ liệu này chỉ dành cho Owner/Admin (có thông tin giá vốn / tài chính).")
    fh, n = export_svc.export_entity(db, ctx.workspace_id, entity, format)
    audit(db, ctx, "bi.export", entity, "", {"format": format, "rows": n})
    db.commit()
    media = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    return _file_response(fh, f"{entity}-{svc.vn_today().isoformat()}.{format}", media, {"X-Row-Count": str(n)})


# ================================================================== import (Master Data only)

def _entity(entity: str) -> str:
    if entity not in imp_eng.COLUMNS:
        raise HTTPException(404, "Chỉ nhập được: products, partners, shops, warehouses.")
    return entity


@router.get("/import/{entity}/template")
def import_template(entity: str, ctx: Ctx = Depends(import_ctx)):
    entity = _entity(entity)
    from ..services.bi_export import rows_to_csv
    cols = imp_eng.TEMPLATES[entity]
    fh, _ = rows_to_csv(cols, iter([dict(zip(cols, imp_eng.EXAMPLES[entity]))]))
    return _file_response(fh, f"mau-nhap-{entity}.csv", "text/csv; charset=utf-8")


async def _read_upload(file: UploadFile) -> bytes:
    data = await file.read()
    if len(data) > get_settings().max_upload_bytes:
        raise HTTPException(413, "File vượt quá 40 MiB.")
    if not data:
        raise _bad("File rỗng.")
    return data


def _parse_upload(entity: str, data: bytes, filename: str) -> dict:
    try:
        rows = import_svc.read_rows(data, filename)
        return imp_eng.parse(entity, rows)
    except (SheetError, ValueError) as e:
        raise _bad(str(e))


@router.post("/import/{entity}/preview")
async def import_preview(entity: str, file: UploadFile = File(...), ctx: Ctx = Depends(import_ctx), db: Session = Depends(get_db)):
    entity = _entity(entity)
    parsed = _parse_upload(entity, await _read_upload(file), file.filename or "")
    pl = import_svc.plan(db, ctx.workspace_id, entity, parsed)
    return {**pl, "filename": file.filename, "items": pl["items"][:500], "items_truncated": max(0, len(pl["items"]) - 500),
            "errors": pl["errors"][:500], "errors_truncated": max(0, len(pl["errors"]) - 500),
            "notes": ["Chỉ tạo mới và cập nhật theo mã; không xóa dữ liệu nào.", "Ô để trống trong file không ghi đè giá trị hiện có."]}


@router.post("/import/{entity}/commit")
async def import_commit(entity: str, file: UploadFile = File(...), digest: str = Form(...), skip_errors: bool = Form(False),
                        ctx: Ctx = Depends(import_ctx), db: Session = Depends(get_db)):
    entity = _entity(entity)
    parsed = _parse_upload(entity, await _read_upload(file), file.filename or "")
    pl = import_svc.plan(db, ctx.workspace_id, entity, parsed)
    if digest != pl["digest"]:
        raise _bad("File khác với bản đã xem trước. Hãy xem trước lại rồi xác nhận.")
    if pl["errors"] and not skip_errors:
        raise _bad("File còn dòng lỗi; sửa file hoặc chọn bỏ qua dòng lỗi.", [f"Dòng {e['row']} ({e['field']}): {e['message']}" for e in pl["errors"][:30]])
    try:
        done = import_svc.apply(db, ctx.workspace_id, entity, parsed, pl)
        audit(db, ctx, "bi.import.commit", entity, "", {"filename": file.filename, "counts": pl["counts"], **done, "skipped_errors": len(pl["errors"])})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Dữ liệu vừa bị thay đổi bởi người khác (trùng mã). Hãy xem trước lại.")
    return {"entity": entity, "applied": done, "counts": pl["counts"], "skipped_rows": pl["error_rows"]}


# ================================================================== API keys

class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(min_length=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


@router.get("/api-keys")
def list_keys(ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(ApiKey).where(ApiKey.workspace_id == ctx.workspace_id).order_by(ApiKey.created_at.desc())))
    names = svc.user_names(db, {k.created_by for k in rows})
    return {"keys": [keys_svc.key_dict(k, names) for k in rows], "scopes": [{"scope": s, "label": keys_svc.SCOPE_LABEL[s]} for s in API_SCOPES],
            "rate_limit": {"requests": keys_svc.RATE_LIMIT, "per_seconds": int(keys_svc.RATE_WINDOW)}}


@router.post("/api-keys", status_code=201)
def create_key(body: KeyIn, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    bad = [s for s in body.scopes if s not in API_SCOPES]
    if bad:
        raise _bad("Phạm vi (scope) không hợp lệ.", [f"'{s}' không tồn tại; chọn trong: {', '.join(API_SCOPES)}" for s in bad])
    if not body.name.strip():
        raise _bad("Tên key không được để trống.")
    key, secret = keys_svc.create_key(db, ctx.workspace_id, ctx.user.id, body.name, body.scopes, body.expires_in_days)
    audit(db, ctx, "bi.api_key.create", "api_key", key.id, {"name": key.name, "scopes": key.scopes, "prefix": key.prefix})
    db.commit()
    db.refresh(key)
    return {**keys_svc.key_dict(key, {ctx.user.id: ctx.user.full_name or ctx.user.email}), "secret": secret,
            "notice": "Đây là lần duy nhất secret được hiển thị. Hệ thống chỉ lưu bản băm; nếu mất, hãy thu hồi và tạo key mới."}


@router.delete("/api-keys/{kid}")
def revoke_key(kid: uuid.UUID, ctx: Ctx = Depends(bi_write), db: Session = Depends(get_db)):
    k = db.get(ApiKey, kid)
    if k is None or k.workspace_id != ctx.workspace_id:
        raise HTTPException(404, "Không tìm thấy API key.")
    if k.revoked_at is None:
        k.revoked_at, k.revoked_by = datetime.now(timezone.utc), ctx.user.id
        audit(db, ctx, "bi.api_key.revoke", "api_key", k.id, {"name": k.name, "prefix": k.prefix})
        db.commit()
    return keys_svc.key_dict(k)


# ================================================================== public read-only API (X-API-Key)

class Principal:
    def __init__(self, workspace_id: uuid.UUID, key: ApiKey):
        self.workspace_id, self.key = workspace_id, key


def api_key_auth(scope: str | None):
    def dep(request: Request, response: Response, x_api_key: str | None = Header(default=None), db: Session = Depends(get_db)) -> Principal:
        client = request.client.host if request.client else "?"
        path = request.url.path
        fail_key = f"fail:{client}"
        if keys_svc.limiter.count(fail_key, keys_svc.RATE_WINDOW) >= keys_svc.FAIL_LIMIT:
            raise HTTPException(429, "Quá nhiều yêu cầu xác thực thất bại. Thử lại sau ít phút.", headers={"Retry-After": "60"})
        try:
            key = keys_svc.authenticate(db, x_api_key)
        except keys_svc.AuthFailure as f:
            keys_svc.limiter.hit(fail_key, 10**9, keys_svc.RATE_WINDOW)
            keys_svc.audit_failure(db, f.key, f.reason, path, client)
            raise HTTPException(401, f.message, headers={"WWW-Authenticate": "ApiKey"})
        ok, remaining, retry = keys_svc.limiter.hit(f"key:{key.id}", keys_svc.RATE_LIMIT, keys_svc.RATE_WINDOW)
        if not ok:
            keys_svc.audit_failure(db, key, "rate_limited", path, client, {"limit": keys_svc.RATE_LIMIT})
            raise HTTPException(429, f"Vượt giới hạn {keys_svc.RATE_LIMIT} yêu cầu/{int(keys_svc.RATE_WINDOW)} giây.",
                                headers={"Retry-After": str(int(retry) + 1), "X-RateLimit-Limit": str(keys_svc.RATE_LIMIT), "X-RateLimit-Remaining": "0"})
        if scope and scope not in (key.scopes or []):
            keys_svc.audit_failure(db, key, "scope_denied", path, client, {"required": scope})
            raise HTTPException(403, f"API key không có quyền '{scope}'.")
        response.headers["X-RateLimit-Limit"] = str(keys_svc.RATE_LIMIT)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        keys_svc.touch(db, key)
        return Principal(key.workspace_id, key)
    return dep


@public_router.get("/me")
def public_me(p: Principal = Depends(api_key_auth(None))):
    return {"name": p.key.name, "prefix": p.key.prefix, "scopes": p.key.scopes, "workspace_id": str(p.workspace_id),
            "expires_at": p.key.expires_at.isoformat() if p.key.expires_at else None}


@public_router.get("/orders/summary")
def public_orders_summary(date_from: str, date_to: str, p: Principal = Depends(api_key_auth("read:orders")), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    s = orders_svc.summary(db, p.workspace_id, a, b)
    return {"from": s["from"], "to": s["to"], "total_orders": s["total_orders"], "total_revenue": round(s["total_revenue"]),
            "channels": [{"channel": c["channel"], "orders": c["orders"], "qty": c["qty"], "revenue": round(c["revenue"]), "by_status": c["by_status"]}
                         for c in s["channels"]], "notes": s["notes"]}


@public_router.get("/orders")
def public_orders(date_from: str, date_to: str, channel: str | None = None, status: str | None = None, limit: int = Query(100, ge=1, le=500),
                  offset: int = Query(0, ge=0), p: Principal = Depends(api_key_auth("read:orders")), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    rows = orders_svc.collect(db, p.workspace_id, a, b, [c for c in (channel or "").split(",") if c] or None)
    if status:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: (r["date"], r["number"]), reverse=True)
    # no customer name / phone / address leave the system through the public API
    items = [{"channel": r["channel"], "number": r["number"], "date": r["date"], "status": r["status"], "quantity": r["qty"],
              "revenue": round(r["revenue"]), "product_codes": sorted(r["codes"]), "source": r["source"]} for r in rows[offset:offset + limit]]
    return {"total": len(rows), "limit": limit, "offset": offset, "items": items}


@public_router.get("/products")
def public_products(status: str | None = None, limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0),
                    p: Principal = Depends(api_key_auth("read:products")), db: Session = Depends(get_db)):
    stmt = select(m.Product).where(m.Product.workspace_id == p.workspace_id)
    if status:
        stmt = stmt.where(m.Product.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(m.Product.code).limit(limit).offset(offset))
    return {"total": total, "limit": limit, "offset": offset,
            "items": [{"code": x.code, "name": x.name, "category": x.category, "unit": x.unit, "status": x.status,
                       "skus": [{"sku_code": s.sku_code, "variation": s.variation, "list_price": s.list_price, "barcode": s.barcode, "status": s.status}
                                for s in x.skus]} for x in rows]}


@public_router.get("/stock")
def public_stock(warehouse_id: int | None = None, p: Principal = Depends(api_key_auth("read:stock")), db: Session = Depends(get_db)):
    if warehouse_id is not None:
        w = db.get(m.Warehouse, warehouse_id)
        if w is None or w.workspace_id != p.workspace_id:
            raise HTTPException(404, "Không tìm thấy kho.")
    lv = inv.stock_levels(db, p.workspace_id, warehouse_id)
    names = {x.code.upper(): x.name for x in db.scalars(select(m.Product).where(m.Product.workspace_id == p.workspace_id))}
    return {"warehouse_id": warehouse_id, "items": [{"product_code": c, "name": names.get(c, ""), "on_hand": lv.get(c, 0)} for c in sorted(set(lv) | set(names))]}


@public_router.get("/kpis")
def public_kpis(date_from: str, date_to: str, p: Principal = Depends(api_key_auth("read:kpis")), db: Session = Depends(get_db)):
    a, b = _period(date_from, date_to)
    res = svc.run_providers(db, p.workspace_id, a, b, with_alerts=False)
    kpis = [k for k in res["kpis"] if not k.get("requires")]  # finance-restricted KPIs never leave through an API key
    return {"from": a, "to": b, "kpis": [{k: v for k, v in x.items() if k != "requires"} for x in kpis],
            "modules": [{"module": x["module"], "status": x["status"]} for x in res["modules"]],
            "notes": ["Chỉ số tài chính (GMV, lợi nhuận, tỷ lệ chi phí) không được cung cấp qua API key."]}


router.include_router(public_router)
