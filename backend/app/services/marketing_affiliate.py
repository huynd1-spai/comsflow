"""TikTok Shop Creator List (affiliate) reports: preview / commit / supersede / rollback, username matching and GMV by group.

Rules: rows are immutable; importing the same file for the same shop and period is a no-op; a newer file of EXACTLY the same shop and
period supersedes the old one (kept, restorable by rollback); overlapping periods stay active side by side but two batches are never
summed; a file never creates a KOC.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing_affiliate as eng
from ..engines.common import norm
from ..engines.marketing_koc import extract_username
from . import marketing as svc
from .marketing_data import Koc, booking_infos, koc_directory, lock, username_index
from .sheets import SheetError, read_workbook

MAX_BYTES = 40 * 1024 * 1024
REPORT_TYPE = "creator_period"
NOTE = ("GMV Affiliate lấy từ báo cáo Creator List đã nhập (không có kết nối API TikTok). Đây là GMV bán cho shop trong kỳ báo cáo, "
        "không phải lợi nhuận hay doanh thu ròng, và không cộng với GMV toàn kênh nhập tay.")


# ------------------------------------------------------------------ reading
def read_report(data: bytes, filename: str, mapping: dict | None) -> dict:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File vượt quá 40 MiB.")
    try:
        sheets = read_workbook(data, filename)
    except SheetError as e:
        raise HTTPException(422, str(e))
    sheet = next((s for s in sheets if eng.default_mapping(s["rows"][eng.find_header_row(s["rows"])])["username"] >= 0), sheets[0])
    return {**eng.parse_sheet(sheet["rows"], mapping), "sheet": sheet["name"]}


def resolve_shop(db: Session, ws: uuid.UUID, shop_id: int | None, shop_name: str) -> tuple[int | None, str, str]:
    """-> (shop id, name, key). A Master Data shop wins over free text; free text matching a shop's name is linked to it."""
    shop = None
    if shop_id:
        shop = db.get(m.Shop, shop_id)
        if shop is None or shop.workspace_id != ws:
            raise svc.fail(["Gian hàng không tồn tại trong workspace."])
    name = " ".join(((shop.name if shop else shop_name) or "").split())[:200]
    if not name:
        raise svc.fail(["Chưa chọn gian hàng TikTok."])
    if shop is None:
        shop = next((s for s in db.scalars(select(m.Shop).where(m.Shop.workspace_id == ws)) if norm(s.name) == norm(name)), None)
    return (shop.id if shop else None), name, norm(name)[:200]


def period_errors(start: date | None, end: date | None) -> list[str]:
    if not start or not end:
        return ["Chọn đủ ngày bắt đầu và kết thúc của kỳ báo cáo."]
    if start > end:
        return ["Kỳ báo cáo không hợp lệ: ngày bắt đầu sau ngày kết thúc."]
    if (end - start).days > 400:
        return ["Kỳ báo cáo tối đa 400 ngày."]
    return []


# ------------------------------------------------------------------ batches
def batch_dict(b: mk.AffiliateBatch) -> dict:
    t = b.totals or {}
    return {"id": str(b.id), "filename": b.filename, "shop_id": b.shop_id, "shop_name": b.shop_name, "shop_key": b.shop_key,
            "start_date": b.start_date.isoformat(), "end_date": b.end_date.isoformat(), "status": b.status,
            "replaced_by": str(b.replaced_by_id) if b.replaced_by_id else None, "row_count": b.row_count,
            **{k: int(t.get(k, 0)) for k in eng.TOTAL_KEYS},
            "completed_at": b.completed_at.isoformat() if b.completed_at else None,
            "rolled_back_at": b.rolled_back_at.isoformat() if b.rolled_back_at else None}


def list_batches(db: Session, ws: uuid.UUID) -> list[dict]:
    B = mk.AffiliateBatch
    return [batch_dict(b) for b in db.scalars(select(B).where(B.workspace_id == ws).order_by(B.completed_at.desc()).limit(200))]


