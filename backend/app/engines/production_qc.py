"""QC, defect-case and delivery-schedule rules (pure functions, no DB).

Conservation (slide 30), per physical source: received = accepted + waiting for QC / re-QC + open rework + rejected/returned.
Re-inspection moves units between buckets; it never adds a received unit.
"""
from __future__ import annotations

from datetime import datetime, time
from typing import Any, Iterable

from .production import VN_TZ, valid_reason
from .production_samples import applies, decimal_or_none, dec_text

DISPOSITIONS = {"accept": "Đạt", "rework": "Cần sửa", "reject": "Loại / hỏng"}
CHECK_ANSWERS = ("ok", "fail", "na")
PLANS = {"REPAIR": "Sửa tại xưởng / sửa nội bộ", "RETURN": "Hoàn trả xưởng", "SCRAP": "Loại / hỏng"}
OPEN_BUCKETS = ("held", "workshop", "reqc", "rejected_pending")
BUCKETS = (*OPEN_BUCKETS, "accepted", "rejected", "split")
BUCKET_LABEL = {"held": "Chờ sửa / chờ xử lý", "workshop": "Đang ở xưởng", "reqc": "Chờ tái QC",
                "rejected_pending": "Loại, chờ quyết định", "accepted": "Đạt lại", "rejected": "Đã loại / hoàn trả",
                "split": "Đã tách sang case con"}
CASE_STATUSES = ("OPEN", "PLAN_APPROVED", "IN_ACTION", "AWAIT_REQC", "RESOLVED", "CLOSED")
MAX_SAMPLE_NO = 100_000


# ---------------------------------------------------------------- measurements & one inspection batch

def measurement_spec(standard: dict, code: str) -> dict | None:
    return next((m for m in standard.get("measurements", []) if m["code"] == str(code).strip().upper()), None)


def evaluate(spec: dict, size: str, value: Any) -> dict:
    """Compare one measured value with the locked bounds (inclusive)."""
    table = spec["sizes"][size]
    v, lo, hi = decimal_or_none(value), decimal_or_none(table["lower"]), decimal_or_none(table["upper"])
    return {"value": dec_text(v), "lower": table["lower"], "upper": table["upper"], "unit": spec["unit"], "passed": lo <= v <= hi}


