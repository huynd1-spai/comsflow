"""Sample production (DB glue): sample files, versions, acceptance rounds, locking a version and market notes."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import production as eng
from ..engines import production_samples as rules
from ..models_production import Order, SalesLine
from ..models_production_quality import (LineBinding, ProductionFile, Sample, SampleMarketNote, SampleReview, SampleVersion)
from . import production as svc
from . import production_base as base
from . import production_imports as imports
from .production import bad, conflict, user_name

HEADER_FIELDS = ("name", "temp_code", "product_code", "category", "goods_type", "season", "owner_name", "workshop", "due_date")


# ---------------------------------------------------------------- reading

def get_sample(db: Session, ws: uuid.UUID, sample_id: uuid.UUID, for_update: bool = False) -> Sample:
    q = select(Sample).where(Sample.id == sample_id, Sample.workspace_id == ws)
    s = db.scalar(q.with_for_update().execution_options(populate_existing=True) if for_update else q)
    if s is None:
        raise HTTPException(404, "Không tìm thấy mẫu.")
    return s


def get_version(db: Session, ws: uuid.UUID, version_id: uuid.UUID) -> SampleVersion:
    v = db.scalar(select(SampleVersion).where(SampleVersion.id == version_id, SampleVersion.workspace_id == ws)
                  .execution_options(populate_existing=True))
    if v is None:
        raise HTTPException(404, "Không tìm thấy phiên bản mẫu.")
    return v


def versions_of(db: Session, sample_id: uuid.UUID) -> list[SampleVersion]:
    return list(db.scalars(select(SampleVersion).where(SampleVersion.sample_id == sample_id).order_by(SampleVersion.seq)
                           .execution_options(populate_existing=True)))


def version_files(db: Session, ws: uuid.UUID, v: SampleVersion) -> list[ProductionFile]:
    """The files of a version are the ones its content lists (a later version may keep files of an earlier one)."""
    ids = [uuid.UUID(x) for x in v.content.get("file_ids") or []]
    if not ids:
        return []
    rows = {f.id: f for f in db.scalars(select(ProductionFile).where(ProductionFile.workspace_id == ws, ProductionFile.id.in_(ids)))}
    return [rows[i] for i in ids if i in rows]


def version_label(sample_code: str, seq: int) -> str:
    return f"{sample_code} v{seq}"


def labels(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, dict]:
    """{version id: {label, sample_id, product_code, seq, hash, snapshot}} of every locked version of the workspace."""
    out = {}
    for v, s in db.execute(select(SampleVersion, Sample).join(Sample, Sample.id == SampleVersion.sample_id)
                           .where(SampleVersion.workspace_id == ws, SampleVersion.state == "approved")):
        out[v.id] = {"label": version_label(s.code, v.seq), "sample_id": s.id, "sample_code": s.code, "seq": v.seq,
                     "hash": v.snapshot_hash, "snapshot": v.snapshot, "effective": s.effective_version_id == v.id}
    return out


def version_dict(db: Session, ws: uuid.UUID, s: Sample, v: SampleVersion) -> dict:
    files = [base.file_dict(f) for f in version_files(db, ws, v)]
    gaps = rules.approval_gaps(header_dict(s), v.content, files) if v.state == "draft" else []
    return {"id": str(v.id), "seq": v.seq, "label": version_label(s.code, v.seq), "state": v.state, "version": v.version,
            "content": {**rules.EMPTY_CONTENT, **v.content}, "files": files, "approval_gaps": gaps,
            "review_gaps": rules.review_gaps(v.content, files) if v.state == "draft" else [],
            "snapshot": v.snapshot, "snapshot_hash": v.snapshot_hash, "approved_by": v.approved_name,
            "approved_at": v.approved_at.isoformat() if v.approved_at else None, "change_reason": v.change_reason,
            "effective": s.effective_version_id == v.id}


def header_dict(s: Sample) -> dict:
    return {"id": str(s.id), "code": s.code, "temp_code": s.temp_code, "product_code": s.product_code, "name": s.name,
            "category": s.category, "goods_type": s.goods_type, "season": s.season, "owner_name": s.owner_name,
            "workshop": s.workshop, "due_date": s.due_date.isoformat() if s.due_date else None, "status": s.status,
            "status_changed_at": s.status_changed_at.isoformat() if s.status_changed_at else None,
            "status_age_days": (eng.vn_today() - eng.vn_day(s.status_changed_at)).days if s.status_changed_at else 0,
            "revision_rounds": s.revision_rounds, "version": s.version,
            "effective_version_id": str(s.effective_version_id) if s.effective_version_id else None}


def _orders_using(db: Session, ws: uuid.UUID, version_ids: list[uuid.UUID]) -> list[dict]:
    if not version_ids:
        return []
    latest: dict[tuple, LineBinding] = {}
    for b in db.scalars(select(LineBinding).where(LineBinding.workspace_id == ws).order_by(LineBinding.id)):
        latest[(b.order_id, b.line_id)] = b
    wanted = set(version_ids)
    used: dict[uuid.UUID, set] = {}
    for (order_id, _), b in latest.items():
        if b.sample_version_id in wanted:
            used.setdefault(order_id, set()).add(b.sample_version_id)
    if not used:
        return []
    seqs = dict(db.execute(select(SampleVersion.id, SampleVersion.seq).where(SampleVersion.id.in_(wanted))).all())
    return [{"id": str(o.id), "code": o.code, "supplier": o.supplier_name, "versions": sorted(f"v{seqs[x]}" for x in used[o.id])}
            for o in db.scalars(select(Order).where(Order.id.in_(used)).order_by(Order.ordered_at.desc()))]


def list_samples(db: Session, ws: uuid.UUID, q: str = "", status: str = "", owner: str = "", page: int = 1, page_size: int = 20) -> dict:
    where = [Sample.workspace_id == ws]
    if status:
        where.append(Sample.status == status)
    if owner:
        where.append(Sample.owner_name == owner)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        where.append(or_(*[func.lower(c).like(like) for c in (Sample.code, Sample.temp_code, Sample.product_code, Sample.name,
                                                              Sample.season, Sample.owner_name, Sample.workshop)]))
    page, page_size = max(1, page), max(1, min(100, page_size))
    total = db.scalar(select(func.count()).select_from(Sample).where(*where))
    rows = list(db.scalars(select(Sample).where(*where).order_by(Sample.created_at.desc(), Sample.code.desc())
                           .offset((page - 1) * page_size).limit(page_size)))
    items = []
    for s in rows:
        versions = versions_of(db, s.id)
        working = next((v for v in reversed(versions) if v.state == "draft"), None)
        effective = next((v for v in versions if v.id == s.effective_version_id), None)
        source = working or effective
        files = version_files(db, ws, source) if source else []
        photo = next((f for f in files if f.kind in ("reference", "actual") and f.mime.startswith("image/")), None)
        items.append({**header_dict(s), "working_seq": working.seq if working else None,
                      "effective_seq": effective.seq if effective else None,
                      "photo_url": f"/production/files/{photo.id}/data" if photo else None,
                      "orders": _orders_using(db, ws, [v.id for v in versions if v.state == "approved"])[:10]})
    counts = dict(db.execute(select(Sample.status, func.count()).where(Sample.workspace_id == ws).group_by(Sample.status)).all())
    owners = sorted(x for x in db.scalars(select(Sample.owner_name).where(Sample.workspace_id == ws).distinct()) if x)
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "counts": {st: counts.get(st, 0) for st in rules.SAMPLE_STATUSES}, "owners": owners,
            "statuses": list(rules.SAMPLE_STATUSES), "file_kinds": rules.FILE_KINDS}


def internal_sales(db: Session, ws: uuid.UUID, product_code: str) -> dict:
    """The company's own confirmed sales of the product code, with the period they cover. Market notes are never mixed in."""
    if not product_code:
        return {"period_start": None, "period_end": None, "total": 0, "rows": [], "note": "Mẫu chưa ánh xạ mã sản phẩm."}
    data = imports.sales_variants(db, ws)
    mine = [r for r in data["variants"] if r["sku"].upper() == product_code.upper()]
    first, last = db.execute(select(func.min(SalesLine.sale_date), func.max(SalesLine.sale_date))
                             .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True))).one()
    return {"period_start": first.isoformat() if first else None, "period_end": last.isoformat() if last else None,
            "last_full_day": data["last_full_day"], "total": sum(r["qty"] for r in mine),
            "rows": [{k: r[k] for k in ("color", "size", "qty", "r2", "r7", "signal")} for r in mine],
            "note": svc.SALES_SOURCE_NOTE}


