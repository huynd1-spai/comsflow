"""Reports of the returns module: operational overview (reference KPIs), reconciliation, the per-carrier follow-up
workbook, and the ERP return-rate report.

Return rate: when the manual denominator (orders sold, exact period and channel, ``ret2_denominators``) exists it is V25's ratio
(return orders / denominator, see ``returns_v25_report``); otherwise it stays returned units / units sold in the same period
(``services.inventory.units_sold_by_day_code``) and ``denominator_missing`` is true so the UI can say "chưa nhập mẫu số".
Money values from costs are estimates."""
from __future__ import annotations

import io
import uuid
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import returns as eng
from ..engines import returns_facts as facts
from ..engines.wms import VN_TZ
from ..models_returns import ReturnCase, ReturnClaim, ReturnParcel, ReturnReceipt
from . import inventory as inv
from . import returns as svc
from . import returns_orders
from . import returns_v25_report as v25_report

UNKNOWN = "Chưa rõ"
MAX_EXPORT_ROWS = 50_000


def _cases(db: Session, where: list) -> list[ReturnCase]:
    return list(db.scalars(select(ReturnCase).where(*where).order_by(ReturnCase.return_date, ReturnCase.number)))


def carrier_label(c: ReturnCase) -> str:
    return c.carrier or ("Chưa xác định" if c.parcel_count else "Chưa có mã vận đơn")


# ----------------------------------------------------------------------------- operational overview

def operations(db: Session, ctx: Ctx, filters: dict[str, Any]) -> dict:
    cases = _cases(db, svc.case_conditions(ctx, filters))
    claims = svc.claim_totals(db, [c.id for c in cases])
    today = svc.today_local()
    keys = ("total", "required", "cancelled", "received", "needs_check", "in_transit", "suspected_lost", "lost", "refund_only",
            "not_required", "verify", "claims", "received_full", "received_short", "inspected", "waiting_inspection",
            "goods_problem", "overdue", "refund_missing")
    t: dict[str, Any] = {k: 0 for k in keys}
    money = {"check_value": 0, "problem_value": 0, "compensation": 0, "refund_amount": 0}
    unknown = {"check_value": 0, "problem_value": 0}
    carriers: dict[str, dict] = {}
    states: dict[str, int] = defaultdict(int)
    days: dict[str, int] = defaultdict(int)
    for c in cases:
        cl = claims.get(c.id, {})
        no_return = c.no_physical_return or c.obligation == "not_required"
        check = c.primary_state in facts.NEEDS_CHECK_STATES
        short = c.has_receipt and c.quantity_known and c.received_qty < c.expected_qty
        flags = {
            "total": True, "required": c.obligation == "required" and not no_return, "cancelled": c.source_cancelled,
            "received": c.has_receipt, "needs_check": check, "in_transit": c.primary_state == "in_transit",
            "suspected_lost": c.primary_state == "suspected_lost", "lost": c.primary_state == "lost", "refund_only": c.refund_only,
            "not_required": no_return, "verify": c.primary_state == "verify", "claims": cl.get("open", 0) > 0,
            "received_full": c.received_full, "received_short": short,
            "inspected": c.inspection_status != "pending" and not c.inspection_partial and not c.inspection_stale,
            "waiting_inspection": c.has_receipt and (c.inspection_status == "pending" or c.inspection_partial or c.inspection_stale),
            "goods_problem": c.goods_problem, "overdue": svc.is_overdue(c, today),
            "refund_missing": c.refund_paid and (c.refund_amount or 0) > 0 and not c.has_receipt and not no_return,
        }
        for k, v in flags.items():
            t[k] += bool(v)
        for key, applies in (("check_value", check), ("problem_value", c.goods_problem)):
            if applies:
                if c.goods_value is None:
                    unknown[key] += 1
                else:
                    money[key] += c.goods_value
        money["compensation"] += cl.get("received", 0)
        money["refund_amount"] += c.refund_amount or 0 if c.refund_paid else 0
        row = carriers.setdefault(carrier_label(c), {"carrier": carrier_label(c), "filter": c.carrier, "total": 0, "required": 0,
                                                     "received": 0, "needs_check": 0, "in_transit": 0, "overdue": 0, "claims": 0,
                                                     "check_value": 0})
        row["total"] += 1
        for k in ("required", "received", "needs_check", "in_transit", "overdue", "claims"):
            row[k] += bool(flags[k])
        if check:
            row["check_value"] += c.goods_value or 0
        states[c.primary_state] += 1
        days[c.return_date.isoformat()] += 1
    return {
        "totals": {**t, **money, "unknown_check_value": unknown["check_value"], "unknown_problem_value": unknown["problem_value"],
                   "expected_units": sum(c.expected_qty for c in cases)},
        "carriers": sorted(carriers.values(), key=lambda r: (-r["needs_check"], r["carrier"])),
        "states": [{"state": k, "label": facts.PRIMARY_STATE_LABEL[k], "count": states.get(k, 0)} for k in facts.PRIMARY_STATE_LABEL],
        "days": [{"date": d, "total": n} for d, n in sorted(days.items())],
        "waiting_receipts": db.scalar(select(func.count()).select_from(ReturnReceipt).where(
            ReturnReceipt.workspace_id == ctx.workspace_id, ReturnReceipt.active,
            ReturnReceipt.match_state.in_(("unmatched", "ambiguous")))) or 0,
    }


