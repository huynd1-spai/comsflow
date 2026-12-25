"""Reference-flow reports: sample / budget report on RECORDED cost, Shop vs Agency comparison, per-owner view and XLSX exports.

"Đã trả" (cash actually paid, from the optional payments feature) is always shown BESIDE the recorded cost, never mixed into it.
"""
from __future__ import annotations

import io
import uuid
from collections import defaultdict
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models_marketing as mk
from ..engines import marketing as base_eng
from ..engines import marketing_affiliate as aff_eng
from ..engines import marketing_costs as eng
from . import marketing_affiliate as affiliate
from .marketing_data import booking_infos, koc_directory, sample_rows

NOTES = [
    "Chi phí ghi nhận = giá vốn hàng mẫu + phí ship + đóng gói + chi phí khác + booking fee + agency fee (không phụ thuộc đã trả hay chưa).",
    "Đơn mẫu và booking đã hủy bị loại khỏi mọi số tổng hợp (ứng dụng cũ chưa loại ở trang Hàng mẫu / Ngân sách nên số có thể khác).",
    "Hoa hồng và thưởng (tính năng thanh toán tùy chọn) và hoa hồng ước tính của TikTok không nằm trong chi phí ghi nhận.",
]


# ------------------------------------------------------------------ payments beside recorded cost
def paid_by_booking(db: Session, ws: uuid.UUID, d_from: date | None = None, d_to: date | None = None) -> dict[str, int]:
    from .marketing_reports import period_spend

    return {str(k): v for k, v in period_spend(db, ws, d_from, d_to).items()}


# ------------------------------------------------------------------ sample / budget report
def report(db: Session, ws: uuid.UUID, filters: dict, preset: str = "ALL", d_from: date | None = None, d_to: date | None = None,
           search: str = "", grouping: str = "auto", today: date | None = None) -> dict:
    if preset not in eng.PRESETS:
        raise HTTPException(422, "Khoảng thời gian không hợp lệ.")
    d_from, d_to = eng.preset_range(preset, today or eng.vn_today(), d_from, d_to)
    if d_from and d_to and d_from > d_to:
        raise HTTPException(422, "Từ ngày phải trước hoặc bằng đến ngày.")
    directory = koc_directory(db, ws)
    samples = sample_rows(db, ws, directory)
    bookings = booking_infos(db, ws)
    for b in bookings.values():
        k = directory.get(b["koc_id"])
        b["koc_name"] = k.partner.name if k else None
    out = eng.summarize(samples, bookings, filters, d_from, d_to, search)
    paid = paid_by_booking(db, ws, d_from, d_to)
    linked = {s["booking_id"] for s in out["rows"] if s["booking_id"] and s["status"] != eng.SAMPLE_CANCELLED}
    out["kpis"]["paid"] = sum(v for k, v in paid.items() if out["fee_mode"] == "all-bookings" or k in linked)
    for s in out["rows"]:
        s.update(units=eng.units_of(s), goods_cost=eng.goods_cost(s), total_cost=eng.sample_cost(s))
    out["grouping"], out["timeline"] = eng.group_timeline(out["timeline"], grouping)
    agencies = {s["agency_partner_id"]: s["agency_name"] for s in samples if s["agency_partner_id"]}
    out["options"] = {
        "owners": sorted({s["owner"] for s in samples if s["owner"]}), "carriers": sorted({s["carrier"] for s in samples if s["carrier"]}),
        "skus": sorted({eng.sku_of(i) for s in samples for i in s["items"]}),
        "agencies": sorted(({"id": k, "name": v} for k, v in agencies.items()), key=lambda a: a["name"]),
        "statuses": list(eng.SAMPLE_STATUSES)}
    out["from"], out["to"] = (d_from.isoformat() if d_from else None), (d_to.isoformat() if d_to else None)
    out["total_samples"] = len(samples)
    out["notes"] = NOTES
    return out