def detail(db: Session, ws: uuid.UUID, sample_id: uuid.UUID) -> dict:
    s = get_sample(db, ws, sample_id)
    versions = versions_of(db, s.id)
    reviews = db.scalars(select(SampleReview).where(SampleReview.sample_id == s.id).order_by(SampleReview.id))
    notes = db.scalars(select(SampleMarketNote).where(SampleMarketNote.sample_id == s.id).order_by(SampleMarketNote.id.desc()))
    return {**header_dict(s), "versions": [version_dict(db, ws, s, v) for v in versions],
            "reviews": [{"id": r.id, "version_id": str(r.version_id), "round": r.round_no, "decision": r.decision,
                         "failed_points": r.failed_points, "note": r.note, "requested_by": r.requested_by,
                         "evidence_ids": r.evidence_ids, "checklist": r.checklist, "sales_snapshot": r.sales_snapshot,
                         "actor": r.actor_name, "at": r.at.isoformat()} for r in reviews],
            "market_notes": [{**n.body, "id": n.id, "observed_on": n.observed_on.isoformat(), "source": n.source,
                              "by": n.actor_name, "at": n.at.isoformat()} for n in notes],
            "internal_sales": internal_sales(db, ws, s.product_code),
            "orders": _orders_using(db, ws, [v.id for v in versions if v.state == "approved"]),
            "history": base.events_of(db, ws, "sample", s.id)}


