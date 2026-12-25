"""Read models of the KOC hub: the filterable KOC list, the KOC 360 profile (with history) and the affiliate overview."""
from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..engines import marketing_affiliate as aff_eng
from ..engines import marketing_costs as costs
from ..engines import marketing_koc as eng
from ..engines.common import strip_accents
from . import marketing as svc
from . import marketing_affiliate as affiliate
from . import marketing_cost_reports as reports
from . import marketing_samples as samples
from . import marketing_tasks as tasks
from .marketing_data import Koc, agency_names, booking_infos, koc_directory, sample_rows
from .marketing_koc import profile_dict

NONE = "__none__"
SORTS = ("gmv", "cost", "name")


def _fold(s: str) -> str:
    return strip_accents(s).lower()


def _wanted(value: str, selected: str) -> bool:
    return not selected or (not value if selected == NONE else value == selected)


def koc_rows(db: Session, ws: uuid.UUID, *, q: str = "", source: str = "", agency: str = "", owner: str = "", crm_status: str = "",
             gmv: str = "", sort: str = "gmv", batch_id: uuid.UUID | None = None, mode: str = "historical", status: str = "active") -> dict:
    """Every KOC that passes the filters, sorted. ``counts`` are per source tab over all KOCs of the chosen record status."""
    if sort not in SORTS:
        raise HTTPException(422, "Cách sắp xếp không hợp lệ.")
    if mode not in aff_eng.MODES:
        raise HTTPException(422, "Cách phân loại không hợp lệ.")
    directory = koc_directory(db, ws)
    bookings = booking_infos(db, ws)
    agencies = agency_names(db, ws)
    batch = affiliate.pick_batch(db, ws, batch_id)
    metrics = affiliate.analyse(db, ws, batch, mode, directory, bookings)["per_koc"] if batch else {}
    cost = reports.cost_by_koc(sample_rows(db, ws, directory), bookings, (batch.start_date, batch.end_date) if batch else None)
    pool = [k for k in directory.values() if status in ("", "all") or k.partner.status == status]
    counts = {"ALL": len(pool), **{s: sum(1 for k in pool if k.source_type == s) for s in eng.SOURCE_TYPES}}
    needle = _fold(q.strip()).lstrip("@")
    rows = []
    for k in pool:
        crm = k.profile.crm_status if k.profile else ""
        metric = metrics.get(k.id)
        if source and k.source_type != source:
            continue
        if not (_wanted(k.agency_id or "", agency) and _wanted(k.owner, owner) and _wanted(crm, crm_status)):
            continue
        positive = bool(metric and metric["gmv"] > 0)
        if (gmv == "positive" and not positive) or (gmv == "none" and positive):
            continue
        if needle and needle not in _fold(" ".join([k.partner.name, k.partner.code, *k.aliases, k.owner, crm, agencies.get(k.agency_id or "", ""),
                                                    k.partner.phone, k.partner.email])).replace("@", ""):
            continue
        c = cost.get(k.id, 0)
        rows.append((k, metric, c))
    if sort == "name":
        rows.sort(key=lambda r: _fold(r[0].partner.name))
    else:
        rows.sort(key=lambda r: (-(r[2] if sort == "cost" else (r[1]["gmv"] if r[1] else -1)), _fold(r[0].partner.name)))
    return {"rows": rows, "counts": counts, "total": len(pool), "agencies": agencies, "batch": batch,
            "owners": sorted({k.owner for k in directory.values() if k.owner})}


def _row_view(k: Koc, metric: dict | None, cost: int, agencies: dict[str, str]) -> dict:
    d = profile_dict(k, agencies)
    return {**d, "affiliate_gmv": metric["gmv"] if metric else None, "affiliate_orders": metric["orders"] if metric else None,
            "group": metric["group"] if metric else None, "period_cost": cost,
            "gmv_per_cost": aff_eng.ratios(metric["gmv"], cost)["gmv_per_cost"] if metric else None}


