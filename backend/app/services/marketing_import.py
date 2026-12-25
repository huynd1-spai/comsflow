"""TikTok Data Center: preview and commit of creator / content performance files (XLSX / CSV exported by the user).

Rules: content is upserted by (type, external_id); bookings are NEVER created from a file; unknown handles are reported and a KOC
account is created only for handles the user explicitly confirms; verified content is never overwritten.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing as eng
from ..engines.marketing_import import parse_rows, plan_booking
from . import marketing as svc
from .sheets import SheetError, read_workbook

MAX_BYTES = 40 * 1024 * 1024
PREVIEW_ROWS = 200
METRICS = ("views", "likes", "comments", "shares", "orders", "gmv")


def read_rows(data: bytes, filename: str) -> dict:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File vượt quá 40 MiB.")
    try:
        sheets = read_workbook(data, filename)
    except SheetError as e:
        raise HTTPException(422, str(e))
    first = None
    for sh in sheets:
        parsed = parse_rows(sh["rows"])
        parsed["sheet"] = sh["name"]
        if parsed["header_row"] >= 0:
            return parsed
        first = first or parsed
    return first


def _open_bookings_by_koc(db: Session, ws: uuid.UUID, campaign_id: uuid.UUID | None) -> dict[uuid.UUID, list[dict]]:
    B, C = mk.Booking, mk.Campaign
    stmt = select(B, C).join(C, C.id == B.campaign_id).where(B.workspace_id == ws, B.status.in_(eng.BOOKING_LIVE))
    if campaign_id:
        stmt = stmt.where(B.campaign_id == campaign_id)
    terms = svc.terms_map(db, ws)
    out: dict[uuid.UUID, list[dict]] = {}
    for b, c in db.execute(stmt):
        code, start, end = c.code, c.start_date, c.end_date
        if svc.is_placeholder(c):  # no campaign: use the booking's own period
            t = terms.get(b.id)
            code = (t.campaign_label if t else "") or "Booking không chiến dịch"
            start, end = (t.start_date if t else None) or b.booked_at, (t.end_date if t else None) or date.max
        out.setdefault(b.koc_partner_id, []).append({"id": b.id, "account_id": b.account_id, "campaign_code": code,
                                                     "campaign_start": start.isoformat(), "campaign_end": end.isoformat(), "status": b.status})
    return out


def build_plan(db: Session, ws: uuid.UUID, filename: str, data: bytes, campaign_id: uuid.UUID | None = None) -> dict:
    if campaign_id:
        svc.own_campaign(db, campaign_id, ws)
    parsed = read_rows(data, filename)
    recs, errors = parsed["records"], list(parsed["errors"])
    # last row wins for repeated (type, id) inside one file
    last: dict[tuple[str, str], dict] = {}
    dups = 0
    for r in recs:
        k = (r["type"], r["external_id"])
        if k in last:
            dups += 1
        last[k] = r
    recs = sorted(last.values(), key=lambda r: r["row"])
    accounts = {a.handle: a for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws))}
    existing: dict[tuple[str, str], mk.ContentItem] = {}
    ids = [r["external_id"] for r in recs]
    for i in range(0, len(ids), 1000):
        for c in db.scalars(select(mk.ContentItem).where(mk.ContentItem.workspace_id == ws, mk.ContentItem.external_id.in_(ids[i:i + 1000]))):
            existing[(c.type, c.external_id)] = c
    bookings_by_koc = _open_bookings_by_koc(db, ws, campaign_id)
    live_ids = {b["id"] for lst in bookings_by_koc.values() for b in lst}
    all_bookings = {b.id: b for b in db.scalars(select(mk.Booking).where(mk.Booking.workspace_id == ws))}
    rows: list[dict] = []
    counts = {k: 0 for k in ("create", "update", "unchanged", "locked", "conflict", "unknown_handle", "no_booking", "ambiguous", "closed_booking", "error")}
    unknown: dict[str, int] = {}
    for r in recs:
        acc = accounts.get(r["handle"])
        out = {"row": r["row"], "handle": r["handle"], "type": r["type"], "external_id": r["external_id"], "post_date": r["post_date"], "views": r["views"],
               "orders": r["orders"], "gmv": r["gmv"], "action": "", "message": "", "booking_id": None, "campaign_code": None}
        ex = existing.get((r["type"], r["external_id"]))
        if acc is None:
            out["action"], out["message"] = "unknown_handle", f"Tài khoản @{r['handle']} chưa có trong danh sách KOC."
            unknown[r["handle"]] = unknown.get(r["handle"], 0) + 1
        elif ex is not None:
            b = all_bookings.get(ex.booking_id)
            out["booking_id"] = str(ex.booking_id)
            if b is not None and b.koc_partner_id != acc.partner_id:
                out["action"], out["message"] = "conflict", "ID này đã thuộc booking của KOC khác."
            elif b is None or b.status not in eng.BOOKING_LIVE:
                out["action"], out["message"] = "closed_booking", "Booking của nội dung này đã tất toán hoặc đã hủy."
            elif ex.status == "verified":
                out["action"], out["message"] = "locked", "Nội dung đã xác minh: không ghi đè số liệu (bỏ xác minh trước nếu cần cập nhật)."
            elif all(getattr(ex, k) == r[k] for k in METRICS) and (not r["post_date"] or ex.post_date and ex.post_date.isoformat() == r["post_date"]):
                out["action"] = "unchanged"
            else:
                out["action"] = "update"
        else:
            outcome, bk = plan_booking(bookings_by_koc.get(acc.partner_id, []), r["post_date"])
            if outcome == "matched" and not r["post_date"]:
                out["action"], out["message"] = "error", "Nội dung mới cần có ngày đăng."
            elif outcome == "matched":
                out["action"], out["booking_id"], out["campaign_code"] = "create", str(bk["id"]), bk["campaign_code"]
            elif outcome == "ambiguous":
                out["action"], out["message"] = "ambiguous", "KOC có nhiều booking đang chạy khớp: chọn chiến dịch ở bước tải file."
            else:
                out["action"], out["message"] = "no_booking", "KOC chưa có booking đang chạy (Đã chốt / Đang thực hiện / Đã giao): file không tự tạo booking."
        counts[out["action"]] += 1
        rows.append(out)
    return {"filename": filename, "sheet": parsed.get("sheet"), "header_row": parsed["header_row"], "columns": parsed["columns"],
            "ignored_headers": parsed["ignored_headers"], "total_rows": len(recs) + len(errors) + dups, "duplicates_in_file": dups,
            "summary": {**counts, "error": counts["error"] + len(errors)}, "unknown_handles": [{"handle": h, "rows": n} for h, n in sorted(unknown.items())],
            "errors": errors[:100], "errors_total": len(errors), "rows": rows[:PREVIEW_ROWS], "rows_truncated": max(0, len(rows) - PREVIEW_ROWS),
            "_apply": rows, "_records": {(r["type"], r["external_id"]): r for r in recs},
            "note": "Số liệu lấy từ file xuất đã tải lên (chưa có kết nối API TikTok). Hệ thống không tự tạo booking."}


def _partner_code(db: Session, ws: uuid.UUID, handle: str) -> str:
    base = "KOC-" + re.sub(r"[^A-Z0-9]+", "-", handle.upper()).strip("-")[:50]
    code, n = base, 1
    while db.scalar(select(m.Partner.id).where(m.Partner.workspace_id == ws, m.Partner.code == code)):
        n += 1
        code = f"{base}-{n}"
    return code


def commit(db: Session, ctx: Ctx, filename: str, data: bytes, campaign_id: uuid.UUID | None, create_accounts: list[str]) -> dict:
    ws = ctx.workspace_id
    plan = build_plan(db, ws, filename, data, campaign_id)
    created_accounts: list[str] = []
    wanted = {h.strip().lstrip("@").lower() for h in create_accounts if h.strip()}
    unknown = {u["handle"] for u in plan["unknown_handles"]}
    bad = sorted(wanted - unknown)
    if bad:
        raise svc.fail([f"Handle {', '.join(bad)} không nằm trong danh sách chưa biết của file này."], "Xác nhận tạo tài khoản không hợp lệ.")
    if wanted:
        for h in sorted(wanted):
            p = m.Partner(workspace_id=ws, type="koc", code=_partner_code(db, ws, h), name=h, note="Tạo từ TikTok Data Center sau khi người dùng xác nhận.",
                          extra={"tiktok_handle": h})
            db.add(p)
            db.flush()
            db.add(mk.KocAccount(workspace_id=ws, partner_id=p.id, handle=h, platform="tiktok"))
            created_accounts.append(h)
        db.flush()
        plan = build_plan(db, ws, filename, data, campaign_id)  # re-plan: the new accounts are now known (still without bookings)
    now = datetime.now(timezone.utc)
    accounts = {a.handle: a for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws))}
    created = updated = 0
    for row in plan["_apply"]:
        rec = plan["_records"][(row["type"], row["external_id"])]
        if row["action"] == "create":
            post = date.fromisoformat(rec["post_date"])
            item = mk.ContentItem(workspace_id=ws, booking_id=uuid.UUID(row["booking_id"]), type=rec["type"], external_id=rec["external_id"], url=rec["url"],
                                  title=rec["title"], post_date=post, status="posted", source="import",
                                  **{k: rec[k] for k in METRICS})
            errs = eng.validate_content({**rec, "status": "posted"}, "posted")
            if errs:
                raise svc.fail(errs, f"Dòng {rec['row']} không hợp lệ.")
            db.add(item)
            created += 1
        elif row["action"] == "update":
            item = db.scalar(select(mk.ContentItem).where(mk.ContentItem.workspace_id == ws, mk.ContentItem.type == rec["type"],
                                                          mk.ContentItem.external_id == rec["external_id"]))
            for k in METRICS:
                setattr(item, k, rec[k])
            if rec["url"]:
                item.url = rec["url"]
            if rec["title"]:
                item.title = rec["title"]
            if rec["post_date"]:
                item.post_date = date.fromisoformat(rec["post_date"])
            if item.status == "planned" and item.post_date:
                item.status = "posted"
            item.source, item.version = "import", item.version + 1
            updated += 1
        else:
            continue
        a = accounts.get(row["handle"])
        if a is not None:
            a.last_synced_at = now
    s = plan["summary"]
    result = {"created": created, "updated": updated, "skipped": s["unchanged"] + s["locked"] + s["conflict"] + s["unknown_handle"] + s["no_booking"]
              + s["ambiguous"] + s["closed_booking"] + s["error"], "summary": s, "accounts_created": created_accounts,
              "unknown_handles": [u for u in plan["unknown_handles"] if u["handle"] not in created_accounts]}
    db.add(mk.ImportRun(workspace_id=ws, filename=filename[:300], rows_total=plan["total_rows"], created=created, updated=updated, skipped=result["skipped"],
                        result={**result, "errors": plan["errors"][:20]}, created_by=ctx.user.id))
    audit(db, ctx, "marketing.import.commit", "import", filename, {"created": created, "updated": updated, "accounts_created": created_accounts})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Có nội dung trùng ID được tạo song song. Hãy tải lại file và thử lại.")
    return {**result, "note": plan["note"]}


def history(db: Session, ws: uuid.UUID, limit: int = 30) -> list[dict]:
    rows = db.scalars(select(mk.ImportRun).where(mk.ImportRun.workspace_id == ws).order_by(mk.ImportRun.created_at.desc()).limit(limit))
    return [{"id": str(r.id), "filename": r.filename, "rows_total": r.rows_total, "created": r.created, "updated": r.updated, "skipped": r.skipped,
             "accounts_created": (r.result or {}).get("accounts_created", []), "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]