# ---------------------------------------------------------------- writing

def _clean_header(d: dict) -> dict:
    out = {k: (v.strip() if isinstance(v, str) else v) for k, v in d.items() if k in HEADER_FIELDS}
    errs = []
    if "name" in out and not 1 <= len(out["name"] or "") <= 300:
        errs.append("Tên mẫu dài 1–300 ký tự.")
    if out.get("goods_type") not in (None, "", *eng.GOODS_TYPES):
        errs.append("Loại hàng chỉ nhận In hoặc Trơn.")
    for k, limit in (("temp_code", 90), ("product_code", 60), ("category", 120), ("season", 120), ("owner_name", 200), ("workshop", 200)):
        if len(out.get(k) or "") > limit:
            errs.append(f"{k} tối đa {limit} ký tự.")
    if errs:
        bad("Hồ sơ mẫu chưa hợp lệ.", errs)
    if "product_code" in out:
        out["product_code"] = eng.code_of(out["product_code"] or "")
    if "goods_type" in out:
        out["goods_type"] = out["goods_type"] or None
    for k in ("temp_code", "category", "season", "owner_name", "workshop"):
        if k in out:
            out[k] = out[k] or ""
    return out


def create_sample(db: Session, ctx: Ctx, data: dict) -> Sample:
    header = _clean_header(data)
    if "name" not in header:
        bad("Cần tên mẫu.")
    svc.lock(db, f"prd-sample-code:{ctx.workspace_id}")
    used = db.scalars(select(Sample.code).where(Sample.workspace_id == ctx.workspace_id))
    s = Sample(id=uuid.uuid4(), workspace_id=ctx.workspace_id, code=eng.next_code("SAM-", used, 3), status=rules.IDEA,
               revision_rounds=0, version=1, created_by=ctx.user.id)
    for k, v in header.items():
        setattr(s, k, v)
    s.owner_name = s.owner_name or user_name(ctx)
    db.add(s)
    db.flush()
    v = SampleVersion(id=uuid.uuid4(), workspace_id=ctx.workspace_id, sample_id=s.id, seq=1, state="draft",
                      content=dict(rules.EMPTY_CONTENT), version=1, created_by=ctx.user.id)
    db.add(v)
    db.flush()
    db.refresh(s)
    base.record(db, ctx, "sample", s.id, "create", data={"code": s.code, "name": s.name})
    return s