def active_batches(db: Session, ws: uuid.UUID) -> list[mk.AffiliateBatch]:
    """Latest report period first (not latest upload: back-filling an old period must not become the default)."""
    B = mk.AffiliateBatch
    return list(db.scalars(select(B).where(B.workspace_id == ws, B.status == "active")
                           .order_by(B.end_date.desc(), B.start_date.desc(), B.completed_at.desc())))


def pick_batch(db: Session, ws: uuid.UUID, batch_id: uuid.UUID | None = None) -> mk.AffiliateBatch | None:
    if batch_id:
        b = svc.own(db, mk.AffiliateBatch, batch_id, ws, "báo cáo")
        if b.status != "active":
            raise HTTPException(409, "Báo cáo này không còn được sử dụng (đã bị thay thế hoặc hoàn tác).")
        return b
    found = active_batches(db, ws)
    return found[0] if found else None


def overlapping(db: Session, ws: uuid.UUID, shop_key: str, start: date, end: date, exclude: uuid.UUID | None = None) -> list[dict]:
    """Other active reports of the same shop whose period overlaps but is not identical."""
    return [batch_dict(b) for b in active_batches(db, ws)
            if b.shop_key == shop_key and b.id != exclude and b.start_date <= end and b.end_date >= start
            and not (b.start_date == start and b.end_date == end)]


def _same(db: Session, ws: uuid.UUID, shop_key: str, start: date, end: date) -> list[mk.AffiliateBatch]:
    B = mk.AffiliateBatch
    return list(db.scalars(select(B).where(B.workspace_id == ws, B.shop_key == shop_key, B.report_type == REPORT_TYPE,
                                           B.start_date == start, B.end_date == end, B.status != "rolled_back")))


# ------------------------------------------------------------------ preview / commit
def preview(db: Session, ws: uuid.UUID, filename: str, data: bytes, *, shop_id: int | None, shop_name: str, start: date | None,
            end: date | None, mapping: dict | None) -> dict:
    """Parses the file and reports what a commit would do. Writes nothing."""
    parsed = read_report(data, filename, mapping)
    file_hash = hashlib.sha256(data).hexdigest()
    records = parsed["records"]
    classifier = build_classifier(db, ws)
    shop_key = norm(shop_name)[:200]
    if shop_id or shop_name.strip():
        _, _, shop_key = resolve_shop(db, ws, shop_id, shop_name)
    matched = sum(1 for r in records if classifier.match(r["username_norm"], shop_key)[0])
    duplicate = supersedes = None
    overlaps: list[dict] = []
    if shop_key and start and end and start <= end:
        same = _same(db, ws, shop_key, start, end)
        dup = next((b for b in same if b.file_hash == file_hash), None)
        duplicate = batch_dict(dup) if dup else None
        old = next((b for b in same if b.status == "active"), None)
        supersedes = batch_dict(old) if old and not dup else None
        overlaps = overlapping(db, ws, shop_key, start, end)
    suggested = eng.dates_from_filename(filename)
    return {"filename": filename, "file_hash": file_hash, "sheet": parsed["sheet"], "header_row": parsed["header_row"],
            "headers": parsed["headers"], "mapping": parsed["mapping"],
            "columns": [{"key": k, "label": label, "required": k in eng.REQUIRED} for k, label, _ in eng.COLUMNS],
            "description_rows": parsed["description_rows"], "totals": eng.totals_of(records), "errors": parsed["errors"],
            "errors_total": parsed["errors_total"],
            "sample": [{k: r[k] for k in ("row_no", "username", "gmv", "orders", "live_gmv", "video_gmv", "card_gmv", "commission")} for r in records[:6]],
            "matched": matched, "unmatched": len(records) - matched, "duplicate_batch": duplicate, "supersedes": supersedes, "overlaps": overlaps,
            "suggested_period": {"start": suggested[0], "end": suggested[1]} if suggested else None,
            "can_commit": bool(records) and not parsed["errors_total"], "note": NOTE}


