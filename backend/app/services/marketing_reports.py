"""Marketing reports: performance (ROI / CPO / engagement), overview KPIs, budget vs spend, payment reconciliation, KOC / agency lists.

Honesty: content numbers come from manual entry or uploaded files (there is no TikTok API). Only content that is posted / verified counts.
"""
from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..engines import marketing as eng
from . import marketing as svc
from . import marketing_koc as svc_koc
from . import orders as orders_svc

DATA_NOTE = "Số liệu hiệu quả (lượt xem, đơn, GMV) từ dữ liệu nhập / nhập tay, chỉ tính nội dung đã đăng hoặc đã xác minh; chưa có kết nối API TikTok."
LIVE_STATUSES = ("confirmed", "in_progress", "delivered", "settled")  # bookings that count for performance (not draft / cancelled)
COST_HINT = ("Đây là số để ghi nhận chi phí Marketing: vào Tài chính > Chi phí, danh mục Marketing. "
             "Mô-đun Marketing không ghi vào bảng Tài chính.")


def _zero_perf() -> dict:
    return {"spend": 0, "gmv": 0, "orders": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0}


def period_spend(db: Session, ws: uuid.UUID, d_from: date | None, d_to: date | None) -> dict[uuid.UUID, int]:
    """Net paid per booking (fee + commission + bonus - refund) with paid_date inside the period (all time when no dates)."""
    P = mk.KocPayment
    stmt = select(P.booking_id, P.kind, func.coalesce(func.sum(P.amount), 0)).where(P.workspace_id == ws, P.status == "paid")
    if d_from:
        stmt = stmt.where(P.paid_date >= d_from)
    if d_to:
        stmt = stmt.where(P.paid_date <= d_to)
    out: dict[uuid.UUID, int] = defaultdict(int)
    for bid, kind, amt in db.execute(stmt.group_by(P.booking_id, P.kind)):
        out[bid] += -int(amt) if kind == "refund" else int(amt)
    return out


def _bookings(db: Session, ws: uuid.UUID) -> list[mk.Booking]:
    return list(db.scalars(select(mk.Booking).where(mk.Booking.workspace_id == ws, mk.Booking.status.in_(LIVE_STATUSES))))


def booking_perf(db: Session, ws: uuid.UUID, d_from: date | None, d_to: date | None, today: date | None = None) -> list[dict]:
    """One row per live/settled booking: period spend + period content numbers + all-time money."""
    today = today or date.today()
    rows = svc.booking_rows(db, ws, today=today)
    live = [r for r in rows if r["status"] in LIVE_STATUSES]
    ids = [uuid.UUID(r["id"]) for r in live]
    cagg = svc.content_agg(db, ws, d_from=d_from, d_to=d_to, booking_ids=ids) if ids else {}
    spend = period_spend(db, ws, d_from, d_to)
    for r in live:
        bid = uuid.UUID(r["id"])
        c = (cagg.get(bid) or {}).get("counted", svc.ZERO_COUNTS)
        r["p"] = {"spend": spend.get(bid, 0), "gmv": c["gmv"], "orders": c["orders"], "views": c["views"], "likes": c["likes"],
                  "comments": c["comments"], "shares": c["shares"], "content": c["count"], "imported": int((cagg.get(bid) or {}).get("imported", 0))}
    return live


def _fold(rows: list[dict], keyfn, namefn) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in rows:
        k = keyfn(r)
        g = groups.setdefault(str(k), {"key": k, "name": namefn(r), "bookings": 0, "committed": 0, "recorded_cost": 0, "total_due": 0, "paid": 0,
                                       "outstanding": 0, "content": 0, "imported": 0, **_zero_perf()})
        p = r["p"]
        g["bookings"] += 1
        g["committed"] += r["fixed_fee"]
        g["recorded_cost"] += r["recorded_cost"]
        g["total_due"] += r["money"]["total_due"]
        g["paid"] += r["money"]["paid"]
        g["outstanding"] += r["money"]["outstanding"]
        g["content"] += p["content"]
        g["imported"] += p["imported"]
        for k2 in ("spend", "gmv", "orders", "views", "likes", "comments", "shares"):
            g[k2] += p[k2]
    out = []
    for g in groups.values():
        g.update({k: v for k, v in eng.perf_metrics(g["spend"], g["gmv"], g["orders"], g["views"], g["likes"], g["comments"], g["shares"]).items()
                  if k in ("roi", "cpo", "engagement")})
        g["roi_on_due"] = eng.ratio(g["gmv"], g["total_due"])
        out.append(g)
    return out


