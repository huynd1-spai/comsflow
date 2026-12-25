"""Production dashboard (slides 8-11). Every figure is computed from the list of source rows that the drill-down and the
export return, so a number, its detail list and its file can never disagree.

Three date axes are never mixed: "order" (a cohort of orders and their balances now), "receipt" (goods that arrived in the
period) and "qc" (inspections approved in the period). On-time delivery has its own cohort: delivery batches due in the
period and already due at the cut-off.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines import production as eng
from ..engines import production_qc as rules
from ..models_production_quality import QcBatch, QcDisposition, Sample
from . import production as svc
from . import production_defects as defects
from . import production_ledger as ledgers
from . import production_orders as ords
from . import production_standards as standards
from .production import bad

BASES = {"order": "Ngày lập lệnh", "receipt": "Ngày nhận hàng", "qc": "Ngày duyệt QC"}
FILTER_KEYS = ("basis", "date_from", "date_to", "supplier", "sku", "color", "size", "status", "order")

# key: (label, unit, explanation of basis and exclusions)
METRICS: dict[str, tuple[str, str, str]] = {
    "ordered": ("Tổng SL đặt", "sp", "Tổng số đặt hiện hành của các dòng lệnh trong cohort (không gồm nháp chưa duyệt, lệnh đã xóa)."),
    "ordered_original": ("Cam kết gốc lúc duyệt", "sp", "Số đặt tại lúc xác nhận sản xuất; lệnh cũ chưa qua cổng duyệt lấy số hiện hành."),
    "released": ("Cam kết đã hủy / đóng thiếu", "sp", "Phần chưa giao đã hủy hoặc được duyệt đóng thiếu."),
    "received_new": ("Thực nhận mới", "sp", "Hàng mới đã xác nhận nhận (gồm giao bù). Hàng sửa nhận lại không cộng thêm; phiếu đảo không tính."),
    "pending_delivery": ("Chờ giao mới", "sp", "Σ max(đặt − nhận mới, 0) theo từng dòng lệnh; bỏ phần đã hủy / đóng."),
    "accepted": ("Đạt QC", "sp", "Lượng đạt duy nhất đã duyệt; tái kiểm chỉ cộng phần đạt thêm."),
    "quality_short": ("Còn thiếu đạt QC", "sp", "Σ max(đặt − đạt QC, 0) theo dòng, đúng số của chi tiết lệnh. Loại phần đã hủy / đóng. Gồm cả dòng "
                      "lệnh cũ chưa từng đưa vào QC (xem \"chưa đánh giá\")."),
    "shortage_unassessed": ("Thiếu đạt QC · chưa đánh giá", "sp", "Một phần của Còn thiếu đạt QC: dòng lệnh cũ chưa từng đưa vào QC. "
                            "Đã nằm trong con số thiếu đạt nhưng không có nghĩa là hàng lỗi."),
    "pending_qc": ("Chờ QC / tái QC", "sp", "Số dư tại thời điểm xem = Chờ kiểm lần đầu + Đã về chờ tái QC (kể cả đang treo vì chưa có chuẩn)."),
    "pending_first_qc": ("Chờ kiểm lần đầu", "sp", "Hàng đã nhận, chưa có lần QC đầu (kể cả đang treo vì chưa có chuẩn)."),
    "awaiting_reqc": ("Đã về, chờ tái QC", "sp", "Hàng sửa xong đã nhận lại, chờ kiểm lại."),
    "qc_blocked": ("QC treo vì chưa có chuẩn", "sp", "Một phần của Chờ kiểm lần đầu: chưa có mẫu chốt hoặc chuẩn ngoại lệ được duyệt."),
    "rework_open": ("Chờ sửa", "sp", "Số dư chờ sửa = Đang ở xưởng + Chờ sửa chưa gửi."),
    "at_workshop": ("Đang ở xưởng", "sp", "Đã gửi sửa, chưa nhận lại."),
    "rework_unsent": ("Chờ sửa, chưa gửi", "sp", "Hàng cần sửa còn ở kho, chưa gửi xưởng."),
    "rejected": ("Loại / hoàn trả", "sp", "Số dư đã phân loại loại hoặc đã hoàn trả."),
    "legacy_unassessed": ("Hàng cũ chưa đánh giá", "sp", "Nhận trước khi có QC theo chuẩn. Không phải đạt, không phải lỗi; ngoài mọi tỷ lệ."),
    "excess": ("Giao dư", "sp", "Σ max(nhận − đặt, 0) theo dòng; không bù trừ giữa các dòng."),
    "accepted_excess": ("Đạt dư", "sp", "Σ max(đạt QC − đặt, 0) theo dòng."),
    "acc_over_received": ("Đạt QC / thực nhận", "%", "SL đạt duy nhất / SL nhận mới (không gồm hàng cũ chưa đánh giá). Không phải tỷ lệ kiểm đạt khi còn hàng chưa kiểm."),
    "fpy": ("Đạt ngay lần đầu (FPY)", "%", "SL đạt ở lần QC đầu / SL thực kiểm lần đầu. Kết quả tái kiểm không vào tử số."),
    "defect_rate": ("Tỷ lệ sản phẩm lỗi", "%", "SL sản phẩm lỗi duy nhất / SL thực kiểm lần đầu."),
    "defect_observations": ("Lượt ghi nhận lỗi", "lượt", "Số lượng × số mã lỗi trên từng dòng phân loại; không phải số sản phẩm lỗi."),
    "open_defects": ("Hàng lỗi còn mở", "sp", "Số chưa giải quyết của các case (chờ sửa, ở xưởng, chờ tái QC, loại chờ quyết định)."),
    "handling_days": ("Thời gian xử lý lỗi TB", "ngày", "Từ mở case đến khi xử lý xong, trên các case đã xong. Case còn mở xem tuổi nợ."),
    "otd_qty": ("OTD theo SL", "%", "SL nhận đúng hạn / SL các đợt giao đã đến hạn, đo theo lịch GỐC (bản đầu tiên xưởng cam kết); "
                "hẹn lại ngày sau không xóa việc trễ."),
    "otd_batch": ("OTD theo đợt", "%", "Số đợt đủ số lượng đúng hạn / số đợt đã đến hạn, đo theo lịch GỐC."),
    "otd_latest_qty": ("OTD theo SL (lịch mới nhất)", "%", "Như OTD theo SL nhưng đo theo lời hẹn mới nhất đã duyệt. Chỉ để tham khảo, "
                       "không thay OTD theo lịch gốc."),
    "otd_latest_batch": ("OTD theo đợt (lịch mới nhất)", "%", "Như OTD theo đợt nhưng đo theo lời hẹn mới nhất đã duyệt."),
    "no_schedule": ("Chưa đủ dữ liệu lịch giao", "sp", "Số đặt của dòng lệnh chưa có lịch giao theo đợt; không tính là trễ hay 0%."),
}
RATIOS = ("acc_over_received", "fpy", "defect_rate", "otd_qty", "otd_batch", "otd_latest_qty", "otd_latest_batch", "handling_days")
NOT_APPLICABLE = {"receipt": ("ordered", "ordered_original", "released", "pending_delivery", "quality_short", "shortage_unassessed", "excess",
                              "accepted_excess"),
                  "qc": ("ordered", "ordered_original", "released", "received_new", "pending_delivery", "quality_short",
                         "shortage_unassessed", "pending_qc", "pending_first_qc", "awaiting_reqc", "qc_blocked", "rework_open", "at_workshop",
                         "rework_unsent", "rejected", "legacy_unassessed", "excess", "accepted_excess", "acc_over_received",
                         "open_defects", "handling_days")}


def clean_filters(f: dict) -> dict:
    out = {k: (f.get(k) or "").strip() for k in FILTER_KEYS}
    out["basis"] = out["basis"] or "order"
    if out["basis"] not in BASES:
        bad("Trục ngày phải là order, receipt hoặc qc.")
    for k in ("date_from", "date_to"):
        if out[k]:
            svc.parse_day(out[k])
    if out["date_from"] and out["date_to"] and out["date_from"] > out["date_to"]:
        bad("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
    out["sku"] = eng.code_of(out["sku"])
    return out


def compute(db: Session, ws: uuid.UUID, filters: dict, cutoff: datetime | None = None) -> dict:
    f = clean_filters(filters)
    cutoff = cutoff or eng.vn_now()
    today = eng.vn_day(cutoff)
    basis = f["basis"]
    ledger = ledgers.load(db, ws)
    orders = standards.decorate(db, ws, [ords.order_dict(o, today) for o in ords.all_orders(db, ws)])
    by_order = {uuid.UUID(o["id"]): o for o in orders}
    rows: dict[str, list[dict]] = {k: [] for k in METRICS}
    excluded: dict[str, dict] = {}

    def exclude(metric: str, qty: int, why: str) -> None:
        if qty:
            slot = excluded.setdefault(metric, {"count": 0, "reasons": {}})
            slot["count"] += qty
            slot["reasons"][why] = slot["reasons"].get(why, 0) + qty

    def in_range(day: str) -> bool:
        return (not f["date_from"] or day >= f["date_from"]) and (not f["date_to"] or day <= f["date_to"])

    def sku_ok(sku: str, color: str, size: str) -> bool:
        return ((not f["sku"] or sku.upper() == f["sku"]) and (not f["color"] or eng.color_key(color) == eng.color_key(f["color"]))
                and (not f["size"] or size == f["size"]))

    def is_order(o: dict | None) -> bool:
        """The ``order`` filter: an order code (any case) or its id."""
        if not f["order"]:
            return True
        return o is not None and (o["code"].lower() == f["order"].lower() or o["id"] == f["order"].lower())

    def party_ok(supplier: str, order: dict | None) -> bool:
        return ((not f["supplier"] or supplier == f["supplier"])
                and (not f["status"] or (order is not None and f["status"] in (order["stage"], order.get("stage_detail"))))
                and is_order(order))

    def row(qty: float, **kw: Any) -> dict:
        base_ = {"supplier": "", "order_id": None, "order_code": "", "sku": "", "color": "", "size": "", "receipt_number": "",
                 "qc_code": "", "case_code": "", "date": "", "note": "", "flag": "", "qty": qty, "base": None}
        return {**base_, **kw}

    def line_row(o: dict, ln: dict, qty: int, **kw: Any) -> dict:
        return row(qty, supplier=o["supplier"], order_id=o["id"], order_code=o["code"], sku=ln["sku"], color=ln["color"],
                   size=ln["size"], date=o["date"], **kw)

    def item_row(s: dict, qty: float, **kw: Any) -> dict:
        return row(qty, supplier=s["supplier"], order_id=str(s["order_id"]) if s["order_id"] else None, order_code=s["order_code"],
                   sku=s["sku"], color=s["color"], size=s["size"], receipt_number=s["receipt_number"],
                   date=s["date"].isoformat(), **kw)

    # ------------------------------------------------ the cohort of physical items for the quality figures
    physical = list(ledger["sources"].values())
    legacy = ledger["legacy"]
    cohort_lines: set[tuple[uuid.UUID, int]] = set()
    if basis == "order":
        for o in orders:
            lines = [ln for ln in o["lines"] if sku_ok(ln["sku"], ln["color"], ln["size"])]
            if not lines or not party_ok(o["supplier"], o) or not in_range(o["date"]):
                continue
            qty_all = sum(ln["qty"] for ln in lines)
            if o["deleted_at"]:
                exclude("ordered", qty_all, "Lệnh đã xóa")
                continue
            if o["stage"] == "Nháp" or (o["status"] == "Nháp" and not o["confirmation"] and not o["totals"]["received"]):
                exclude("ordered", qty_all, "Nháp chưa duyệt (chưa là cam kết)")
                continue
            stopped = o["cancelled"] or o["closure"] is not None
            original = {x["line_id"]: x["qty"] for x in (o["confirmation"] or {}).get("lines", [])}
            for ln in lines:
                oid = uuid.UUID(o["id"])
                cohort_lines.add((oid, ln["id"]))
                q = ln["quality"]
                rows["ordered"].append(line_row(o, ln, ln["qty"]))
                rows["ordered_original"].append(line_row(o, ln, original.get(ln["id"], ln["qty"])))
                short = max(0, ln["qty"] - ln["received"])
                if stopped:
                    if short:
                        rows["released"].append(line_row(o, ln, short, note=o["stage"]))
                elif short:
                    rows["pending_delivery"].append(line_row(o, ln, short))
                if not stopped and q["quality_short"]:
                    # same number as the order detail; a line that never entered QC is kept in the total but flagged
                    flagged = {"flag": "legacy_unassessed", "note": "Chưa đánh giá QC (hàng cũ) — không phải hàng lỗi"} if q["unassessed"] else {}
                    rows["quality_short"].append(line_row(o, ln, q["quality_short"], **flagged))
                    if q["unassessed"]:
                        rows["shortage_unassessed"].append(line_row(o, ln, q["quality_short"], **flagged))
                if ln["received"] > ln["qty"]:
                    rows["excess"].append(line_row(o, ln, ln["received"] - ln["qty"]))
                if q["accepted_excess"]:
                    rows["accepted_excess"].append(line_row(o, ln, q["accepted_excess"]))
        physical = [s for s in physical if (s["order_id"], s["line_id"]) in cohort_lines]
        legacy = [x for x in legacy if (x["order_id"], x["line_id"]) in cohort_lines]
    else:
        def keep(s: dict) -> bool:
            o = by_order.get(s["order_id"]) if s["order_id"] else None
            if not (party_ok(s["supplier"], o) and sku_ok(s["sku"], s["color"], s["size"])):
                return False  # (an order filter drops goods that are not on an order, as well)
            return basis == "qc" or in_range(s["date"].isoformat())
        physical, legacy = [s for s in physical if keep(s)], [x for x in legacy if keep(x)]

    # ------------------------------------------------ quality buckets (balances at the cut-off)
    batches = {b.id: b for b in db.scalars(select(QcBatch).where(QcBatch.workspace_id == ws, QcBatch.state == "approved"))}
    dispositions: dict[uuid.UUID, list[QcDisposition]] = {}
    for d in db.scalars(select(QcDisposition).where(QcDisposition.workspace_id == ws).order_by(QcDisposition.batch_id)):
        dispositions.setdefault(d.source_id, []).append(d)

    def observe(s: dict, d: QcDisposition, b: QcBatch) -> None:
        if d.disposition != "accept":
            rows["defect_observations"].append(item_row(s, d.qty * len(d.defect_codes), qc_code=b.code, units=d.qty,
                                                        codes=list(d.defect_codes), note=", ".join(d.defect_codes)))

    if basis != "qc":
        for s in physical:
            rows["received_new"].append(item_row(s, s["qty"], note="Giao bù" if s["origin"] == "replacement" else ""))
            for metric, qty in (("accepted", s["accepted"]), ("pending_qc", s["pending_first"] + s["reqc"]),
                                ("pending_first_qc", s["pending_first"]), ("awaiting_reqc", s["reqc"]), ("qc_blocked", s["blocked"]),
                                ("rework_open", s["rework_open"]), ("at_workshop", s["workshop"]), ("rework_unsent", s["held"]),
                                ("rejected", s["rejected"])):
                if qty:
                    rows[metric].append(item_row(s, qty))
            rows["acc_over_received"].append(item_row(s, s["accepted"], base=s["qty"]))
            if s["checked_first"]:
                rows["fpy"].append(item_row(s, s["first_accepted"], base=s["checked_first"]))
                rows["defect_rate"].append(item_row(s, s["defective"], base=s["checked_first"]))
            for d in dispositions.get(s["id"], []):
                if d.batch_id in batches and batches[d.batch_id].round == "first":
                    observe(s, d, batches[d.batch_id])
        for x in legacy:
            rows["received_new"].append(item_row(x, x["qty"], note="Hàng cũ, chưa đánh giá QC"))
            rows["legacy_unassessed"].append(item_row(x, x["qty"]))
            exclude("acc_over_received", x["qty"], "Hàng cũ chưa đánh giá (LEGACY_UNASSESSED)")
            exclude("fpy", x["qty"], "Hàng cũ chưa đánh giá (LEGACY_UNASSESSED)")
            exclude("defect_rate", x["qty"], "Hàng cũ chưa đánh giá (LEGACY_UNASSESSED)")
        for s in physical:
            exclude("fpy", s["pending_first"], "Chưa kiểm lần đầu")
            exclude("defect_rate", s["pending_first"], "Chưa kiểm lần đầu")
    else:
        wanted = {s["id"]: s for s in physical}
        in_period = {bid for bid, b in batches.items() if in_range(eng.vn_day(b.approved_at).isoformat())}
        for sid, s in wanted.items():
            checked = first_ok = bad_units = accepted = 0
            for d in dispositions.get(sid, []):
                if d.batch_id not in in_period:
                    continue
                b = batches[d.batch_id]
                accepted += d.qty if d.disposition == "accept" else 0
                if b.round == "first":
                    checked += d.qty
                    first_ok += d.qty if d.disposition == "accept" else 0
                    bad_units += d.qty if d.disposition != "accept" else 0
                    observe(s, d, b)
            if accepted:
                rows["accepted"].append(item_row(s, accepted))
            if checked:
                rows["fpy"].append(item_row(s, first_ok, base=checked))
                rows["defect_rate"].append(item_row(s, bad_units, base=checked))

    # ------------------------------------------------ defect cases of the same physical cohort
    mine = {s["id"] for s in physical}
    for c in defects.case_list(db, ws, {}, ledger):
        case = ledger["cases"][uuid.UUID(c["id"])]["case"]
        if case.source_id not in mine:
            continue
        info = {"supplier": c["supplier"], "order_id": c["order_id"], "order_code": c["order_code"], "sku": c["sku"], "color": c["color"],
                "size": c["size"], "receipt_number": c["receipt_number"], "qc_code": c["qc_code"], "case_code": c["code"],
                "case_id": c["id"], "date": eng.vn_day(case.opened_at).isoformat()}
        if c["open"]:
            rows["open_defects"].append(row(c["open"], **info, note=f"{c['age_days']} ngày" + (" · quá hạn" if c["overdue"] else "")))
        if case.resolved_at is not None and case.parent_case_id is None:
            days = round((case.resolved_at - case.opened_at).total_seconds() / 86400, 2)
            rows["handling_days"].append(row(days, **info, base=1))

    # ------------------------------------------------ on-time delivery: its own cohort (batches due in the period)
    # The headline OTD is measured against the BASELINE (first approved schedule): re-promising a later date does not erase
    # lateness. The same figures against the latest promise are kept beside it as a secondary view.
    progress_latest = standards.batch_progress(db, ws)
    progress_baseline = standards.batch_progress(db, ws, version="baseline")
    scheduled_lines = {(b["order_id"], b["line_id"]) for b in progress_latest if b["kind"] == "original"}
    due: list[dict] = []  # batches of the latest promise that are due and not yet complete (alert)

    def on_time_rows(progress: list[dict], key_qty: str, key_batch: str, version: str) -> list[dict]:
        hits = []
        for b in progress:
            o = by_order.get(b["order_id"])
            if o is None or b["kind"] != "original":
                continue
            ln = next((x for x in o["lines"] if x["id"] == b["line_id"]), None)
            if ln is None or not (sku_ok(ln["sku"], ln["color"], ln["size"]) and party_ok(o["supplier"], o)):
                continue
            if not in_range(eng.vn_day(b["due_at"]).isoformat()):
                continue
            if o["deleted_at"] or o["cancelled"]:
                exclude(key_qty, b["qty"], "Lệnh đã xóa / hủy phần còn lại")
                continue
            qty = b["qty"]
            if o["closure"] is not None and b["due_at"] > datetime.fromisoformat(o["closure"]["at"]):
                qty = b["assigned"]  # the unmet part was released by the approved closing before it fell due
            if not qty:
                continue
            if b["due_at"] > cutoff:
                exclude(key_qty, qty, "Đợt chưa đến hạn")
                continue
            hits.append({**b, "qty": qty})
            info = {"supplier": o["supplier"], "order_id": o["id"], "order_code": o["code"], "sku": ln["sku"], "color": ln["color"],
                    "size": ln["size"], "date": eng.vn_day(b["due_at"]).isoformat(),
                    "note": f"Đợt {b['batch_no']} ({version} {b['baseline']}): hẹn {b['qty']}, đúng hạn {b['on_time']}, đã nhận {b['assigned']}"}
            rows[key_qty].append(row(min(b["on_time"], qty), **info, base=qty))
            rows[key_batch].append(row(1 if b["on_time"] >= qty else 0, **info, base=1))
        return hits

    on_time_rows(progress_baseline, "otd_qty", "otd_batch", "lịch gốc, bản")
    due = on_time_rows(progress_latest, "otd_latest_qty", "otd_latest_batch", "lời hẹn mới nhất, bản")
    for oid, line_id in sorted(cohort_lines, key=str):
        if (oid, line_id) not in scheduled_lines:
            o = by_order[oid]
            ln = next(x for x in o["lines"] if x["id"] == line_id)
            rows["no_schedule"].append(line_row(o, ln, ln["qty"], note="Chưa đủ dữ liệu lịch giao theo đợt"))

    # ------------------------------------------------ values
    metrics = []
    assessed_any = any(s["checked_first"] for s in physical) if basis != "qc" else bool(rows["fpy"] or rows["accepted"])
    for key, (label, unit, text) in METRICS.items():
        data = rows[key]
        numerator = sum(r["qty"] for r in data)
        numerator = round(numerator, 2)
        denominator = sum(r["base"] for r in data) if key in RATIOS else None
        value: float | None = numerator
        note = ""
        if key in NOT_APPLICABLE.get(basis, ()):
            value, note = None, f"Không áp dụng cho trục {BASES[basis].lower()}."
        elif key in RATIOS:
            value = None if not denominator else (numerator / denominator if key == "handling_days" else numerator / denominator * 100)
            if value is None:
                note = "Chưa đủ dữ liệu."
        elif key in ("accepted", "accepted_excess", "defect_observations") and not assessed_any:
            value, note = None, "Chưa kiểm: chưa có kết quả QC được duyệt trong phạm vi."
        metrics.append({"key": key, "label": label, "unit": unit, "value": None if value is None else round(value, 2),
                        "numerator": numerator, "denominator": denominator, "basis": text, "note": note,
                        "date_axis": ("Ngày hẹn giao (lịch mới nhất)" if "latest" in key else "Ngày hẹn giao") if key.startswith("otd")
                        else BASES[basis],
                        "excluded": excluded.get(key, {"count": 0, "reasons": {}}), "rows": len(data)})

    # ------------------------------------------------ breakdowns, workshop ranking, alerts, samples (kept apart)
    codes: dict[str, int] = {}
    for r in rows["defect_observations"]:
        for code in r["codes"]:
            codes[code] = codes.get(code, 0) + r["units"]
    suppliers = []
    case_filter = {"sku": f["sku"], "color": f["color"], "size": f["size"]}
    order_ids = {o["id"] for o in orders if is_order(o)}
    case_in_order = lambda c: not f["order"] or c["order_id"] in order_ids  # noqa: E731
    names = sorted({r["supplier"] for k in ("received_new", "fpy", "otd_qty", "open_defects") for r in rows[k] if r["supplier"]})
    for name in names:
        part = lambda key, field="qty": sum(r[field] for r in rows[key] if r["supplier"] == name)  # noqa: E731
        rework_ages = [c["age_days"] for c in defects.case_list(db, ws, {**case_filter, "supplier": name, "status": "unresolved"}, ledger)
                       if (c["held"] or c["workshop"] or c["reqc"]) and case_in_order(c)]
        due_base, checked = part("otd_qty", "base"), part("fpy", "base")
        suppliers.append({"supplier": name, "otd_pct": round(part("otd_qty") / due_base * 100, 1) if due_base else None,
                          "otd_due_qty": due_base, "fpy_pct": round(part("fpy") / checked * 100, 1) if checked else None,
                          "checked": checked, "open_defects": part("open_defects"),
                          "oldest_rework_days": max(rework_ages) if rework_ages else None})
    case_rows = [c for c in defects.case_list(db, ws, {**case_filter, "supplier": f["supplier"]}, ledger) if case_in_order(c)]
    overdue_batches = [b for b in due if b["assigned"] < b["qty"]]
    unbound = sum(1 for o in orders if is_order(o) and (o["legacy"] or o["confirmation"]) and not o["deleted_at"] and not o["cancelled"] and o["status"] != "Nháp"
                  and any(not ln["standard"] for ln in o["lines"]) and o["totals"]["pending"])
    alerts = []

    def alert(code: str, severity: str, count: int, text: str, link: str) -> None:
        if count:
            alerts.append({"code": code, "severity": severity, "count": count, "message": text, "link": link})

    alert("late_batches", "danger", len(overdue_batches), f"{len(overdue_batches)} đợt giao đã quá hạn còn thiếu hàng.", "/production/history")
    blocked = sum(r["qty"] for r in rows["qc_blocked"])
    alert("qc_blocked", "warning", blocked, f"{blocked} sản phẩm QC đang treo vì chưa có chuẩn được duyệt.", "/production/qc?tab=blocked")
    alert("missing_standard", "warning", unbound, f"{unbound} lệnh còn hàng chờ nhưng chưa gắn mẫu chốt.", "/production/orders")
    late_cases = [c for c in case_rows if c["overdue"]]
    alert("late_cases", "danger", len(late_cases), f"{len(late_cases)} case hàng lỗi quá hạn trả.", "/production/defects?overdue=true")
    counts: dict[str, int] = {}
    for status in db.scalars(select(Sample.status).where(Sample.workspace_id == ws)):
        counts[status] = counts.get(status, 0) + 1
    all_orders = [o for o in orders if not o["deleted_at"]]
    return {"cutoff": cutoff.isoformat(), "basis": basis, "basis_label": BASES[basis], "filters": f, "metrics": metrics, "rows": rows,
            "defect_codes": [{"code": k, "units": v} for k, v in sorted(codes.items(), key=lambda x: (-x[1], x[0]))],
            "suppliers": suppliers, "alerts": alerts, "samples": counts,
            "options": {"suppliers": sorted({o["supplier"] for o in all_orders}),
                        "skus": sorted({ln["sku"] for o in all_orders for ln in o["lines"]}),
                        "colors": sorted({ln["color"] for o in all_orders for ln in o["lines"]}),
                        "sizes": sorted({ln["size"] for o in all_orders for ln in o["lines"]}, key=lambda z: (eng.SIZES.index(z) if z in eng.SIZES else 99, z)),
                        "orders": [{"id": o["id"], "code": o["code"], "supplier": o["supplier"], "stage": o["stage"]}
                                   for o in sorted(all_orders, key=lambda x: x["code"], reverse=True)],
                        "statuses": list(standards.STAGES[:-1])},
            "note": "Số dư (chờ QC, chờ sửa, hàng lỗi mở…) là số tại thời điểm xem; chưa có chiếu lịch sử theo ngày quá khứ."}


def view(result: dict) -> dict:
    return {k: v for k, v in result.items() if k != "rows"}


def drill(result: dict, metric: str) -> dict:
    if metric not in METRICS:
        bad("Chỉ số không hợp lệ.")
    rows = result["rows"][metric]
    meta = next(m for m in result["metrics"] if m["key"] == metric)
    return {"metric": meta, "rows": rows, "total_qty": round(sum(r["qty"] for r in rows), 2),
            "total_base": sum(r["base"] for r in rows) if metric in RATIOS else None, "cutoff": result["cutoff"],
            "filters": result["filters"]}


def export_table(result: dict, metric: str) -> list[list[Any]]:
    """The same rows and totals as the screen, over every matching row (never a page of them)."""
    d = drill(result, metric)
    m = d["metric"]
    ratio = metric in RATIOS
    head = ["Xưởng", "Lệnh", "Mã SP", "Màu", "Size", "Phiếu nhận", "Lô QC", "Case", "Ngày", "Ghi chú",
            "Tử số" if ratio else "Số lượng", *(["Mẫu số"] if ratio else [])]
    table: list[list[Any]] = [head]
    for r in d["rows"]:
        table.append([r["supplier"], r["order_code"], r["sku"], r["color"], r["size"], r["receipt_number"], r["qc_code"], r["case_code"],
                      r["date"], r["note"], r["qty"], *([r["base"]] if ratio else [])])
    table.append(["TỔNG", "", "", "", "", "", "", "", "", "", d["total_qty"], *([d["total_base"]] if ratio else [])])
    f = result["filters"]
    table += [[], ["Chỉ số", m["label"]], ["Giá trị", m["value"] if m["value"] is not None else (m["note"] or "Chưa đủ dữ liệu")],
              ["Cách tính", m["basis"]], ["Trục ngày", m["date_axis"]], ["Dữ liệu tại", result["cutoff"]],
              ["Bộ lọc", "; ".join(f"{k}={v}" for k, v in f.items() if v) or "không"],
              ["Số lượng loại trừ", m["excluded"]["count"],
               "; ".join(f"{k}: {v}" for k, v in m["excluded"]["reasons"].items())]]
    return table