def commit(db: Session, ctx: Ctx, filename: str, data: bytes, *, shop_id: int | None, shop_name: str, start: date | None,
           end: date | None, mapping: dict | None) -> dict:
    ws = ctx.workspace_id
    errs = period_errors(start, end)
    if errs:
        raise svc.fail(errs, "Thiếu thông tin báo cáo.")
    sid, name, key = resolve_shop(db, ws, shop_id, shop_name)
    parsed = read_report(data, filename, mapping)
    if parsed["errors_total"]:
        raise svc.fail([f"Dòng {e['row']}: {e['message']}" for e in parsed["errors"][:50]],
                       f"File có {parsed['errors_total']} lỗi: chưa nhập dòng nào.")
    records = parsed["records"]
    file_hash = hashlib.sha256(data).hexdigest()
    lock(db, ws, f"affiliate:{key}")
    same = _same(db, ws, key, start, end)
    dup = next((b for b in same if b.file_hash == file_hash), None)
    if dup is not None:
        return {"duplicate": True, "batch": batch_dict(dup), "overlaps": [], "superseded": None,
                "message": "File này đã được nhập cho đúng gian hàng và kỳ; GMV không bị cộng lại."}
    totals = eng.totals_of(records)
    new_id = uuid.uuid4()
    superseded = None
    for old in same:
        if old.status == "active":
            old.status, old.replaced_by_id, superseded = "superseded", new_id, str(old.id)
    db.flush()  # free the "one active batch per shop and period" index before inserting the new one
    batch = mk.AffiliateBatch(id=new_id, workspace_id=ws, filename=filename[:300], file_hash=file_hash, shop_id=sid, shop_name=name,
                              shop_key=key, report_type=REPORT_TYPE, start_date=start, end_date=end, status="active",
                              row_count=len(records), totals={k: totals[k] for k in eng.TOTAL_KEYS}, headers=parsed["headers"],
                              mapping=parsed["mapping"], created_by=ctx.user.id)
    db.add(batch)
    db.flush()
    keys = ("row_no", "username", "username_norm", "raw", *(k for k in eng.KEYS if k != "username"))
    for i in range(0, len(records), 2000):
        db.execute(insert(mk.AffiliateSnapshot), [{**{k: r[k] for k in keys}, "username": r["username"][:150], "workspace_id": ws,
                                                    "batch_id": new_id} for r in records[i:i + 2000]])
    audit(db, ctx, "marketing.affiliate.import", "affiliate_batch", new_id,
          {"file": filename, "shop": name, "from": start.isoformat(), "to": end.isoformat(), "rows": len(records), "superseded": superseded})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Có người vừa nhập báo cáo cho cùng gian hàng và kỳ. Hãy tải lại và thử lại.")
    db.refresh(batch)
    return {"duplicate": False, "batch": batch_dict(batch), "superseded": superseded,
            "overlaps": overlapping(db, ws, key, start, end, exclude=new_id), "message": f"Đã nhập {len(records)} nhà sáng tạo."}


def rollback(db: Session, ctx: Ctx, batch_id: uuid.UUID) -> dict:
    """Stop using a batch (rows are kept). Rolling back the active one restores the version it had replaced."""
    ws = ctx.workspace_id
    b = svc.own(db, mk.AffiliateBatch, batch_id, ws, "báo cáo")
    lock(db, ws, f"affiliate:{b.shop_key}")
    db.refresh(b)
    if b.status == "rolled_back":
        raise HTTPException(409, "Báo cáo này đã được hoàn tác.")
    was_active = b.status == "active"
    b.status, b.rolled_back_at = "rolled_back", datetime.now(timezone.utc)
    db.flush()
    B = mk.AffiliateBatch
    previous = list(db.scalars(select(B).where(B.workspace_id == ws, B.replaced_by_id == b.id, B.status == "superseded").order_by(B.completed_at.desc())))
    restored = None
    if was_active and previous:
        previous[0].status, previous[0].replaced_by_id, restored = "active", None, str(previous[0].id)
    elif not was_active:
        for p in previous:  # keep the restore chain intact when a middle version is removed
            p.replaced_by_id = b.replaced_by_id
    audit(db, ctx, "marketing.affiliate.rollback", "affiliate_batch", b.id, {"restored": restored})
    db.commit()
    db.refresh(b)
    return {"batch": batch_dict(b), "restored": restored}