def campaign_title(r: dict) -> str:
    return f"{r['campaign_code']} · {r['campaign_name']}" if r["campaign_id"] else "Không thuộc chiến dịch"


def performance(db: Session, ws: uuid.UUID, group: str, d_from: date | None, d_to: date | None, today: date | None = None) -> dict:
    rows = booking_perf(db, ws, d_from, d_to, today)
    if group == "koc":
        out = _fold(rows, lambda r: r["koc_partner_id"], lambda r: r["koc_name"])
    elif group == "campaign":
        out = _fold(rows, lambda r: r["campaign_id"] or "", campaign_title)
    else:
        out = _fold(rows, lambda r: r["agency_partner_id"] or "", lambda r: r["agency_name"] or "Không qua agency")
    out.sort(key=lambda g: (-g["gmv"], g["name"] or ""))
    return {"group": group, "from": d_from.isoformat() if d_from else None, "to": d_to.isoformat() if d_to else None, "items": out,
            "note": DATA_NOTE + " Chi phí = số đã chi (thanh toán trong kỳ); GMV theo ngày đăng trong kỳ."}


# ================================================================== overview
def kpi_values(db: Session, ws: uuid.UUID, d_from: date, d_to: date, today: date | None = None) -> dict:
    today = today or date.today()
    rows = booking_perf(db, ws, d_from, d_to, today)
    spend = sum(r["p"]["spend"] for r in rows)
    gmv = sum(r["p"]["gmv"] for r in rows)
    orders = sum(r["p"]["orders"] for r in rows)
    payables = sum(max(0, r["money"]["outstanding"]) for r in rows if r["status"] in eng.BOOKING_LIVE)
    overdue_n = sum(r["overdue_count"] for r in rows)
    overdue_amt = sum(r["overdue_amount"] for r in rows)
    due = [r for r in rows if r["status"] in ("delivered", "settled") and r["due_date"] and d_from.isoformat() <= r["due_date"] <= d_to.isoformat()]
    on_time = [r for r in due if r["delivered_at"] and r["delivered_at"] <= r["due_date"]]
    active = db.scalar(select(func.count()).select_from(mk.Campaign).where(mk.Campaign.workspace_id == ws, mk.Campaign.status == "active",
                                                                           mk.Campaign.code != eng.NO_CAMPAIGN_CODE)) or 0
    return {"active_campaigns": int(active), "spend": spend, "gmv": gmv, "orders": orders, "roi": eng.ratio(gmv, spend), "cpo": eng.perf_metrics(spend, gmv, orders, 0, 0, 0, 0)["cpo"],
            "outstanding_payables": payables, "overdue_payments": overdue_n, "overdue_amount": overdue_amt, "on_time_total": len(due),
            "on_time": len(on_time), "on_time_rate": eng.ratio(len(on_time), len(due))}


def _trend(db: Session, ws: uuid.UUID, d_from: date, d_to: date) -> dict:
    C, P = mk.ContentItem, mk.KocPayment
    daily = (d_to - d_from).days <= 62
    pts: dict[str, dict] = {}

    def slot(d: date) -> dict:
        k = d.isoformat() if daily else d.isoformat()[:7]
        return pts.setdefault(k, {"label": k, "gmv": 0, "orders": 0, "views": 0, "spend": 0})

    for d, gmv, od, vw in db.execute(select(C.post_date, func.sum(C.gmv), func.sum(C.orders), func.sum(C.views)).where(
            C.workspace_id == ws, C.status.in_(eng.COUNTED_CONTENT), C.post_date >= d_from, C.post_date <= d_to).group_by(C.post_date)):
        s = slot(d)
        s["gmv"] += int(gmv or 0)
        s["orders"] += int(od or 0)
        s["views"] += int(vw or 0)
    for d, kind, amt in db.execute(select(P.paid_date, P.kind, func.sum(P.amount)).where(
            P.workspace_id == ws, P.status == "paid", P.paid_date >= d_from, P.paid_date <= d_to).group_by(P.paid_date, P.kind)):
        slot(d)["spend"] += -int(amt or 0) if kind == "refund" else int(amt or 0)
    return {"granularity": "day" if daily else "month", "points": [pts[k] for k in sorted(pts)]}


