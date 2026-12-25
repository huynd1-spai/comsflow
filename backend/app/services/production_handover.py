"""Defect hand-over records ("Biên bản bàn giao hàng lỗi"): a printable list of defective goods handed back to one workshop.

A record only documents. It never moves a case quantity (the person runs "Hoàn trả xưởng" separately and may quote the record
code as the document reference) and its lines are a snapshot, so a later change of a case never alters the printed paper.
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import production as eng
from ..models_production_quality import DefectCase, DefectHandover, DefectHandoverLine
from . import production as svc
from . import production_base as base
from . import production_defects as defects
from . import production_qc as qc
from .production import bad, user_name

MAX_LINES = 200
OPEN_STATUSES_EXCLUDED = ("CLOSED",)


def _same(a: str, b: str) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


def available_of(row: dict) -> int:
    """Units of a case still physically with us: waiting to be repaired / decided (held) or rejected and not yet sent away
    (rejected_pending). These are exactly the buckets the "return to workshop" action draws from, so a record can never list
    more than that action could later return. Units at the workshop, waiting for re-QC, accepted or already returned are not ours to hand over."""
    return row["held"] + row["rejected_pending"]


def _reasons(codes: list[str], names: dict[str, str]) -> str:
    return ", ".join(names.get(c, c) for c in codes)


def candidates(db: Session, ws: uuid.UUID, supplier: str = "") -> list[dict]:
    names = {c["code"]: c["name"] for c in qc.get_criteria(db, ws)["defect_codes"]}
    out = []
    for r in defects.case_list(db, ws, {}):
        avail = available_of(r)
        if avail <= 0 or r["status"] in OPEN_STATUSES_EXCLUDED or (supplier.strip() and not _same(r["supplier"], supplier)):
            continue
        out.append({"case_id": r["id"], "case_code": r["code"], "sku": r["sku"], "color": r["color"], "size": r["size"],
                    "available": avail, "reasons": _reasons(r["defect_codes"], names), "severity": r["severity"],
                    "order_code": r["order_code"], "receipt_number": r["receipt_number"], "status": r["status"]})
    out.sort(key=lambda x: x["case_code"])
    return out


def create(db: Session, ctx: Ctx, data: dict) -> dict:
    ws = ctx.workspace_id
    supplier = (data.get("supplier") or "").strip()
    handed_by, received_by, note = ((data.get(k) or "").strip() for k in ("handed_by", "received_by", "note"))
    day: date | None = data.get("handed_date")
    lines = data.get("lines") or []
    errors = []
    if not 1 <= len(supplier) <= 200:
        errors.append("Cần nhập xưởng nhận hàng (tối đa 200 ký tự).")
    if day is None:
        errors.append("Cần nhập ngày bàn giao.")
    elif day > eng.vn_today():
        errors.append("Ngày bàn giao không được ở tương lai.")
    if len(handed_by) > 200 or len(received_by) > 200:
        errors.append("Tên người giao / người nhận tối đa 200 ký tự.")
    if len(note) > 1000:
        errors.append("Ghi chú tối đa 1.000 ký tự.")
    if not 1 <= len(lines) <= MAX_LINES:
        errors.append(f"Biên bản cần từ 1 đến {MAX_LINES} dòng hàng lỗi.")
    ids = [x["case_id"] for x in lines]
    if len(set(ids)) != len(ids):
        errors.append("Mỗi case chỉ xuất hiện một lần trong một biên bản.")
    if errors:
        bad("Biên bản bàn giao chưa hợp lệ.", errors)
    # the cases are locked, in id order, so a concurrent action cannot move the units we are about to list
    db.execute(select(DefectCase.id).where(DefectCase.workspace_id == ws, DefectCase.id.in_(ids)).order_by(DefectCase.id)
               .with_for_update()).all()
    rows = {uuid.UUID(r["id"]): r for r in defects.case_list(db, ws, {})}
    names = {c["code"]: c["name"] for c in qc.get_criteria(db, ws)["defect_codes"]}
    snapshot = []
    for n, x in enumerate(lines, 1):
        r = rows.get(x["case_id"])
        if r is None:
            errors.append(f"Dòng {n}: không tìm thấy case hàng lỗi trong workspace này (hoặc phiếu nhận đã bị đảo).")
            continue
        avail = available_of(r)
        if not _same(r["supplier"], supplier):
            errors.append(f"Dòng {n}: case {r['code']} thuộc xưởng '{r['supplier']}', không phải '{supplier}'.")
        elif isinstance(x["qty"], bool) or x["qty"] < 1:
            errors.append(f"Dòng {n}: số lượng phải từ 1 trở lên.")
        elif x["qty"] > avail:
            errors.append(f"Dòng {n}: case {r['code']} chỉ còn {avail} sản phẩm đang giữ tại kho, không bàn giao {x['qty']}.")
        else:
            snapshot.append({"case_id": x["case_id"], "case_code": r["code"], "sku": r["sku"], "color": r["color"], "size": r["size"],
                             "qty": x["qty"], "reasons": _reasons(r["defect_codes"], names), "severity": r["severity"],
                             "order_code": r["order_code"], "receipt_number": r["receipt_number"], "standard": r["standard"]})
    if errors:
        bad("Biên bản bàn giao chưa hợp lệ.", errors[:30])
    svc.lock(db, f"prd-handover-code:{ws}")
    prefix = f"BB-{eng.vn_today():%Y%m%d}-"
    used = db.scalars(select(DefectHandover.code).where(DefectHandover.workspace_id == ws, DefectHandover.code.like(prefix + "%")))
    h = DefectHandover(id=uuid.uuid4(), workspace_id=ws, code=eng.next_code(prefix, used, 2), supplier=supplier, handed_date=day,
                       handed_by=handed_by, received_by=received_by, note=note, created_by=ctx.user.id, created_name=user_name(ctx))
    db.add(h)
    db.flush()
    for i, s in enumerate(snapshot):
        db.add(DefectHandoverLine(workspace_id=ws, handover_id=h.id, sort=i, **s))
    db.flush()
    base.record(db, ctx, "handover", h.id, "create", data={"code": h.code, "supplier": supplier, "date": day.isoformat(),
                                                           "qty": sum(s["qty"] for s in snapshot),
                                                           "cases": [s["case_code"] for s in snapshot]})
    return detail(db, ws, h.id)


# ---------------------------------------------------------------- reading

def _lines(db: Session, handover_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[DefectHandoverLine]]:
    out: dict[uuid.UUID, list[DefectHandoverLine]] = {}
    for x in db.scalars(select(DefectHandoverLine).where(DefectHandoverLine.handover_id.in_(handover_ids))
                        .order_by(DefectHandoverLine.sort, DefectHandoverLine.id)):
        out.setdefault(x.handover_id, []).append(x)
    return out


def _head(h: DefectHandover) -> dict:
    return {"id": str(h.id), "code": h.code, "supplier": h.supplier, "handed_date": h.handed_date.isoformat(), "handed_by": h.handed_by,
            "received_by": h.received_by, "created_at": h.created_at.isoformat() if h.created_at else None,
            "created_by_name": h.created_name}


def listing(db: Session, ws: uuid.UUID, f: dict) -> dict:
    q = select(DefectHandover).where(DefectHandover.workspace_id == ws)
    day_from, day_to = svc.parse_day(f.get("date_from"), "Từ ngày"), svc.parse_day(f.get("date_to"), "Đến ngày")
    if day_from and day_to and day_from > day_to:
        bad("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
    if day_from:
        q = q.where(DefectHandover.handed_date >= day_from)
    if day_to:
        q = q.where(DefectHandover.handed_date <= day_to)
    if (f.get("supplier") or "").strip():
        q = q.where(func.lower(DefectHandover.supplier) == f["supplier"].strip().lower())
    rows = list(db.scalars(q.order_by(DefectHandover.created_at.desc(), DefectHandover.code.desc()).limit(2000)))
    lines = _lines(db, [h.id for h in rows])
    words = eng.searchable(f.get("q") or "")
    items = []
    for h in rows:
        mine = lines.get(h.id, [])
        if words and words not in eng.searchable(" ".join([h.code, h.supplier, h.handed_by, h.received_by, h.note,
                                                           *(x.case_code for x in mine), *(x.sku for x in mine)])):
            continue
        items.append({**_head(h), "lines": len(mine), "qty": sum(x.qty for x in mine)})
    return {"items": items[:200]}


def detail(db: Session, ws: uuid.UUID, handover_id: uuid.UUID) -> dict:
    h = db.scalar(select(DefectHandover).where(DefectHandover.id == handover_id, DefectHandover.workspace_id == ws))
    if h is None:
        raise HTTPException(404, "Không tìm thấy biên bản bàn giao.")
    mine = _lines(db, [h.id]).get(h.id, [])
    return {**_head(h), "note": h.note, "total_qty": sum(x.qty for x in mine),
            "lines": [{"case_id": str(x.case_id), "case_code": x.case_code, "sku": x.sku, "color": x.color, "size": x.size, "qty": x.qty,
                       "reasons": x.reasons, "severity": x.severity, "order_code": x.order_code, "receipt_number": x.receipt_number,
                       "standard": x.standard} for x in mine]}