# ------------------------------------------------------------------ cost of one report period
def period_cost_parts(samples: list[dict], bookings: dict[str, dict], period: tuple[date, date] | None) -> tuple[list[dict], list[dict]]:
    """Reference rule for the cost that goes with an affiliate period: live bookings overlapping it, plus live samples linked to one
    of those bookings or shipped (else created) inside it. Without a period everything live counts."""
    eligible = [b for b in bookings.values() if b["status"] != "cancelled" and (period is None or aff_eng.overlaps(b["start"], b["end"], period))]
    ids = {b["id"] for b in eligible}
    picked = []
    for s in samples:
        if s["status"] == eng.SAMPLE_CANCELLED:
            continue
        if period is not None and s["booking_id"] not in ids:
            day = s["ship_date"] or s["created_date"] or ""
            if not period[0].isoformat() <= day <= period[1].isoformat():
                continue
        picked.append(s)
    return picked, eligible


def cost_by_koc(samples: list[dict], bookings: dict[str, dict], period: tuple[date, date] | None) -> dict[str, int]:
    picked, eligible = period_cost_parts(samples, bookings, period)
    out: dict[str, int] = defaultdict(int)
    for s in picked:
        out[s["koc_id"]] += eng.sample_cost(s)
    for b in eligible:
        out[b["koc_id"]] += b["fee"] + b["agency_fee"]
    return out


def comparison(db: Session, ws: uuid.UUID, batch_id: uuid.UUID | None = None, mode: str = "historical") -> dict:
    """Shop vs Agency (plus Unallocated and Organic) for ONE affiliate batch and the recorded cost of the same period."""
    if mode not in aff_eng.MODES:
        raise HTTPException(422, "Cách phân loại không hợp lệ.")
    directory = koc_directory(db, ws)
    bookings = booking_infos(db, ws)
    batch = affiliate.pick_batch(db, ws, batch_id)
    period = (batch.start_date, batch.end_date) if batch else None
    picked, eligible = period_cost_parts(sample_rows(db, ws, directory), bookings, period)
    result = affiliate.analyse(db, ws, batch, mode, directory, bookings) if batch else None
    paid = paid_by_booking(db, ws, *(period or (None, None)))
    groups = {}
    for g in aff_eng.GROUPS:
        metrics = result["groups"][g] if result else {k: None for k in (*aff_eng.GROUP_METRICS, "creators_with_data", "creators_with_gmv")}
        groups[g] = {**metrics, "group": g, "label": aff_eng.GROUP_LABEL[g], "sample_count": 0, "sample_qty": 0, "sample_cost": 0,
                     "ship_cost": 0, "extra_cost": 0, "booking_fees": 0, "agency_fees": 0, "cost": 0, "paid": 0}
    for s in picked:
        g = groups[s["source_type"] if s["source_type"] in ("SHOP", "AGENCY") else "UNALLOCATED"]
        g["sample_count"] += 1
        g["sample_qty"] += eng.units_of(s)
        g["sample_cost"] += eng.goods_cost(s)
        g["ship_cost"] += s["ship_cost"]
        g["extra_cost"] += eng.extra_cost(s)
        g["cost"] += eng.sample_cost(s)
    for b in eligible:
        g = groups[b["booking_type"]]
        g["booking_fees"] += b["fee"]
        g["agency_fees"] += b["agency_fee"]
        g["cost"] += b["fee"] + b["agency_fee"]
    for bid, amount in paid.items():
        if bid in bookings:
            groups[bookings[bid]["booking_type"]]["paid"] += amount
    for g in groups.values():
        g.update(aff_eng.ratios(g["gmv"], g["cost"]) if g["gmv"] is not None else {"gmv_per_cost": None, "cost_per_1000_gmv": None})
    return {"mode": mode, "modes": [{"key": k, "label": v} for k, v in aff_eng.MODE_LABEL.items()],
            "batch": affiliate.batch_dict(batch) if batch else None,
            "overlaps": affiliate.overlapping(db, ws, batch.shop_key, batch.start_date, batch.end_date, batch.id) if batch else [],
            "matched_kocs": result["matched_kocs"] if result else 0, "totals": result["totals"] if result else None,
            "groups": [groups[g] for g in aff_eng.GROUPS], "notes": [affiliate.NOTE, *NOTES]}