def overview(db: Session, ws: uuid.UUID, d_from: date, d_to: date, today: date | None = None) -> dict:
    rows = booking_perf(db, ws, d_from, d_to, today)
    kocs = _fold(rows, lambda r: r["koc_partner_id"], lambda r: r["koc_name"])
    camps = _fold(rows, lambda r: r["campaign_id"] or "", campaign_title)
    agencies = _fold([r for r in rows if r["agency_partner_id"]], lambda r: r["agency_partner_id"], lambda r: r["agency_name"])
    with_roi = [k for k in kocs if k["roi"] is not None]
    top_roi = sorted([k for k in with_roi if k["spend"] > 0], key=lambda k: -k["roi"])[:5]
    worst = sorted([k for k in kocs if k["spend"] > 0], key=lambda k: (k["roi"] if k["roi"] is not None else 0, -k["spend"]))[:5]
    imported = sum(r["p"]["imported"] for r in rows)
    counted = sum(r["p"]["content"] for r in rows)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "kpis": kpi_values(db, ws, d_from, d_to, today),
            "top_koc_roi": top_roi, "top_koc_gmv": sorted(kocs, key=lambda k: -k["gmv"])[:5], "worst_koc": worst,
            "campaigns": sorted(camps, key=lambda g: -g["gmv"])[:10], "agencies": sorted(agencies, key=lambda g: -g["gmv"])[:10],
            "trend": _trend(db, ws, d_from, d_to),
            "data_basis": {"content_counted": counted, "from_import": imported, "manual": counted - imported, "note": DATA_NOTE}}