# ----------------------------------------------------------------------------- per-carrier follow-up workbook

COLUMNS = ("STT", "Mã đơn hàng", "Mã vận đơn", "Đơn vị vận chuyển", "Ngày tạo đơn", "Ngày hủy / Ngày phát sinh hoàn", "Lý do hoàn",
           "Trạng thái đơn trên sàn", "Tên sản phẩm", "SKU", "Số lượng", "Giá trị đơn hàng", "Trạng thái nhận kho",
           "Nhân viên giao hoàn về kho", "Ngày bàn giao hàng về kho", "Tình trạng tra soát", "Kết quả xác minh của ĐVVC", "Ghi chú")


def _text_day(v: datetime | date | None) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.astimezone(VN_TZ).strftime("%d/%m/%Y %H:%M")
    return v.strftime("%d/%m/%Y")


def export_needs_check(db: Session, ctx: Ctx, filters: dict[str, Any]) -> bytes:
    """Exactly the "not received, needs checking" set, one sheet per carrier, codes kept as text, no customer data.
    The last five columns (yellow) are for the carrier to answer."""
    cases = _cases(db, svc.case_conditions(ctx, {**filters, "state": "needs_check", "include_inactive": False}))
    if not cases:
        svc.fail("Không có đơn chưa nhận cần kiểm tra trong bộ lọc; không tạo file trống.")
    groups: dict[str, list[ReturnCase]] = defaultdict(list)
    for c in cases:
        groups[carrier_label(c)].append(c)
    if sum(max(1, len([i for i in c.items if i.active])) for c in cases) > MAX_EXPORT_ROWS:
        svc.fail(f"Báo cáo tối đa {MAX_EXPORT_ROWS:,} dòng sản phẩm. Thu hẹp ngày hoặc đơn vị vận chuyển.")
    book = Workbook()
    book.remove(book.active)
    used: set[str] = set()
    priced: set[tuple[str, str, str]] = set()
    stamp = _text_day(svc.now())
    span = f"{filters.get('date_from') or 'Từ đầu'} → {filters.get('date_to') or 'Hiện tại'}"
    for carrier, records in sorted(groups.items()):
        base = "".join(ch for ch in carrier if ch not in '\\/?*[]:').strip()[:27] or UNKNOWN
        name, n = base, 1
        while name.lower() in used:
            n += 1
            name = f"{base[:25]} {n}"
        used.add(name.lower())
        sheet = book.create_sheet(name)
        head = ["COMS-FLOW – DANH SÁCH CHƯA NHẬN CẦN KIỂM TRA", f"Đơn vị vận chuyển: {carrier}", f"Thời điểm đối soát: {stamp} (giờ Việt Nam)",
                f"Tổng hồ sơ của hãng: {len(records)} · Tổng toàn báo cáo: {len(cases)} · Phạm vi ngày: {span}",
                "Các cột vàng dành cho đơn vị vận chuyển phản hồi. Giá trị đơn chỉ ghi một lần dù có nhiều SKU."]
        for i, text in enumerate(head, start=1):
            sheet.cell(i, 1, text).font = Font(bold=i == 1, size=14 if i == 1 else 11)
            sheet.merge_cells(start_row=i, start_column=1, end_row=i, end_column=len(COLUMNS))
        for col, title in enumerate(COLUMNS, start=1):
            cell = sheet.cell(6, col, title)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="285A8D")
            sheet.column_dimensions[cell.column_letter].width = 7 if col == 1 else min(40, max(16, len(title) + 2))
        row_no, index = 7, 0
        for c in records:
            lines = [i for i in c.items if i.active] or [None]
            for item in lines:
                index += 1
                order_key = (c.order_channel, c.shop, c.order_number)
                amount = None
                if c.order_amount is not None and order_key not in priced:
                    amount = c.order_amount
                    priced.add(order_key)
                state = {"suspected_lost": "Nghi thất lạc – cần xác minh", "lost": "Đã xác nhận mất"}.get(c.primary_state, "Chưa nhận – cần kiểm tra")
                values = [index, c.order_number, ", ".join(p.tracking_code for p in c.parcels if p.active), carrier_label(c),
                          _text_day(c.ordered_at), _text_day(c.cancelled_at or c.return_date), c.reason_text,
                          " / ".join(x for x in (c.platform_status, c.platform_substatus) if x), item.name if item else "",
                          (item.seller_sku or item.sku_id or item.product_code) if item else "", item.qty_expected if item else "",
                          amount, state, "", "", eng.VERIFICATION.get(c.verification_status, c.verification_status),
                          c.verification_result, ""]
                for col, value in enumerate(values, start=1):
                    cell = sheet.cell(row_no, col, value)
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    if isinstance(value, str):
                        cell.data_type = "s"  # codes and free text stay text: never a number, never a formula
                    if col in (2, 3, 10):
                        cell.number_format = "@"
                    if col >= 14:
                        cell.fill = PatternFill("solid", fgColor="FFF3CD")
                row_no += 1
        sheet.freeze_panes = "A7"
        sheet.auto_filter.ref = f"A6:R{row_no - 1}"
    audit(db, ctx, "returns.export_needs_check", "return_case", "", {"cases": len(cases), "carriers": len(groups)})
    db.commit()
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ----------------------------------------------------------------------------- ERP return-rate report

