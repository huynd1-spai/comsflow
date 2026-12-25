"""Sample production rules (pure functions): the five statuses, what must be filled in before review and before locking
a version, measurement bounds and the snapshot hash of a locked standard."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from typing import Any

from .production import GOODS_TYPES, SIZES, color_key, searchable

IDEA, MAKING, REVISING, REVIEW, LOCKED = "Ý tưởng", "Đang làm mẫu", "Chỉnh sửa mẫu", "Nghiệm thu mẫu", "Chốt sản xuất"
SAMPLE_STATUSES = (IDEA, MAKING, REVISING, REVIEW, LOCKED)
TRANSITIONS: dict[str, tuple[str, ...]] = {
    IDEA: (MAKING,),
    MAKING: (REVISING, REVIEW),
    REVISING: (REVIEW,),
    REVIEW: (REVISING, LOCKED),  # REVISING = rejected (review endpoint), LOCKED = approval endpoint only
    LOCKED: (),  # a later change is a new version, never an unlock
}
UNITS = ("cm", "mm")
MEASURE_MODES = ("", "phẳng", "vòng")
FILE_KINDS = {"reference": "Ảnh chuẩn", "actual": "Ảnh thực tế bản mẫu", "measure_guide": "Ảnh hướng dẫn đo",
              "techpack": "Tech pack", "reject_evidence": "Ảnh điểm không đạt"}
CHECK_RESULTS = ("ok", "not_ok", "na")
MAX_MEASUREMENTS, MAX_CHECKLIST = 100, 100
TEXT_FIELDS = ("material", "composition", "weight", "color_notes", "print_position", "stitching", "trims", "acceptance")

EMPTY_CONTENT: dict[str, Any] = {**{k: "" for k in TEXT_FIELDS}, "colors": [], "sizes": [], "measurements": [], "checklist": [],
                                 "sample_check": [], "file_ids": []}


def decimal_or_none(v: Any) -> Decimal | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"'{v}' không phải số.")
    if not d.is_finite() or abs(d) > 100000 or d != d.quantize(Decimal("0.001")):
        raise ValueError(f"'{v}': số đo tối đa 3 chữ số thập phân, trị tuyệt đối đến 100.000.")
    return d


def dec_text(d: Decimal) -> str:
    t = f"{d:f}"
    return (t.rstrip("0").rstrip(".") if "." in t else t) or "0"


def bounds(spec: dict) -> tuple[Decimal, Decimal] | None:
    """(lower, upper) of one size of one measurement point, e.g. 64 -0.5 +0.5 -> 63.5 .. 64.5."""
    nominal, minus, plus = (decimal_or_none(spec.get(k)) for k in ("nominal", "minus", "plus"))
    if nominal is None or minus is None or plus is None:
        return None
    return nominal - minus, nominal + plus


def applies(measurement: dict, color: str) -> bool:
    scope = measurement.get("colors") or []
    return not scope or color_key(color) in {color_key(c) for c in scope}


def content_errors(c: dict) -> list[str]:
    """Structural checks that even a draft must pass (nothing may be silently wrong; things may be missing)."""
    errs: list[str] = []
    for k in TEXT_FIELDS:
        if len(c.get(k) or "") > 3000:
            errs.append(f"Trường {k} tối đa 3.000 ký tự.")
    if any(s not in SIZES for s in c.get("sizes") or []):
        errs.append("Phạm vi size chỉ gồm S, M, L, XL.")
    colors = [color_key(x) for x in c.get("colors") or []]
    if len(colors) != len(set(colors)) or any(not x or len(x) > 200 for x in colors):
        errs.append("Màu trong phạm vi không được trống hoặc trùng.")
    measurements, checklist = c.get("measurements") or [], c.get("checklist") or []
    if len(measurements) > MAX_MEASUREMENTS or len(checklist) > MAX_CHECKLIST:
        errs.append("Tối đa 100 điểm đo và 100 tiêu chí.")
    for label, rows in (("điểm đo", measurements), ("tiêu chí", checklist)):
        codes = [str(x.get("code") or "").strip().upper() for x in rows]
        if any(not x or len(x) > 40 for x in codes):
            errs.append(f"Mỗi {label} cần mã (tối đa 40 ký tự).")
        if len(codes) != len(set(codes)):
            errs.append(f"Mã {label} bị trùng.")
    for m in measurements:
        if m.get("unit") not in ("", None, *UNITS):
            errs.append(f"{m.get('code')}: đơn vị chỉ nhận cm hoặc mm.")
        if (m.get("mode") or "") not in MEASURE_MODES:
            errs.append(f"{m.get('code')}: cách đo là 'phẳng', 'vòng' hoặc để trống.")
        for size, spec in (m.get("sizes") or {}).items():
            if size not in SIZES:
                errs.append(f"{m.get('code')}: size {size} không hợp lệ.")
                continue
            for k, label in (("nominal", "giá trị chuẩn"), ("minus", "dung sai dưới"), ("plus", "dung sai trên")):
                try:
                    v = decimal_or_none(spec.get(k))
                except ValueError as e:
                    errs.append(f"{m.get('code')} size {size} {label}: {e}")
                    continue
                if v is not None and (v < 0 or (k == "nominal" and v == 0)):
                    errs.append(f"{m.get('code')} size {size}: {label} phải {'lớn hơn 0' if k == 'nominal' else 'không âm'}.")
    for a in c.get("sample_check") or []:
        if a.get("result") not in CHECK_RESULTS:
            errs.append("Kết quả tự kiểm bản mẫu chỉ nhận đạt / không đạt / không áp dụng.")
    return errs


def _missing(field: str, message: str) -> dict:
    return {"field": field, "message": message}


# The measurement points every shirt sample must carry before it goes to acceptance: (label, accepted spellings, accent-less).
CORE_POINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Dài áo", ("dai ao",)),
    ("Rộng ngực (ngang ngực)", ("ngang nguc", "rong nguc", "vong nguc")),
    ("Dài tay", ("dai tay",)),
)


def missing_core_points(measurements: list[dict]) -> list[str]:
    names = [searchable(m.get("name")) for m in measurements]
    return [label for label, spellings in CORE_POINTS if not any(sp in n for n in names for sp in spellings)]


def review_gaps(content: dict, files: list[dict]) -> list[dict]:
    """What is still missing before a sample may go to acceptance (slide 16): the made sample, actual photos, the
    measurement table and a filled-in checklist."""
    gaps = []
    if not any(f["kind"] == "actual" for f in files):
        gaps.append(_missing("files.actual", "Chưa có ảnh thực tế của bản mẫu."))
    if not content.get("measurements"):
        gaps.append(_missing("measurements", "Chưa có bảng thông số."))
    else:
        lacking = missing_core_points(content["measurements"])
        if lacking:
            gaps.append(_missing("measurements.core", "Bảng thông số thiếu điểm đo bắt buộc: " + ", ".join(lacking) + "."))
    if not content.get("checklist"):
        gaps.append(_missing("checklist", "Chưa có checklist cần kiểm."))
    answered = {str(a.get("code", "")).upper() for a in content.get("sample_check") or []}
    for item in content.get("checklist") or []:
        if item.get("required", True) and str(item.get("code", "")).upper() not in answered:
            gaps.append(_missing(f"sample_check.{item.get('code')}", f"Chưa điền kết quả kiểm bản mẫu cho tiêu chí {item.get('code')}."))
    return gaps


def approval_gaps(sample: dict, content: dict, files: list[dict]) -> list[dict]:
    """Everything a locked standard must contain. Each gap names its field; a missing criterion never counts as met."""
    gaps = []
    if not (sample.get("name") or "").strip():
        gaps.append(_missing("name", "Thiếu tên mẫu."))
    if not (sample.get("product_code") or "").strip():
        gaps.append(_missing("product_code", "Chưa ánh xạ mã sản phẩm chính thức."))
    if sample.get("goods_type") not in GOODS_TYPES:
        gaps.append(_missing("goods_type", "Chưa chọn loại hàng In / Trơn."))
    colors, sizes = content.get("colors") or [], [s for s in SIZES if s in (content.get("sizes") or [])]
    if not colors:
        gaps.append(_missing("colors", "Chưa chọn phạm vi màu được duyệt."))
    if not sizes:
        gaps.append(_missing("sizes", "Chưa chọn phạm vi size được duyệt."))
    if not (content.get("material") or "").strip():
        gaps.append(_missing("material", "Thiếu chất liệu."))
    by_id = {f["id"]: f for f in files}
    measurements = content.get("measurements") or []
    for m in measurements:
        code = m.get("code")
        for key, label in (("name", "tên điểm đo"), ("method", "phương pháp đo")):
            if not (m.get(key) or "").strip():
                gaps.append(_missing(f"measurements.{code}.{key}", f"Điểm đo {code}: thiếu {label}."))
        if m.get("unit") not in UNITS:
            gaps.append(_missing(f"measurements.{code}.unit", f"Điểm đo {code}: thiếu đơn vị (cm / mm)."))
        guide = by_id.get(m.get("guide_file_id") or "")
        if guide is None or guide["kind"] not in ("measure_guide", "reference"):
            gaps.append(_missing(f"measurements.{code}.guide_file_id", f"Điểm đo {code}: thiếu ảnh minh họa cách đặt điểm đo."))
        outside = [c for c in m.get("colors") or [] if color_key(c) not in {color_key(x) for x in colors}]
        if outside:
            gaps.append(_missing(f"measurements.{code}.colors", f"Điểm đo {code}: màu {', '.join(outside)} ngoài phạm vi được duyệt."))
        for size in sizes:
            if bounds((m.get("sizes") or {}).get(size) or {}) is None:
                gaps.append(_missing(f"measurements.{code}.sizes.{size}",
                                     f"Điểm đo {code} size {size}: thiếu giá trị chuẩn hoặc dung sai dưới / trên."))
    for color in colors:
        if measurements and not any(applies(m, color) for m in measurements):
            gaps.append(_missing(f"measurements.color.{color}", f"Màu {color} chưa có điểm đo nào áp dụng."))
        if not any(f["kind"] == "reference" and (not f.get("color") or color_key(f["color"]) == color_key(color)) for f in files):
            gaps.append(_missing(f"files.reference.{color}", f"Màu {color}: thiếu ảnh chuẩn."))
    for item in content.get("checklist") or []:
        if not (item.get("text") or "").strip():
            gaps.append(_missing(f"checklist.{item.get('code')}.text", f"Tiêu chí {item.get('code')}: thiếu nội dung."))
    gaps.extend(review_gaps(content, files))
    results = {str(a.get("code", "")).upper(): a.get("result") for a in content.get("sample_check") or []}
    for item in content.get("checklist") or []:
        got = results.get(str(item.get("code", "")).upper())
        if item.get("required", True) and got is not None and got != "ok":
            gaps.append(_missing(f"sample_check.{item.get('code')}", f"Tiêu chí bắt buộc {item.get('code')} chưa đạt trên bản mẫu."))
    return gaps


def build_snapshot(sample: dict, seq: int, content: dict, files: list[dict]) -> dict:
    """The technical content of a locked version: what QC compares against, plus the reference documents by hash."""
    sizes = [s for s in SIZES if s in content.get("sizes", [])]
    measurements = []
    for m in content.get("measurements") or []:
        table = {}
        for s in sizes:
            spec = (m.get("sizes") or {}).get(s) or {}
            lo, hi = bounds(spec)  # approval already guarantees completeness
            table[s] = {"nominal": dec_text(decimal_or_none(spec["nominal"])), "minus": dec_text(decimal_or_none(spec["minus"])),
                        "plus": dec_text(decimal_or_none(spec["plus"])), "lower": dec_text(lo), "upper": dec_text(hi)}
        measurements.append({"code": str(m["code"]).strip().upper(), "name": m["name"], "method": m["method"], "unit": m["unit"],
                             "mode": m.get("mode") or "", "colors": m.get("colors") or [], "guide_file_id": m.get("guide_file_id"),
                             "required": m.get("required", True), "sizes": table})
    checklist = [{"code": str(x["code"]).strip().upper(), "text": x["text"], "category": x.get("category") or "",
                  "required": x.get("required", True)} for x in content.get("checklist") or []]
    standard_files = sorted(({"id": f["id"], "kind": f["kind"], "color": f.get("color") or "", "sha256": f["sha256"],
                              "name": f["name"], "mime": f["mime"]} for f in files if f["kind"] != "reject_evidence"),
                            key=lambda f: (f["kind"], f["color"], f["sha256"], f["id"]))
    return {"sample_code": sample["code"], "sample_name": sample["name"], "product_code": sample["product_code"],
            "goods_type": sample["goods_type"], "seq": seq, "scope": {"colors": list(content["colors"]), "sizes": sizes},
            **{k: content.get(k) or "" for k in TEXT_FIELDS}, "measurements": measurements, "checklist": checklist,
            "files": standard_files}


def snapshot_hash(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def covers(snapshot: dict, product_code: str, color: str, size: str) -> bool:
    """Is this SKU inside the approved scope of the standard?"""
    scope = snapshot.get("scope") or {}
    return (snapshot.get("product_code", "").upper() == product_code.upper() and size in scope.get("sizes", [])
            and color_key(color) in {color_key(c) for c in scope.get("colors", [])})