def validate_batch(standard: dict, sku: dict, sources: dict[str, int], content: dict, files: dict[str, str], defect_codes: set[str],
                   final: bool) -> tuple[list[str], dict]:
    """``sku`` {color, size}; ``sources`` {source id: units it still offers}; ``files`` {file id of this batch: kind}.

    Drafts are checked for things that are wrong; ``final`` (submit / approve) also for things that are missing.
    """
    errs: list[str] = []
    lines = content.get("lines") or []
    totals = {"checked": 0, "accept": 0, "rework": 0, "reject": 0}
    seen: set[str] = set()
    for line in lines:
        sid = line.get("source_id")
        if sid not in sources:
            errs.append("Có nguồn hàng không thuộc lô QC này.")
            continue
        if sid in seen:
            errs.append("Một nguồn hàng chỉ được ghi một dòng trong lô QC.")
        seen.add(sid)
        checked, parts = line.get("checked_qty") or 0, 0
        for d in line.get("dispositions") or []:
            kind, qty = d.get("disposition"), d.get("qty") or 0
            if kind not in DISPOSITIONS or not isinstance(qty, int) or qty < 0:
                errs.append("Phân loại chỉ gồm đạt / cần sửa / loại với số lượng nguyên không âm.")
                continue
            codes = d.get("defect_codes") or []
            if len(codes) != len(set(codes)) or any(c not in defect_codes for c in codes):
                errs.append("Mã lỗi không có trong danh mục tiêu chí QC hoặc bị lặp trên cùng một dòng.")
            if kind == "accept" and codes:
                errs.append("Dòng đạt không gắn mã lỗi.")
            if final and kind != "accept" and qty and not codes:
                errs.append(f"Dòng {DISPOSITIONS[kind].lower()} cần ít nhất một mã lỗi.")
            parts += qty
            totals[kind] += qty
        if checked > sources[sid]:
            errs.append(f"Số kiểm {checked} vượt số còn chờ kiểm {sources[sid]} của nguồn.")
        if parts > checked:
            errs.append(f"Tổng phân loại {parts} vượt số thực kiểm {checked}.")
        if final and (checked < 1 or parts != checked):
            errs.append(f"Số phân loại ({parts}) phải bằng số thực kiểm ({checked}) và lớn hơn 0.")
        totals["checked"] += checked

    computed, failing, measured_pieces, measured_codes, overrides = [], set(), set(), set(), 0

    def check_override(o: dict, what: str) -> None:
        if not valid_reason(o.get("reason")):
            errs.append(f"{what}: override cần lý do (3–450 ký tự).")
        if files.get(o.get("evidence_id") or "") is None:
            errs.append(f"{what}: override cần ảnh / bằng chứng đính kèm của chính lô QC này.")

    keys = set()
    for m in content.get("measurements") or []:
        spec = measurement_spec(standard, m.get("code", ""))
        if spec is None:
            errs.append(f"Điểm đo {m.get('code')} không có trong chuẩn của lô.")
            continue
        if m.get("size") != sku["size"] or m.get("size") not in spec["sizes"]:
            errs.append(f"Điểm đo {spec['code']}: size {m.get('size')} không khớp size {sku['size']} của lô.")
            continue
        if not applies(spec, sku["color"]):
            errs.append(f"Điểm đo {spec['code']} không áp dụng cho màu {sku['color']}.")
            continue
        if m.get("unit") != spec["unit"]:
            errs.append(f"Điểm đo {spec['code']}: đơn vị '{m.get('unit')}' khác đơn vị chuẩn '{spec['unit']}'.")
            continue
        number = m.get("sample_no")
        if not isinstance(number, int) or not 1 <= number <= MAX_SAMPLE_NO:
            errs.append("Số thứ tự sản phẩm đo phải từ 1.")
            continue
        if (number, spec["code"]) in keys:
            errs.append(f"Sản phẩm {number}: điểm đo {spec['code']} bị nhập hai lần.")
            continue
        keys.add((number, spec["code"]))
        try:
            result = evaluate(spec, m["size"], m.get("value"))
        except (ValueError, TypeError, KeyError):
            errs.append(f"Điểm đo {spec['code']}: giá trị đo không phải số hợp lệ.")
            continue
        measured_pieces.add(number)
        measured_codes.add(spec["code"])
        override = m.get("override")
        if override:
            overrides += 1
            check_override(override, f"Điểm đo {spec['code']}")
        if not result["passed"] and not override:
            failing.add(number)
        computed.append({"sample_no": number, "code": spec["code"], "size": m["size"], "override": override, **result})

    answers = {}
    items = {c["code"]: c for c in standard.get("checklist", [])}
    failed_items = []
    for a in content.get("checklist") or []:
        code = str(a.get("code", "")).upper()
        if code not in items:
            errs.append(f"Tiêu chí {code} không có trong chuẩn của lô.")
            continue
        if a.get("result") not in CHECK_ANSWERS:
            errs.append(f"Tiêu chí {code}: chọn đạt / không đạt / không áp dụng.")
            continue
        answers[code] = a["result"]
        if a.get("override"):
            overrides += 1
            check_override(a["override"], f"Tiêu chí {code}")
        if a["result"] == "fail" and not a.get("override"):
            failed_items.append(code)

    defective = totals["rework"] + totals["reject"]
    if final:
        if not lines:
            errs.append("Lô QC chưa có nguồn hàng và số lượng kiểm.")
        for spec in standard.get("measurements", []):
            if spec.get("required", True) and applies(spec, sku["color"]) and sku["size"] in spec["sizes"] and spec["code"] not in measured_codes:
                errs.append(f"Thiếu kết quả đo bắt buộc: {spec['code']} – {spec['name']}.")
        for code, item in items.items():
            if item.get("required", True) and answers.get(code) not in ("ok", "fail"):
                errs.append(f"Thiếu kết quả tiêu chí bắt buộc: {code} – {item['text']}.")
        if len(measured_pieces) > totals["checked"]:
            errs.append("Số sản phẩm được đo nhiều hơn số thực kiểm.")
        if len(failing) > defective:
            errs.append(f"Có {len(failing)} sản phẩm đo không đạt nhưng chỉ phân loại {defective} sản phẩm cần sửa / loại.")
        if failed_items and not defective:
            errs.append("Có tiêu chí không đạt (" + ", ".join(failed_items) + ") nhưng không có sản phẩm cần sửa / loại.")
        if defective and "defect_photo" not in files.values():
            errs.append("Có hàng lỗi nên bắt buộc đính kèm ít nhất một ảnh lỗi.")
    summary = {**totals, "measurements": computed, "failing_samples": sorted(failing), "failed_items": failed_items,
               "overrides": overrides}
    return list(dict.fromkeys(errs)), summary