def _check(row: Any, expected: int, what: str) -> None:
    if row.version != expected:
        conflict(f"{what} vừa được người khác thay đổi. Hãy tải lại.")


def update_header(db: Session, ctx: Ctx, sample_id: uuid.UUID, expected: int, patch: dict) -> Sample:
    s = get_sample(db, ctx.workspace_id, sample_id, for_update=True)
    _check(s, expected, "Hồ sơ mẫu")
    header = _clean_header(patch)
    locked = any(v.state == "approved" for v in versions_of(db, s.id))
    if locked and any(k in header and header[k] != getattr(s, k) for k in ("product_code", "goods_type", "name")):
        conflict("Mẫu đã có phiên bản chốt: không đổi tên, mã sản phẩm hay loại hàng của hồ sơ. Tạo mẫu mới nếu là sản phẩm khác.")
    if s.status == rules.REVIEW and any(k in header and header[k] != getattr(s, k) for k in ("product_code", "goods_type", "name")):
        conflict("Mẫu đang nghiệm thu: không đổi định danh. Trả lại chỉnh sửa trước.")
    before = header_dict(s)
    for k, v in header.items():
        setattr(s, k, v)
    s.version += 1
    db.flush()
    base.record(db, ctx, "sample", s.id, "update", data={"before": before, "after": header_dict(s)})
    return s


def _draft_for_edit(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int) -> tuple[Sample, SampleVersion]:
    v = get_version(db, ctx.workspace_id, version_id)
    s = get_sample(db, ctx.workspace_id, v.sample_id, for_update=True)
    v = get_version(db, ctx.workspace_id, version_id)  # re-read under the sample lock
    if v.state != "draft":
        conflict("Phiên bản đã chốt là bất biến. Tạo phiên bản mới để thay đổi.")
    _check(v, expected, "Phiên bản mẫu")
    if s.status == rules.REVIEW:
        conflict("Mẫu đang nghiệm thu nên nội dung bị khóa. Trả lại chỉnh sửa trước khi sửa.")
    return s, v


def save_content(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int, content: dict) -> SampleVersion:
    s, v = _draft_for_edit(db, ctx, version_id, expected)
    new = {**rules.EMPTY_CONTENT, **{k: x for k, x in content.items() if k in rules.EMPTY_CONTENT and k != "file_ids"},
           "file_ids": v.content.get("file_ids", [])}
    errs = rules.content_errors(new)
    if errs:
        bad("Thông số mẫu chưa hợp lệ.", errs[:40])
    own = {str(f.id) for f in version_files(db, ctx.workspace_id, v)}
    for m in new["measurements"]:
        if m.get("guide_file_id") and m["guide_file_id"] not in own:
            bad(f"Điểm đo {m.get('code')}: ảnh minh họa không thuộc phiên bản mẫu này.")
    before = dict(v.content)
    v.content, v.version = new, v.version + 1
    db.flush()
    base.record(db, ctx, "sample", s.id, "edit_version", data={"seq": v.seq, "before": before, "after": new})
    return v