# ================================================================== budget & costs
def budget_report(db: Session, ws: uuid.UUID, d_from: date, d_to: date, today: date | None = None) -> dict:
    campaigns = list(db.scalars(select(mk.Campaign).where(mk.Campaign.workspace_id == ws, mk.Campaign.code != eng.NO_CAMPAIGN_CODE)
                                .order_by(mk.Campaign.start_date.desc())))
    stats = svc.campaign_stats(db, ws, campaigns)
    terms = svc.terms_map(db, ws)
    agency_fee = {bid: int(t.agency_fee) for bid, t in terms.items()}
    camp_rows = []
    for c in campaigns:
        if c.status != "closed" or (c.start_date <= d_to and c.end_date >= d_from):
            v = svc.campaign_view(c, stats.get(c.id))
            camp_rows.append(v)
    months = eng.month_keys(d_from, d_to)
    m_budget = {k: 0 for k in months}
    for c in campaigns:
        for k, v in eng.allocate_budget_by_month(c.budget, c.start_date, c.end_date).items():
            if k in m_budget:
                m_budget[k] += v
    B = mk.Booking
    m_committed = {k: 0 for k in months}
    for bid, booked_at, fee in db.execute(select(B.id, B.booked_at, B.fixed_fee).where(B.workspace_id == ws, B.status.in_(("draft",) + LIVE_STATUSES),
                                                                                       B.booked_at >= d_from.replace(day=1), B.booked_at <= d_to)):
        k = booked_at.isoformat()[:7]
        if k in m_committed:
            m_committed[k] += fee + agency_fee.get(bid, 0)
    P = mk.KocPayment
    m_spent = {k: 0 for k in months}
    by_kind: dict[str, int] = defaultdict(int)
    pay_rows = db.execute(select(P.paid_date, P.kind, P.booking_id, P.amount).where(P.workspace_id == ws, P.status == "paid", P.paid_date >= d_from,
                                                                                    P.paid_date <= d_to)).all()
    spent_by_booking: dict[uuid.UUID, int] = defaultdict(int)
    for pd, kind, bid, amt in pay_rows:
        sgn = -1 if kind == "refund" else 1
        k = pd.isoformat()[:7]
        if k in m_spent:
            m_spent[k] += sgn * amt
        by_kind[kind] += amt
        spent_by_booking[bid] += sgn * amt
    bookings = {b.id: b for b in db.scalars(select(B).where(B.workspace_id == ws))}
    partners = svc.partner_names(db, ws)
    agg: dict[str, dict[str, dict]] = {"agency": {}, "koc": {}}

    def add(kind: str, key: str, name: str, committed: int, spent: int) -> None:
        g = agg[kind].setdefault(key, {"key": key, "name": name, "committed": 0, "spent": 0})
        g["committed"] += committed
        g["spent"] += spent

    for b in bookings.values():
        in_period = d_from <= b.booked_at <= d_to and b.status in ("draft",) + LIVE_STATUSES
        committed = b.fixed_fee + agency_fee.get(b.id, 0) if in_period else 0
        spent = spent_by_booking.get(b.id, 0)
        if not committed and not spent:
            continue
        ag = partners.get(b.agency_partner_id)
        add("agency", str(b.agency_partner_id or ""), ag.name if ag else "Không qua agency", committed, spent)
        k = partners.get(b.koc_partner_id)
        add("koc", str(b.koc_partner_id), k.name if k else "?", committed, spent)
    total_spent = sum(spent_by_booking.values())
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "campaigns": camp_rows,
            "months": [{"month": k, "budget": m_budget[k], "committed": m_committed[k], "spent": m_spent[k]} for k in months],
            "by_agency": sorted(agg["agency"].values(), key=lambda g: -(g["spent"] + g["committed"])),
            "by_koc": sorted(agg["koc"].values(), key=lambda g: -(g["spent"] + g["committed"]))[:50],
            "marketing_cost": {"total": total_spent, "by_kind": {k: by_kind.get(k, 0) for k in eng.PAY_KINDS}, "hint": COST_HINT,
                               "payments": len(pay_rows)},
            "warnings": [f"Chiến dịch {c['code']} vượt ngân sách (chi phí ghi nhận {c['recorded_cost']:,} ₫ / đã chi {c['spent']:,} ₫ trên ngân sách {c['budget']:,} ₫).".replace(",", ".")
                         for c in camp_rows if c["over_budget"] and c["status"] != "closed"],
            "notes": ["So ngân sách bằng chi phí ghi nhận (booking fee + agency fee + chi phí đơn mẫu gắn booking) hoặc số đã trả.",
                      "Ngân sách tháng = ngân sách chiến dịch phân bổ theo số ngày chiến dịch rơi vào tháng.",
                      "Cam kết theo tháng / Agency / KOC = booking fee + agency fee của booking không hủy; đã chi = thanh toán đã trả trừ hoàn lại.",
                      "Theo Agency/KOC: cam kết là booking tạo trong kỳ, đã chi là thanh toán trả trong kỳ.",
                      "Chi phí đơn mẫu không gắn booking thuộc chiến dịch chỉ xuất hiện ở báo cáo chi phí ghi nhận."]}