def koc_page(db: Session, ws: uuid.UUID, page: int = 1, page_size: int = 50, **filters) -> dict:
    found = koc_rows(db, ws, **filters)
    rows = found["rows"]
    pages = max(1, (len(rows) + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    batch = found["batch"]
    return {"items": [_row_view(k, met, c, found["agencies"]) for k, met, c in rows[(page - 1) * page_size: page * page_size]],
            "matching": len(rows), "total": found["total"], "page": page, "pages": pages, "page_size": page_size, "counts": found["counts"],
            "owners": found["owners"],
            "agencies": sorted(({"id": i, "name": n} for i, n in found["agencies"].items()), key=lambda a: a["name"]),
            # id + profile version of every match, so "select all results" can bulk edit across pages
            "selection": [{"id": k.id, "version": k.profile.version if k.profile else 0} for k, _, _ in rows[:eng.BULK_LIMIT]],
            "batch": affiliate.batch_dict(batch) if batch else None, "crm_statuses": list(eng.CRM_STATUSES),
            "bulk_limit": eng.BULK_LIMIT}


def export_kocs(db: Session, ws: uuid.UUID, **filters) -> bytes:
    found = koc_rows(db, ws, **filters)
    items = [_row_view(k, met, c, found["agencies"]) for k, met, c in found["rows"]]
    cols = [("code", "Mã KOC"), ("name", "Tên KOC"), ("username", "TikTok username"), ("source_type", "Nguồn booking"), ("agency_name", "Agency"),
            ("owner_name", "Phụ trách"), ("crm_status", "Trạng thái"), ("followers", "Followers"), ("phone", "Số điện thoại"), ("email", "Email"),
            ("city", "Tỉnh/Thành"), ("channel_gmv_30d", "GMV toàn kênh 30 ngày (nhập tay)"), ("channel_metrics_as_of", "Ngày chốt GMV toàn kênh"),
            ("affiliate_gmv", "GMV Affiliate (kỳ báo cáo)"), ("affiliate_orders", "Đơn Affiliate"), ("period_cost", "Chi phí ghi nhận cùng kỳ"),
            ("gmv_per_cost", "GMV Affiliate / chi phí")]
    batch = found["batch"]
    info = [["Báo cáo Affiliate", batch.filename if batch else "Chưa có"], ["Gian hàng", batch.shop_name if batch else ""],
            ["Kỳ", f"{batch.start_date} → {batch.end_date}" if batch else "Toàn thời gian (chi phí)"]]
    return reports.workbook([("KOC", [c[1] for c in cols], [["" if i[c[0]] is None else i[c[0]] for c in cols] for i in items]),
                             ("Thông tin", ["Mục", "Giá trị"], info)])


# ------------------------------------------------------------------ KOC 360
def history(db: Session, ws: uuid.UUID, partner_id: uuid.UUID, limit: int = 200) -> list[dict]:
    A = m.AuditLog
    pid = str(partner_id)
    stmt = (select(A, m.User).outerjoin(m.User, m.User.id == A.user_id)
            .where(A.workspace_id == ws, A.action.like("marketing.%"),
                   or_(A.data["koc_id"].astext == pid, A.data["koc"].astext == pid, (A.entity == "koc") & (A.entity_id == pid)))
            .order_by(A.at.desc(), A.id.desc()).limit(limit))
    return [{"id": a.id, "at": a.at.isoformat() if a.at else None, "action": a.action, "actor": (u.full_name or u.email) if u else "",
             "data": a.data or {}} for a, u in db.execute(stmt)]


def koc_360(db: Session, ws: uuid.UUID, partner_id: uuid.UUID, batch_id: uuid.UUID | None = None, mode: str = "historical") -> dict:
    if mode not in aff_eng.MODES:
        raise HTTPException(422, "Cách phân loại không hợp lệ.")
    directory = koc_directory(db, ws)
    k = directory.get(str(partner_id))
    if k is None:
        raise HTTPException(404, "Không tìm thấy KOC.")
    bookings = booking_infos(db, ws)
    mine = samples.decorate(db, ws, sample_rows(db, ws, directory, koc_id=partner_id))
    live = [s for s in mine if s["status"] != costs.SAMPLE_CANCELLED]
    own = [b for b in bookings.values() if b["koc_id"] == k.id and b["status"] != "cancelled"]
    batch = affiliate.pick_batch(db, ws, batch_id)
    metric = affiliate.analyse(db, ws, batch, mode, directory, bookings)["per_koc"].get(k.id) if batch else None
    paid = reports.paid_by_booking(db, ws)
    booking_rows = svc.booking_rows(db, ws, koc_id=partner_id)
    content = db.execute(select(mk.ContentItem).join(mk.Booking, mk.Booking.id == mk.ContentItem.booking_id)
                         .where(mk.ContentItem.workspace_id == ws, mk.Booking.koc_partner_id == partner_id)
                         .order_by(mk.ContentItem.post_date.desc().nullslast()).limit(500)).scalars()
    fees = sum(b["fee"] + b["agency_fee"] for b in own)
    sample_total = sum(s["total_cost"] for s in live)
    return {
        "profile": profile_dict(k, agency_names(db, ws)),
        "cards": {"sample_orders": len(live), "units": sum(s["units"] for s in live), "coop_cost": fees + sample_total, "fee_cost": fees,
                  "sample_cost": sample_total, "paid": sum(paid.get(b["id"], 0) for b in bookings.values() if b["koc_id"] == k.id),
                  "channel_gmv_30d": k.profile.channel_gmv_30d if k.profile else None, "affiliate_gmv": metric["gmv"] if metric else None},
        "affiliate": {"batch": affiliate.batch_dict(batch) if batch else None, "metric": metric, "note": affiliate.NOTE,
                      "batches": [affiliate.batch_dict(b) for b in affiliate.active_batches(db, ws)]},
        "bookings": booking_rows, "samples": mine,
        "tasks": tasks.list_tasks(db, ws, koc_id=partner_id)["items"],
        "videos": [svc.content_dict(c) for c in content],
        "history": history(db, ws, partner_id),
    }


# ------------------------------------------------------------------ overview of the reference dashboard
def overview(db: Session, ws: uuid.UUID, batch_id: uuid.UUID | None = None, mode: str = "historical") -> dict:
    if mode not in aff_eng.MODES:
        raise HTTPException(422, "Cách phân loại không hợp lệ.")
    directory = koc_directory(db, ws)
    bookings = booking_infos(db, ws)
    active = [k for k in directory.values() if k.partner.status == "active"]
    rows = sample_rows(db, ws, directory)
    live = [s for s in rows if s["status"] != costs.SAMPLE_CANCELLED]
    batch = affiliate.pick_batch(db, ws, batch_id)
    result = affiliate.analyse(db, ws, batch, mode, directory, bookings) if batch else None
    top = sorted(result["per_koc"].values(), key=lambda x: (-x["gmv"], x["name"]))[:6] if result else []
    batches = affiliate.active_batches(db, ws)
    return {
        "counts": {"kocs": len(active), "shop": sum(1 for k in active if k.source_type == "SHOP"),
                   "agency": sum(1 for k in active if k.source_type == "AGENCY"), "sample_orders": len(live)},
        "batch": affiliate.batch_dict(batch) if batch else None, "batches": [affiliate.batch_dict(b) for b in batches], "mode": mode,
        "affiliate": {"gmv": result["totals"]["gmv"], "orders": result["totals"]["orders"], "matched_kocs": result["matched_kocs"]} if result else None,
        "groups": [result["groups"][g] for g in aff_eng.GROUPS] if result else [],
        "top": top, "recent_samples": samples.decorate(db, ws, rows[:5]),
        "quality": {"unmatched": affiliate.unmatched(db, ws, batch, limit=1, result=result)["total"] if batch else 0,
                    "overlaps": affiliate.overlapping(db, ws, batch.shop_key, batch.start_date, batch.end_date, batch.id) if batch else [],
                    "samples_missing_cost": sum(1 for s in live if any(i["unit_cost"] is None for i in s["items"]))},
        "note": affiliate.NOTE,
    }