def add_files(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int, files: list[tuple[str, bytes]], kind: str, color: str,
              note: str, business_date: date | None) -> SampleVersion:
    if kind not in rules.FILE_KINDS:
        bad("Loại tài liệu mẫu không hợp lệ.")
    s, v = _draft_for_edit(db, ctx, version_id, expected) if kind != "reject_evidence" else _evidence_target(db, ctx, version_id, expected)
    rows = base.store_files(db, ctx, files, {"sample_version_id": v.id}, kind, color.strip(), note, business_date,
                            allow_pdf=kind == "techpack")
    if kind != "reject_evidence":
        v.content = {**v.content, "file_ids": [*v.content.get("file_ids", []), *[str(r.id) for r in rows]]}
        v.version += 1
    db.flush()
    base.record(db, ctx, "sample", s.id, "add_files", data={"seq": v.seq, "kind": kind, "files": [r.sha256 for r in rows]})
    return v


def _evidence_target(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int) -> tuple[Sample, SampleVersion]:
    """Reviewers attach "failed point" photos while the sample is in review (the content itself stays locked)."""
    v = get_version(db, ctx.workspace_id, version_id)
    s = get_sample(db, ctx.workspace_id, v.sample_id, for_update=True)
    if v.state != "draft" or s.status != rules.REVIEW:
        conflict("Ảnh điểm không đạt chỉ đính kèm khi mẫu đang nghiệm thu.")
    _check(v, expected, "Phiên bản mẫu")
    return s, v


def remove_file(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int, file_id: uuid.UUID) -> SampleVersion:
    """Takes a file out of a draft version. The stored original is kept."""
    s, v = _draft_for_edit(db, ctx, version_id, expected)
    ids = v.content.get("file_ids", [])
    if str(file_id) not in ids:
        raise HTTPException(404, "Tệp không thuộc phiên bản này.")
    measurements = [{**m, "guide_file_id": None} if m.get("guide_file_id") == str(file_id) else m for m in v.content.get("measurements", [])]
    v.content = {**v.content, "file_ids": [x for x in ids if x != str(file_id)], "measurements": measurements}
    v.version += 1
    base.record(db, ctx, "sample", s.id, "remove_file", data={"seq": v.seq, "file": str(file_id)})
    return v


def _round(db: Session, version_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(SampleReview)
                     .where(SampleReview.version_id == version_id, SampleReview.decision == "submitted")) or 0


def _review(db: Session, ctx: Ctx, s: Sample, v: SampleVersion, decision: str, **kw: Any) -> None:
    round_no = _round(db, v.id) + (1 if decision == "submitted" else 0)
    db.add(SampleReview(workspace_id=ctx.workspace_id, sample_id=s.id, version_id=v.id, round_no=round_no, decision=decision,
                        checklist=v.content.get("sample_check", []), actor_id=ctx.user.id, actor_name=user_name(ctx), **kw))
    db.flush()


def _set_status(s: Sample, status: str) -> None:
    s.status, s.status_changed_at, s.version = status, datetime.now(timezone.utc), s.version + 1


def working_version(db: Session, s: Sample) -> SampleVersion | None:
    return next((v for v in reversed(versions_of(db, s.id)) if v.state == "draft"), None)


def transition(db: Session, ctx: Ctx, sample_id: uuid.UUID, expected: int, to: str, reason: str) -> Sample:
    """The ordinary moves. Rejecting and locking have their own endpoints, so neither can be reached from here."""
    s = get_sample(db, ctx.workspace_id, sample_id, for_update=True)
    _check(s, expected, "Hồ sơ mẫu")
    if to == rules.LOCKED:
        conflict("Chốt sản xuất là thao tác duyệt phiên bản (cần quyền duyệt), không đổi trạng thái trực tiếp.")
    if s.status == rules.REVIEW and to == rules.REVISING:
        conflict("Trả lại mẫu đang nghiệm thu bằng thao tác 'Không đạt' (cần quyền duyệt, ghi điểm không đạt).")
    if to not in rules.TRANSITIONS.get(s.status, ()):
        conflict(f"Không chuyển được từ '{s.status}' sang '{to}'.")
    if to == rules.REVISING and not eng.valid_reason(reason):
        bad("Quay lại chỉnh sửa cần lý do (3–450 ký tự).")
    v = working_version(db, s)
    if to == rules.REVIEW:
        files = [base.file_dict(f) for f in version_files(db, ctx.workspace_id, v)]
        gaps = rules.review_gaps(v.content, files)
        if gaps:
            raise HTTPException(422, {"message": "Chưa đủ điều kiện gửi nghiệm thu.", "errors": [g["message"] for g in gaps], "gaps": gaps})
        _review(db, ctx, s, v, "submitted", note=reason or "")
    before = s.status
    if to == rules.REVISING:
        s.revision_rounds += 1
    _set_status(s, to)
    db.flush()
    base.record(db, ctx, "sample", s.id, "status", reason, {"before": before, "after": to})
    return s