def cases_in_period(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> list[ReturnCase]:
    return _cases(db, [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive,
                       ReturnCase.return_date >= date.fromisoformat(d_from), ReturnCase.return_date <= date.fromisoformat(d_to)])


def _rate_row(name: str, units: int, sold: int | None, **extra) -> dict:
    return {"name": name, "returned_units": units, "units_sold": sold, "return_rate": eng.pct(units, sold) if sold else None, **extra}


def _v25_rate(db: Session, ws: uuid.UUID, d_from: str, d_to: str, channel: str, sales_rate: float | None) -> dict:
    """The rate to show: V25's (orders / denominator) when a matching denominator exists, else the sales-based one (kept, flagged)."""
    v = v25_report.ratio_for_overview(db, ws, d_from, d_to, channel)
    use = v["return_rate"] is not None
    # same scale as the sales-based figure: a fraction (0.034 = 3.4 %)
    return {"return_rate": round(v["return_rate"] / 100, 4) if use else sales_rate, "return_rate_basis": "denominator" if use else "sales",
            "return_rate_sales_based": sales_rate, "denominator_missing": bool(v["denominator_missing"]),
            "denominator_invalid": bool(not v["denominator_missing"] and not use), "denominator_orders": v["denominator"],
            "return_orders": v["return_orders"]}


def overview(db: Session, ws: uuid.UUID, d_from: str, d_to: str) -> dict:
    svc.ensure_defaults(db, ws)
    reasons = svc.reasons_map(db, ws)
    all_cases = cases_in_period(db, ws, d_from, d_to)
    # refund-only / rejected requests send no goods back: they are not returned units
    cases = [c for c in all_cases if c.has_receipt or not (c.no_physical_return or c.obligation == "not_required")]
    claim_rows: dict[uuid.UUID, list[ReturnClaim]] = defaultdict(list)
    ids = [c.id for c in all_cases]
    if ids:
        for cl in db.scalars(select(ReturnClaim).where(ReturnClaim.case_id.in_(ids))):
            claim_rows[cl.case_id].append(cl)
    sold_day = inv.units_sold_by_day_code(db, ws, d_from, d_to)
    fam = svc.sku_family_map(db, ws)
    sold_total = 0
    sold_ch: dict[str, int] = defaultdict(int)
    sold_code: dict[str, int] = defaultdict(int)
    sold_week: dict[str, int] = defaultdict(int)
    for (day, code), by in sold_day.items():
        n = sum(by.values())
        sold_total += n
        sold_code[code] += n
        sold_week[eng.week_start(day)] += n
        for ch, q in by.items():
            sold_ch[ch] += q
    cost_cache: dict[tuple[str, str], int | None] = {}

    def cost(code: str, var: str) -> int | None:
        if (code, var) not in cost_cache:
            cost_cache[(code, var)] = svc.unit_cost(db, ws, code, var, fam)
        return cost_cache[(code, var)]

    tot = {k: 0 for k in ("units", "good", "damaged", "missing", "restocked", "physical", "value_lost", "value_recovered",
                          "unknown_cost", "claim_open", "claim_paid", "claims")}
    ch_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0})
    code_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "lines": 0, "lost": 0, "restocked": 0})
    reason_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0, "side": None})
    group_u: dict[str, int] = defaultdict(int)
    carrier_u: dict[str, dict] = defaultdict(lambda: {"units": 0, "cases": 0, "lost": 0, "claims": 0})
    week_u: dict[str, int] = defaultdict(int)
    cond_u: dict[str, int] = defaultdict(int)
    for c in all_cases:
        for cl in claim_rows.get(c.id, []):
            tot["claims"] += 1
            if cl.status in eng.OPEN_CLAIMS:
                tot["claim_open"] += cl.requested or 0
            if cl.received_on:
                tot["claim_paid"] += cl.received or 0
    for c in cases:
        items = [i for i in c.items if i.active]
        units = sum(i.qty_expected or (i.qty_received or 0) for i in items)
        tot["units"] += units
        chn = c.order_channel or "khac"
        ch_u[chn]["units"] += units
        ch_u[chn]["cases"] += 1
        r = reasons.get(c.reason_id) if c.reason_id else None
        rn = r["label"] if r else (c.reason_text or UNKNOWN)
        reason_u[rn]["units"] += units
        reason_u[rn]["cases"] += 1
        reason_u[rn]["side"] = r["side"] if r else None
        group_u[facts.REASON_GROUPS.get(c.reason_group, UNKNOWN)] += 1
        cn = carrier_label(c)
        carrier_u[cn]["units"] += units
        carrier_u[cn]["cases"] += 1
        carrier_u[cn]["claims"] += bool(claim_rows.get(c.id))
        week_u[eng.week_start(c.return_date.isoformat())] += units
        inspected = c.inspection_status != "pending" and not c.inspection_partial
        for i in items:
            family = eng.code_family(i.product_code, fam)
            u = i.qty_expected or (i.qty_received or 0)
            code_u[family]["units"] += u
            code_u[family]["lines"] += 1
            if inspected:
                if i.condition_code:
                    cond_u[eng.CONDITION_LABEL.get(i.condition_code, i.condition_code)] += i.qty_received or 0
                lost = i.qty_damaged + i.qty_missing
                for k, v in (("good", i.qty_good), ("damaged", i.qty_damaged), ("missing", i.qty_missing),
                             ("physical", i.qty_received or 0), ("restocked", i.restocked_qty)):
                    tot[k] += v
                code_u[family]["lost"] += lost
                code_u[family]["restocked"] += i.restocked_qty
                carrier_u[cn]["lost"] += lost
                if lost or i.restocked_qty:
                    value = cost(i.product_code, i.variation)
                    if value is None:
                        tot["unknown_cost"] += 1
                    else:
                        tot["value_lost"] += lost * value
                        tot["value_recovered"] += i.restocked_qty * value
    by_channel = sorted((_rate_row(k, v["units"], sold_ch.get(k) if k != "khac" else None, cases=v["cases"]) for k, v in ch_u.items()),
                        key=lambda r: -r["returned_units"])
    for row in by_channel:
        row.update(_v25_rate(db, ws, d_from, d_to, row["name"], row["return_rate"]) if row["name"] != "khac" else
                   {"return_rate_basis": "sales", "return_rate_sales_based": row["return_rate"], "denominator_missing": True,
                    "denominator_invalid": False, "denominator_orders": None, "return_orders": None})
    by_product = sorted((_rate_row(k, v["units"], sold_code.get(k), lines=v["lines"], lost_units=v["lost"], restocked_units=v["restocked"])
                         for k, v in code_u.items()), key=lambda r: -r["returned_units"])[:100]
    by_reason = sorted(({"name": k, "side": v["side"], "returned_units": v["units"], "cases": v["cases"],
                         "share": eng.pct(v["units"], tot["units"]), "return_rate": eng.pct(v["units"], sold_total)} for k, v in reason_u.items()),
                       key=lambda r: -r["returned_units"])
    by_carrier = sorted(({"name": k, "returned_units": v["units"], "cases": v["cases"], "lost_units": v["lost"], "claims": v["claims"],
                          "share": eng.pct(v["units"], tot["units"])} for k, v in carrier_u.items()), key=lambda r: -r["returned_units"])
    weeks = sorted(set(week_u) | set(sold_week))
    return {
        "from": d_from, "to": d_to,
        "totals": {
            "cases": len(cases), "excluded_no_goods": len(all_cases) - len(cases), "returned_units": tot["units"], "units_sold": sold_total,
            **_v25_rate(db, ws, d_from, d_to, "all", eng.pct(tot["units"], sold_total)), "inspected_physical_units": tot["physical"], "good_units": tot["good"],
            "damaged_units": tot["damaged"], "missing_units": tot["missing"], "restocked_units": tot["restocked"],
            "recovery_rate": eng.pct(tot["restocked"], tot["physical"]), "value_lost_estimate": int(tot["value_lost"]),
            "value_recovered_estimate": int(tot["value_recovered"]), "claim_paid": int(tot["claim_paid"]),
            "net_value_lost_estimate": int(tot["value_lost"] - tot["claim_paid"]), "claim_open_value": int(tot["claim_open"]),
            "claims": tot["claims"], "lines_without_cost": tot["unknown_cost"],
        },
        "by_channel": by_channel, "by_product": by_product, "by_reason": by_reason, "by_carrier": by_carrier,
        "by_reason_group": sorted(({"name": k, "cases": v} for k, v in group_u.items()), key=lambda r: -r["cases"]),
        "by_week": [{"week": w, "returned_units": week_u.get(w, 0), "units_sold": sold_week.get(w, 0),
                     "return_rate": eng.pct(week_u.get(w, 0), sold_week.get(w, 0))} for w in weeks],
        "by_condition": sorted(({"name": k, "units": v} for k, v in cond_u.items()), key=lambda r: -r["units"]),
        "notes": [
            "Tỷ lệ hoàn: khi đã nhập mẫu số (tổng đơn bán đúng kỳ và kênh) thì = số đơn có yêu cầu hoàn ÷ mẫu số (cách của app V25); "
            "chưa nhập mẫu số thì giữ cách cũ (tạm tính) = số lượng hoàn ÷ số lượng bán cùng kỳ và báo denominator_missing = true.",
            "Hồ sơ không cần trả hàng (chỉ hoàn tiền, bị từ chối) không tính vào số lượng hoàn.",
            "Giá trị thiệt hại và thu hồi là ước tính theo giá vốn hiện hành trong Tài chính; "
            f"{tot['unknown_cost']} dòng chưa có giá vốn không được tính.",
            "Dữ liệu lấy từ file đã nhập, hồ sơ tạo tay và kiện đã quét; chưa có kết nối API sàn / đơn vị vận chuyển.",
        ],
    }


