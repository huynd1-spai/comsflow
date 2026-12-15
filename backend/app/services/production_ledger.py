"""The one quantity projection of the production module: physical sources, their QC buckets, defect cases and the
per-order-line totals. Orders, QC, defect cases and the dashboard all read it, so their numbers cannot disagree.

Receipts written before the QC layer have no source row: they are "legacy, not assessed" and are in no pass/fail figure.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..engines import production_qc as qc
from ..models_production import Receipt, ReceiptLine, ReceiptVoid, UnmatchedReceipt
from ..models_production_quality import (Acceptance, Baseline, DefectAction, DefectCase, LineBinding, OrderClosure,
                                         OrderClosureReversal, OrderConfirmation, OrderMeta, QcBatch, QcDisposition, QcSource,
                                         ReceiptMeta, SourceStandard)
from . import production_samples as samples

LINE_KEYS = ("accepted", "pending_first", "blocked", "reqc", "rework_open", "held", "workshop", "rejected", "legacy_unassessed",
             "checked_first", "first_accepted", "defective")
NO_CASES = {"rework_open": 0, "held": 0, "workshop": 0, "reqc": 0, "rejected": 0}


# ---------------------------------------------------------------- order level facts

def new_orders(db: Session, ws: uuid.UUID) -> set[uuid.UUID]:
    """Orders created under the standard gate; every other order is legacy data."""
    return set(db.scalars(select(OrderMeta.order_id).where(OrderMeta.workspace_id == ws)))


def confirmations(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, OrderConfirmation]:
    out: dict[uuid.UUID, OrderConfirmation] = {}
    for c in db.scalars(select(OrderConfirmation).where(OrderConfirmation.workspace_id == ws).order_by(OrderConfirmation.at)):
        out[c.order_id] = c
    return out


def closures(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, OrderClosure]:
    """Orders currently closed (a reversed closure does not count)."""
    reversed_ids = set(db.scalars(select(OrderClosureReversal.closure_id).where(OrderClosureReversal.workspace_id == ws)))
    out: dict[uuid.UUID, OrderClosure] = {}
    for c in db.scalars(select(OrderClosure).where(OrderClosure.workspace_id == ws).order_by(OrderClosure.at)):
        if c.id not in reversed_ids:
            out[c.order_id] = c
    return out


def binding_rows(db: Session, ws: uuid.UUID, order_id: uuid.UUID | None = None) -> dict[tuple[uuid.UUID, int], LineBinding]:
    """Latest binding row of every order line (it may say "unbound")."""
    q = select(LineBinding).where(LineBinding.workspace_id == ws)
    if order_id is not None:
        q = q.where(LineBinding.order_id == order_id)
    out: dict[tuple[uuid.UUID, int], LineBinding] = {}
    for b in db.scalars(q.order_by(LineBinding.id)):
        out[(b.order_id, b.line_id)] = b
    return out


def valid_binding(rows: dict, order_id: uuid.UUID, line_id: int, variant_id: int) -> LineBinding | None:
    b = rows.get((order_id, line_id))
    return b if b is not None and b.sample_version_id is not None and b.variant_id == variant_id else None


# ---------------------------------------------------------------- standards of physical sources

def standards(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, dict]:
    """{source id: the standard it is inspected against} (latest assignment)."""
    rows: dict[uuid.UUID, SourceStandard] = {}
    for r in db.scalars(select(SourceStandard).where(SourceStandard.workspace_id == ws).order_by(SourceStandard.id)):
        rows[r.source_id] = r
    if not rows:
        return {}
    versions = samples.labels(db, ws)
    baselines = {b.id: b for b in db.scalars(select(Baseline).where(Baseline.workspace_id == ws))}
    out = {}
    for source_id, r in rows.items():
        if r.sample_version_id is not None:
            v = versions[r.sample_version_id]
            out[source_id] = {"type": "sample_version", "id": str(r.sample_version_id), "hash": r.snapshot_hash, "label": v["label"],
                              "origin": r.origin, "snapshot": v["snapshot"]}
        else:
            b = baselines[r.baseline_id]
            label = ("Chuẩn ngoại lệ " if b.kind == "exception" else f"{b.snapshot.get('sample_code', '')} v{b.snapshot.get('seq')} (duyệt cho lô) ") + str(b.id)[:8]
            out[source_id] = {"type": "baseline", "id": str(r.baseline_id), "hash": r.snapshot_hash, "label": label.strip(),
                              "origin": r.origin, "snapshot": b.snapshot}
    return out


# ---------------------------------------------------------------- defect cases

def case_rows(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, dict]:
    actions: dict[uuid.UUID, list[dict]] = {}
    for a in db.scalars(select(DefectAction).where(DefectAction.workspace_id == ws).order_by(DefectAction.id)):
        actions.setdefault(a.case_id, []).append({"id": a.id, "action": a.action, "qty": a.qty, "moves": a.moves})
    out = {}
    for c in db.scalars(select(DefectCase).where(DefectCase.workspace_id == ws).order_by(DefectCase.code)
                        .execution_options(populate_existing=True)):
        mine = actions.get(c.id, [])
        buckets = qc.case_buckets(c.origin, c.qty, mine)
        moved = any(a["moves"] for a in mine)
        out[c.id] = {"case": c, "buckets": buckets, "status": qc.case_status(c.plan, c.closed_at is not None, buckets, moved)}
    return out


# ---------------------------------------------------------------- the ledger

def load(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    """sources, legacy (physical items without QC management), cases and per-line totals. Voided receipts are left out."""
    voided = set(db.scalars(select(ReceiptVoid.receipt_id).where(ReceiptVoid.workspace_id == ws)))
    assigned = standards(db, ws)
    cases = case_rows(db, ws)
    meta = {m.receipt_id: m for m in db.scalars(select(ReceiptMeta).where(ReceiptMeta.workspace_id == ws))}
    receipts = {r.id: r for r in db.scalars(select(Receipt).where(Receipt.workspace_id == ws))}

    first: dict[uuid.UUID, dict] = {}
    for d in db.scalars(select(QcDisposition).join(QcBatch, QcBatch.id == QcDisposition.batch_id)
                        .where(QcDisposition.workspace_id == ws, QcBatch.round == "first")):
        slot = first.setdefault(d.source_id, {"checked": 0, "accept": 0, "rework": 0, "reject": 0})
        slot["checked"] += d.qty
        slot[d.disposition] += d.qty
    accepted: dict[uuid.UUID, int] = {}
    for a in db.scalars(select(Acceptance).where(Acceptance.workspace_id == ws)):
        accepted[a.source_id] = accepted.get(a.source_id, 0) + a.qty
    by_source_case: dict[uuid.UUID, dict[str, int]] = {}
    for c in cases.values():
        slot = by_source_case.setdefault(c["case"].source_id, dict(NO_CASES))
        b = c["buckets"]
        slot["rework_open"] += b["held"] + b["workshop"]
        slot["held"] += b["held"]  # waiting for repair, not sent yet
        slot["workshop"] += b["workshop"]  # sent for repair, not back yet
        slot["reqc"] += b["reqc"]
        slot["rejected"] += b["rejected_pending"] + b["rejected"]

    sources, managed_lines, managed_unmatched = {}, set(), set()
    for s in db.scalars(select(QcSource).where(QcSource.workspace_id == ws).order_by(QcSource.received_at, QcSource.at, QcSource.receipt_line_id)):
        managed_lines.add(s.receipt_line_id)
        managed_unmatched.add(s.unmatched_id)
        if s.receipt_id in voided:
            continue
        f = first.get(s.id, {"checked": 0, "accept": 0, "rework": 0, "reject": 0})
        k = by_source_case.get(s.id, NO_CASES)
        standard = assigned.get(s.id)
        pending = s.qty - f["checked"]
        receipt = receipts.get(s.receipt_id) if s.receipt_id else None
        sources[s.id] = {
            "id": s.id, "receipt_line_id": s.receipt_line_id, "unmatched_id": s.unmatched_id, "receipt_id": s.receipt_id,
            "receipt_number": receipt.number if receipt else "", "order_id": s.order_id, "line_id": s.line_id,
            "order_code": receipt.order_code if receipt else "", "variant_id": s.variant_id, "sku": s.product_code,
            "color": s.color, "size": s.size, "qty": s.qty, "supplier": s.supplier_name, "date": s.received_date,
            "received_at": s.received_at, "origin": s.origin, "case_id": s.case_id, "standard": standard,
            "pending_first": pending, "blocked": pending if standard is None else 0, "accepted": accepted.get(s.id, 0),
            "checked_first": f["checked"], "first_accepted": f["accept"], "defective": f["rework"] + f["reject"], **k}

    legacy = []
    for r in receipts.values():
        if r.id in voided:
            continue
        for x in r.lines:
            if x.id not in managed_lines:
                at = meta[r.id].received_at if r.id in meta else qc.end_of_day(r.received_date)
                legacy.append({"receipt_line_id": x.id, "unmatched_id": None, "receipt_id": r.id, "receipt_number": r.number,
                               "order_id": r.order_id, "line_id": x.order_line_id, "order_code": r.order_code,
                               "variant_id": x.variant_id, "sku": x.product_code, "color": x.color, "size": x.size, "qty": x.qty,
                               "supplier": r.supplier_name, "date": r.received_date, "received_at": at})
    for u in db.scalars(select(UnmatchedReceipt).where(UnmatchedReceipt.workspace_id == ws)):
        if u.id not in managed_unmatched:
            legacy.append({"receipt_line_id": None, "unmatched_id": u.id, "receipt_id": None, "receipt_number": "", "order_id": None,
                           "line_id": None, "order_code": "", "variant_id": u.variant_id, "sku": u.product_code, "color": u.color,
                           "size": u.size, "qty": u.qty, "supplier": u.supplier_name, "date": u.received_date,
                           "received_at": qc.end_of_day(u.received_date)})

    lines: dict[tuple[uuid.UUID, int], dict] = {}

    def slot_of(order_id: uuid.UUID, line_id: int) -> dict:
        return lines.setdefault((order_id, line_id), {k: 0 for k in LINE_KEYS})

    for s in sources.values():
        if s["order_id"] is not None:
            slot = slot_of(s["order_id"], s["line_id"])
            for k in LINE_KEYS:
                if k != "legacy_unassessed":
                    slot[k] += s[k]
    for x in legacy:
        if x["order_id"] is not None:
            slot_of(x["order_id"], x["line_id"])["legacy_unassessed"] += x["qty"]
    return {"sources": sources, "legacy": legacy, "cases": cases, "lines": lines, "meta": meta, "voided": voided}


def line_quality(ledger: dict, order_id: uuid.UUID, line_id: int) -> dict:
    slot = ledger["lines"].get((order_id, line_id)) or {k: 0 for k in LINE_KEYS}
    return {**slot, "pending_qc": slot["pending_first"] + slot["reqc"], "assessed": slot["checked_first"] > 0}


def source_json(s: dict) -> dict:
    standard = s.get("standard")
    return {**{k: s[k] for k in s if k != "standard"}, "id": str(s["id"]) if s.get("id") else None,
            "unmatched_id": str(s["unmatched_id"]) if s.get("unmatched_id") else None,
            "receipt_id": str(s["receipt_id"]) if s.get("receipt_id") else None,
            "order_id": str(s["order_id"]) if s.get("order_id") else None,
            "case_id": str(s["case_id"]) if s.get("case_id") else None, "date": s["date"].isoformat(),
            "received_at": s["received_at"].astimezone(eng.VN_TZ).isoformat(),
            "standard": None if standard is None else {k: standard[k] for k in ("type", "id", "hash", "label", "origin")}}