# ------------------------------------------------------------------ matching
def decision_map(db: Session, ws: uuid.UUID) -> dict[tuple[str, str], str | None]:
    D = mk.MatchDecision
    return {(d.username_norm, d.shop_key): str(d.koc_partner_id) if d.koc_partner_id else None
            for d in db.scalars(select(D).where(D.workspace_id == ws))}


def build_classifier(db: Session, ws: uuid.UUID, directory: dict[str, Koc] | None = None, bookings: dict[str, dict] | None = None) -> eng.Classifier:
    directory = directory if directory is not None else koc_directory(db, ws)
    bookings = bookings if bookings is not None else booking_infos(db, ws)
    periods = [eng.BookingPeriod(b["koc_id"], b["booking_type"], b["start"], b["end"], b["status"], b["attribution_approved"]) for b in bookings.values()]
    return eng.Classifier(username_index(directory), decision_map(db, ws), periods, {k: v.source_type for k, v in directory.items()})


def analyse(db: Session, ws: uuid.UUID, batch: mk.AffiliateBatch, mode: str = "historical", directory: dict[str, Koc] | None = None,
            bookings: dict[str, dict] | None = None) -> dict:
    """GMV of one batch by group and by KOC (all accounts of a KOC added up). Only rows whose username could match are loaded; the
    remainder of the batch total is Organic, so the four groups always add up to the batch totals."""
    directory = directory if directory is not None else koc_directory(db, ws)
    classifier = build_classifier(db, ws, directory, bookings)
    names = sorted(set(classifier.aliases) | {u for u, _ in classifier.decisions})
    S = mk.AffiliateSnapshot
    cols = [S.username_norm, *(getattr(S, k) for k in (*eng.GROUP_METRICS, "refund"))]
    rows = []
    for i in range(0, len(names), 5000):
        rows += db.execute(select(*cols).where(S.batch_id == batch.id, S.username_norm.in_(names[i:i + 5000]))).all()
    period = (batch.start_date, batch.end_date)
    groups = {g: {"group": g, "label": eng.GROUP_LABEL[g], **{k: 0 for k in eng.GROUP_METRICS}, "creators_with_data": 0, "creators_with_gmv": 0}
              for g in eng.GROUPS}
    per_koc: dict[str, dict] = {}
    classified = {k: 0 for k in eng.GROUP_METRICS}
    for row in rows:
        koc, group, reason = classifier.classify(row.username_norm, batch.shop_key, period, mode)
        for k in eng.GROUP_METRICS:
            value = int(getattr(row, k))
            groups[group][k] += value
            classified[k] += value
        if koc and koc in directory:
            slot = per_koc.setdefault(koc, {"koc_id": koc, "group": group, "reason": reason, "usernames": [],
                                            **{k: 0 for k in (*eng.GROUP_METRICS, "refund")}})
            slot["usernames"].append(row.username_norm)
            for k in (*eng.GROUP_METRICS, "refund"):
                slot[k] += int(getattr(row, k))
    totals = batch.totals or {}
    for k in eng.GROUP_METRICS:
        groups["ORGANIC"][k] += int(totals.get(k, 0)) - classified[k]
    for slot in per_koc.values():
        g = groups[slot["group"]]
        g["creators_with_data"] += 1
        g["creators_with_gmv"] += 1 if slot["gmv"] > 0 else 0
        k = directory[slot["koc_id"]]
        slot.update(name=k.partner.name, username=k.username)
    matched_names = [u for slot in per_koc.values() for u in slot["usernames"]]
    ignored = [u for u in names if classifier.match(u, batch.shop_key)[1] == "manual-unmatched"]
    return {"groups": groups, "per_koc": per_koc, "matched_kocs": len(per_koc), "matched_usernames": matched_names, "ignored_usernames": ignored,
            "totals": {k: int(totals.get(k, 0)) for k in eng.TOTAL_KEYS}}