# ================================================================== payment reconciliation
def reconcile(db: Session, ws: uuid.UUID, *, koc_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, only_issues: bool = False,
              today: date | None = None) -> dict:
    today = today or date.today()
    rows = [r for r in svc.booking_rows(db, ws, koc_id=koc_id, campaign_id=campaign_id, today=today)
            if r["status"] in LIVE_STATUSES or (r["status"] == "cancelled" and r["payments_count"])]
    items = []
    for r in rows:
        mo = r["money"]
        unscheduled = mo["outstanding"] - r["pending_amount"]
        issues = []
        if mo["outstanding"] < 0:
            issues.append("Trả thừa")
        if r["overdue_count"]:
            issues.append("Có khoản quá hạn")
        if r["status"] in ("delivered", "settled") and mo["outstanding"] > 0:
            issues.append("Còn nợ sau khi giao")
        if r["status"] == "settled" and mo["outstanding"] != 0:
            issues.append("Đã tất toán nhưng chênh lệch")
        item = {"booking_id": r["id"], "koc_partner_id": r["koc_partner_id"], "koc_name": r["koc_name"], "handle": r["handle"],
                "campaign_id": r["campaign_id"], "campaign_code": r["campaign_code"], "agency_name": r["agency_name"], "status": r["status"],
                "status_label": r["status_label"], "due_date": r["due_date"], "fixed_fee": mo["fixed_fee"], "commission_due": mo["commission_due"],
                "bonus": mo["bonus"], "total_due": mo["total_due"], "paid": mo["paid"], "pending": r["pending_amount"], "outstanding": mo["outstanding"],
                "unscheduled": unscheduled, "overpaid": mo["overpaid"], "overdue_count": r["overdue_count"], "overdue_amount": r["overdue_amount"],
                "issues": issues}
        if only_issues and not issues and mo["outstanding"] == 0:
            continue
        items.append(item)
    kocs: dict[str, dict] = {}
    for it in items:
        g = kocs.setdefault(it["koc_partner_id"], {"koc_partner_id": it["koc_partner_id"], "koc_name": it["koc_name"], "bookings": 0, "total_due": 0,
                                                    "paid": 0, "pending": 0, "outstanding": 0, "overpaid": 0, "overdue_amount": 0, "overdue_count": 0})
        g["bookings"] += 1
        for k in ("total_due", "paid", "pending", "outstanding", "overpaid", "overdue_amount", "overdue_count"):
            g[k] += it[k]
    tot = {k: sum(i[k] for i in items) for k in ("total_due", "paid", "pending", "outstanding", "overpaid", "overdue_amount", "overdue_count")}
    return {"items": items, "kocs": sorted(kocs.values(), key=lambda g: -g["outstanding"]), "totals": tot,
            "notes": ["Phải trả = phí cố định + hoa hồng (GMV nội dung đã xác minh × %) + thưởng đã thỏa thuận; Đã trả = khoản đã trả trừ hoàn lại.",
                      "Còn lại âm = trả thừa. Khoản đã trả không sửa được: muốn hủy hãy ghi nhận một khoản hoàn lại (refund)."]}


def reconcile_csv(data: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["KOC", "Tài khoản", "Chiến dịch", "Agency", "Trạng thái booking", "Hạn giao", "Phí cố định", "Hoa hồng (tạm tính)", "Thưởng",
                "Tổng phải trả", "Đã trả", "Chờ trả (đã lên lịch)", "Còn lại", "Trả thừa", "Số khoản quá hạn", "Tiền quá hạn", "Vấn đề"])
    for i in data["items"]:
        w.writerow([eng.safe_csv(v) for v in (i["koc_name"], i["handle"] or "", i["campaign_code"], i["agency_name"] or "", i["status_label"], i["due_date"] or "",
                                              i["fixed_fee"], i["commission_due"], i["bonus"], i["total_due"], i["paid"], i["pending"], i["outstanding"],
                                              i["overpaid"], i["overdue_count"], i["overdue_amount"], "; ".join(i["issues"]))])
    t = data["totals"]
    w.writerow(["TỔNG", "", "", "", "", "", "", "", "", t["total_due"], t["paid"], t["pending"], t["outstanding"], t["overpaid"], t["overdue_count"], t["overdue_amount"], ""])
    return "﻿" + buf.getvalue()


# ================================================================== KOC & agency lists
def _koc_item(p: m.Partner, accs: list[mk.KocAccount], pf: dict) -> dict:
    return {"id": str(p.id), "code": p.code, "name": p.name, "phone": p.phone, "email": p.email, "status": p.status, "note": p.note,
            "default_commission_percent": (p.extra or {}).get("commission_percent"), "tiktok_handle_in_master": (p.extra or {}).get("tiktok_handle"),
            "accounts": [svc.account_dict(a, p) for a in accs], "followers": sum(a.followers for a in accs if a.status == "active"),
            "stats": {"bookings": pf.get("bookings", 0), "committed": pf.get("committed", 0), "recorded_cost": pf.get("recorded_cost", 0), "total_due": pf.get("total_due", 0), "paid": pf.get("paid", 0),
                      "outstanding": pf.get("outstanding", 0), "gmv": pf.get("gmv", 0), "orders": pf.get("orders", 0), "roi": pf.get("roi"),
                      "content": pf.get("content", 0)}}