def reject(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int, failed_points: list[str], note: str, requested_by: str,
           evidence_ids: list[str]) -> Sample:
    v = get_version(db, ctx.workspace_id, version_id)
    s = get_sample(db, ctx.workspace_id, v.sample_id, for_update=True)
    v = get_version(db, ctx.workspace_id, version_id)
    if v.state != "draft" or s.status != rules.REVIEW:
        conflict("Chỉ trả lại phiên bản đang nghiệm thu.")
    _check(v, expected, "Phiên bản mẫu")
    points = [p.strip() for p in failed_points if p.strip()]
    errs = []
    if not points:
        errs.append("Ghi ít nhất một điểm không đạt.")
    if not requested_by.strip():
        errs.append("Ghi người yêu cầu chỉnh sửa.")
    if not eng.valid_reason(note):
        errs.append("Nhập lý do trả lại (3–450 ký tự).")
    own = {str(f.id) for f in base.files_for(db, ctx.workspace_id, sample_version_id=v.id) if f.kind == "reject_evidence"}
    if not evidence_ids:
        errs.append("Đính kèm ảnh điểm không đạt.")
    if any(x not in own for x in evidence_ids):
        errs.append("Ảnh đính kèm không thuộc phiên bản đang nghiệm thu.")
    if errs:
        bad("Chưa đủ thông tin trả lại mẫu.", errs)
    _review(db, ctx, s, v, "rejected", failed_points=points, note=note.strip(), requested_by=requested_by.strip(),
            evidence_ids=evidence_ids)
    s.revision_rounds += 1
    _set_status(s, rules.REVISING)
    db.flush()
    base.record(db, ctx, "sample", s.id, "reject", note, {"seq": v.seq, "failed_points": points, "requested_by": requested_by})
    return s


def new_version(db: Session, ctx: Ctx, sample_id: uuid.UUID, expected: int, reason: str) -> SampleVersion:
    """After locking, a change is a new draft copied from the effective version. The locked one stays in force."""
    s = get_sample(db, ctx.workspace_id, sample_id, for_update=True)
    _check(s, expected, "Hồ sơ mẫu")
    if working_version(db, s) is not None:
        conflict("Mẫu đang có một phiên bản nháp; sửa phiên bản đó.")
    if not eng.valid_reason(reason):
        bad("Nhập lý do tạo phiên bản mới (3–450 ký tự).")
    versions = versions_of(db, s.id)
    source = next(v for v in versions if v.id == s.effective_version_id)
    content = {**source.content, "sample_check": []}
    v = SampleVersion(id=uuid.uuid4(), workspace_id=ctx.workspace_id, sample_id=s.id, seq=versions[-1].seq + 1, state="draft",
                      content=content, version=1, change_reason=reason.strip(), created_by=ctx.user.id)
    db.add(v)
    _set_status(s, rules.REVISING)
    s.revision_rounds += 1
    db.flush()
    base.record(db, ctx, "sample", s.id, "new_version", reason, {"seq": v.seq, "from_seq": source.seq})
    return v


