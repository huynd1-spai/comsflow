"""Orders against locked standards: bindings per line, the confirm gate, the delivery schedule, approved closing, the
physical sources created by receiving and the approved baseline exceptions."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import production as eng
from ..engines import production_qc as qc
from ..engines import production_samples as sample_rules
from ..models_production import Order, OrderLine, Receipt, ReceiptLine, ReceiptVoid, UnmatchedReceipt
from ..models_production_quality import (Baseline, DefectAction, DeliveryBatch, LineBinding, OrderClosure, OrderClosureReversal,
                                         OrderConfirmation, OrderMeta, QcBatch, QcDisposition, QcSource, ReceiptMeta, SourceStandard)
from . import production as svc
from . import production_base as base
from . import production_ledger as ledgers
from . import production_samples as samples
from .production import bad, conflict, user_name

STAGES = ("Nháp", "Chờ giao", "Chờ giao / giao dở", "Đã giao đủ, chờ chốt", "Hoàn tất có duyệt", "Tạm dừng",
          "Đã hủy phần còn lại", "Đã xóa")
# Earlier label of an order that is confirmed / in production with nothing received yet. It is now "Chờ giao" (LOGIC §5);
# the old wording stays in ``stage_detail`` and is still accepted by the dashboard stage filter.
LEGACY_STAGES = ("Đã xác nhận", "Đang sản xuất")
UNCONFIRMED = "Lệnh chưa được duyệt xác nhận sản xuất. Dùng thao tác 'Lên chính thức'."


# ---------------------------------------------------------------- context & gate

def is_new(db: Session, order_id: uuid.UUID) -> bool:
    return db.get(OrderMeta, order_id) is not None


def confirmation_of(db: Session, order_id: uuid.UUID) -> OrderConfirmation | None:
    return db.scalar(select(OrderConfirmation).where(OrderConfirmation.order_id == order_id).order_by(OrderConfirmation.at.desc()).limit(1))


def closure_of(db: Session, ws: uuid.UUID, order_id: uuid.UUID) -> OrderClosure | None:
    c = db.scalar(select(OrderClosure).where(OrderClosure.workspace_id == ws, OrderClosure.order_id == order_id)
                  .order_by(OrderClosure.at.desc()).limit(1))
    return None if c is None or db.get(OrderClosureReversal, c.id) is not None else c


def check_not_closed(db: Session, o: Order) -> None:
    if closure_of(db, o.workspace_id, o.id) is not None:
        conflict("Lệnh đã chốt hoàn tất. Mở lại lệnh (cần quyền duyệt và lý do) trước khi thao tác.")


def guard_status(db: Session, o: Order, new_status: str) -> None:
    """A draft leaves "Nháp" only through confirmation. Existing (legacy) orders keep their free internal statuses."""
    if new_status == o.status:
        return
    confirmed = confirmation_of(db, o.id) is not None
    if not confirmed and (o.status == "Nháp" or is_new(db, o.id)) and new_status != "Nháp":
        conflict(f"{o.code}: {UNCONFIRMED}")
    if confirmed and new_status == "Nháp":
        conflict(f"{o.code}: lệnh đã xác nhận không quay về Nháp được; dùng Tạm dừng hoặc Hủy phần còn chờ.")


def stage_detail_of(d: dict) -> str:
    """The wording used before "Chờ giao" existed: Đã xác nhận / Đang sản xuất for an order with nothing received yet."""
    return "Đang sản xuất" if d["status"] == "Đang sản xuất" else "Đã xác nhận"


def stage_of(d: dict, confirmed: bool, closed: bool) -> str:
    """Display stage (LOGIC §5). Mapping of the internal statuses: Nháp -> Nháp; Đã gửi xưởng / Đã xác nhận / Đang sản xuất with
    nothing received -> Chờ giao; received and still owing -> Chờ giao / giao dở; nothing owed -> Đã giao đủ, chờ chốt; a closing
    -> Hoàn tất có duyệt. Tạm dừng, Đã hủy phần còn lại and Đã xóa are unchanged. The internal status is never changed."""
    if d["deleted_at"]:
        return "Đã xóa"
    if closed:
        return "Hoàn tất có duyệt"
    if d["cancelled"]:
        return "Đã hủy phần còn lại"
    if d["status"] == "Tạm dừng":
        return "Tạm dừng"
    if d["status"] == "Nháp" and not confirmed and not d["totals"]["received"]:
        return "Nháp"
    if d["totals"]["received"]:
        return "Chờ giao / giao dở" if d["totals"]["pending"] else "Đã giao đủ, chờ chốt"
    return "Chờ giao"


# ---------------------------------------------------------------- eligible standards & bindings

def eligible(labels: dict, sku: str, color: str, size: str) -> list[tuple[uuid.UUID, dict]]:
    """Locked versions whose approved scope contains the SKU, newest first."""
    found = [(vid, v) for vid, v in labels.items() if sample_rules.covers(v["snapshot"], sku, color, size)]
    return sorted(found, key=lambda x: (x[1]["sample_code"], -x[1]["seq"]))


def resolve(labels: dict, rows: dict, order_id: uuid.UUID, line: OrderLine) -> tuple[uuid.UUID | None, str, str]:
    """(version id, how: explicit | effective | missing (no sample at all, may be waived), problem). Only ever the version in force at approval time, or the one a
    person picked: two samples covering one SKU are never guessed between."""
    chosen = ledgers.valid_binding(rows, order_id, line.id, line.variant_id)
    name = f"{line.product_code} {line.color} {line.size}"
    if chosen is not None:
        v = labels.get(chosen.sample_version_id)
        if v is None or not sample_rules.covers(v["snapshot"], line.product_code, line.color, line.size):
            return None, "", f"{name}: chuẩn đã chọn không bao gồm mã–màu–size này."
        return chosen.sample_version_id, "explicit", ""
    current = [(vid, v) for vid, v in eligible(labels, line.product_code, line.color, line.size) if v["effective"]]
    if len(current) == 1:
        return current[0][0], "effective", ""
    if current:
        return None, "", f"{name}: có {len(current)} mẫu chốt cùng phù hợp ({', '.join(v['label'] for _, v in current)}); hãy chọn chuẩn."
    return None, "missing", f"{name}: chưa có mẫu chốt nào đang hiệu lực bao gồm mã–màu–size này."


def _bind(db: Session, ctx: Ctx, o: Order, line: OrderLine, version_id: uuid.UUID | None, labels: dict, approval_ref: str,
          reason: str) -> None:
    db.add(LineBinding(workspace_id=ctx.workspace_id, order_id=o.id, line_id=line.id, variant_id=line.variant_id,
                       sample_version_id=version_id, snapshot_hash=labels[version_id]["hash"] if version_id else "",
                       approval_ref=approval_ref, reason=reason, actor_id=ctx.user.id, actor_name=user_name(ctx)))
    db.flush()


def set_bindings(db: Session, ctx: Ctx, o: Order, choices: list[dict], reason: str) -> None:
    """Pick the standard of lines. On a confirmed order this is a standard change: approval and reason required."""
    confirmed = confirmation_of(db, o.id) is not None
    if confirmed:
        base.require(db, ctx, "order_approve", "Đổi chuẩn trên lệnh đã xác nhận cần quyền duyệt lệnh.")
        if not eng.valid_reason(reason):
            bad("Đổi chuẩn trên lệnh đã xác nhận cần lý do (3–450 ký tự).")
    else:
        base.require(db, ctx, "order_edit")
    if not choices or len({c["line_id"] for c in choices}) != len(choices):
        bad("Chọn chuẩn cho ít nhất một dòng, không trùng dòng.")
    labels = samples.labels(db, ctx.workspace_id)
    by_id = {ln.id: ln for ln in o.lines}
    changed = []
    for c in choices:
        line = by_id.get(c["line_id"])
        if line is None:
            bad("Dòng không thuộc lệnh này.")
        vid = c.get("sample_version_id")
        if vid is None:
            if confirmed:
                bad("Lệnh đã xác nhận: không bỏ chuẩn, chỉ đổi sang phiên bản đã chốt khác.")
        elif vid not in labels:
            bad("Chỉ gắn được phiên bản mẫu đã chốt.")
        elif not sample_rules.covers(labels[vid]["snapshot"], line.product_code, line.color, line.size):
            bad(f"{labels[vid]['label']} không bao gồm {line.product_code} {line.color} {line.size} (sai mã, màu hoặc size).")
        previous = ledgers.valid_binding(ledgers.binding_rows(db, ctx.workspace_id, o.id), o.id, line.id, line.variant_id)
        changed.append({"line_id": line.id, "from": str(previous.sample_version_id) if previous else None, "to": str(vid) if vid else None})
        _bind(db, ctx, o, line, vid, labels, "binding-change" if confirmed else "", reason.strip())
    o.version += 1
    db.flush()
    base.record(db, ctx, "order", o.id, "binding", reason, {"changes": changed, "confirmed": confirmed})


def check_lines(db: Session, ws: uuid.UUID, lines: list[dict]) -> list[dict]:
    """The same resolution for lines not saved yet, so the person can be told before the order is made official."""
    labels = samples.labels(db, ws)
    out = []
    for x in lines:
        current = [v for _, v in eligible(labels, x["sku"], x["color"], x["size"]) if v["effective"]]
        if len(current) != 1:
            out.append({"sku": x["sku"], "color": x["color"], "size": x["size"], "how": "ambiguous" if current else "missing"})
    return out


def confirm(db: Session, ctx: Ctx, o: Order, reason: str, status: str, allow_missing: bool = False) -> dict:
    """The production gate. Called with the order locked and its version checked. ``allow_missing``: the approver has
    seen that some lines have no locked sample and goes ahead; QC of those goods waits until a standard is assigned."""
    if o.deleted_at or o.cancelled:
        conflict("Lệnh đã xóa hoặc đã hủy phần còn lại.")
    check_not_closed(db, o)
    if confirmation_of(db, o.id) is not None:
        conflict("Lệnh đã được xác nhận trước đó.")
    if status not in eng.STATUSES or status in ("Nháp", "Tạm dừng"):
        bad("Trạng thái sau xác nhận: Đã gửi xưởng, Đã xác nhận hoặc Đang sản xuất.")
    labels = samples.labels(db, ctx.workspace_id)
    rows = ledgers.binding_rows(db, ctx.workspace_id, o.id)
    resolved, problems = [], []
    for line in o.lines:
        vid, how, problem = resolve(labels, rows, o.id, line)
        if problem and not (allow_missing and how == "missing"):
            problems.append(problem)
        else:
            resolved.append((line, vid, how))
    if problems:
        bad("Chưa thể xác nhận sản xuất: có dòng chưa có mẫu chốt phù hợp. Lệnh vẫn được lưu nháp.", problems[:60])
    confirmation = OrderConfirmation(id=uuid.uuid4(), workspace_id=ctx.workspace_id, order_id=o.id, order_version=o.version,
                                     lines=[{"line_id": ln.id, "variant_id": ln.variant_id, "sku": ln.product_code, "color": ln.color,
                                             "size": ln.size, "qty": ln.qty, "sample_version_id": str(vid) if vid else None,
                                             "standard": labels[vid]["label"] if vid else "",
                                             "hash": labels[vid]["hash"] if vid else "", "chosen": how}
                                            for ln, vid, how in resolved],
                                     reason=(reason or "").strip()[:450], actor_id=ctx.user.id, actor_name=user_name(ctx))
    db.add(confirmation)
    db.flush()
    for line, vid, _ in resolved:
        if vid is None:
            continue
        _bind(db, ctx, o, line, vid, labels, str(confirmation.id), (reason or "").strip()[:450])
    self_approved = o.created_by == ctx.user.id
    base.record(db, ctx, "order", o.id, "confirm", reason, {"lines": confirmation.lines, "self_approved": self_approved})
    return {"confirmation_id": str(confirmation.id), "self_approved": self_approved}


def bind_new_lines(db: Session, ctx: Ctx, o: Order) -> None:
    """After editing a confirmed order: every line (new or changed too) must still carry an approved standard."""
    confirmation = confirmation_of(db, o.id)
    if confirmation is None:
        return
    labels = samples.labels(db, ctx.workspace_id)
    rows = ledgers.binding_rows(db, ctx.workspace_id, o.id)
    waived = any(x["sample_version_id"] is None for x in confirmation.lines)  # made official without every sample
    problems = []
    for line in o.lines:
        if ledgers.valid_binding(rows, o.id, line.id, line.variant_id) is None:
            vid, how, problem = resolve(labels, rows, o.id, line)
            if problem:
                if not (waived and how == "missing"):
                    problems.append(problem)
            else:
                _bind(db, ctx, o, line, vid, labels, str(confirmation.id), "Dòng thêm / đổi khi sửa lệnh đã xác nhận")
    if problems:
        bad("Lệnh đã xác nhận: dòng mới hoặc đã đổi cần mẫu chốt phù hợp.", problems[:60])


# ---------------------------------------------------------------- delivery schedule

def parse_due(value: str) -> tuple[datetime, bool]:
    """"YYYY-MM-DD" = end of that day in Vietnam. A date-time must say its time zone."""
    text = (value or "").strip()
    if len(text) == 10:
        try:
            return qc.end_of_day(date.fromisoformat(text)), True
        except ValueError:
            bad(f"Ngày hẹn '{value}' không hợp lệ (YYYY-MM-DD).")
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        bad(f"Thời điểm hẹn '{value}' không hợp lệ.")
    if at.tzinfo is None:
        bad(f"Thời điểm '{value}' thiếu múi giờ (ví dụ +07:00).")
    return at, False


def current_batches(db: Session, ws: uuid.UUID, order_id: uuid.UUID | None = None) -> list[DeliveryBatch]:
    """The batches of the latest baseline of every (order line, kind, case)."""
    q = select(DeliveryBatch).where(DeliveryBatch.workspace_id == ws)
    if order_id is not None:
        q = q.where(DeliveryBatch.order_id == order_id)
    rows = list(db.scalars(q))
    latest: dict[tuple, int] = {}
    for b in rows:
        key = (b.order_id, b.line_id, b.kind, b.case_id)
        latest[key] = max(latest.get(key, 0), b.baseline)
    return sorted((b for b in rows if b.baseline == latest[(b.order_id, b.line_id, b.kind, b.case_id)]),
                  key=lambda b: (str(b.order_id), b.line_id, b.due_at, b.batch_no))


def baseline_batches(db: Session, ws: uuid.UUID, order_id: uuid.UUID | None = None) -> list[DeliveryBatch]:
    """The FIRST version of the schedule of every (order line, kind, case): the commitment the workshop first gave. Later
    re-promises (new baselines) never replace it; on-time delivery is measured against it (LOGIC §2)."""
    q = select(DeliveryBatch).where(DeliveryBatch.workspace_id == ws)
    if order_id is not None:
        q = q.where(DeliveryBatch.order_id == order_id)
    rows = list(db.scalars(q))
    first: dict[tuple, int] = {}
    for b in rows:
        key = (b.order_id, b.line_id, b.kind, b.case_id)
        first[key] = min(first.get(key, b.baseline), b.baseline)
    return sorted((b for b in rows if b.baseline == first[(b.order_id, b.line_id, b.kind, b.case_id)]),
                  key=lambda b: (str(b.order_id), b.line_id, b.due_at, b.batch_no))


def next_baseline(db: Session, order_id: uuid.UUID, line_id: int) -> int:
    used = db.scalars(select(DeliveryBatch.baseline).where(DeliveryBatch.order_id == order_id, DeliveryBatch.line_id == line_id))
    return max(used, default=0) + 1


def set_schedule(db: Session, ctx: Ctx, o: Order, plans: list[dict], reason: str) -> None:
    """A new baseline for the given lines. After confirmation this changes a commitment: approval and reason required."""
    if o.deleted_at or o.cancelled:
        conflict("Lệnh đã xóa hoặc đã hủy phần còn lại.")
    check_not_closed(db, o)
    has_baseline = db.scalar(select(DeliveryBatch.id).where(DeliveryBatch.order_id == o.id).limit(1)) is not None
    confirmed = confirmation_of(db, o.id) is not None
    if confirmed or has_baseline and not is_new(db, o.id):
        base.require(db, ctx, "order_approve", "Lập / đổi lịch giao của lệnh đã xác nhận cần quyền duyệt lệnh.")
    else:
        base.require(db, ctx, "order_edit")
    if (confirmed or has_baseline) and not eng.valid_reason(reason):
        bad("Đổi lịch giao cần lý do (3–450 ký tự).")
    if not plans or len({p["line_id"] for p in plans}) != len(plans):
        bad("Chọn ít nhất một dòng, không trùng.")
    by_id = {ln.id: ln for ln in o.lines}
    changes = []
    old = current_batches(db, o.workspace_id, o.id)
    for plan in plans:
        line = by_id.get(plan["line_id"])
        if line is None:
            bad("Dòng không thuộc lệnh này.")
        batches = plan.get("batches") or []
        if not 1 <= len(batches) <= 50:
            bad("Mỗi dòng cần 1–50 đợt giao.")
        parsed = []
        for b in batches:
            if not isinstance(b.get("qty"), int) or not 1 <= b["qty"] <= eng.MAX_QTY:
                bad("Số lượng mỗi đợt giao phải là số nguyên dương.")
            due, date_only = parse_due(b.get("due", ""))
            parsed.append((b["qty"], due, date_only, (b.get("owner") or "")[:200]))
        if sum(p[0] for p in parsed) > line.qty:
            bad(f"{line.product_code} {line.color} {line.size}: tổng lịch giao vượt số đặt {line.qty}.")
        number = next_baseline(db, o.id, line.id)
        for n, (qty, due, date_only, owner) in enumerate(sorted(parsed, key=lambda p: p[1]), 1):
            db.add(DeliveryBatch(id=uuid.uuid4(), workspace_id=ctx.workspace_id, order_id=o.id, line_id=line.id, baseline=number,
                                 batch_no=n, qty=qty, due_at=due, date_only=date_only, kind="original", owner=owner,
                                 reason=(reason or "").strip()[:450], approved_by=ctx.user.id, approved_name=user_name(ctx)))
        changes.append({"line_id": line.id, "baseline": number,
                        "before": [{"qty": b.qty, "due_at": b.due_at.isoformat()} for b in old if b.line_id == line.id and b.kind == "original"],
                        "after": [{"qty": p[0], "due_at": p[1].isoformat()} for p in parsed]})
        db.flush()
    o.version += 1
    db.flush()
    base.record(db, ctx, "order", o.id, "schedule", reason, {"lines": changes})


def batch_progress(db: Session, ws: uuid.UUID, order_id: uuid.UUID | None = None, version: str = "latest") -> list[dict]:
    """Delivery batches with the received quantity assigned to them (each unit to one batch only). ``version``: "latest" = the
    schedule now in force (what is still promised), "baseline" = the first schedule ever approved (what on-time delivery is
    measured against). A replacement batch never promises more than its case still has approved (part of an approval may have
    been withdrawn)."""
    batches = baseline_batches(db, ws, order_id) if version == "baseline" else current_batches(db, ws, order_id)
    approved: dict[uuid.UUID, int] = {}
    for case_id, action, qty in db.execute(select(DefectAction.case_id, DefectAction.action, DefectAction.qty).where(
            DefectAction.workspace_id == ws, DefectAction.action.in_(("replacement_approve", "replacement_cancel")))):
        approved[case_id] = approved.get(case_id, 0) + (qty if action == "replacement_approve" else -qty)
    if not batches:
        return []
    q = select(Receipt).where(Receipt.workspace_id == ws, Receipt.order_id.in_({b.order_id for b in batches}),
                              ~select(ReceiptVoid.receipt_id).where(ReceiptVoid.receipt_id == Receipt.id).exists())
    meta = {x.receipt_id: x for x in db.scalars(select(ReceiptMeta).where(ReceiptMeta.workspace_id == ws))}
    arrivals: dict[tuple, list[dict]] = {}
    for r in db.scalars(q):
        info = meta.get(r.id)
        kind, case_id = (info.kind, info.case_id) if info else ("new", None)
        at = info.received_at if info else qc.end_of_day(r.received_date)
        for x in r.lines:
            key = (r.order_id, x.order_line_id, "replacement" if kind == "replacement" else "original",
                   case_id if kind == "replacement" else None)
            arrivals.setdefault(key, []).append({"qty": x.qty, "received_at": at})
    groups: dict[tuple, list[DeliveryBatch]] = {}
    for b in batches:
        groups.setdefault((b.order_id, b.line_id, b.kind, b.case_id), []).append(b)
    out = []
    for key, mine in groups.items():
        rows = [{"id": str(b.id), "order_id": b.order_id, "line_id": b.line_id, "kind": b.kind, "case_id": b.case_id,
                 "baseline": b.baseline, "batch_no": b.batch_no,
                 "qty": min(b.qty, approved.get(b.case_id, 0)) if b.kind == "replacement" else b.qty, "due_at": b.due_at,
                 "date_only": b.date_only, "owner": b.owner, "reason": b.reason, "approved_by": b.approved_name} for b in mine]
        rows = [r for r in rows if r["qty"] > 0]
        out.extend(qc.assign_receipts(rows, arrivals.get(key, [])))
    return sorted(out, key=lambda r: (str(r["order_id"]), r["line_id"], r["due_at"], r["batch_no"]))


def schedule_history(db: Session, ws: uuid.UUID, order_id: uuid.UUID, lines: list[dict] | None = None) -> list[dict]:
    """Every promised version of every line's delivery schedule (kind "original"): who changed the promise, when and why.
    One entry per line that has a schedule; ``versions`` oldest first, the first is the baseline, the last the current promise."""
    rows = list(db.scalars(select(DeliveryBatch).where(DeliveryBatch.workspace_id == ws, DeliveryBatch.order_id == order_id,
                                                       DeliveryBatch.kind == "original")
                           .order_by(DeliveryBatch.line_id, DeliveryBatch.baseline, DeliveryBatch.batch_no)))
    info = {ln["id"]: ln for ln in lines or []}
    per_line: dict[int, dict[int, list[DeliveryBatch]]] = {}
    for b in rows:
        per_line.setdefault(b.line_id, {}).setdefault(b.baseline, []).append(b)
    out = []
    for line_id, versions in per_line.items():
        first, last = min(versions), max(versions)
        items = []
        for number, parts in sorted(versions.items()):
            head = parts[0]
            items.append({"version": number, "is_baseline": number == first, "is_current": number == last,
                          "at": head.at.astimezone(eng.VN_TZ).isoformat(), "by": head.approved_name,
                          "by_id": str(head.approved_by) if head.approved_by else None, "reason": head.reason,
                          "total_qty": sum(p.qty for p in parts),
                          "last_due_date": eng.vn_day(max(p.due_at for p in parts)).isoformat(),
                          "batches": [{"batch_no": p.batch_no, "qty": p.qty, "due_at": p.due_at.astimezone(eng.VN_TZ).isoformat(),
                                       "due_date": eng.vn_day(p.due_at).isoformat(), "owner": p.owner} for p in parts]})
        ln = info.get(line_id) or {}
        slip = (date.fromisoformat(items[-1]["last_due_date"]) - date.fromisoformat(items[0]["last_due_date"])).days
        out.append({"line_id": line_id, "sku": ln.get("sku", ""), "color": ln.get("color", ""), "size": ln.get("size", ""),
                    "changes": len(items) - 1, "slip_days": slip, "versions": items})
    return out


def batch_json(b: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    left = max(0, b["qty"] - b["assigned"])
    state = ("Đủ vật lý" if not left else "Quá hạn, còn chờ" if b["due_at"] < now else "Còn chờ giao mới")
    return {**b, "order_id": str(b["order_id"]), "case_id": str(b["case_id"]) if b["case_id"] else None,
            "due_at": b["due_at"].astimezone(eng.VN_TZ).isoformat(), "due_date": eng.vn_day(b["due_at"]).isoformat(),
            "waiting": left, "state": state}


# ---------------------------------------------------------------- closing ("completed with approval")

def closing_check(db: Session, o: Order) -> dict:
    """The balances that decide whether the order may be closed, and what an approver would have to accept."""
    ledger = ledgers.load(db, o.workspace_id)
    lines, blockers = [], []
    totals = {k: 0 for k in ("ordered", "received", "accepted", "shortage_physical", "shortage_quality", "excess", "accepted_excess",
                             "waiting_qc", "blocked", "legacy_unassessed", "open_defects", "rejected")}
    for ln in o.lines:
        q = ledgers.line_quality(ledger, o.id, ln.id)
        row = {"line_id": ln.id, "sku": ln.product_code, "color": ln.color, "size": ln.size, "ordered": ln.qty, "received": ln.received,
               "accepted": q["accepted"], "shortage_physical": 0 if o.cancelled else max(0, ln.qty - ln.received),
               "shortage_quality": 0 if o.cancelled else max(0, ln.qty - q["accepted"]), "excess": max(0, ln.received - ln.qty),
               "accepted_excess": max(0, q["accepted"] - ln.qty), "waiting_qc": q["pending_first"] - q["blocked"], "blocked": q["blocked"],
               "legacy_unassessed": q["legacy_unassessed"], "open_defects": 0, "rejected": q["rejected"]}
        lines.append(row)
    open_cases = []
    for c in ledger["cases"].values():
        source = ledger["sources"].get(c["case"].source_id)
        if source and source["order_id"] == o.id:
            owed = c["buckets"]["replacement_approved"] - c["buckets"]["replacement_delivered"]
            if c["buckets"]["open"] or owed:
                open_cases.append({"code": c["case"].code, "open": c["buckets"]["open"], "replacement_waiting": owed})
                next(r for r in lines if r["line_id"] == source["line_id"])["open_defects"] += c["buckets"]["open"]
    for row in lines:
        for k in totals:
            totals[k] += row[k]
    if open_cases:
        blockers.append("Còn hàng lỗi chưa có quyết định xử lý: " + ", ".join(
            f"{c['code']} ({c['open']} mở" + (f", {c['replacement_waiting']} chờ giao bù" if c["replacement_waiting"] else "") + ")"
            for c in open_cases) + ".")
    if totals["waiting_qc"]:
        blockers.append(f"Còn {totals['waiting_qc']} sản phẩm đã có chuẩn nhưng chưa kiểm hoặc chưa duyệt QC.")
    mine = {sid for sid, s in ledger["sources"].items() if s["order_id"] == o.id}
    open_lots = select(QcBatch).where(QcBatch.workspace_id == o.workspace_id, QcBatch.state.in_(("draft", "submitted")))
    pending_batches = [b.code for b in db.scalars(open_lots) if {uuid.UUID(x) for x in b.content.get("source_ids", [])} & mine]
    if pending_batches:
        blockers.append("Còn lô QC chưa duyệt: " + ", ".join(pending_batches) + ".")
    needs = {"accept_shortage": bool(totals["shortage_physical"] or totals["shortage_quality"]),
             "accept_excess": bool(totals["excess"] or totals["accepted_excess"]),
             "accept_unassessed": bool(totals["blocked"] or totals["legacy_unassessed"])}
    return {"lines": lines, "totals": totals, "blockers": blockers, "needs": needs, "open_cases": open_cases}


def close(db: Session, ctx: Ctx, o: Order, reason: str, accepts: dict) -> dict:
    if o.deleted_at:
        conflict("Lệnh đã xóa.")
    check_not_closed(db, o)
    if o.status == "Nháp" and confirmation_of(db, o.id) is None:
        conflict("Lệnh nháp chưa phải cam kết sản xuất nên không chốt được.")
    if not eng.valid_reason(reason):
        bad("Chốt lệnh cần lý do (3–450 ký tự).")
    state = closing_check(db, o)
    if state["blockers"]:
        raise HTTPException(409, {"message": "Chưa chốt được lệnh: còn việc treo.", "errors": state["blockers"]})
    missing = {"accept_shortage": "Còn thiếu so với số đặt: phải đánh dấu duyệt chốt thiếu.",
               "accept_excess": "Có giao dư / đạt dư: phải đánh dấu đã duyệt phần dư.",
               "accept_unassessed": "Có hàng chưa được đánh giá QC (hàng cũ / chờ chuẩn): phải đánh dấu chấp nhận."}
    errors = [text for k, text in missing.items() if state["needs"][k] and not accepts.get(k)]
    if errors:
        bad("Chốt lệnh với ngoại lệ cần quyết định rõ cho từng phần còn lại.", errors)
    summary = {"lines": state["lines"], "totals": state["totals"], "needs": state["needs"],
               "accepted_exceptions": {k: bool(accepts.get(k)) for k in missing}, "exception": any(state["needs"].values())}
    row = OrderClosure(id=uuid.uuid4(), workspace_id=ctx.workspace_id, order_id=o.id, order_version=o.version, summary=summary,
                       reason=reason.strip(), actor_id=ctx.user.id, actor_name=user_name(ctx))
    db.add(row)
    db.flush()
    base.record(db, ctx, "order", o.id, "close", reason, summary)
    return summary


def reopen_closure(db: Session, ctx: Ctx, o: Order, reason: str) -> None:
    closure = closure_of(db, ctx.workspace_id, o.id)
    if closure is None:
        conflict("Lệnh chưa chốt.")
    if not eng.valid_reason(reason):
        bad("Mở lại lệnh cần lý do (3–450 ký tự).")
    db.add(OrderClosureReversal(closure_id=closure.id, workspace_id=ctx.workspace_id, reason=reason.strip(), actor_id=ctx.user.id,
                                actor_name=user_name(ctx)))
    base.record(db, ctx, "order", o.id, "reopen_closure", reason, {"closure_id": str(closure.id)})


# ---------------------------------------------------------------- physical sources

def _assign(db: Session, ctx: Ctx, source: QcSource, origin: str, digest_: str, version_id: uuid.UUID | None = None,
            baseline_id: uuid.UUID | None = None) -> None:
    db.add(SourceStandard(workspace_id=ctx.workspace_id, source_id=source.id, sample_version_id=version_id, baseline_id=baseline_id,
                          snapshot_hash=digest_, origin=origin, actor_id=ctx.user.id))


def on_receipt(db: Session, ctx: Ctx, o: Order, receipt: Receipt, received_at: datetime, backdated: bool, kind: str = "new",
               case_id: uuid.UUID | None = None, standard: dict | None = None) -> None:
    """Every new physical receipt line becomes one QC source. Its standard is the line's approved binding at this moment;
    without one (legacy or unconfirmed order) the goods are kept and QC waits."""
    db.add(ReceiptMeta(receipt_id=receipt.id, workspace_id=ctx.workspace_id, kind=kind, case_id=case_id, received_at=received_at,
                       backdated=backdated))
    rows = ledgers.binding_rows(db, ctx.workspace_id, o.id)
    confirmed = confirmation_of(db, o.id) is not None
    created = []
    for line in receipt.lines:
        source = QcSource(id=uuid.uuid4(), workspace_id=ctx.workspace_id, receipt_line_id=line.id, receipt_id=receipt.id,
                          order_id=o.id, line_id=line.order_line_id, variant_id=line.variant_id, product_code=line.product_code,
                          color=line.color, size=line.size, qty=line.qty, supplier_name=receipt.supplier_name,
                          received_date=receipt.received_date, received_at=received_at,
                          origin="replacement" if kind == "replacement" else "new", case_id=case_id)
        db.add(source)
        created.append((source, line))
    db.flush()
    for source, line in created:
        if standard is not None:  # a replacement is inspected against the standard approved for its case
            if standard["type"] == "sample_version":
                _assign(db, ctx, source, "replacement", standard["hash"], version_id=uuid.UUID(standard["id"]))
            else:
                _assign(db, ctx, source, "replacement", standard["hash"], baseline_id=uuid.UUID(standard["id"]))
            continue
        binding = ledgers.valid_binding(rows, o.id, line.order_line_id, line.variant_id)
        if confirmed and binding is not None and binding.approval_ref:
            _assign(db, ctx, source, "binding", binding.snapshot_hash, version_id=binding.sample_version_id)
    db.flush()


def on_unmatched(db: Session, ctx: Ctx, items: list[UnmatchedReceipt], received_at: datetime) -> None:
    for u in items:
        db.add(QcSource(id=uuid.uuid4(), workspace_id=ctx.workspace_id, unmatched_id=u.id, variant_id=u.variant_id,
                        product_code=u.product_code, color=u.color, size=u.size, qty=u.qty, supplier_name=u.supplier_name,
                        received_date=u.received_date, received_at=received_at, origin="new"))
    db.flush()


def receiving_time(db: Session, ctx: Ctx, day: date, received_at: datetime | None) -> tuple[datetime, bool]:
    """(arrival time, backdated). Today without a time = now; an earlier day without a time = end of that day (the
    careful choice for on-time figures). Recording an earlier day needs the exception right."""
    today = eng.vn_today()
    if day > today:
        bad("Ngày nhận hàng không được ở tương lai.")
    if received_at is not None:
        if received_at.tzinfo is None:
            bad("Thời điểm nhận thiếu múi giờ (ví dụ +07:00).")
        if eng.vn_day(received_at) != day:
            bad(f"Thời điểm nhận ({eng.vn_day(received_at).isoformat()} giờ Việt Nam) không khớp ngày nhận {day.isoformat()}.")
        if received_at > eng.vn_now():
            bad("Thời điểm nhận không được ở tương lai.")
    if day < today:
        base.require(db, ctx, "receive_exception", f"Ghi lùi ngày nhận ({day.isoformat()}) cần quyền duyệt ngoại lệ nhận hàng.")
    at = received_at or (eng.vn_now() if day == today else qc.end_of_day(day))
    return at, day < today


# ---------------------------------------------------------------- approved baseline for goods without a standard

def _physical(db: Session, ctx: Ctx, ref: dict) -> tuple[QcSource, bool]:
    """The QC source of a physical item, creating it for legacy receipts and unmatched goods. (source, was created)"""
    ws = ctx.workspace_id
    if ref.get("source_id"):
        s = db.scalar(select(QcSource).where(QcSource.id == ref["source_id"], QcSource.workspace_id == ws))
        if s is None:
            raise HTTPException(404, "Không tìm thấy nguồn hàng.")
        return s, False
    if ref.get("receipt_line_id") is not None:
        found = db.execute(select(ReceiptLine, Receipt).join(Receipt, Receipt.id == ReceiptLine.receipt_id)
                           .where(ReceiptLine.id == ref["receipt_line_id"], Receipt.workspace_id == ws)).first()
        if found is None:
            raise HTTPException(404, "Không tìm thấy dòng biên nhận.")
        line, receipt = found
        existing = db.scalar(select(QcSource).where(QcSource.receipt_line_id == line.id))
        if existing is not None:
            return existing, False
        s = QcSource(id=uuid.uuid4(), workspace_id=ws, receipt_line_id=line.id, receipt_id=receipt.id, order_id=receipt.order_id,
                     line_id=line.order_line_id, variant_id=line.variant_id, product_code=line.product_code, color=line.color,
                     size=line.size, qty=line.qty, supplier_name=receipt.supplier_name, received_date=receipt.received_date,
                     received_at=qc.end_of_day(receipt.received_date), origin="legacy")
    elif ref.get("unmatched_id"):
        u = db.scalar(select(UnmatchedReceipt).where(UnmatchedReceipt.id == ref["unmatched_id"], UnmatchedReceipt.workspace_id == ws))
        if u is None:
            raise HTTPException(404, "Không tìm thấy hàng chưa đối chiếu.")
        existing = db.scalar(select(QcSource).where(QcSource.unmatched_id == u.id))
        if existing is not None:
            return existing, False
        s = QcSource(id=uuid.uuid4(), workspace_id=ws, unmatched_id=u.id, variant_id=u.variant_id, product_code=u.product_code,
                     color=u.color, size=u.size, qty=u.qty, supplier_name=u.supplier_name, received_date=u.received_date,
                     received_at=qc.end_of_day(u.received_date), origin="legacy")
    else:
        bad("Mỗi nguồn cần source_id, receipt_line_id hoặc unmatched_id.")
    db.add(s)
    db.flush()
    return s, True


def approve_baseline(db: Session, ctx: Ctx, data: dict, files: list[tuple[str, bytes]]) -> dict:
    """Goods received without a standard get one only by an explicit approval with a stated scope, reason and evidence.
    Nothing is picked automatically, receipts are not edited and no result is implied."""
    kind, reason, refs = data.get("kind"), (data.get("reason") or "").strip(), data.get("sources") or []
    if kind not in ("sample_version", "exception"):
        bad("Chọn: mẫu chốt cho đúng lô, hoặc chuẩn ngoại lệ.")
    if not eng.valid_reason(reason):
        bad("Nhập lý do áp chuẩn (3–450 ký tự).")
    if not 1 <= len(refs) <= 500:
        bad("Chọn 1–500 nguồn hàng.")
    svc.lock(db, f"prd-baseline:{ctx.workspace_id}")
    voided = set(db.scalars(select(ReceiptVoid.receipt_id).where(ReceiptVoid.workspace_id == ctx.workspace_id)))
    found = [_physical(db, ctx, r)[0] for r in refs]
    if len({s.id for s in found}) != len(found):
        bad("Trùng nguồn hàng.")
    for s in found:
        if s.receipt_id in voided:
            conflict("Có nguồn thuộc phiếu nhận đã đảo.")
        if db.scalar(select(QcDisposition.id).where(QcDisposition.source_id == s.id).limit(1)):
            conflict("Nguồn đã có kết quả QC được duyệt: không đổi chuẩn hồi tố.")
    mapped = data.get("mapped") or None
    identities = {(s.product_code, eng.color_key(s.color), s.size) for s in found}
    if len(identities) != 1:
        bad("Một lần duyệt chuẩn chỉ áp cho một mã–màu–size.")
    first = found[0]
    target = {"sku": first.product_code, "color": first.color, "size": first.size}
    if mapped:
        target = {"sku": eng.code_of(mapped.get("sku", "")), "color": (mapped.get("color") or "").strip(), "size": first.size}
        if (target["sku"], eng.color_key(target["color"]), target["size"]) not in svc.variant_map(db, ctx.workspace_id):
            bad("Ánh xạ danh mục: mã–màu–size này chưa có trong danh mục.")
    labels = samples.labels(db, ctx.workspace_id)
    version_id = None
    if kind == "sample_version":
        version_id = data.get("sample_version_id")
        v = labels.get(version_id)
        if v is None:
            bad("Chọn một phiên bản mẫu đã chốt.")
        if not sample_rules.covers(v["snapshot"], target["sku"], target["color"], target["size"]):
            bad(f"{v['label']} không bao gồm {target['sku']} {target['color']} {target['size']}.")
        snapshot = {**v["snapshot"], "baseline": {"mapped": target, "version_hash": v["hash"]}}
    else:
        checklist = [{"code": str(c.get("code", "")).strip().upper(), "text": (c.get("text") or "").strip(),
                      "category": c.get("category") or "", "required": c.get("required", True)} for c in data.get("checklist") or []]
        if not checklist or any(not c["code"] or not c["text"] for c in checklist) or len({c["code"] for c in checklist}) != len(checklist):
            bad("Chuẩn ngoại lệ cần ít nhất một tiêu chí có mã và nội dung, không trùng mã.")
        if not files:
            bad("Chuẩn ngoại lệ bắt buộc đính kèm tệp bằng chứng.")
        snapshot = {"sample_code": "", "sample_name": "Chuẩn ngoại lệ", "product_code": target["sku"], "seq": 0,
                    "scope": {"colors": [target["color"]], "sizes": [target["size"]]}, "measurements": [], "checklist": checklist,
                    "acceptance": reason, "baseline": {"mapped": target}}
        snapshot["files"] = sorted(({"sha256": svc.digest(d), "name": n} for n, d in files), key=lambda f: f["sha256"])
    digest_ = sample_rules.snapshot_hash(snapshot)
    row = Baseline(id=uuid.uuid4(), workspace_id=ctx.workspace_id, kind=kind, sample_version_id=version_id, snapshot=snapshot,
                   snapshot_hash=digest_, scope=[{"source_id": str(s.id), "qty": s.qty} for s in found], reason=reason,
                   actor_id=ctx.user.id, actor_name=user_name(ctx))
    db.add(row)
    db.flush()
    if files:
        base.store_files(db, ctx, files, {"baseline_id": row.id}, "baseline_evidence", note=reason, allow_pdf=True)
    for s in found:
        _assign(db, ctx, s, "baseline", digest_, baseline_id=row.id)
    db.flush()
    base.record(db, ctx, "baseline", row.id, "approve", reason, {"kind": kind, "scope": row.scope, "hash": digest_,
                                                                  "sample_version_id": str(version_id) if version_id else None})
    return {"baseline_id": str(row.id), "hash": digest_, "sources": [str(s.id) for s in found]}


# ---------------------------------------------------------------- order payload decoration

def decorate(db: Session, ws: uuid.UUID, orders: list[dict]) -> list[dict]:
    """Add the standard / quality layer to order dictionaries (never stored in revisions)."""
    if not orders:
        return orders
    new, confirmed, closed = ledgers.new_orders(db, ws), ledgers.confirmations(db, ws), ledgers.closures(db, ws)
    rows, labels, ledger = ledgers.binding_rows(db, ws), samples.labels(db, ws), ledgers.load(db, ws)
    for d in orders:
        oid = uuid.UUID(d["id"])
        c, done = confirmed.get(oid), closed.get(oid)
        d["legacy"] = oid not in new
        d["confirmation"] = None if c is None else {"id": str(c.id), "by": c.actor_name, "at": c.at.isoformat(), "lines": c.lines}
        d["closure"] = None if done is None else {"by": done.actor_name, "at": done.at.isoformat(), "reason": done.reason,
                                                  "summary": done.summary}
        if done is not None:
            d["totals"] = {**d["totals"], "pending": 0, "delivery_status": "Hoàn tất có duyệt"}
            d["overdue"] = False
        d["stage"] = stage_of(d, c is not None, done is not None)
        d["stage_detail"] = stage_detail_of(d) if d["stage"] == "Chờ giao" else d["stage"]
        sums = {k: 0 for k in ("accepted", "pending_qc", "pending_first_qc", "awaiting_reqc", "blocked", "rework_open", "at_workshop",
                               "rework_unsent", "rejected", "legacy_unassessed", "quality_short", "shortage_unassessed",
                               "accepted_excess")}
        assessed = False
        for ln in d["lines"]:
            vid = None
            b = ledgers.valid_binding(rows, oid, ln["id"], ln["variant_id"])
            if b is not None:
                vid = b.sample_version_id
            v = labels.get(vid) if vid else None
            ln["standard"] = None if v is None else {"version_id": str(vid), "label": v["label"], "hash": b.snapshot_hash,
                                                     "sample_id": str(v["sample_id"]), "approved": bool(c and b.approval_ref)}
            q = ledgers.line_quality(ledger, oid, ln["id"])
            stopped = d["cancelled"] or done is not None
            # a line of an old order that never entered QC: its shortage is counted in full (nothing is "accepted"), but it is
            # labelled "chưa đánh giá" so nobody reads it as goods that failed QC
            unassessed = d["legacy"] and not q["assessed"] and not q["blocked"] and not q["pending_qc"]
            short = 0 if stopped else max(0, ln["qty"] - q["accepted"])
            ln["quality"] = {**{k: q[k] for k in ("accepted", "pending_qc", "blocked", "rework_open", "rejected", "legacy_unassessed")},
                             "pending_first_qc": q["pending_first"], "awaiting_reqc": q["reqc"], "at_workshop": q["workshop"],
                             "rework_unsent": q["held"], "assessed": q["assessed"], "quality_short": short,
                             "unassessed": bool(unassessed), "shortage_unassessed": short if unassessed else 0,
                             "accepted_excess": max(0, q["accepted"] - ln["qty"])}
            for k in sums:
                sums[k] += ln["quality"][k]
            assessed = assessed or q["assessed"]
        d["quality"] = {**sums, "assessed": assessed, "unassessed_lines": sum(1 for ln in d["lines"] if ln["quality"]["unassessed"])}
    return orders
