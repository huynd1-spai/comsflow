"""Defect cases (DB glue). Every quantity change is an append-only action; the balances are derived from them.

Two different "goods came back" actions exist on purpose (slide 36):
* ``rework_return``: the very units that were sent to be repaired. Nothing new was received.
* replacement delivery: other, new pieces sent instead of defective ones. A new physical receipt, linked to the case.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx
from ..engines import production as eng
from ..engines import production_qc as rules
from ..models_production_quality import ActionExecutor, DefectAction, DefectCase, DeliveryBatch, QcBatch, QcSource
from . import production as svc
from . import production_base as base
from . import production_ledger as ledgers
from . import production_orders as ords
from . import production_qc as qc
from . import production_standards as standards
from .production import bad, conflict, user_name

# action -> capabilities of which one is needed
ACTIONS: dict[str, tuple[str, ...]] = {
    "propose_plan": ("qc_record", "defect_handle", "order_edit"),
    "approve_plan": ("defect_approve",),
    "assign": ("defect_handle", "defect_approve"),
    "send_repair": ("defect_handle",),
    "rework_return": ("defect_handle",),
    "return_goods": ("defect_handle",),
    "scrap": ("defect_approve",),
    "accept_loss": ("defect_approve",),
    "split": ("defect_approve",),
    "approve_replacement": ("defect_approve",),
    "cancel_replacement": ("defect_approve",),
    "close": ("defect_approve",),
    "reopen": ("defect_approve",),
}
NEEDS_REASON = ("propose_plan", "approve_plan", "scrap", "accept_loss", "split", "approve_replacement", "cancel_replacement",
                "close", "reopen")
EXECUTOR_ACTIONS = ("send_repair", "return_goods", "scrap")  # actions a workshop partner can carry out
FILE_KINDS = {"defect_photo": "Ảnh lỗi", "repair_photo": "Ảnh sửa xong", "approval_record": "Biên bản duyệt / loại bỏ",
              "transfer_slip": "Phiếu gửi / nhận"}


def _get(db: Session, ws: uuid.UUID, case_id: uuid.UUID, for_update: bool = False) -> DefectCase:
    q = select(DefectCase).where(DefectCase.id == case_id, DefectCase.workspace_id == ws).execution_options(populate_existing=True)
    c = db.scalar(q.with_for_update() if for_update else q)
    if c is None:
        raise HTTPException(404, "Không tìm thấy case hàng lỗi.")
    return c


def _actions(db: Session, case_id: uuid.UUID) -> list[DefectAction]:
    return list(db.scalars(select(DefectAction).where(DefectAction.case_id == case_id).order_by(DefectAction.id)))


def _buckets(db: Session, case: DefectCase) -> dict:
    return rules.case_buckets(case.origin, case.qty, [{"action": a.action, "qty": a.qty, "moves": a.moves} for a in _actions(db, case.id)])


def _log(db: Session, ctx: Ctx, case: DefectCase, action: str, qty: int = 0, moves: list | None = None, **kw: Any) -> DefectAction:
    row = DefectAction(workspace_id=ctx.workspace_id, case_id=case.id, action=action, qty=qty, moves=moves or [],
                       reason=(kw.pop("reason", "") or "")[:1000], document_ref=(kw.pop("document_ref", "") or "")[:200],
                       business_date=kw.pop("business_date", None) or eng.vn_today(), actor_id=ctx.user.id, actor_name=user_name(ctx),
                       data=base.jsonable(kw.pop("data", {})), **kw)
    db.add(row)
    db.flush()
    return row


def _settle(db: Session, case: DefectCase) -> dict:
    """Keep the "resolved since" stamp in step with the ledger."""
    buckets = _buckets(db, case)
    if buckets["open"] == 0 and case.resolved_at is None:
        case.resolved_at = datetime.now(timezone.utc)
    elif buckets["open"]:
        case.resolved_at = None
    case.version += 1
    db.flush()
    return buckets


def apply_reinspection(db: Session, ctx: Ctx, batch: QcBatch, moves: list[list], units: dict) -> None:
    case = _get(db, ctx.workspace_id, batch.case_id, for_update=True)
    if case.closed_at is not None:
        conflict("Case đã đóng.")
    buckets = _buckets(db, case)
    if units["checked"] > buckets["reqc"]:
        conflict(f"Số tái kiểm {units['checked']} vượt số đang chờ tái QC {buckets['reqc']}.")
    _log(db, ctx, case, "reqc_result", units["checked"], moves, qc_batch_id=batch.id, data=units, reason=f"Tái QC {batch.code}")
    _settle(db, case)
    base.record(db, ctx, "case", case.id, "reqc_result", data={**units, "batch": batch.code})


# ---------------------------------------------------------------- executors (who carries an action out)

def active_suppliers(db: Session, ws: uuid.UUID) -> list[m.Partner]:
    return list(db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "supplier",
                                                   m.Partner.status == "active").order_by(m.Partner.name, m.Partner.code)))


def _executor_of(db: Session, ws: uuid.UUID, name: str, executor_id: uuid.UUID | None) -> m.Partner | None:
    if executor_id is None:
        return None
    if name not in EXECUTOR_ACTIONS:
        bad("Chỉ chọn đơn vị thực hiện cho thao tác gửi sửa, hoàn trả hoặc loại bỏ.")
    p = db.scalar(select(m.Partner).where(m.Partner.id == executor_id, m.Partner.workspace_id == ws, m.Partner.type == "supplier",
                                          m.Partner.status == "active"))
    if p is None:
        bad("Đơn vị thực hiện phải là xưởng / nhà cung cấp đang hoạt động trong Master Data.")
    return p


def _executors(db: Session, case_id: uuid.UUID) -> dict[int, dict]:
    rows = db.scalars(select(ActionExecutor).join(DefectAction, DefectAction.id == ActionExecutor.action_id)
                      .where(DefectAction.case_id == case_id))
    return {x.action_id: {"id": str(x.partner_id), "name": x.partner_name} for x in rows}


# ---------------------------------------------------------------- actions

def act(db: Session, ctx: Ctx, case_id: uuid.UUID, data: dict) -> dict:
    """Runs inside ``idempotent``: the case row is locked, so concurrent actions cannot consume the same units twice."""
    name = data.get("action") or ""
    if name not in ACTIONS:
        bad("Thao tác không hợp lệ.")
    if not set(ACTIONS[name]) & base.caps_of(db, ctx):
        raise HTTPException(403, "Bạn chưa được cấp quyền cho thao tác này.")
    case = _get(db, ctx.workspace_id, case_id, for_update=True)
    if case.version != data.get("version"):
        conflict("Case vừa được người khác thay đổi. Hãy tải lại.")
    if case.closed_at is not None and name != "reopen":
        conflict("Case đã đóng; mở lại (có lý do) trước khi thao tác.")
    reason = (data.get("reason") or "").strip()
    if name in NEEDS_REASON and not eng.valid_reason(reason):
        bad("Thao tác này cần lý do (3–450 ký tự).")
    day = data.get("date") or eng.vn_today()
    if day > eng.vn_today():
        bad("Ngày thực hiện không được ở tương lai.")
    executor = _executor_of(db, ctx.workspace_id, name, data.get("executor_id"))
    own = {str(f.id) for f in base.files_for(db, ctx.workspace_id, case_id=case.id)}
    file_ids = [str(x) for x in data.get("file_ids") or []]
    if any(x not in own for x in file_ids):
        bad("Có tệp đính kèm không thuộc case này.")
    buckets = _buckets(db, case)
    qty = data.get("qty") or 0
    location, due = (data.get("location") or "").strip(), data.get("due_date")
    common = {"reason": reason, "document_ref": data.get("document_ref") or "", "business_date": day, "file_ids": file_ids,
              "due_date": due}
    plan = data.get("plan") or ""
    child = done = None

    def move(order: tuple[str, ...], target: str) -> list[list]:
        try:
            return rules.take_from(buckets, order, qty, target)
        except ValueError as e:
            conflict(str(e))

    def needs_plan(*allowed: str) -> None:
        if case.plan not in allowed:
            conflict("Cần phương án đã duyệt: " + " / ".join(rules.PLANS[p] for p in allowed) + ".")

    if name in ("propose_plan", "approve_plan"):
        if plan not in rules.PLANS:
            bad("Chọn phương án: sửa, hoàn trả hoặc loại / hỏng.")
    if name == "propose_plan":
        _log(db, ctx, case, name, data={"plan": plan}, **common)
    elif name == "approve_plan":
        if plan != case.plan and (buckets["workshop"] or buckets["reqc"]):
            conflict("Còn hàng ở xưởng hoặc chờ tái QC nên chưa đổi được phương án.")
        moves = []
        if plan == "REPAIR" and buckets["rejected_pending"]:
            moves = [["rejected_pending", "held", buckets["rejected_pending"]]]  # these units will be repaired instead
        case.plan = plan
        case.location, case.due_date = location or case.location, due or case.due_date
        case.assignee = (data.get("assignee") or "").strip() or case.assignee
        _log(db, ctx, case, name, moves=moves, data={"plan": plan, "location": case.location, "assignee": case.assignee}, **common)
    elif name == "assign":
        before = {"location": case.location, "assignee": case.assignee, "due_date": case.due_date}
        case.location, case.due_date = location or case.location, due or case.due_date
        case.assignee = (data.get("assignee") or "").strip() or case.assignee
        _log(db, ctx, case, name, data={"before": before, "location": case.location, "assignee": case.assignee}, **common)
    elif name == "send_repair":
        needs_plan("REPAIR")
        case.location, case.due_date = location or case.location, due or case.due_date
        if not case.location or not case.due_date:
            bad("Gửi sửa cần ghi nơi sửa (vị trí hàng) và hạn trả.")
        if case.due_date < day:
            bad("Hạn trả không được trước ngày gửi.")
        done = _log(db, ctx, case, name, qty, move(("held",), "workshop"), data={"location": case.location},
                    **{**common, "due_date": case.due_date})
    elif name == "rework_return":
        if not (data.get("document_ref") or "").strip():
            bad("Nhận lại hàng sửa cần số phiếu / chứng từ.")
        _log(db, ctx, case, name, qty, move(("workshop",), "reqc"), **common)
    elif name == "return_goods":
        needs_plan("RETURN")
        if not (data.get("document_ref") or "").strip():
            bad("Hoàn trả cần số phiếu / chứng từ.")
        done = _log(db, ctx, case, name, qty, move(("rejected_pending", "held"), "rejected"), **common)
    elif name == "scrap":
        needs_plan("SCRAP")
        if not file_ids:
            bad("Loại bỏ hàng bắt buộc đính kèm biên bản / ảnh.")
        done = _log(db, ctx, case, name, qty, move(("rejected_pending", "held"), "rejected"), **common)
    elif name == "accept_loss":
        if not case.plan:
            conflict("Cần phương án đã duyệt trước khi chấp nhận mất / thiếu.")
        _log(db, ctx, case, name, qty, move(("workshop",), "rejected"), **common)
    elif name == "split":
        source_bucket = data.get("bucket") or ("held" if buckets["held"] else "rejected_pending")
        if source_bucket not in ("held", "rejected_pending"):
            bad("Chỉ tách được phần chờ xử lý tại kho.")
        if not 1 <= qty < buckets["open"]:
            conflict("Số tách phải nhỏ hơn số còn mở của case (case cha giữ lại một phần).")
        moves = move((source_bucket,), "split")
        child = _child(db, ctx, case, qty, "rework" if source_bucket == "held" else "reject")
        _log(db, ctx, case, name, qty, moves, data={"child_case": child.code}, **common)
    elif name == "approve_replacement":
        room = buckets["rejected"] + buckets["rejected_pending"] - buckets["replacement_approved"]
        if not 1 <= qty <= room:
            conflict(f"Giao bù chỉ duyệt tối đa số hàng đã loại / hoàn trả chưa được bù ({room}).")
        source = db.get(QcSource, case.source_id)
        if source.order_id is None:
            conflict("Nguồn chưa gắn lệnh nên không lập được giao bù theo lệnh.")
        if due:
            number = standards.next_baseline(db, source.order_id, source.line_id)
            db.add(DeliveryBatch(id=uuid.uuid4(), workspace_id=ctx.workspace_id, order_id=source.order_id, line_id=source.line_id,
                                 baseline=number, batch_no=1, qty=buckets["replacement_approved"] + qty,
                                 due_at=rules.end_of_day(due), date_only=True, kind="replacement", case_id=case.id,
                                 reason=reason[:450], approved_by=ctx.user.id, approved_name=user_name(ctx)))
        _log(db, ctx, case, "replacement_approve", qty, **common)
    elif name == "cancel_replacement":
        waiting = buckets["replacement_approved"] - buckets["replacement_delivered"]
        if not 1 <= qty <= waiting:
            conflict(f"Chỉ bỏ được phần giao bù chưa giao ({waiting}).")
        _log(db, ctx, case, "replacement_cancel", qty, **common)
    elif name == "close":
        waiting = buckets["replacement_approved"] - buckets["replacement_delivered"]
        if buckets["open"] or waiting:
            conflict(f"Chưa đóng được: còn {buckets['open']} sản phẩm chưa giải quyết" +
                     (f" và {waiting} chờ giao bù" if waiting else "") + ".")
        case.closed_at = datetime.now(timezone.utc)
        _log(db, ctx, case, name, **common)
    elif name == "reopen":
        if case.closed_at is None:
            conflict("Case chưa đóng.")
        case.closed_at = None
        _log(db, ctx, case, name, **common)
    if executor is not None:
        db.add(ActionExecutor(action_id=done.id, workspace_id=ctx.workspace_id, partner_id=executor.id, partner_name=executor.name))
    after = _settle(db, case)
    base.record(db, ctx, "case", case.id, name, reason, {"qty": qty, "plan": plan, "before": buckets, "after": after,
                                                         **({"child": child.code} if child else {}),
                                                         **({"executor": {"id": str(executor.id), "name": executor.name}} if executor else {})})
    row = ledgers.case_rows(db, ctx.workspace_id)[case.id]
    return {"id": str(case.id), "code": case.code, "version": case.version, "status": row["status"], "buckets": row["buckets"],
            **({"child_case": {"id": str(child.id), "code": child.code}} if child else {})}


def _child(db: Session, ctx: Ctx, parent: DefectCase, qty: int, origin: str) -> DefectCase:
    svc.lock(db, f"prd-case-code:{ctx.workspace_id}")
    prefix = f"DEF-{eng.vn_today():%Y%m%d}-"
    used = db.scalars(select(DefectCase.code).where(DefectCase.workspace_id == ctx.workspace_id, DefectCase.code.like(prefix + "%")))
    child = DefectCase(id=uuid.uuid4(), workspace_id=ctx.workspace_id, code=eng.next_code(prefix, used, 3), source_id=parent.source_id,
                       qc_batch_id=parent.qc_batch_id, disposition_id=parent.disposition_id, parent_case_id=parent.id, qty=qty,
                       origin=origin, defect_codes=parent.defect_codes, severity=parent.severity, version=1)
    db.add(child)
    db.flush()
    return child


def add_files(db: Session, ctx: Ctx, case_id: uuid.UUID, files: list[tuple[str, bytes]], kind: str, note: str,
              business_date: date | None) -> None:
    if kind not in FILE_KINDS:
        bad("Loại tệp không hợp lệ.")
    case = _get(db, ctx.workspace_id, case_id, for_update=True)
    if case.closed_at is not None:
        conflict("Case đã đóng.")
    rows = base.store_files(db, ctx, files, {"case_id": case.id}, kind, note=note, business_date=business_date,
                            allow_pdf=kind in ("approval_record", "transfer_slip"))
    base.record(db, ctx, "case", case.id, "add_files", data={"kind": kind, "files": [r.sha256 for r in rows]})


# ---------------------------------------------------------------- replacement delivery (new goods)

def _replacement_state(db: Session, ctx: Ctx, case_id: uuid.UUID, qty: int, day: date) -> tuple[DefectCase, dict, Any, Any, dict]:
    case = _get(db, ctx.workspace_id, case_id)
    if case.closed_at is not None:
        conflict("Case đã đóng.")
    buckets = _buckets(db, case)
    waiting = buckets["replacement_approved"] - buckets["replacement_delivered"]
    if not 1 <= qty <= waiting:
        conflict(f"Giao bù tối đa {waiting} sản phẩm đã được duyệt cho case {case.code}.")
    ledger = ledgers.load(db, ctx.workspace_id)
    source = ledger["sources"].get(case.source_id)
    if source is None or source["order_id"] is None or source["standard"] is None:
        conflict("Case không còn nguồn gắn lệnh và chuẩn hợp lệ.")
    order = ords.get_order(db, ctx.workspace_id, source["order_id"])
    ords._check_active(order)
    standards.check_not_closed(db, order)
    if order.cancelled:
        conflict("Lệnh đã hủy phần còn chờ nên không nhận thêm hàng.")
    line = next((x for x in order.lines if x.id == source["line_id"]), None)
    if line is None:
        conflict("Dòng lệnh gốc không còn.")
    return case, buckets, order, line, source


def preview_replacement(db: Session, ctx: Ctx, case_id: uuid.UUID, qty: int, day: date, note: str, received_at: datetime | None) -> dict:
    case, buckets, order, line, source = _replacement_state(db, ctx, case_id, qty, day)
    standards.receiving_time(db, ctx, day, received_at)
    body = {"case_id": str(case.id), "case_version": case.version, "order_id": str(order.id), "order_version": order.version,
            "line_id": line.id, "qty": qty, "date": day.isoformat(), "note": note[:900],
            "received_at": received_at.isoformat() if received_at else None}
    p = svc.create_preview(db, ctx, "replacement", body)
    return {"id": str(p.id), "case": case.code, "order_code": order.code, "sku": line.product_code, "color": line.color,
            "size": line.size, "qty": qty, "ordered": line.qty, "received_before": line.received,
            "received_after": line.received + qty, "physical_excess_after": max(0, line.received + qty - line.qty),
            "standard": source["standard"]["label"],
            "replacement_waiting_after": buckets["replacement_approved"] - buckets["replacement_delivered"] - qty,
            "explain": "Đây là hàng MỚI giao thay cho hàng lỗi: số nhận tăng, số đặt giữ nguyên, QC kiểm riêng lô này. "
                       "Hàng cũ sửa xong dùng thao tác 'Nhận lại hàng sửa'."}


def confirm_replacement(db: Session, ctx: Ctx, case_id: uuid.UUID, preview_id: uuid.UUID, key: str) -> dict:
    p = svc.load_preview(db, ctx, preview_id, "replacement")
    body = p.body
    if body["case_id"] != str(case_id):
        bad("Bản xem trước không thuộc case này.")
    if p.status != "pending":
        conflict("Bản xem trước này đã được xác nhận.")
    if datetime.now(timezone.utc) - p.created_at > timedelta(minutes=15):
        conflict("Bản xem trước quá 15 phút; hãy xem trước lại.")
    case = _get(db, ctx.workspace_id, case_id, for_update=True)
    if case.version != body["case_version"]:
        conflict("Case đã thay đổi sau khi xem trước. Hãy xem trước lại.")
    day = date.fromisoformat(body["date"])
    _, _, order, line, source = _replacement_state(db, ctx, case_id, body["qty"], day)
    standard = source["standard"]
    result, _ = ords.receive(db, ctx, order.id, f"replacement-{preview_id}", body["order_version"], day,
                             f"Giao bù cho {case.code}. {body['note']}".strip(), [{"line_id": line.id, "qty": body["qty"]}],
                             received_at=datetime.fromisoformat(body["received_at"]) if body["received_at"] else None,
                             kind="replacement", case_id=case.id, standard=standard)
    receipt_id = uuid.UUID(result["receipt_id"])
    _log(db, ctx, case, "replacement_delivery", body["qty"], receipt_id=receipt_id, reason=body["note"],
         document_ref=result["number"], business_date=day)
    _settle(db, case)
    p.status = "done"
    base.record(db, ctx, "case", case.id, "replacement_delivery", body["note"], {"qty": body["qty"], "receipt": result["number"]}, key)
    return {"case_id": str(case.id), "case": case.code, "version": case.version, **result}


# ---------------------------------------------------------------- reading

def case_list(db: Session, ws: uuid.UUID, f: dict, ledger: dict | None = None) -> list[dict]:
    """One row per case with its unresolved balance; the same filters feed the screen and the export."""
    ledger = ledger or ledgers.load(db, ws)
    batches = {b.id: b for b in db.scalars(select(QcBatch).where(QcBatch.workspace_id == ws))}
    today = eng.vn_today()
    codes_by_id = {cid: row["case"].code for cid, row in ledger["cases"].items()}
    out = []
    for cid, row in ledger["cases"].items():
        c, b = row["case"], row["buckets"]
        s = ledger["sources"].get(c.source_id)
        if s is None:
            continue
        end = eng.vn_day(c.resolved_at) if c.resolved_at else today
        item = {"id": str(cid), "code": c.code, "parent": codes_by_id.get(c.parent_case_id, ""), "supplier": s["supplier"],
                "order_id": str(s["order_id"]) if s["order_id"] else None, "order_code": s["order_code"],
                "receipt_number": s["receipt_number"], "sku": s["sku"], "color": s["color"], "size": s["size"],
                "standard": s["standard"]["label"] if s["standard"] else "", "qc_code": batches[c.qc_batch_id].code,
                "qc_batch_id": str(c.qc_batch_id), "defect_codes": c.defect_codes, "severity": c.severity, "initial": c.qty,
                "open": b["open"], "held": b["held"], "workshop": b["workshop"], "reqc": b["reqc"],
                "rejected_pending": b["rejected_pending"], "accepted": b["accepted"], "rejected": b["rejected"], "split": b["split"],
                "replacement_approved": b["replacement_approved"], "replacement_delivered": b["replacement_delivered"],
                "plan": c.plan, "plan_label": rules.PLANS.get(c.plan, "Chờ quyết định"), "location": c.location,
                "assignee": c.assignee, "due_date": c.due_date.isoformat() if c.due_date else None,
                "overdue": bool(c.due_date and c.due_date < today and b["open"]), "status": row["status"],
                "age_days": (end - eng.vn_day(c.opened_at)).days, "opened_at": c.opened_at.isoformat(),
                "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None, "version": c.version}
        words = eng.searchable(f.get("q") or "")
        if ((f.get("supplier") and item["supplier"] != f["supplier"]) or (f.get("sku") and item["sku"] != eng.code_of(f["sku"]))
                or (f.get("color") and eng.color_key(item["color"]) != eng.color_key(f["color"]))
                or (f.get("size") and item["size"] != f["size"].strip().upper())
                or (f.get("order") and f["order"].lower() not in item["order_code"].lower())
                or (f.get("standard") and f["standard"] != item["standard"])
                or (f.get("defect_code") and f["defect_code"] not in item["defect_codes"])
                or (f.get("severity") and f["severity"] != item["severity"])
                or (f.get("assignee") and f["assignee"] != item["assignee"])
                or (f.get("status") == "unresolved" and not item["open"])
                or (f.get("status") not in (None, "", "unresolved") and f["status"] != item["status"])
                or (f.get("overdue") in (True, "true") and not item["overdue"])
                or (f.get("min_age") and item["age_days"] < int(f["min_age"]))
                or (words and words not in eng.searchable(" ".join([item["code"], item["order_code"], item["sku"], item["color"],
                                                                    item["supplier"], item["receipt_number"]])))):
            continue
        out.append(item)
    out.sort(key=lambda r: (r["status"] == "CLOSED", not r["overdue"], -r["age_days"], r["code"]))
    return out


def case_detail(db: Session, ws: uuid.UUID, case_id: uuid.UUID) -> dict:
    case = _get(db, ws, case_id)
    ledger = ledgers.load(db, ws)
    rows = case_list(db, ws, {}, ledger)
    item = next((r for r in rows if r["id"] == str(case.id)), None)
    if item is None:
        raise HTTPException(404, "Case thuộc phiếu đã đảo.")
    batch = qc.batch_detail(db, ws, case.qc_batch_id)
    reinspections = [qc.batch_summary(b) for b in db.scalars(select(QcBatch).where(
        QcBatch.workspace_id == ws, QcBatch.case_id == case.id, QcBatch.state != "discarded").order_by(QcBatch.code))]
    names = {c["code"]: c["name"] for c in qc.get_criteria(db, ws)["defect_codes"]}
    executors = _executors(db, case.id)
    return {**item, "defect_names": [names.get(c, c) for c in case.defect_codes],
            "source": ledgers.source_json(ledger["sources"][case.source_id]),
            "qc_batch": batch, "reinspections": reinspections,
            "files": [base.file_dict(x) for x in base.files_for(db, ws, case_id=case.id)], "file_kinds": FILE_KINDS,
            "plans": rules.PLANS, "bucket_labels": rules.BUCKET_LABEL,
            "children": [{"id": r["id"], "code": r["code"], "initial": r["initial"], "open": r["open"]} for r in rows if r["parent"] == case.code],
            "actions": [{"id": a.id, "action": a.action, "qty": a.qty, "moves": a.moves, "reason": a.reason,
                         "document_ref": a.document_ref, "date": a.business_date.isoformat(),
                         "due_date": a.due_date.isoformat() if a.due_date else None, "data": a.data, "file_ids": a.file_ids,
                         "actor": a.actor_name, "at": a.at.isoformat(), "executor": executors.get(a.id)} for a in _actions(db, case.id)],
            "executors": [{"id": str(p.id), "name": p.name} for p in active_suppliers(db, ws)]}
