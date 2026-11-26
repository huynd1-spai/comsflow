"""DB glue of the Marketing / KOC module: serializers, ownership checks, aggregates and the workflow actions (status machines).

Business rules live in ``engines/marketing.py``; routers only call these functions.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing as eng
from ..engines.marketing_costs import SAMPLE_CANCELLED
from ..engines.marketing_koc import extract_username

ZERO_COUNTS = {"count": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0, "orders": 0, "gmv": 0}


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def parse_date(s: str | None, label: str = "Ngày") -> date | None:
    if s in (None, ""):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(422, f"{label} không hợp lệ (định dạng YYYY-MM-DD).")


def fail(errors: list[str], message: str = "Dữ liệu không hợp lệ.") -> HTTPException:
    return HTTPException(422, {"message": message, "errors": errors})


def own(db: Session, model, oid, ws: uuid.UUID, what: str):
    row = db.get(model, oid)
    if row is None or row.workspace_id != ws:
        raise HTTPException(404, f"Không tìm thấy {what}.")
    return row


def check_version(row, version: int | None, current: dict, what: str = "Bản ghi") -> None:
    if version is None or version != row.version:
        raise HTTPException(409, {"message": f"{what} đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.", "current": current})


# ================================================================== serializers
def account_dict(a: mk.KocAccount, partner: m.Partner | None = None) -> dict:
    return {"id": str(a.id), "partner_id": str(a.partner_id), "partner_name": partner.name if partner else None,
            "partner_code": partner.code if partner else None, "platform": a.platform, "handle": a.handle, "followers": a.followers,
            "category": a.category, "status": a.status, "note": a.note, "last_synced_at": a.last_synced_at.isoformat() if a.last_synced_at else None,
            "version": a.version}


def campaign_dict(c: mk.Campaign) -> dict:
    return {"id": str(c.id), "code": c.code, "name": c.name, "start_date": iso(c.start_date), "end_date": iso(c.end_date), "budget": c.budget,
            "status": c.status, "status_label": eng.CAMPAIGN_LABEL.get(c.status, c.status), "goal": c.goal, "product_codes": list(c.product_codes or []),
            "note": c.note, "version": c.version}


def content_dict(c: mk.ContentItem) -> dict:
    return {"id": str(c.id), "booking_id": str(c.booking_id), "type": c.type, "type_label": eng.CONTENT_TYPE_LABEL.get(c.type, c.type),
            "external_id": c.external_id, "url": c.url, "title": c.title, "post_date": iso(c.post_date), "views": c.views, "likes": c.likes,
            "comments": c.comments, "shares": c.shares, "orders": c.orders, "gmv": c.gmv, "status": c.status,
            "status_label": eng.CONTENT_LABEL.get(c.status, c.status), "source": c.source,
            "source_label": "Từ file đã nhập" if c.source == "import" else "Nhập tay", "note": c.note,
            "verified_at": c.verified_at.isoformat() if c.verified_at else None, "version": c.version,
            "engagement": eng.ratio(c.likes + c.comments + c.shares, c.views)}


def payment_dict(p: mk.KocPayment, today: date | None = None) -> dict:
    today = today or date.today()
    return {"id": str(p.id), "booking_id": str(p.booking_id), "amount": p.amount, "kind": p.kind, "kind_label": eng.PAY_KIND_LABEL.get(p.kind, p.kind),
            "due_date": iso(p.due_date), "paid_date": iso(p.paid_date), "method": p.method, "status": p.status, "reference": p.reference,
            "note": p.note, "reverses_id": str(p.reverses_id) if p.reverses_id else None, "version": p.version,
            "overdue": eng.is_overdue(p.due_date, p.status, today), "created_at": p.created_at.isoformat() if p.created_at else None}


# ================================================================== lookups
def partner_names(db: Session, ws: uuid.UUID, types: tuple[str, ...] = ("koc", "agency")) -> dict[uuid.UUID, m.Partner]:
    return {p.id: p for p in db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type.in_(types)))}


def get_partner(db: Session, ws: uuid.UUID, pid: uuid.UUID, typ: str, label: str) -> m.Partner:
    p = db.get(m.Partner, pid)
    if p is None or p.workspace_id != ws:
        raise fail([f"{label} không tồn tại trong workspace."])
    if p.type != typ:
        raise fail([f"Đối tác '{p.name}' không phải loại {label}."])
    return p


# ================================================================== aggregates
def content_agg(db: Session, ws: uuid.UUID, *, d_from: date | None = None, d_to: date | None = None,
                booking_ids: list[uuid.UUID] | None = None) -> dict[uuid.UUID, dict]:
    C = mk.ContentItem
    stmt = select(C.booking_id, C.status, C.type, func.count(), func.coalesce(func.sum(C.views), 0), func.coalesce(func.sum(C.likes), 0),
                  func.coalesce(func.sum(C.comments), 0), func.coalesce(func.sum(C.shares), 0), func.coalesce(func.sum(C.orders), 0),
                  func.coalesce(func.sum(C.gmv), 0), func.count().filter(C.source == "import")).where(C.workspace_id == ws)
    if d_from:
        stmt = stmt.where(C.post_date >= d_from)
    if d_to:
        stmt = stmt.where(C.post_date <= d_to)
    if booking_ids is not None:
        stmt = stmt.where(C.booking_id.in_(booking_ids))
    out: dict[uuid.UUID, dict] = {}
    for bid, st, typ, n, v, lk, cm, sh, od, gm, imp in db.execute(stmt.group_by(C.booking_id, C.status, C.type)):
        o = out.setdefault(bid, {"by_status": {}, "counted_by_type": defaultdict(int), "imported": 0, "counted": dict(ZERO_COUNTS)})
        s = o["by_status"].setdefault(st, dict(ZERO_COUNTS))
        for k, val in zip(("count", "views", "likes", "comments", "shares", "orders", "gmv"), (n, v, lk, cm, sh, od, gm)):
            s[k] += int(val)
        if st in eng.COUNTED_CONTENT:
            o["counted_by_type"][typ] += int(n)
            o["imported"] += int(imp)
            for k, val in zip(("count", "views", "likes", "comments", "shares", "orders", "gmv"), (n, v, lk, cm, sh, od, gm)):
                o["counted"][k] += int(val)
    return out


def payment_agg(db: Session, ws: uuid.UUID, booking_ids: list[uuid.UUID] | None = None) -> dict[uuid.UUID, dict]:
    """All-time payment sums per booking: paid per kind, pending (non-refund) amount/count, agreed bonus."""
    P = mk.KocPayment
    stmt = select(P.booking_id, P.kind, P.status, func.count(), func.coalesce(func.sum(P.amount), 0)).where(P.workspace_id == ws)
    if booking_ids is not None:
        stmt = stmt.where(P.booking_id.in_(booking_ids))
    out: dict[uuid.UUID, dict] = {}
    for bid, kind, st, n, amt in db.execute(stmt.group_by(P.booking_id, P.kind, P.status)):
        o = out.setdefault(bid, {"paid": defaultdict(int), "pending_amount": 0, "pending_count": 0, "bonus": 0, "count": 0})
        o["count"] += int(n) if st != "cancelled" else 0
        if st == "paid":
            o["paid"][kind] += int(amt)
        if st == "pending" and kind != "refund":
            o["pending_amount"] += int(amt)
            o["pending_count"] += int(n)
        if st == "pending" and kind == "refund":
            o["pending_count"] += int(n)
        if kind == "bonus" and st in ("pending", "paid"):
            o["bonus"] += int(amt)
    return out


def overdue_agg(db: Session, ws: uuid.UUID, today: date) -> dict[uuid.UUID, dict]:
    P = mk.KocPayment
    stmt = select(P.booking_id, func.count(), func.coalesce(func.sum(P.amount), 0)).where(
        P.workspace_id == ws, P.status == "pending", P.due_date < today, P.kind != "refund").group_by(P.booking_id)
    return {bid: {"count": int(n), "amount": int(a)} for bid, n, a in db.execute(stmt)}


def sample_agg(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, dict]:
    """Live (not archived, not cancelled) samples per booking: count and recorded cost (goods + shipping + packing + other)."""
    S, I = mk.Sample, mk.SampleItem
    live = (S.workspace_id == ws, S.booking_id.is_not(None), S.archived_at.is_(None), S.status != SAMPLE_CANCELLED)
    out: dict[uuid.UUID, dict] = {}
    for bid, n, fees in db.execute(select(S.booking_id, func.count(), func.sum(S.ship_cost + S.packing_cost + S.other_cost)).where(*live).group_by(S.booking_id)):
        out[bid] = {"count": int(n), "cost": int(fees or 0)}
    for bid, goods in db.execute(select(S.booking_id, func.sum(I.qty * func.coalesce(I.unit_cost, 0))).join(I, I.sample_id == S.id).where(*live).group_by(S.booking_id)):
        out[bid]["cost"] += int(goods or 0)
    return out


def terms_map(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, mk.BookingTerms]:
    return {t.booking_id: t for t in db.scalars(select(mk.BookingTerms).where(mk.BookingTerms.workspace_id == ws))}


def no_campaign_id(db: Session, ws: uuid.UUID) -> uuid.UUID:
    """The hidden campaign row that stands for "no campaign" (``mkt_bookings.campaign_id`` is NOT NULL and the table is not altered)."""
    db.execute(pg_insert(mk.Campaign).values(id=uuid.uuid4(), workspace_id=ws, code=eng.NO_CAMPAIGN_CODE, name="Không thuộc chiến dịch",
                                             start_date=date(2000, 1, 1), end_date=date(2999, 12, 31), budget=0, status="active",
                                             goal="", product_codes=[], note="", version=1)
               .on_conflict_do_nothing(constraint="uq_mkt_campaign_code"))
    return db.scalar(select(mk.Campaign.id).where(mk.Campaign.workspace_id == ws, mk.Campaign.code == eng.NO_CAMPAIGN_CODE))


def is_placeholder(c: mk.Campaign | None) -> bool:
    return c is not None and c.code == eng.NO_CAMPAIGN_CODE


def own_campaign(db: Session, cid: uuid.UUID, ws: uuid.UUID) -> mk.Campaign:
    c = own(db, mk.Campaign, cid, ws, "chiến dịch")
    if is_placeholder(c):
        raise HTTPException(404, "Không tìm thấy chiến dịch.")
    return c


def campaign_code_of(c: mk.Campaign | None) -> str | None:
    """Code shown to users; the hidden "no campaign" placeholder has none."""
    return None if c is None or is_placeholder(c) else c.code


def booking_labels(db: Session, ws: uuid.UUID) -> dict[str, str]:
    """booking id -> short text 'campaign · date · status' for pickers and sample rows."""
    terms = terms_map(db, ws)
    camps = {c.id: c for c in db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws))}
    out = {}
    for b in db.scalars(select(mk.Booking).where(mk.Booking.workspace_id == ws)):
        c, t = camps.get(b.campaign_id), terms.get(b.id)
        name = (t.campaign_label if t else "") if is_placeholder(c) else (c.code if c else "")
        out[str(b.id)] = f"{name or 'Booking'} · {b.booked_at.isoformat()} · {eng.BOOKING_LABEL.get(b.status, b.status)}"
    return out


def money_of(b: mk.Booking, cagg: dict | None, pagg: dict | None) -> dict:
    if b.status == "cancelled":  # nothing is owed on a cancelled booking (a cancel needs net paid == 0)
        return eng.booking_money(0, 0, 0, dict((pagg or {}).get("paid", {})), 0)
    vg = int(((cagg or {}).get("by_status", {}).get("verified") or {}).get("gmv", 0))
    return eng.booking_money(b.fixed_fee, float(b.commission_percent or 0), vg, dict((pagg or {}).get("paid", {})), int((pagg or {}).get("bonus", 0)))


# ================================================================== bookings: rows
def booking_rows(db: Session, ws: uuid.UUID, *, campaign_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None,
                 agency_id: uuid.UUID | None = None, status: str | None = None, q: str | None = None, booking_id: uuid.UUID | None = None,
                 today: date | None = None) -> list[dict]:
    today = today or date.today()
    B = mk.Booking
    stmt = select(B).where(B.workspace_id == ws)
    if campaign_id:
        stmt = stmt.where(B.campaign_id == campaign_id)
    if koc_id:
        stmt = stmt.where(B.koc_partner_id == koc_id)
    if agency_id:
        stmt = stmt.where(B.agency_partner_id == agency_id)
    if status:
        stmt = stmt.where(B.status.in_([s for s in status.split(",") if s]))
    if booking_id:
        stmt = stmt.where(B.id == booking_id)
    bookings = list(db.scalars(stmt.order_by(B.booked_at.desc(), B.created_at.desc()).limit(2000)))
    if not bookings:
        return []
    ids = [b.id for b in bookings]
    cagg, pagg = content_agg(db, ws, booking_ids=ids), payment_agg(db, ws, ids)
    oagg, sagg = overdue_agg(db, ws, today), sample_agg(db, ws)
    terms = terms_map(db, ws)
    partners = partner_names(db, ws)
    campaigns = {c.id: c for c in db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws))}
    accounts = {a.id: a for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws))}
    rows = []
    for b in bookings:
        c, k, ag, acc = campaigns.get(b.campaign_id), partners.get(b.koc_partner_id), partners.get(b.agency_partner_id), accounts.get(b.account_id)
        r = booking_dict(b, c, k, ag, acc, cagg.get(b.id), pagg.get(b.id), oagg.get(b.id), sagg.get(b.id), today, terms.get(b.id))
        if q:
            needle = q.strip().lower()
            if not any(needle in str(x or "").lower() for x in (r["koc_name"], r["koc_code"], r["handle"], r["campaign_code"], r["campaign_name"], r["agency_name"], r["owner_name"])):
                continue
        rows.append(r)
    return rows


def booking_dict(b: mk.Booking, c: mk.Campaign | None, koc: m.Partner | None, agency: m.Partner | None, acc: mk.KocAccount | None,
                 cagg: dict | None, pagg: dict | None, oagg: dict | None, samples: dict | None, today: date,
                 t: mk.BookingTerms | None = None) -> dict:
    money = money_of(b, cagg, pagg)
    none = is_placeholder(c)
    label = t.campaign_label if t else ""
    agency_fee = int(t.agency_fee) if t else 0
    sample_count, sample_cost = (samples or {}).get("count", 0), (samples or {}).get("cost", 0)
    cancelled = b.status == "cancelled"
    by = (cagg or {}).get("by_status", {})
    counted_by_type = dict((cagg or {}).get("counted_by_type", {}))
    dl = b.deliverables or {}
    past_due = bool(b.due_date and b.due_date < today and b.status in ("confirmed", "in_progress"))
    pending_amount = int((pagg or {}).get("pending_amount", 0))
    return {"id": str(b.id), "campaign_id": None if none else str(b.campaign_id), "campaign_code": None if none or not c else c.code,
            "campaign_name": (label or None) if none else (c.name if c else None), "campaign_label": label,
            "booking_type": t.booking_type if t else ("AGENCY" if b.agency_partner_id else "SHOP"), "agency_fee": agency_fee,
            "owner_name": t.owner_name if t else "", "start_date": iso(t.start_date) if t else None, "end_date": iso(t.end_date) if t else None,
            "attribution_approved": bool(t and t.attribution_approved), "sample_cost": sample_cost,
            # recorded cost: fees count as soon as the booking is not cancelled, paid or not
            "recorded_cost": 0 if cancelled else b.fixed_fee + agency_fee + sample_cost,
            "koc_partner_id": str(b.koc_partner_id), "koc_code": koc.code if koc else None, "koc_name": koc.name if koc else None,
            "account_id": str(b.account_id) if b.account_id else None, "handle": acc.handle if acc else None,
            "agency_partner_id": str(b.agency_partner_id) if b.agency_partner_id else None, "agency_name": agency.name if agency else None,
            "status": b.status, "status_label": eng.BOOKING_LABEL.get(b.status, b.status),
            "deliverables": {"videos": int(dl.get("videos") or 0), "lives": int(dl.get("lives") or 0), "followups": int(dl.get("followups") or 0)},
            "delivered": {"videos": counted_by_type.get("video", 0), "lives": counted_by_type.get("live", 0), "followups": counted_by_type.get("followup", 0)},
            "fixed_fee": b.fixed_fee, "fee_committed": b.fixed_fee, "commission_percent": float(b.commission_percent or 0),
            "booked_at": iso(b.booked_at), "due_date": iso(b.due_date), "delivered_at": iso(b.delivered_at), "settled_at": iso(b.settled_at),
            "cancel_reason": b.cancel_reason, "note": b.note, "version": b.version, "money": money,
            "content": {"planned": by.get("planned", ZERO_COUNTS)["count"], "posted": by.get("posted", ZERO_COUNTS)["count"],
                        "verified": by.get("verified", ZERO_COUNTS)["count"],
                        "imported": int((cagg or {}).get("imported", 0)), "counted": dict((cagg or {}).get("counted", ZERO_COUNTS))},
            "pending_amount": pending_amount, "pending_count": int((pagg or {}).get("pending_count", 0)),
            "overdue_count": int((oagg or {}).get("count", 0)), "overdue_amount": int((oagg or {}).get("amount", 0)),
            "past_due": past_due, "samples": sample_count,
            "payments_count": int((pagg or {}).get("count", 0)), "content_count": sum(v["count"] for v in by.values())}


def get_booking_row(db: Session, ws: uuid.UUID, bid: uuid.UUID) -> dict:
    own(db, mk.Booking, bid, ws, "booking")
    return booking_rows(db, ws, booking_id=bid)[0]


# ================================================================== campaigns
def campaign_stats(db: Session, ws: uuid.UUID, campaigns: list[mk.Campaign] | None = None) -> dict[uuid.UUID, dict]:
    """committed = sum(fixed_fee) of non-cancelled bookings; spent = net paid; accrued adds commission and bonus (all-time)."""
    B = mk.Booking
    bookings = list(db.scalars(select(B).where(B.workspace_id == ws, B.status != "cancelled")))
    ids = [b.id for b in bookings]
    cagg, pagg = content_agg(db, ws, booking_ids=ids) if ids else {}, payment_agg(db, ws, ids) if ids else {}
    terms, sagg = terms_map(db, ws), sample_agg(db, ws)
    out: dict[uuid.UUID, dict] = defaultdict(lambda: {"bookings": 0, "committed": 0, "agency_fee": 0, "sample_cost": 0, "recorded_cost": 0,
                                                      "accrued": 0, "spent": 0, "gmv": 0, "orders": 0})
    for b in bookings:
        s = out[b.campaign_id]
        mo = money_of(b, cagg.get(b.id), pagg.get(b.id))
        s["bookings"] += 1
        s["committed"] += b.fixed_fee
        agency_fee = int(terms[b.id].agency_fee) if b.id in terms else 0
        sample_cost = sagg.get(b.id, {}).get("cost", 0)
        s["agency_fee"] += agency_fee
        s["sample_cost"] += sample_cost
        s["recorded_cost"] += b.fixed_fee + agency_fee + sample_cost
        s["accrued"] += mo["total_due"]
        s["spent"] += mo["paid"]
        cc = (cagg.get(b.id) or {}).get("counted", ZERO_COUNTS)
        s["gmv"] += cc["gmv"]
        s["orders"] += cc["orders"]
    cancelled = dict(db.execute(select(B.campaign_id, func.count()).where(B.workspace_id == ws, B.status == "cancelled").group_by(B.campaign_id)).all())
    for cid in list(out) + [c.id for c in campaigns or []]:
        out[cid]["cancelled"] = int(cancelled.get(cid, 0))
    return out


def campaign_view(c: mk.Campaign, st: dict | None) -> dict:
    st = {"bookings": 0, "committed": 0, "agency_fee": 0, "sample_cost": 0, "recorded_cost": 0, "accrued": 0, "spent": 0, "gmv": 0, "orders": 0,
          "cancelled": 0, **(st or {})}
    d = campaign_dict(c)
    d.update({"bookings_count": st["bookings"], "cancelled_bookings": st.get("cancelled", 0), "committed": st["committed"],
              "agency_fee": st["agency_fee"], "sample_cost": st["sample_cost"], "recorded_cost": st["recorded_cost"],
              "accrued": st["accrued"], "spent": st["spent"], "gmv": st["gmv"], "orders": st["orders"], "roi": eng.ratio(st["gmv"], st["spent"])})
    d.update(eng.budget_flags(c.budget, st["recorded_cost"], st["spent"]))
    return d


def change_campaign_status(db: Session, ctx: Ctx, c: mk.Campaign, to: str, version: int) -> mk.Campaign:
    check_version(c, version, campaign_dict(c), "Chiến dịch")
    if not eng.can_transition(eng.CAMPAIGN_TRANSITIONS, c.status, to):
        raise HTTPException(409, f"Không thể chuyển chiến dịch từ '{eng.CAMPAIGN_LABEL.get(c.status)}' sang '{eng.CAMPAIGN_LABEL.get(to)}'.")
    if to == "closed":
        open_n = db.scalar(select(func.count()).select_from(mk.Booking).where(
            mk.Booking.workspace_id == ctx.workspace_id, mk.Booking.campaign_id == c.id, mk.Booking.status.in_(eng.BOOKING_OPEN)))
        if open_n:
            raise fail([f"Còn {open_n} booking chưa tất toán hoặc chưa hủy: hãy tất toán/hủy trước khi đóng chiến dịch."], "Chưa thể đóng chiến dịch.")
    if to == "active" and c.end_date < date.today() - timedelta(days=3650):
        raise fail(["Chiến dịch đã quá cũ."], "Không thể kích hoạt.")
    prev = c.status
    c.status = to
    c.version += 1
    audit(db, ctx, "marketing.campaign.status", "campaign", c.id, {"from": prev, "to": to})
    return c


# ================================================================== bookings: workflow
def check_booking_refs(db: Session, ws: uuid.UUID, campaign_id: uuid.UUID | None, koc_id: uuid.UUID, account_id: uuid.UUID | None,
                       agency_id: uuid.UUID | None, *, creating: bool, current: mk.Booking | None = None) -> None:
    if campaign_id and (current is None or current.campaign_id != campaign_id):
        camp = db.get(mk.Campaign, campaign_id)
        if camp is None or camp.workspace_id != ws or is_placeholder(camp):
            raise fail(["Chiến dịch không tồn tại trong workspace."])
        if camp.status == "closed":
            raise fail(["Chiến dịch đã đóng: không thêm booking mới."])
    koc = get_partner(db, ws, koc_id, "koc", "KOC")
    if koc.status != "active" and (creating or current is None or current.koc_partner_id != koc_id):
        raise fail([f"KOC '{koc.name}' đang ngừng dùng."])
    if account_id:
        acc = db.get(mk.KocAccount, account_id)
        if acc is None or acc.workspace_id != ws:
            raise fail(["Tài khoản TikTok không tồn tại trong workspace."])
        if acc.partner_id != koc_id:
            raise fail(["Tài khoản TikTok không thuộc KOC đã chọn."])
    if agency_id:
        get_partner(db, ws, agency_id, "agency", "Agency")


def has_history(db: Session, ws: uuid.UUID, bid: uuid.UUID) -> tuple[int, int, int]:
    """(content rows and content tasks, payments, sample records and old sample links) that refer to the booking."""
    n_content = db.scalar(select(func.count()).select_from(mk.ContentItem).where(mk.ContentItem.workspace_id == ws, mk.ContentItem.booking_id == bid)) or 0
    n_pay = db.scalar(select(func.count()).select_from(mk.KocPayment).where(mk.KocPayment.workspace_id == ws, mk.KocPayment.booking_id == bid)) or 0
    n_sample = sum(db.scalar(select(func.count()).select_from(t).where(t.workspace_id == ws, t.booking_id == bid)) or 0 for t in (mk.SampleLink, mk.Sample))
    n_task = db.scalar(select(func.count()).select_from(mk.ContentTask).where(mk.ContentTask.workspace_id == ws, mk.ContentTask.booking_id == bid)) or 0
    return int(n_content) + int(n_task), int(n_pay), int(n_sample)


def change_booking_status(db: Session, ctx: Ctx, b: mk.Booking, to: str, version: int, reason: str = "", today: date | None = None) -> list[str]:
    """Any status may follow any other (reference behaviour). Only the optional "Đã tất toán" requires that nothing is owed.
    Returns warnings about the optional payment records."""
    ws, today = ctx.workspace_id, today or date.today()
    check_version(b, version, get_booking_row(db, ws, b.id), "Booking")
    if not eng.can_transition(eng.BOOKING_TRANSITIONS, b.status, to):
        raise HTTPException(409, f"Booking đã ở trạng thái '{eng.BOOKING_LABEL.get(b.status)}'.")
    cagg = content_agg(db, ws, booking_ids=[b.id]).get(b.id)
    pagg = payment_agg(db, ws, [b.id]).get(b.id)
    warnings: list[str] = []
    if to == "settled":
        errs = eng.settle_blockers(money_of(b, cagg, pagg), {k: v["count"] for k, v in (cagg or {}).get("by_status", {}).items()},
                                    int((pagg or {}).get("pending_count", 0)))
        if errs:
            raise fail(errs, "Chưa đủ điều kiện tất toán.")
    prev = b.status
    if to == "cancelled":
        net = money_of(b, cagg, pagg)["paid"]
        pending = list(db.scalars(select(mk.KocPayment).where(mk.KocPayment.workspace_id == ws, mk.KocPayment.booking_id == b.id,
                                                              mk.KocPayment.status == "pending")))
        for p in pending:
            p.status, p.version = "cancelled", p.version + 1
        if pending:
            warnings.append(f"Đã hủy {len(pending)} khoản đang chờ trả của booking (mở lại booking không khôi phục các khoản này).")
        if net != 0:
            warnings.append(f"Booking đã trả net {net:,} ₫: lịch sử thanh toán được giữ, hãy ghi nhận hoàn tiền nếu thu lại.".replace(",", "."))
        b.cancel_reason = (reason or "").strip()[:300]
    elif prev == "cancelled":
        b.cancel_reason = ""
    if to == "delivered" and b.delivered_at is None:
        b.delivered_at = today
    elif to not in ("delivered", "settled", "cancelled"):
        b.delivered_at = None
    b.settled_at = today if to == "settled" else None
    b.status, b.version = to, b.version + 1
    audit(db, ctx, "marketing.booking.status", "booking", b.id, {"koc_id": str(b.koc_partner_id), "from": prev, "to": to, "reason": reason})
    return warnings


# ================================================================== content
def content_engine_dict(c: mk.ContentItem) -> dict:
    return {"type": c.type, "views": c.views, "likes": c.likes, "comments": c.comments, "shares": c.shares, "orders": c.orders, "gmv": c.gmv,
            "post_date": iso(c.post_date), "status": c.status}


def require_live_booking(b: mk.Booking, what: str) -> None:
    if b.status not in eng.BOOKING_LIVE:
        raise HTTPException(409, f"Booking đang '{eng.BOOKING_LABEL.get(b.status)}': không thêm/sửa {what} (chỉ khi Đã chốt, Đang thực hiện hoặc Đã giao).")


def check_external_unique(db: Session, ws: uuid.UUID, typ: str, external_id: str | None, exclude: uuid.UUID | None = None) -> None:
    if not external_id:
        return
    q = select(mk.ContentItem.id).where(mk.ContentItem.workspace_id == ws, mk.ContentItem.type == typ, mk.ContentItem.external_id == external_id)
    if exclude:
        q = q.where(mk.ContentItem.id != exclude)
    if db.scalar(q):
        raise HTTPException(409, f"ID {external_id} đã tồn tại ở nội dung khác cùng loại.")


def change_content_status(db: Session, ctx: Ctx, c: mk.ContentItem, to: str, version: int) -> mk.ContentItem:
    check_version(c, version, content_dict(c), "Nội dung")
    b = own(db, mk.Booking, c.booking_id, ctx.workspace_id, "booking")
    require_live_booking(b, "nội dung")
    if not eng.can_transition(eng.CONTENT_TRANSITIONS, c.status, to):
        raise HTTPException(409, f"Không thể chuyển nội dung từ '{eng.CONTENT_LABEL.get(c.status)}' sang '{eng.CONTENT_LABEL.get(to)}'.")
    errs = eng.validate_content(content_engine_dict(c), to)
    if errs:
        raise fail(errs, "Chưa đủ điều kiện chuyển trạng thái.")
    prev = c.status
    c.status, c.version = to, c.version + 1
    if to == "verified":
        c.verified_at, c.verified_by = datetime.now(timezone.utc), ctx.user.id
    elif prev == "verified":
        c.verified_at, c.verified_by = None, None
    audit(db, ctx, "marketing.content.status", "content", c.id, {"from": prev, "to": to})
    return c


# ================================================================== payments
def check_paid_date(d: date | None, today: date | None = None) -> date:
    today = today or date.today()
    if d is None:
        raise fail(["Cần nhập ngày trả (paid_date) khi đánh dấu đã trả."])
    if d > today:
        raise fail(["Ngày trả không được ở tương lai."])
    return d


def overpay_warnings(db: Session, ws: uuid.UUID, bid: uuid.UUID) -> list[str]:
    row = booking_rows(db, ws, booking_id=bid)[0]
    out = []
    if row["money"]["outstanding"] < 0:
        out.append(f"Đã trả vượt phải trả {row['money']['overpaid']:,} ₫ (trả thừa). Hãy kiểm tra hoặc ghi nhận hoàn tiền.".replace(",", "."))
    return out


def payment_rows(db: Session, ws: uuid.UUID, *, booking_id: uuid.UUID | None = None, koc_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None,
                 status: str | None = None, overdue: bool = False, kind: str | None = None, date_from: date | None = None, date_to: date | None = None,
                 today: date | None = None) -> list[dict]:
    today = today or date.today()
    P, B = mk.KocPayment, mk.Booking
    stmt = select(P, B).join(B, B.id == P.booking_id).where(P.workspace_id == ws)
    if booking_id:
        stmt = stmt.where(P.booking_id == booking_id)
    if koc_id:
        stmt = stmt.where(B.koc_partner_id == koc_id)
    if campaign_id:
        stmt = stmt.where(B.campaign_id == campaign_id)
    if status:
        stmt = stmt.where(P.status == status)
    if kind:
        stmt = stmt.where(P.kind == kind)
    if overdue:
        stmt = stmt.where(P.status == "pending", P.due_date < today, P.kind != "refund")
    if date_from:
        stmt = stmt.where(func.coalesce(P.paid_date, P.due_date) >= date_from)
    if date_to:
        stmt = stmt.where(func.coalesce(P.paid_date, P.due_date) <= date_to)
    partners = partner_names(db, ws)
    camps = {c.id: c for c in db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws))}
    out = []
    for p, b in db.execute(stmt.order_by(func.coalesce(P.paid_date, P.due_date).desc().nullslast(), P.created_at.desc()).limit(1500)):
        d = payment_dict(p, today)
        k, c = partners.get(b.koc_partner_id), camps.get(b.campaign_id)
        d.update({"koc_partner_id": str(b.koc_partner_id), "koc_name": k.name if k else None,
                  "campaign_id": None if is_placeholder(c) else str(b.campaign_id), "campaign_code": campaign_code_of(c), "booking_status": b.status})
        out.append(d)
    return out


# ================================================================== KOC accounts
def clean_handle(raw: str) -> str:
    h = extract_username(raw)  # accepts a tiktok.com/@name link; a name with spaces is rejected, not silently glued
    if not h or len(h) > 100 or not all(ch.isalnum() or ch in "._-" for ch in h):
        raise fail(["Handle chỉ gồm chữ, số, dấu chấm, gạch dưới hoặc gạch ngang (bỏ @)."], "Handle không hợp lệ.")
    return h


def account_in_use(db: Session, ws: uuid.UUID, aid: uuid.UUID) -> int:
    return int(db.scalar(select(func.count()).select_from(mk.Booking).where(mk.Booking.workspace_id == ws, mk.Booking.account_id == aid)) or 0)


def accounts_of(db: Session, ws: uuid.UUID) -> dict[uuid.UUID, list[mk.KocAccount]]:
    out: dict[uuid.UUID, list[mk.KocAccount]] = defaultdict(list)
    for a in db.scalars(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws).order_by(mk.KocAccount.handle)):
        out[a.partner_id].append(a)
    return out