def unmatched(db: Session, ws: uuid.UUID, batch: mk.AffiliateBatch, q: str = "", offset: int = 0, limit: int = 75, result: dict | None = None) -> dict:
    """Creators of the batch that point to no KOC and have no 'not our KOC' decision, highest GMV first."""
    result = result or analyse(db, ws, batch)
    skip = result["matched_usernames"] + result["ignored_usernames"]
    S = mk.AffiliateSnapshot
    cond = [S.batch_id == batch.id]
    if skip:
        cond.append(S.username_norm.not_in(skip))
    if q.strip():
        cond.append(S.username_norm.contains(extract_username(q) or q.strip().lower(), autoescape=True))
    total = db.scalar(select(func.count()).select_from(S).where(*cond)) or 0
    rows = db.execute(select(S.username, S.username_norm, S.gmv, S.orders, S.live_gmv, S.video_gmv).where(*cond)
                      .order_by(S.gmv.desc(), S.username_norm).offset(offset).limit(limit)).all()
    return {"total": int(total), "offset": offset, "items": [dict(r._mapping) for r in rows]}


def decision_rows(db: Session, ws: uuid.UUID) -> list[dict]:
    D = mk.MatchDecision
    directory = koc_directory(db, ws)
    out = []
    for d in db.scalars(select(D).where(D.workspace_id == ws).order_by(D.verified_at.desc()).limit(1000)):
        k = directory.get(str(d.koc_partner_id))
        out.append({"id": str(d.id), "username": d.username_norm, "shop_key": d.shop_key, "koc_id": str(d.koc_partner_id) if d.koc_partner_id else None,
                    "koc_name": k.partner.name if k else None, "note": d.note, "verified_at": d.verified_at.isoformat() if d.verified_at else None})
    return out


def save_decision(db: Session, ctx: Ctx, username: str, koc_id: uuid.UUID | None, shop_key: str, note: str) -> dict:
    ws = ctx.workspace_id
    name = extract_username(username)
    if not name or len(name) > 150:
        raise svc.fail(["Username không hợp lệ."])
    if koc_id:
        svc.get_partner(db, ws, koc_id, "koc", "KOC")
    key = "*" if shop_key.strip() in ("", "*") else norm(shop_key)[:200]
    lock(db, ws, "match")
    D = mk.MatchDecision
    d = db.scalar(select(D).where(D.workspace_id == ws, D.username_norm == name, D.shop_key == key))
    previous = str(d.koc_partner_id) if d and d.koc_partner_id else None
    if d is None:
        d = D(workspace_id=ws, username_norm=name, shop_key=key)
        db.add(d)
    d.koc_partner_id, d.note, d.created_by, d.verified_at = koc_id, note, ctx.user.id, datetime.now(timezone.utc)
    db.flush()
    audit(db, ctx, "marketing.match.decide", "koc" if koc_id else "match", koc_id or d.id,
          {"username": name, "shop": key, "koc_id": str(koc_id) if koc_id else None, "previous_koc_id": previous})
    db.commit()
    return {"id": str(d.id), "username": name, "shop_key": key, "koc_id": str(koc_id) if koc_id else None}


def delete_decision(db: Session, ctx: Ctx, decision_id: uuid.UUID) -> None:
    """Remove a manual decision: the username goes back to automatic matching (the audit log keeps what it was)."""
    d = svc.own(db, mk.MatchDecision, decision_id, ctx.workspace_id, "quyết định đối soát")
    audit(db, ctx, "marketing.match.remove", "koc" if d.koc_partner_id else "match", d.koc_partner_id or d.id,
          {"username": d.username_norm, "shop": d.shop_key, "koc_id": str(d.koc_partner_id) if d.koc_partner_id else None})
    db.delete(d)
    db.commit()
