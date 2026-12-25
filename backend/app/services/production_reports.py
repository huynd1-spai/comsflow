"""Production reports and CSV / XLSX exports (the KPI dashboard lives in production_dashboard.py)."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..engines import production_reports as reports
from ..engines import production_sales as sales
from . import production as svc
from . import production_defects as defects
from . import production_imports as imports
from . import production_incoming as incoming
from . import production_orders as ords
from . import production_standards as standards


def share_report(db: Session, ws: uuid.UUID, filters: dict) -> dict:
    _check_range(filters)
    orders = ords.order_rows(db, ws)
    result = reports.production_report(orders, filters, eng.vn_today().isoformat())
    live = [o for o in orders if not o["deleted"] and not o["cancelled"]]
    result["options"] = {"suppliers": sorted({o["supplier"] for o in live}), "skus": sorted({i["sku"] for o in live for i in o["items"]}),
                         "orders": [{"id": o["id"], "code": o["code"]} for o in live]}
    return result


def pending_report(db: Session, ws: uuid.UUID, filters: dict) -> dict:
    _check_range(filters)
    return reports.pending_production(ords.order_rows(db, ws), filters, eng.vn_today().isoformat())


def _check_range(f: dict) -> None:
    a, b = f.get("date_from"), f.get("date_to")
    for d in (a, b):
        if d:
            svc.parse_day(d)
    if a and b and a > b:
        svc.bad("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")


# ---------------------------------------------------------------- exports

def _decorated(db: Session, ws: uuid.UUID) -> list[tuple[dict, Any]]:
    orders = ords.all_orders(db, ws)
    return list(zip(standards.decorate(db, ws, [ords.order_dict(o) for o in orders]), orders))


def _order_lines_rows(db: Session, ws: uuid.UUID, deleted: bool, search: str, delivery: str, order_id: str,
                      status: str = "", supplier: str = "") -> list[list[Any]]:
    head = ["Mã lệnh", "Ngày lệnh", "Xưởng", "Hẹn giao", "Mã SP", "Màu"]
    chosen = []
    needle = eng.searchable(search)
    for d, o in _decorated(db, ws):
        if order_id:
            if d["id"] != order_id:
                continue
        elif bool(o.deleted_at) != deleted:
            continue
        text = eng.searchable(" ".join([d["code"], d["supplier"], d["requested_by"], d["deleted_reason"],
                                        *[f"{x['sku']} {x['color']}" for x in d["lines"]]]))
        t = d["totals"]
        if needle and needle not in text:
            continue
        if delivery == "pending" and not t["pending"] or delivery == "done" and (d["cancelled"] or t["pending"]) \
                or delivery == "cancelled" and not d["cancelled"]:
            continue
        if status and d["status"] != status or supplier and d["supplier"] != supplier:
            continue
        chosen.append(d)
    if order_id:  # one order: the factory document, colour x size matrix
        if not chosen:
            raise HTTPException(404, "Không tìm thấy lệnh.")
        rows = [[*head, *eng.SIZES, "Tổng", "Ưu tiên", "Người đặt", "Trạng thái", "Ghi chú", "Đã nhận", "Còn chờ", "Giao dư",
                 "Tiến độ (%)", "Loại hàng", "Chuẩn mẫu"]]
        for d in chosen:
            groups: dict[tuple, list[dict]] = {}
            for x in d["lines"]:
                groups.setdefault((x["sku"], x["color"]), []).append(x)
            for (sku, color), items in groups.items():
                placed = sum(x["qty"] for x in items)
                got = sum(x["received"] for x in items)
                rows.append([d["code"], d["date"], d["supplier"], d["delivery"], sku, color,
                             *[sum(x["qty"] for x in items if x["size"] == s) for s in eng.SIZES], placed,
                             eng.highest_priority(x["priority"] for x in items), d["requested_by"], d["totals"]["delivery_status"],
                             d["notes"], got, 0 if d["cancelled"] or d["closure"] else sum(max(0, x["qty"] - x["received"]) for x in items),
                             sum(max(0, x["received"] - x["qty"]) for x in items), round(got / placed * 100, 1),
                             " / ".join(dict.fromkeys(x["goods_type"] or "Chưa chọn" for x in items)),
                             " / ".join(dict.fromkeys(_standard_label(x) for x in items))])
        return rows
    rows = [[*head, "Size", "SL đặt", "Đã nhận", "Còn chờ", "Giao dư", "Ưu tiên", "Người đặt", "Trạng thái", "Ghi chú", "Loại hàng",
             "Chuẩn mẫu"]]
    for d in chosen:
        for x in d["lines"]:
            rows.append([d["code"], d["date"], d["supplier"], d["delivery"], x["sku"], x["color"], x["size"], x["qty"], x["received"],
                         0 if d["cancelled"] or d["closure"] else max(0, x["qty"] - x["received"]), max(0, x["received"] - x["qty"]),
                         x["priority"], d["requested_by"], d["totals"]["delivery_status"], d["notes"], x["goods_type"] or "Chưa chọn",
                         _standard_label(x)])
    return rows


def _standard_label(line: dict) -> str:
    s = line.get("standard")
    return "Chưa gắn" if not s else s["label"] + ("" if s["approved"] else " (chưa duyệt)")


def export_rows(db: Session, ws: uuid.UUID, kind: str, f: dict) -> list[list[Any]]:
    day = lambda k: svc.parse_day(f.get(k))  # noqa: E731
    if kind == "defects":  # the same filters and the same open balances as the defect list
        head = ["Case", "Case cha", "Xưởng", "Lệnh", "Phiếu nhận", "Mã SP", "Màu", "Size", "Chuẩn mẫu", "Lô QC", "Mã lỗi", "Mức độ",
                "SL đầu", "SL còn mở", "Chờ xử lý", "Ở xưởng", "Chờ tái QC", "Loại chờ quyết định", "Đạt lại", "Đã loại / hoàn trả",
                "Phương án", "Vị trí", "Người xử lý", "Hạn", "Quá hạn", "Trạng thái", "Tuổi (ngày)"]
        found = defects.case_list(db, ws, f)
        body = [[r["code"], r["parent"], r["supplier"], r["order_code"], r["receipt_number"], r["sku"], r["color"], r["size"],
                 r["standard"], r["qc_code"], ", ".join(r["defect_codes"]), r["severity"], r["initial"], r["open"], r["held"],
                 r["workshop"], r["reqc"], r["rejected_pending"], r["accepted"], r["rejected"], r["plan_label"], r["location"],
                 r["assignee"], r["due_date"], "Có" if r["overdue"] else "Không", r["status"], r["age_days"]] for r in found]
        total = ["TỔNG", *[""] * 12, sum(r["open"] for r in found), *[""] * 13]
        return [head, *body, total]
    if kind in ("orders", "archived"):
        return _order_lines_rows(db, ws, kind == "archived", f.get("search") or "", f.get("delivery") or "", f.get("order_id") or "",
                                 f.get("status") or "", f.get("supplier") or "")
    if kind == "skus":  # same header as the planner import file
        return [sales.PLANNER_COLUMNS] + [[v.product_code, v.color, v.size, v.day1, v.day2, v.stock, v.inbound, v.health,
                                           "1" if v.abnormal else "0", v.manual_rate, v.pilot_qty] for v in svc.list_variants(db, ws)]
    if kind == "sales":
        data = imports.sales_variants(db, ws, day("date_from"), day("date_to"))
        words = eng.searchable(f.get("search") or "")
        return [["Mã SP", "Màu", "Size", "Số lượng kỳ xem", "Bán 2 ngày", "TB/ngày 2 ngày", "TB/ngày 7 ngày", "Tín hiệu bán"]] + [
            [r["sku"], r["color"], r["size"], r["qty"], r["q2"], r["r2"], round(r["r7"], 2), r["signal"]] for r in data["variants"]
            if r["qty"] > 0 and (not f.get("sku") or r["sku"] == eng.code_of(f["sku"]))
            and words in eng.searchable(" ".join([r["sku"], r["color"], r["size"]]))]
    if kind == "reconciliation":
        rows, _ = imports.issue_rows(db, ws, day("date_from"), day("date_to"), None)
        return [["Ngày", "Mã SP", "Màu / phân loại", "Size", "Số lượng", "Nhóm đối soát", "Lý do"]] + [
            [r["date"], r["sku"], r["variation"], r["size"], r["qty"], r["kind"], r["reason"]] for r in rows
            if not f.get("bucket") or r["kind"] == f["bucket"]]
    if kind == "production-report":
        rep = share_report(db, ws, f)
        by_sku = {p["sku"]: p for p in rep["products"]}
        out = [["Mã SP", "Màu", "Size", "Mã lệnh", "Ngày lập (VN)", "Xưởng", "Hẹn giao", "Trạng thái nội bộ", "Đã đặt", "Đã nhận",
                "Còn chờ", "Tỷ trọng mã trong lệnh (%)", "Tỷ trọng mã trong báo cáo (%)", "Cơ sở tỷ trọng", "Quá hạn"]]
        for x in rep["lines"]:
            p = by_sku[x["sku"]]
            source = next(s for s in p["sources"] if s["id"] == x["order_id"])
            out.append([x["sku"], x["color"], x["size"], x["code"], x["date"], x["supplier"], x["delivery"], x["status"], x["placed"],
                        x["received"], x["pending"], source["share_in_order"], p["share"],
                        "Còn chờ" if rep["basis"] == "pending" else "Đã đặt", "Có" if x["overdue"] else "Không"])
        return out
    if kind == "pending-production":
        rep = pending_report(db, ws, f)
        return [["Mã SP", "Màu", *eng.SIZES, "Tổng còn chờ", "Số lệnh liên quan", "Hẹn sớm nhất", "Có quá hạn", "Lệnh liên quan"]] + [
            [r["sku"], r["color"], *[r["quantities"][s] for s in eng.SIZES], r["pending"], len(r["sources"]), r["due"],
             "Có" if r["overdue"] else "Không", ", ".join(s["code"] for s in r["sources"])] for r in rep["rows"]]
    if kind == "receiving":
        rep = incoming.report(db, ws, f)
        return [["Ngày nhận", "Phân loại", "Mã", "Màu", "Size", "Số lượng", "Nhà xưởng", "Lệnh", "Bao", "Người ghi nhận", "Ghi chú",
                 "Lý do chưa đối chiếu"]] + [
            [r["date"], "Đã đối chiếu lệnh" if r["classification"] == "matched" else "Chưa đối chiếu lệnh", r["sku"], r["color"],
             r["size"], r["qty"], r["supplier"], r["code"], r["bag"], r["actor"], r["note"], r["reason"]] for r in rep["all_entries"]]
    raise HTTPException(404, "Loại báo cáo không hợp lệ.")


def _safe(v: Any) -> Any:
    """Neutralise spreadsheet formulas coming from user text (CSV / XLSX injection)."""
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    s = str(v)
    return "'" + s if s.lstrip()[:1] in ("=", "+", "-", "@") or s[:1] in ("\t", "\r") else s


def to_csv(rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    for row in rows:
        w.writerow([_safe(v) for v in row])
    return ("﻿" + buf.getvalue()).encode()


def to_xlsx(rows: list[list[Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    wb = Workbook()
    ws = wb.active
    ws.title = "COMS-FLOW"
    for row in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", x) if isinstance(x, str) else x for x in (_safe(v) for v in row)])
    ws.freeze_panes = "A2"
    for column in ws.columns:
        ws.column_dimensions[column[0].column_letter].width = 20
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def today_stamp() -> str:
    return date.today().isoformat()