def koc_list(db: Session, ws: uuid.UUID, q: str | None = None, status: str | None = None, today: date | None = None) -> list[dict]:
    """KOC partners (Master Data, type koc) with their TikTok accounts and all-time booking / performance totals."""
    stmt = select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "koc")
    if status:
        stmt = stmt.where(m.Partner.status == status)
    accounts = svc.accounts_of(db, ws)
    if q:
        needle = q.strip().lstrip("@")
        like = f"%{needle}%"
        by_handle = [pid for pid, accs in accounts.items() if any(needle.lower() in a.handle for a in accs)]
        stmt = stmt.where(m.Partner.code.ilike(like) | m.Partner.name.ilike(like) | m.Partner.phone.ilike(like) | m.Partner.id.in_(by_handle))
    perf = {r["key"]: r for r in _fold(booking_perf(db, ws, None, None, today), lambda r: r["koc_partner_id"], lambda r: r["koc_name"])}
    return [_koc_item(p, accounts.get(p.id, []), perf.get(str(p.id)) or {}) for p in db.scalars(stmt.order_by(m.Partner.code).limit(1000))]


def agency_list(db: Session, ws: uuid.UUID, q: str | None = None, today: date | None = None) -> list[dict]:
    stmt = select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "agency")
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(m.Partner.code.ilike(like) | m.Partner.name.ilike(like))
    rows = booking_perf(db, ws, None, None, today)
    by_agency: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["agency_partner_id"]:
            by_agency[r["agency_partner_id"]].append(r)
    profiles = {a.partner_id: a for a in db.scalars(select(mk.AgencyProfile).where(mk.AgencyProfile.workspace_id == ws))}
    # reference cost: every non-cancelled booking of the agency (including "Chờ xác nhận"), paid or not
    recorded: dict[str, dict] = defaultdict(lambda: {"booking_fee": 0, "agency_fee": 0, "sample_cost": 0, "recorded_cost": 0})
    for r in svc.booking_rows(db, ws, today=today):
        if r["agency_partner_id"] and r["status"] != "cancelled":
            c = recorded[r["agency_partner_id"]]
            for key, value in (("booking_fee", r["fixed_fee"]), ("agency_fee", r["agency_fee"]), ("sample_cost", r["sample_cost"]),
                               ("recorded_cost", r["recorded_cost"])):
                c[key] += value
    members = dict(db.execute(select(mk.KocProfile.agency_partner_id, func.count()).where(mk.KocProfile.workspace_id == ws,
                                                                                         mk.KocProfile.agency_partner_id.is_not(None))
                              .group_by(mk.KocProfile.agency_partner_id)).all())
    out = []
    for p in db.scalars(stmt.order_by(m.Partner.code).limit(500)):
        rs = by_agency.get(str(p.id), [])
        f = _fold(rs, lambda r: "x", lambda r: p.name)
        g = f[0] if f else {"committed": 0, "total_due": 0, "paid": 0, "outstanding": 0, "gmv": 0, "orders": 0, "roi": None, "bookings": 0}
        out.append({**svc_koc.agency_profile_dict(profiles.get(p.id)), **recorded[str(p.id)], "member_kocs": int(members.get(p.id, 0)),
                    "id": str(p.id), "code": p.code, "name": p.name, "phone": p.phone, "email": p.email, "status": p.status, "note": p.note,
                    "bookings": g["bookings"], "kocs": len({r["koc_partner_id"] for r in rs}), "committed": g["committed"], "total_due": g["total_due"],
                    "paid": g["paid"], "outstanding": g["outstanding"], "gmv": g["gmv"], "orders": g["orders"], "roi": g["roi"],
                    "open_bookings": sum(1 for r in rs if r["status"] in eng.BOOKING_LIVE)})
    return out