def allocate_lot(sources: list[dict], totals: list[dict]) -> list[dict]:
    """Spread lot-level results over sources in their frozen physical order (slide 27): accepted units first, then the
    units to rework, then rejects. ``sources``: [{source_id, available}] already in order."""
    order = {k: n for n, k in enumerate(DISPOSITIONS)}
    parts = sorted((t for t in totals if t.get("qty")), key=lambda t: order.get(t.get("disposition"), 9))
    if any(t.get("disposition") not in DISPOSITIONS or not isinstance(t["qty"], int) or t["qty"] < 0 for t in parts):
        raise ValueError("Phân loại hoặc số lượng không hợp lệ.")
    if sum(t["qty"] for t in parts) > sum(s["available"] for s in sources):
        raise ValueError("Tổng số kiểm vượt số còn chờ kiểm của các nguồn đã chọn.")
    out, index, free = [], 0, sources[0]["available"] if sources else 0
    lines: dict[str, dict] = {}
    for part in parts:
        left = part["qty"]
        while left:
            while not free:
                index += 1
                free = sources[index]["available"]
            take = min(left, free)
            sid = sources[index]["source_id"]
            line = lines.get(sid)
            if line is None:
                line = lines[sid] = {"source_id": sid, "checked_qty": 0, "dispositions": []}
                out.append(line)
            line["checked_qty"] += take
            line["dispositions"].append({"disposition": part["disposition"], "qty": take, "defect_codes": part.get("defect_codes") or [],
                                         "severity": part.get("severity") or "", "note": part.get("note") or ""})
            left -= take
            free -= take
    return out


# ---------------------------------------------------------------- defect-case quantity ledger

def case_buckets(origin: str, qty: int, actions: Iterable[dict]) -> dict[str, int]:
    b = {k: 0 for k in BUCKETS}
    b["held" if origin == "rework" else "rejected_pending"] = qty
    approved = delivered = 0
    for a in actions:
        for source, target, n in a.get("moves") or []:
            b[source] -= n
            b[target] += n
        if a["action"] == "replacement_approve":
            approved += a["qty"]
        elif a["action"] == "replacement_cancel":
            approved -= a["qty"]
        elif a["action"] == "replacement_delivery":
            delivered += a["qty"]
    b["replacement_approved"], b["replacement_delivered"] = approved, delivered
    b["open"] = sum(b[k] for k in OPEN_BUCKETS)
    return b


def take_from(buckets: dict[str, int], order: tuple[str, ...], qty: int, target: str) -> list[list]:
    """Moves for ``qty`` units out of the buckets in ``order``; raises when they do not hold enough."""
    if qty < 1 or qty > sum(buckets[k] for k in order):
        have = sum(buckets[k] for k in order)
        raise ValueError(f"Số lượng {qty} vượt số dư có thể thao tác ({have}: " + " + ".join(BUCKET_LABEL[k].lower() for k in order) + ").")
    moves, left = [], qty
    for k in order:
        n = min(left, buckets[k])
        if n:
            moves.append([k, target, n])
            left -= n
    return moves


def case_status(plan: str, closed: bool, buckets: dict, moved: bool) -> str:
    if closed:
        return "CLOSED"
    if not plan:
        return "OPEN"
    if buckets["open"] == 0:
        return "RESOLVED"
    if buckets["reqc"]:
        return "AWAIT_REQC"
    return "IN_ACTION" if moved or buckets["workshop"] else "PLAN_APPROVED"


# ---------------------------------------------------------------- delivery schedule & on-time delivery (slide 10)

def end_of_day(day) -> datetime:
    return datetime.combine(day, time(23, 59, 59, 999999), VN_TZ)


def assign_receipts(batches: list[dict], receipts: list[dict]) -> list[dict]:
    """Give every received unit to at most one promised batch: earliest due batch first, receipts in arrival order.

    ``batches`` [{id, qty, due_at, batch_no}], ``receipts`` [{qty, received_at}] of the same order line and kind.
    """
    out = [{**b, "assigned": 0, "on_time": 0} for b in sorted(batches, key=lambda b: (b["due_at"], b["batch_no"]))]
    index = 0
    for r in sorted(receipts, key=lambda r: r["received_at"]):
        left = r["qty"]
        while left and index < len(out):
            b = out[index]
            take = min(left, b["qty"] - b["assigned"])
            b["assigned"] += take
            if r["received_at"] <= b["due_at"]:
                b["on_time"] += take
            left -= take
            if b["assigned"] >= b["qty"]:
                index += 1
    return out


def otd(batches: Iterable[dict], cutoff: datetime) -> dict:
    """On time in full by quantity and by batch, over the batches already due at ``cutoff``. No due batch: None, not 0 %."""
    due = [b for b in batches if b["due_at"] <= cutoff]
    scheduled, on_time = sum(b["qty"] for b in due), sum(min(b["on_time"], b["qty"]) for b in due)
    full = sum(1 for b in due if b["on_time"] >= b["qty"])
    return {"due_qty": scheduled, "on_time_qty": on_time, "qty_pct": on_time / scheduled * 100 if scheduled else None,
            "due_batches": len(due), "on_time_batches": full, "batch_pct": full / len(due) * 100 if due else None}