# ------------------------------------------------------------------ per owner
def staff(db: Session, ws: uuid.UUID) -> list[dict]:
    paid = paid_by_booking(db, ws)
    out: dict[str, dict] = {}
    for b in booking_infos(db, ws).values():
        if b["status"] == "cancelled":
            continue
        name = b["owner"] or "Chưa phân công"
        o = out.setdefault(name, {"owner": name, "bookings": 0, "shop": 0, "agency": 0, "booking_fee": 0, "agency_fee": 0, "cost": 0, "paid": 0})
        o["bookings"] += 1
        o["agency" if b["booking_type"] == "AGENCY" else "shop"] += 1
        o["booking_fee"] += b["fee"]
        o["agency_fee"] += b["agency_fee"]
        o["cost"] += b["fee"] + b["agency_fee"]
        o["paid"] += paid.get(b["id"], 0)
    return sorted(out.values(), key=lambda o: (-o["bookings"], o["owner"]))


# ------------------------------------------------------------------ XLSX
def workbook(sheets: list[tuple[str, list[str], list[list]]]) -> bytes:
    """[(name, headers, rows)] -> XLSX bytes. Text cells are neutralised against spreadsheet formula injection."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    wb = Workbook(write_only=True)
    for name, headers, rows in sheets:
        ws = wb.create_sheet(name[:31])
        ws.freeze_panes = "A2"
        head = []
        for h in headers:
            c = WriteOnlyCell(ws, value=h)
            c.font = Font(bold=True)
            head.append(c)
        ws.append(head)
        for r in rows:
            ws.append([base_eng.safe_csv(v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _lines(s: dict) -> str:
    return "; ".join(f"{eng.sku_of(i)} x{i['qty']}" for i in s["items"])


def export_budget(data: dict, filters: dict) -> bytes:
    k = data["kpis"]
    summary = [["Loại ngày", filters.get("date_field") or "created_date"], ["Từ ngày", data["from"] or ""], ["Đến ngày", data["to"] or ""],
               *[[label, filters.get(key) or "Tất cả"] for key, label in (("source", "Nguồn booking"), ("agency", "Agency"), ("owner", "Phụ trách"),
                                                                          ("status", "Trạng thái"), ("carrier", "Hãng vận chuyển"), ("sku", "SKU"))],
               ["Tổng chi phí ghi nhận", k["total"]], ["Giá vốn hàng mẫu", k["goods_cost"]], ["Phí vận chuyển", k["ship_cost"]],
               ["Đóng gói và khác", k["extra_cost"]], ["Booking fee", k["booking_fee"]], ["Agency fee", k["agency_fee"]], ["Đã trả (thanh toán)", k["paid"]],
               ["Đơn mẫu", k["orders"]], ["KOC nhận mẫu", k["kocs"]], ["Số sản phẩm gửi", k["units"]], ["Đơn đã hủy bị loại", data["excluded_cancelled"]],
               ["Đơn thiếu ngày bị bộ lọc loại", data["excluded_no_date"]], ["Đơn thiếu ngày trong kết quả", data["missing_date"]],
               ["Đơn có dòng chưa có giá vốn", data["missing_cost_orders"]], ["Phí chưa phân bổ (nằm trong tổng)", data["unallocated_fee"]],
               ["Phí không gắn đơn trong bộ lọc (không cộng)", data["unlinked_fee"]],
               ["Cách tính phí", "Mọi booking đang hiệu lực" if data["fee_mode"] == "all-bookings" else "Chỉ booking gắn với đơn trong bộ lọc"]]
    return workbook([
        ("Tổng hợp", ["Chỉ số", "Giá trị"], summary), ("Theo KOC", *_koc_sheet(data)),
        ("Theo SKU", ["SKU", "Số lượng", "Giá vốn", "Số đơn có SKU"], [[s["sku"], s["qty"], s["cost"], s["orders"]] for s in data["skus"]]),
        ("Chi tiết đơn", *_detail_sheet(data))])


def export_samples(data: dict) -> bytes:
    return workbook([("Tổng hợp KOC", *_koc_sheet(data)), ("Chi tiết đơn mẫu", *_detail_sheet(data)),
                     ("Tỷ trọng SKU", ["SKU", "Số lượng", "Giá vốn", "Số đơn có SKU"], [[s["sku"], s["qty"], s["cost"], s["orders"]] for s in data["skus"]])])


def _koc_sheet(data: dict) -> tuple[list[str], list[list]]:
    return (["KOC", "TikTok", "Nguồn", "Agency", "Phụ trách", "Đơn mẫu", "Số lượng", "Giá vốn", "Phí ship", "Đóng gói và khác", "Phí liên kết", "Tổng chi phí"],
            [[k["name"], k["username"], k["source"], k["agency"], k["owner"], k["orders"], k["units"], k["goods_cost"], k["ship_cost"], k["extra_cost"],
              k["fee"], k["total"]] for k in data["kocs"]])


def _detail_sheet(data: dict) -> tuple[list[str], list[list]]:
    return (["Mã đơn", "Ngày tạo", "Ngày gửi", "Ngày giao", "KOC", "TikTok", "Nguồn", "Agency", "Phụ trách", "Trạng thái", "Hãng vận chuyển", "Mã vận đơn",
             "SKU x số lượng", "Số lượng", "Giá vốn", "Phí ship", "Đóng gói", "Chi phí khác", "Tổng tiền đơn", "Ghi chú"],
            [[s["code"], s["created_date"] or "", s["ship_date"] or "", s["delivered_date"] or "", s["koc_name"] or "", s["username"], s["source_type"],
              s["agency_name"], s["owner"], s["status"], s["carrier"], s["tracking"], _lines(s), s["units"], s["goods_cost"], s["ship_cost"],
              s["packing_cost"], s["other_cost"], s["total_cost"], s["notes"]] for s in data["rows"]])


def export_comparison(data: dict) -> bytes:
    cols = [("label", "Nhóm"), ("creators_with_data", "KOC có dữ liệu"), ("creators_with_gmv", "KOC có GMV"), ("gmv", "GMV Affiliate"),
            ("live_gmv", "GMV LIVE"), ("video_gmv", "GMV Video"), ("card_gmv", "GMV thẻ sản phẩm"), ("orders", "Đơn Affiliate"), ("units", "Số món"),
            ("sample_count", "Đơn mẫu"), ("sample_qty", "Số lượng mẫu"), ("sample_cost", "Giá vốn mẫu"), ("ship_cost", "Phí ship"),
            ("extra_cost", "Đóng gói và khác"), ("booking_fees", "Booking fee"), ("agency_fees", "Agency fee"), ("cost", "Chi phí ghi nhận"),
            ("paid", "Đã trả"), ("gmv_per_cost", "GMV / chi phí"), ("cost_per_1000_gmv", "Chi phí trên 1.000đ GMV")]
    batch = data["batch"]
    info = [["Báo cáo", batch["filename"] if batch else "Chưa có"], ["Gian hàng", batch["shop_name"] if batch else ""],
            ["Kỳ", f"{batch['start_date']} → {batch['end_date']}" if batch else ""], ["Cách phân loại", aff_eng.MODE_LABEL[data["mode"]]]]
    return workbook([("Shop vs Agency", [c[1] for c in cols], [["" if g[c[0]] is None else g[c[0]] for c in cols] for g in data["groups"]]),
                     ("Thông tin", ["Mục", "Giá trị"], info)])


def export_batch(db: Session, ws: uuid.UUID, batch: mk.AffiliateBatch) -> bytes:
    S = mk.AffiliateSnapshot
    keys = [k for k in aff_eng.KEYS if k != "username"]
    rows = db.execute(select(S.username, *[getattr(S, k) for k in keys]).where(S.workspace_id == ws, S.batch_id == batch.id)
                      .order_by(S.gmv.desc(), S.username_norm))
    return workbook([("GMV Affiliate", ["Username", *[aff_eng.LABEL[k] for k in keys], "Từ ngày", "Đến ngày", "Gian hàng"],
                      [[r[0], *[float(v) if k in ("ctor", "ctr") else v for k, v in zip(keys, r[1:])], batch.start_date.isoformat(),
                        batch.end_date.isoformat(), batch.shop_name] for r in rows])])