def approve(db: Session, ctx: Ctx, version_id: uuid.UUID, expected: int, note: str) -> dict:
    """Locks the version: completeness gate, SKUs for the approved scope, snapshot + hash. Called inside ``idempotent``."""
    v = get_version(db, ctx.workspace_id, version_id)
    s = get_sample(db, ctx.workspace_id, v.sample_id, for_update=True)
    v = get_version(db, ctx.workspace_id, version_id)
    if v.state != "draft":
        conflict("Phiên bản này đã được chốt.")
    _check(v, expected, "Phiên bản mẫu")
    files = [base.file_dict(f) for f in version_files(db, ctx.workspace_id, v)]
    gaps = rules.approval_gaps(header_dict(s), v.content, files)
    if s.status != rules.REVIEW:
        gaps.insert(0, {"field": "status", "message": f"Mẫu đang ở '{s.status}'; gửi nghiệm thu trước khi chốt."})
    if gaps:
        raise HTTPException(422, {"message": "Chưa thể chốt mẫu: còn thiếu thông tin bắt buộc.",
                                  "errors": [g["message"] for g in gaps], "gaps": gaps})
    content = {**rules.EMPTY_CONTENT, **v.content}
    svc.lock(db, f"prd-catalog:{ctx.workspace_id}")
    existing = svc.variant_map(db, ctx.workspace_id)
    created = 0
    for color in content["colors"]:
        for size in (x for x in eng.SIZES if x in content["sizes"]):
            if (s.product_code, eng.color_key(color), size) not in existing:
                svc.create_variant(db, ctx, s.product_code, color, size, name=s.name)
                created += 1
    svc.ensure_product(db, ctx, s.product_code, s.name)
    snapshot = rules.build_snapshot(header_dict(s), v.seq, content, files)
    submitted = db.scalar(select(SampleReview).where(SampleReview.version_id == v.id, SampleReview.decision == "submitted")
                          .order_by(SampleReview.id.desc()).limit(1))
    self_approved = submitted is not None and submitted.actor_id == ctx.user.id
    _review(db, ctx, s, v, "approved", note=note or "", sales_snapshot=base.jsonable(internal_sales(db, ctx.workspace_id, s.product_code)))
    v.state, v.snapshot, v.snapshot_hash = "approved", snapshot, rules.snapshot_hash(snapshot)
    v.approved_by, v.approved_name, v.approved_at = ctx.user.id, user_name(ctx), datetime.now(timezone.utc)
    v.version += 1
    previous = s.effective_version_id
    s.effective_version_id = v.id
    _set_status(s, rules.LOCKED)
    db.flush()
    base.record(db, ctx, "sample", s.id, "approve", note, {"seq": v.seq, "hash": v.snapshot_hash, "self_approved": self_approved,
                                                          "previous_effective": str(previous) if previous else None})
    return {"sample_id": str(s.id), "version_id": str(v.id), "seq": v.seq, "hash": v.snapshot_hash, "skus_created": created,
            "self_approved": self_approved}


def add_market_note(db: Session, ctx: Ctx, sample_id: uuid.UUID, data: dict) -> None:
    s = get_sample(db, ctx.workspace_id, sample_id)
    errs = []
    if not data.get("source", "").strip():
        errs.append("Ghi nguồn của thông tin.")
    if not data.get("observed_on"):
        errs.append("Ghi ngày quan sát.")
    elif data["observed_on"] > eng.vn_today():
        errs.append("Ngày quan sát không được ở tương lai.")
    if data.get("confidence") not in ("thấp", "trung bình", "cao"):
        errs.append("Độ tin cậy: thấp / trung bình / cao.")
    for k in ("price", "observed_sold"):
        if data.get(k) is not None and not 0 <= data[k] <= eng.MAX_AMOUNT:
            errs.append("Giá và lượt bán quan sát phải là số không âm.")
    if errs:
        bad("Ghi chú thị trường chưa hợp lệ.", errs)
    body = {k: v for k, v in data.items() if k not in ("source", "observed_on")}
    db.add(SampleMarketNote(workspace_id=ctx.workspace_id, sample_id=s.id, body=body, observed_on=data["observed_on"],
                            source=data["source"].strip()[:500], actor_id=ctx.user.id, actor_name=user_name(ctx)))
    base.record(db, ctx, "sample", s.id, "market_note", data={"source": data["source"]})