# ----------------------------------------------------------------------------- reconcile

def reconcile(db: Session, ctx: Ctx, d_from: str, d_to: str, include_cancelled_orders: bool = False) -> dict:
    """Primary view: cases that should have arrived and have not, plus the warehouse ledger waiting for a source.
    Extra: returned orders of the Orders module without any case, and quantity differences after inspection."""
    ws = ctx.workspace_id
    svc.ensure_defaults(db, ws)
    today = svc.today_local()
    cases = cases_in_period(db, ws, d_from, d_to)
    required = [c for c in cases if c.obligation == "required" and not c.no_physical_return]
    arrived = [c for c in required if c.has_receipt]
    mismatch = [c for c in cases if c.inspection_status != "pending" and not c.inspection_partial and c.received_qty != c.expected_qty]
    # the follow-up list is not limited to the period: old open parcels must stay visible
    check = _cases(db, [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive, ReturnCase.primary_state.in_(facts.NEEDS_CHECK_STATES)])
    refs = returns_orders.expected_order_refs(db, ws, d_from, d_to, include_cancelled_orders)
    numbers = set(db.scalars(select(ReturnCase.order_number).where(ReturnCase.workspace_id == ws, ReturnCase.order_number != "",
                                                                   ~ReturnCase.source_inactive)))
    without = [r for r in refs if r["order_number"] not in numbers]
    waiting = db.scalar(select(func.count()).select_from(ReturnReceipt).where(
        ReturnReceipt.workspace_id == ws, ReturnReceipt.active, ReturnReceipt.match_state.in_(("unmatched", "ambiguous")))) or 0
    shared = db.execute(select(ReturnParcel.tracking_code, func.count(func.distinct(ReturnParcel.case_id))).join(
        ReturnCase, ReturnCase.id == ReturnParcel.case_id).where(ReturnParcel.workspace_id == ws, ReturnParcel.active, ~ReturnCase.source_inactive)
        .group_by(ReturnParcel.tracking_code).having(func.count(func.distinct(ReturnParcel.case_id)) > 1).limit(200)).all()
    open_unreceived = _cases(db, [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive, svc.state_condition("unreceived")])
    waiting_check = _cases(db, [ReturnCase.workspace_id == ws, ~ReturnCase.source_inactive, svc.state_condition("waiting_inspection")])
    return {
        "from": d_from, "to": d_to,
        "summary": {
            "required_cases": len(required), "received_cases": len(arrived), "receive_rate": eng.pct(len(arrived), len(required)),
            "needs_check": len(check), "overdue": sum(svc.is_overdue(c, today) for c in open_unreceived),
            "waiting_receipts": waiting, "shared_codes": len(shared), "mismatch_cases": len(mismatch),
            "short_units": sum(max(0, c.expected_qty - c.received_qty) for c in mismatch),
            "excess_units": sum(max(0, c.received_qty - c.expected_qty) for c in mismatch), "orders_without_case": len(without),
        },
        "mismatch": svc.briefs(db, ws, mismatch[:300]), "orders_without_case": without[:300],
        "shared_codes": [{"tracking_code": c, "cases": n} for c, n in shared],
        "ageing_expected": eng.ageing_buckets(eng.days_between(c.return_date, today) for c in open_unreceived),
        "ageing_uninspected": eng.ageing_buckets(eng.days_between(c.received_at.astimezone(VN_TZ), today) for c in waiting_check if c.received_at),
        "notes": ["Chưa nhận – Cần kiểm tra: hồ sơ cần hàng về mà chưa có bằng chứng nhận (gồm nghi thất lạc, đã xác nhận mất); không giới hạn theo kỳ.",
                  "Quá hạn chỉ tính theo “Ngày dự kiến hàng về” do quản lý nhập.",
                  "Chênh lệch số lượng = thực nhận trừ số cần nhận, chỉ tính hồ sơ đã kiểm xong."],
    }
