"""QC of incoming goods (DB glue): physical sources and their standard, inspection batches (draft -> submitted ->
approved), the acceptance ledger and the QC criteria catalogue. Rules live in engines/production_qc.py."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx
from ..engines import production as eng
from ..engines import production_qc as rules
from ..models_production_quality import (Acceptance, DefectAction, DefectCase, ProductionFile, QcBatch, QcDisposition,
                                         QcMeasurement, QcSource)
from . import inventory
from . import production as svc
from . import production_base as base
from . import production_ledger as ledgers
from . import production_settings as settings
from .production import bad, conflict, user_name

CRITERIA_KEY = "production.qc_criteria"
DEFAULT_CRITERIA: dict[str, Any] = {
    "severities": ["Nhẹ", "Nặng", "Nghiêm trọng"],
    "defect_codes": [{"code": c, "name": n, "active": True} for c, n in (
        ("SAI-TS", "Sai thông số"), ("LECH-MAU", "Lệch màu / phối"), ("LOI-MAY", "Lỗi may"), ("LOI-IN", "Lỗi in"),
        ("PHU-LIEU", "Lỗi phụ liệu"), ("BAN-HONG", "Bẩn / hỏng"))],
}
FILE_KINDS = {"defect_photo": "Ảnh lỗi", "evidence": "Bằng chứng override", "measure_record": "Biên bản đo / kiểm"}
SOURCE_STATES = ("pending", "blocked", "legacy", "done", "all")


# ---------------------------------------------------------------- criteria catalogue

def get_criteria(db: Session, ws: uuid.UUID) -> dict:
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ws, m.Setting.key == CRITERIA_KEY))
    return row.value if row else {**DEFAULT_CRITERIA, "version": 0}


def set_criteria(db: Session, ctx: Ctx, version: int, severities: list[str], codes: list[dict]) -> dict:
    svc.lock(db, f"prd-qc-criteria:{ctx.workspace_id}")
    before = get_criteria(db, ctx.workspace_id)
    if before.get("version", 0) != version:
        conflict("Tiêu chí QC vừa được người khác thay đổi. Hãy tải lại.")
    sev = [s.strip() for s in severities if s.strip()]
    clean = [{"code": eng.code_of(c.get("code", "")), "name": (c.get("name") or "").strip(), "active": bool(c.get("active", True))}
             for c in codes]
    if not clean or any(not c["code"] or len(c["code"]) > 40 or not c["name"] for c in clean) or len({c["code"] for c in clean}) != len(clean):
        bad("Danh mục lỗi cần mã (tối đa 40 ký tự, không trùng) và tên.")
    if len(sev) != len(set(sev)) or len(sev) > 10:
        bad("Mức độ không trùng, tối đa 10.")
    value = {"severities": sev, "defect_codes": clean, "version": version + 1}
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ctx.workspace_id, m.Setting.key == CRITERIA_KEY))
    if row:
        row.value = value
    else:
        db.add(m.Setting(workspace_id=ctx.workspace_id, key=CRITERIA_KEY, value=value))
    base.record(db, ctx, "qc_criteria", ctx.workspace_id, "update", data={"before": before, "after": value})
    return value


def _active_codes(db: Session, ws: uuid.UUID) -> set[str]:
    return {c["code"] for c in get_criteria(db, ws)["defect_codes"] if c.get("active", True)}


# ---------------------------------------------------------------- sources

def list_sources(db: Session, ws: uuid.UUID, state: str = "pending", supplier: str = "", sku: str = "", ledger: dict | None = None) -> dict:
    """pending: has a standard and units to inspect; blocked: waits for a standard; legacy: received before QC existed."""
    if state not in SOURCE_STATES:
        bad("Trạng thái nguồn không hợp lệ.")
    ledger = ledger or ledgers.load(db, ws)
    managed = [{**ledgers.source_json(s), "state": "blocked" if s["standard"] is None else "pending" if s["pending_first"] or s["reqc"] else "done"}
               for s in ledger["sources"].values()]
    legacy = [{**ledgers.source_json({**x, "id": None, "origin": "legacy", "case_id": None, "standard": None}), "state": "legacy",
               "pending_first": 0, "blocked": 0, "accepted": 0, "rework_open": 0, "held": 0, "workshop": 0, "reqc": 0, "rejected": 0, "checked_first": 0,
               "first_accepted": 0, "defective": 0} for x in ledger["legacy"]]
    rows = managed + legacy
    counts = {k: sum(r["qty"] for r in rows if r["state"] == k) for k in ("pending", "blocked", "legacy", "done")}
    rows = [r for r in rows if (state == "all" or r["state"] == state) and (not supplier or r["supplier"] == supplier)
            and (not sku or r["sku"].upper() == sku.strip().upper())]
    rows.sort(key=lambda r: (r["received_at"], r["receipt_number"], r["receipt_line_id"] or 0))
    return {"items": rows[:500], "total": len(rows), "units_by_state": counts,
            "suppliers": sorted({r["supplier"] for r in managed + legacy if r["supplier"]})}


# ---------------------------------------------------------------- batches

def _get(db: Session, ws: uuid.UUID, batch_id: uuid.UUID, for_update: bool = False) -> QcBatch:
    q = select(QcBatch).where(QcBatch.id == batch_id, QcBatch.workspace_id == ws).execution_options(populate_existing=True)
    b = db.scalar(q.with_for_update() if for_update else q)
    if b is None:
        raise HTTPException(404, "Không tìm thấy lô QC.")
    return b


def _source_ids(batch: QcBatch) -> list[uuid.UUID]:
    return [uuid.UUID(x) for x in batch.content.get("source_ids", [])]


def _case_of(ledger: dict, case_id: uuid.UUID) -> dict:
    case = ledger["cases"].get(case_id)
    if case is None:
        raise HTTPException(404, "Không tìm thấy case hàng lỗi.")
    return case


def _group(ledger: dict, source_ids: list[uuid.UUID], round_: str, case_id: uuid.UUID | None) -> tuple[list[dict], dict, dict[str, int]]:
    """(sources, their one common standard, units each still offers to this round)."""
    if not 1 <= len(source_ids) <= 200 or len(set(source_ids)) != len(source_ids):
        bad("Chọn 1–200 nguồn hàng, không trùng.")
    sources = []
    for sid in source_ids:
        s = ledger["sources"].get(sid)
        if s is None:
            raise HTTPException(404, "Không tìm thấy nguồn hàng (có thể phiếu đã đảo).")
        sources.append(s)
    if any(s["standard"] is None for s in sources):
        conflict("Nguồn hàng chưa có chuẩn được duyệt nên QC đang treo. Gắn chuẩn (baseline) trước.")
    identities = {(s["sku"], eng.color_key(s["color"]), s["size"]) for s in sources}
    if len(identities) != 1:
        bad("Một lô QC chỉ gồm một mã–màu–size.")
    if len({s["supplier"].strip().casefold() for s in sources}) != 1:
        bad("Một lô QC chỉ gồm hàng của một xưởng.")
    if len({(s["standard"]["type"], s["standard"]["id"], s["standard"]["hash"]) for s in sources}) != 1:
        bad("Không gộp các nguồn dùng chuẩn mẫu khác nhau vào một lô QC. Tách lô theo chuẩn.")
    standard = sources[0]["standard"]
    if round_ == "re_qc":
        case = _case_of(ledger, case_id)
        if len(sources) != 1 or sources[0]["id"] != case["case"].source_id:
            bad("Tái QC chỉ kiểm đúng nguồn gốc của case.")
        available = {str(sources[0]["id"]): case["buckets"]["reqc"]}
    else:
        available = {str(s["id"]): s["pending_first"] for s in sources}
    return sources, standard, available


def _sku(sources: list[dict], standard: dict) -> dict:
    """The catalogue identity the standard speaks about (an approved baseline may map an unclear slip colour)."""
    mapped = (standard["snapshot"].get("baseline") or {}).get("mapped") or {}
    return {"sku": mapped.get("sku") or sources[0]["sku"], "color": mapped.get("color") or sources[0]["color"], "size": sources[0]["size"]}


def allocate_preview(db: Session, ws: uuid.UUID, source_ids: list[uuid.UUID], totals: list[dict]) -> dict:
    """Lot-level result -> per source, in the frozen physical order (earliest arrival first). Writes nothing."""
    ledger = ledgers.load(db, ws)
    sources, _, available = _group(ledger, source_ids, "first", None)
    ordered = sorted(sources, key=lambda s: (s["received_at"], s["receipt_number"], s["receipt_line_id"] or 0))
    offer = [{"source_id": str(s["id"]), "available": available[str(s["id"])]} for s in ordered]
    try:
        lines = rules.allocate_lot(offer, totals)
    except ValueError as e:
        bad(str(e))
    info = {str(s["id"]): s for s in ordered}
    return {"lines": [{**ln, "receipt_number": info[ln["source_id"]]["receipt_number"], "order_code": info[ln["source_id"]]["order_code"],
                       "available": available[ln["source_id"]]} for ln in lines]}


def _files(db: Session, ws: uuid.UUID, batch_id: uuid.UUID) -> dict[str, str]:
    return {str(f.id): f.kind for f in base.files_for(db, ws, qc_batch_id=batch_id)}


def _validate(db: Session, ws: uuid.UUID, batch: QcBatch, ledger: dict, final: bool) -> tuple[list[str], dict, list[dict], dict, dict]:
    sources, standard, available = _group(ledger, _source_ids(batch), batch.round, batch.case_id)
    if standard["hash"] != batch.standard_hash or standard["id"] != str(batch.standard_id):
        conflict("Chuẩn của nguồn hàng đã khác chuẩn của lô QC này. Tạo lô mới theo chuẩn hiện hành của nguồn.")
    sku = _sku(sources, standard)
    errors, summary = rules.validate_batch(standard["snapshot"], sku, available, batch.content, _files(db, ws, batch.id),
                                           _active_codes(db, ws), final)
    return errors, summary, sources, standard, available


def create_batch(db: Session, ctx: Ctx, source_ids: list[uuid.UUID], round_: str, case_id: uuid.UUID | None,
                 standard_hash: str | None) -> QcBatch:
    if round_ not in ("first", "re_qc") or (round_ == "re_qc") != (case_id is not None):
        bad("Lô tái QC phải gắn đúng một case hàng lỗi; lô kiểm lần đầu thì không.")
    ledger = ledgers.load(db, ctx.workspace_id)
    sources, standard, available = _group(ledger, source_ids, round_, case_id)
    if not sum(available.values()):
        conflict("Không còn số lượng chờ kiểm ở các nguồn đã chọn.")
    if standard_hash and standard_hash != standard["hash"]:
        conflict("Sai chuẩn: nguồn hàng này phải kiểm theo " + standard["label"] + ".")
    svc.lock(db, f"prd-qc-code:{ctx.workspace_id}")
    prefix = f"QC-{eng.vn_today():%Y%m%d}-"
    used = db.scalars(select(QcBatch.code).where(QcBatch.workspace_id == ctx.workspace_id, QcBatch.code.like(prefix + "%")))
    sku = _sku(sources, standard)
    b = QcBatch(id=uuid.uuid4(), workspace_id=ctx.workspace_id, code=eng.next_code(prefix, used, 3), state="draft", round=round_,
                case_id=case_id, product_code=sku["sku"], color=sku["color"], size=sku["size"], supplier_name=sources[0]["supplier"],
                standard_type=standard["type"], standard_id=uuid.UUID(standard["id"]), standard_hash=standard["hash"],
                content={"source_ids": [str(s["id"]) for s in sources], "lines": [], "measurements": [], "checklist": [], "note": ""},
                version=1, created_by=ctx.user.id, created_name=user_name(ctx))
    db.add(b)
    db.flush()
    base.record(db, ctx, "qc", b.id, "create", data={"code": b.code, "standard": standard["label"], "hash": standard["hash"],
                                                     "sources": b.content["source_ids"], "round": round_})
    return b


def _editable(batch: QcBatch, version: int, state: str = "draft") -> None:
    if batch.state != state:
        conflict({"draft": "Lô QC không còn ở trạng thái nháp.", "submitted": "Lô QC chưa được gửi duyệt hoặc đã xử lý."}[state])
    if batch.version != version:
        conflict("Lô QC vừa được người khác thay đổi. Hãy tải lại.")


def save_batch(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int, content: dict, standard_hash: str | None) -> QcBatch:
    b = _get(db, ctx.workspace_id, batch_id, for_update=True)
    _editable(b, version)
    if standard_hash and standard_hash != b.standard_hash:
        conflict("Sai chuẩn: lô này kiểm theo một chuẩn khác với chuẩn gửi lên.")
    overridden = any(x.get("override") for x in [*content.get("measurements", []), *content.get("checklist", [])])
    if overridden:
        base.require(db, ctx, "qc_approve", "Override kết quả 'không đạt' cần quyền duyệt QC.")
    before = dict(b.content)
    b.content = {"source_ids": b.content["source_ids"], "lines": content.get("lines", []),
                 "measurements": content.get("measurements", []), "checklist": content.get("checklist", []),
                 "note": content.get("note", "")}
    b.version += 1
    db.flush()
    errors, *_ = _validate(db, ctx.workspace_id, b, ledgers.load(db, ctx.workspace_id), final=False)
    if errors:
        bad("Kết quả QC chưa hợp lệ.", errors[:40])
    base.record(db, ctx, "qc", b.id, "save", data={"before": before, "after": b.content})
    return b


def add_files(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int, files: list[tuple[str, bytes]], kind: str, note: str) -> QcBatch:
    if kind not in FILE_KINDS:
        bad("Loại tệp QC không hợp lệ.")
    b = _get(db, ctx.workspace_id, batch_id, for_update=True)
    _editable(b, version)
    rows = base.store_files(db, ctx, files, {"qc_batch_id": b.id}, kind, note=note, allow_pdf=kind != "defect_photo")
    b.version += 1
    base.record(db, ctx, "qc", b.id, "add_files", data={"kind": kind, "files": [r.sha256 for r in rows]})
    return b


def submit(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int) -> dict:
    b = _get(db, ctx.workspace_id, batch_id, for_update=True)
    _editable(b, version)
    errors, summary, *_ = _validate(db, ctx.workspace_id, b, ledgers.load(db, ctx.workspace_id), final=True)
    if errors:
        bad("Chưa gửi duyệt được lô QC.", errors[:40])
    b.state, b.version = "submitted", b.version + 1
    b.submitted_by, b.submitted_name, b.submitted_at = ctx.user.id, user_name(ctx), datetime.now(timezone.utc)
    db.flush()
    base.record(db, ctx, "qc", b.id, "submit", data={k: summary[k] for k in ("checked", "accept", "rework", "reject", "overrides")})
    return {"id": str(b.id), "code": b.code, "state": b.state, "version": b.version}


def send_back(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int, reason: str) -> None:
    b = _get(db, ctx.workspace_id, batch_id, for_update=True)
    _editable(b, version, "submitted")
    if not eng.valid_reason(reason):
        bad("Nhập lý do trả lại (3–450 ký tự).")
    b.state, b.version = "draft", b.version + 1
    base.record(db, ctx, "qc", b.id, "send_back", reason)


def discard(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int, reason: str) -> None:
    """Drop an unapproved lot. It never counted anywhere; its files and history are kept."""
    b = _get(db, ctx.workspace_id, batch_id, for_update=True)
    if b.state not in ("draft", "submitted"):
        conflict("Chỉ bỏ được lô chưa duyệt.")
    if b.version != version:
        conflict("Lô QC vừa được người khác thay đổi. Hãy tải lại.")
    if not eng.valid_reason(reason):
        bad("Nhập lý do (3–450 ký tự).")
    b.state, b.version = "discarded", b.version + 1
    base.record(db, ctx, "qc", b.id, "discard", reason)


def approve(db: Session, ctx: Ctx, batch_id: uuid.UUID, version: int, note: str) -> dict:
    """One transaction: results, measurements, acceptances, defect cases (or the case's re-inspection move) and history.
    The sources are locked first, so two lots can never both consume the same units. Called inside ``idempotent``."""
    ws = ctx.workspace_id
    b = _get(db, ws, batch_id, for_update=True)
    _editable(b, version, "submitted")
    db.execute(select(QcSource.id).where(QcSource.id.in_(_source_ids(b))).order_by(QcSource.id).with_for_update()).all()
    if b.case_id is not None:
        db.execute(select(DefectCase.id).where(DefectCase.id == b.case_id).with_for_update()).all()
    ledger = ledgers.load(db, ws)
    errors, summary, sources, standard, _ = _validate(db, ws, b, ledger, final=True)
    if errors:
        conflict("Số liệu nguồn đã thay đổi hoặc lô chưa hợp lệ: " + " ".join(errors[:5]))
    info = {str(s["id"]): s for s in sources}
    units = {"checked": summary["checked"], "accept": summary["accept"], "rework": summary["rework"], "reject": summary["reject"]}
    cases, moves, accepted_by_source = [], [], []
    stock_in = settings.usable_stock_in(db, ws)
    for line in b.content["lines"]:
        source = info[line["source_id"]]
        accepted = 0
        for d in line.get("dispositions", []):
            if not d.get("qty"):
                continue
            row = QcDisposition(id=uuid.uuid4(), workspace_id=ws, batch_id=b.id, source_id=source["id"], disposition=d["disposition"],
                                qty=d["qty"], defect_codes=d.get("defect_codes") or [], severity=d.get("severity") or "",
                                note=(d.get("note") or "")[:1000])
            db.add(row)
            db.flush()
            if d["disposition"] == "accept":
                accepted += d["qty"]
            elif b.round == "first":
                cases.append(_open_case(db, ctx, b, source, row))
            if b.round == "re_qc":
                target = {"accept": "accepted", "rework": "held", "reject": "rejected_pending"}[d["disposition"]]
                moves.append(["reqc", target, d["qty"]])
        if accepted:
            db.add(Acceptance(workspace_id=ws, batch_id=b.id, source_id=source["id"], order_id=source["order_id"],
                              line_id=source["line_id"], qty=accepted, round=b.round))
            accepted_by_source.append((source, accepted))
    stock = _post_stock(db, ctx, b, stock_in, accepted_by_source)
    for x in summary["measurements"]:
        db.add(QcMeasurement(workspace_id=ws, batch_id=b.id, sample_no=x["sample_no"], code=x["code"], size=x["size"], value=x["value"],
                             unit=x["unit"], lower=x["lower"], upper=x["upper"], passed=x["passed"], override=x["override"]))
    if b.round == "re_qc":
        from . import production_defects as defects  # the defect ledger owns its own bookkeeping
        defects.apply_reinspection(db, ctx, b, moves, units)
    self_approved = ctx.user.id in (b.created_by, b.submitted_by)
    b.state, b.version = "approved", b.version + 1
    b.approved_by, b.approved_name, b.approved_at = ctx.user.id, user_name(ctx), datetime.now(timezone.utc)
    b.result = base.jsonable({**units, "measurements": summary["measurements"], "failing_samples": summary["failing_samples"],
                              "failed_items": summary["failed_items"], "overrides": summary["overrides"],
                              "standard": {"label": standard["label"], "hash": standard["hash"], "snapshot": standard["snapshot"]},
                              "self_approved": self_approved, "note": note, "stock": stock})
    db.flush()
    base.record(db, ctx, "qc", b.id, "approve", note, {**units, "self_approved": self_approved, "overrides": summary["overrides"],
                                                       "cases": [c.code for c in cases], "stock": stock})
    return {"id": str(b.id), "code": b.code, "state": "approved", **units, "self_approved": self_approved, "stock": stock,
            "cases": [{"id": str(c.id), "code": c.code, "qty": c.qty, "origin": c.origin} for c in cases]}


def _post_stock(db: Session, ctx: Ctx, batch: QcBatch, setting: dict | None, accepted: list[tuple[dict, int]]) -> dict:
    """Accepted units go into the shared stock ledger, one movement per source, inside the approving transaction. Only
    "accept" counts: rework and reject never reach stock here. ``ref_key`` makes every posting idempotent."""
    if setting is None:
        return {"posted": False, "qty": 0, "warehouse_id": None, "warehouse_name": "", "movements": 0, "reason": "disabled"}
    n = qty = 0
    for source, units in accepted:
        ref = source["receipt_number"] or source["order_code"] or str(source["id"])[:8]
        mv = inventory.add_movement(db, ctx.workspace_id, source["sku"], units, "production_in", warehouse_id=setting["warehouse_id"],
                                    variation=f"{source['color']} / {source['size']}", ref_type="production_qc", ref_id=str(batch.id),
                                    ref_key=f"prd-qc:{batch.id}:{source['id']}", user_id=ctx.user.id,
                                    note=f"QC {batch.code} · nguồn {ref}")
        n += mv is not None
        qty += units
    return {"posted": n > 0, "qty": qty, "warehouse_id": setting["warehouse_id"], "warehouse_name": setting["warehouse_name"],
            "movements": n, "reason": ""}


def _open_case(db: Session, ctx: Ctx, batch: QcBatch, source: dict, row: QcDisposition) -> DefectCase:
    """One active case per defective slice; its several defect codes stay on that one case."""
    svc.lock(db, f"prd-case-code:{ctx.workspace_id}")
    prefix = f"DEF-{eng.vn_today():%Y%m%d}-"
    used = db.scalars(select(DefectCase.code).where(DefectCase.workspace_id == ctx.workspace_id, DefectCase.code.like(prefix + "%")))
    case = DefectCase(id=uuid.uuid4(), workspace_id=ctx.workspace_id, code=eng.next_code(prefix, used, 3), source_id=source["id"],
                      qc_batch_id=batch.id, disposition_id=row.id, qty=row.qty, origin=row.disposition,
                      defect_codes=row.defect_codes, severity=row.severity, version=1)
    db.add(case)
    db.flush()
    base.record(db, ctx, "case", case.id, "open", data={"code": case.code, "qty": row.qty, "origin": row.disposition,
                                                        "defect_codes": row.defect_codes, "batch": batch.code})
    return case


# ---------------------------------------------------------------- reading batches

def batch_summary(b: QcBatch) -> dict:
    lines = b.content.get("lines", [])
    result = b.result or {}
    return {"id": str(b.id), "code": b.code, "state": b.state, "round": b.round, "case_id": str(b.case_id) if b.case_id else None,
            "sku": b.product_code, "color": b.color, "size": b.size, "supplier": b.supplier_name, "version": b.version,
            "checked": result.get("checked", sum(x.get("checked_qty") or 0 for x in lines)),
            "accept": result.get("accept"), "rework": result.get("rework"), "reject": result.get("reject"),
            "created_by": b.created_name, "created_at": b.created_at.isoformat() if b.created_at else None,
            "submitted_by": b.submitted_name, "approved_by": b.approved_name,
            "approved_at": b.approved_at.isoformat() if b.approved_at else None, "standard_hash": b.standard_hash}


def list_batches(db: Session, ws: uuid.UUID, state: str = "", supplier: str = "", sku: str = "") -> list[dict]:
    q = select(QcBatch).where(QcBatch.workspace_id == ws, QcBatch.state != "discarded")
    if state:
        q = q.where(QcBatch.state == state)
    if supplier:
        q = q.where(QcBatch.supplier_name == supplier)
    if sku:
        q = q.where(QcBatch.product_code == eng.code_of(sku))
    return [batch_summary(b) for b in db.scalars(q.order_by(QcBatch.created_at.desc(), QcBatch.code.desc()).limit(300))]


def batch_detail(db: Session, ws: uuid.UUID, batch_id: uuid.UUID) -> dict:
    b = _get(db, ws, batch_id)
    ledger = ledgers.load(db, ws)
    stored = b.result.get("standard") if b.result else None
    sources, missing, standard, available = [], [], None, {}
    for sid in _source_ids(b):
        s = ledger["sources"].get(sid)
        if s is None:
            continue
        sources.append(ledgers.source_json(s))
        standard = standard or s["standard"]
        available[str(sid)] = s["pending_first"]
    if b.round == "re_qc" and b.case_id in ledger["cases"] and sources:
        available = {sources[0]["id"]: ledger["cases"][b.case_id]["buckets"]["reqc"]}
    snapshot = stored["snapshot"] if stored else standard["snapshot"] if standard else {}
    label = stored["label"] if stored else standard["label"] if standard else ""
    if b.state in ("draft", "submitted"):
        try:
            missing, *_ = _validate(db, ws, b, ledger, final=True)
        except HTTPException as e:
            missing = [e.detail["message"] if isinstance(e.detail, dict) else str(e.detail)]
    files = base.files_for(db, ws, qc_batch_id=b.id)
    dispositions = [{"source_id": str(d.source_id), "disposition": d.disposition, "qty": d.qty, "defect_codes": d.defect_codes,
                     "severity": d.severity, "note": d.note}
                    for d in db.scalars(select(QcDisposition).where(QcDisposition.batch_id == b.id))]
    cases = [{"id": str(c.id), "code": c.code, "qty": c.qty, "origin": c.origin}
             for c in db.scalars(select(DefectCase).where(DefectCase.qc_batch_id == b.id).order_by(DefectCase.code))]
    standard_files = []
    ids = [uuid.UUID(f["id"]) for f in snapshot.get("files", []) if f.get("id")]
    if ids:
        standard_files = [base.file_dict(f) for f in db.scalars(select(ProductionFile).where(ProductionFile.id.in_(ids)))]
    elif b.standard_type == "baseline":
        standard_files = [base.file_dict(f) for f in base.files_for(db, ws, baseline_id=b.standard_id)]
    return {**batch_summary(b), "content": b.content, "result": b.result, "sources": sources, "available": available,
            "standard": {"label": label, "hash": b.standard_hash, "type": b.standard_type, "id": str(b.standard_id),
                         "snapshot": snapshot, "files": standard_files},
            "files": [base.file_dict(f) for f in files], "file_kinds": FILE_KINDS, "missing": missing,
            "dispositions": dispositions, "cases": cases, "history": base.events_of(db, ws, "qc", b.id)}
