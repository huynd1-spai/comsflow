"""TikTok Shop "order export by SKU" rules, stock-count sheet rules and the planner file (pure functions)."""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from .common import norm, to_iso_date
from .production import RETIRED_SIZES, SIZES, STAGES, VN_TZ, code_of, color_key, nfc, searchable

REQUIRED_COLUMNS = ["Order ID", "Order Status", "Created Time", "Quantity"]
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_DATA_ROWS = 400_000
# The only columns the sales import reads; an order export has some 60, and keeping them all would cost gigabytes of memory.
SALES_COLUMNS = REQUIRED_COLUMNS + ["Order Line ID", "SKU ID", "Seller SKU", "Product Name", "Variation", "Sku Quantity of return",
                                    "Cancelation/Return Type"]
FULL_DAY_CUTOFF = "23:55"
UNKNOWN_CODE, UNKNOWN_SIZE, UNKNOWN_COLOR = "CHƯA RÕ MÃ", "CHƯA RÕ SIZE", "(Không rõ màu)"

# Colour spellings seen in TikTok "Variation" text -> catalogue colour: {code: [[accent-less prefix, colour], ...]}.
# These are the defaults; a workspace may edit them (they were hard-coded in the previous app).
DEFAULT_COLOR_MAPS: dict[str, list[list[str]]] = {
    "MIU66": [["xamdamphoixanhthan", "Xám (phối tay xanh than)"], ["trangphoiden", "Trắng (phối tay đen)"],
              ["hongphoinau", "Hồng (phối tay nâu scl)"], ["trangphoixanhtiffany", "Trắng (phối tay xanh Tiffany)"],
              ["ghitayphoinau", "Ghi tây (phối tay nâu scl)"], ["trangphoido", "Trắng (phối đỏ)"]],
    "MIU01": [["xanhtiffany", "Xanh Tiffany"], ["nausocola", "Nâu scl"], ["nauscl", "Nâu scl"]],
    "MIU37": [["camchay", "Cam cháy (phối đen)"], ["ghitay", "Ghi tây (phối nâu)"], ["den", "Đen (phối hồng)"],
              ["xamtieu", "Xám tiêu (phối xanh than)"]],
}


def compact_key(v: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", searchable(unicodedata.normalize("NFKD", str(v or ""))))


# ---------------------------------------------------------------- product code & variation

def order_code(product_name: str, seller_sku: str) -> str:
    name, seller = nfc(product_name).upper(), nfc(seller_sku).upper()
    m = (re.search(r"(?:^|[^A-Z0-9])MIU\s*[-_]?\s*0*(\d{1,3})(?!\d)", name)
         or re.search(r"MIU\s*[-_]?\s*0*(\d{1,3})(?!\d)", seller))
    if m:
        return "MIU" + m.group(1).zfill(2)
    # up to four digits so that codes such as MAN8688 are recognised (the previous app stopped at three)
    m = re.search(r"MAN\s*[-_]?\s*0*(\d{1,4})(?!\d)", seller)
    if m:
        return "MAN" + m.group(1).zfill(2)
    m = re.search(r"(?:^|[^A-Z0-9])MAN\s*[-_]?\s*(\d{4}|\d{2})(?!\d)", name)
    return "MAN" + m.group(1) if m else UNKNOWN_CODE


_SIZE_AFTER_COMMA = re.compile(r"(?:^|,)\s*(2XL|XXL|XL|XS|S|M|L)(?=\s|\(|$|,)", re.I)
_SIZE_AT_END = re.compile(r"(?<=\S)(?:\s+|\s*[-/|]\s*)(?:SIZE\s+)?(2XL|XXL|XL|XS|S|M|L)\s*(?:\([^)]*\))?\s*$", re.I)


def classify_variation(code: str, variation: str, color_maps: dict[str, list[list[str]]] | None = None) -> tuple[str, str]:
    """"colour, size" text -> (colour, size). Also reads "Đen M" (size as the last word, no comma)."""
    x = nfc(variation).strip()
    m = _SIZE_AFTER_COMMA.search(x) or _SIZE_AT_END.search(x)
    if not m:
        return x or UNKNOWN_COLOR, UNKNOWN_SIZE
    size = m.group(1).upper()
    size = "2XL" if size == "XXL" else size
    color = re.sub(r",\s*$", "", x[:m.start()].strip()).strip()
    if not color or color.lower() == "size":
        color = UNKNOWN_COLOR
    key = compact_key(color)
    for prefix, mapped in (color_maps if color_maps is not None else DEFAULT_COLOR_MAPS).get(code, []):
        if prefix and key.startswith(prefix):
            return mapped, size
    return color, size


# ---------------------------------------------------------------- one order line

_EXCLUDED_STATUS = re.compile(r"hủy|huỷ|cancel|chưa thanh toán|unpaid", re.I)
_EXCLUDED_TYPE = re.compile(r"return|refund|cancel|trả hàng|hoàn tiền", re.I)
_EXCLUDED_RETURN_STATUS = re.compile(r"trả hàng|hoàn tiền|returned", re.I)
_COMBO = re.compile(r"(?:\b[2345]\s*[ÁA]\s*O\b|\bCOMBO\b|\bSET\b|\b2\s*Á0\b)", re.I)


def sales_day(source: Any) -> str:
    s = str(source if source is not None else "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        s = f"{m.group(3)}-{m.group(2).zfill(2)}-{m.group(1).zfill(2)}"
    s = s[:10]
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def whole_number(v: Any, blank: int | None = None) -> int:
    s = str(v if v is not None else "").strip()
    if not s:
        if blank is None:
            raise ValueError("Thiếu số lượng")
        return blank
    try:
        n = float(s)
    except ValueError:
        raise ValueError("Số lượng/hoàn trả phải là số nguyên không âm")
    if not n.is_integer() or n < 0 or n > MAX_DATA_ROWS * 100:
        raise ValueError("Số lượng/hoàn trả phải là số nguyên không âm")
    return int(n)


def parse_sales_row(r: dict[str, Any], line_key: str, color_maps: dict[str, list[list[str]]] | None = None,
                    known_code: str = "") -> dict[str, Any]:
    day = sales_day(r.get("Created Time"))
    if not day:
        raise ValueError("Ngày tạo đơn không hợp lệ")
    qty = whole_number(r.get("Quantity"))
    returned = whole_number(r.get("Sku Quantity of return"), blank=0)
    status = nfc(r.get("Order Status"))
    kind_of_return = nfc(r.get("Cancelation/Return Type"))
    variation = nfc(r.get("Variation"))
    code = known_code or order_code(str(r.get("Product Name") or ""), str(r.get("Seller SKU") or ""))
    color, size = classify_variation(code, variation, color_maps)
    excluded = bool(_EXCLUDED_STATUS.search(status) or _EXCLUDED_TYPE.search(kind_of_return) or _EXCLUDED_RETURN_STATUS.search(status))
    combo = bool(_COMBO.search(variation))
    unknown = code == UNKNOWN_CODE or size == UNKNOWN_SIZE or color == UNKNOWN_COLOR
    retired = size in RETIRED_SIZES
    kind = "excluded" if excluded or retired else "combo" if combo else "unknown" if unknown else "single"
    reason = ("Size đã ngừng kinh doanh" if retired else f"{status} / {kind_of_return}" if excluded
              else "Combo chưa phân bổ màu/size" if combo else "Thiếu mã, màu hoặc size" if unknown else "")
    return {"line_key": line_key, "date": day, "sku": code, "name": nfc(r.get("Product Name"))[:300], "color": color[:300],
            "size": size, "qty": qty if excluded else max(0, qty - returned), "kind": kind, "variation": variation[:500],
            "reason": reason[:300]}


def is_data_row(r: dict[str, Any]) -> bool:
    oid = str(r.get("Order ID") or "").strip()
    return bool(oid) and not oid.startswith("Platform unique") and oid != "Order ID"


def exported_at_from_name(filename: str) -> str | None:
    m = re.search(r"(20\d{2}-\d{2}-\d{2})[-_](\d{2})[_:.\-](\d{2})", filename or "")
    if not m:
        return None
    try:
        return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:00").replace(tzinfo=VN_TZ).isoformat()
    except ValueError:
        return None


def describe_sales_rows(filename: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    data = [r for r in records if is_data_row(r)]
    days = sorted(d for d in (sales_day(r.get("Created Time")) for r in data) if d)
    if not data or not days:
        raise ValueError("File chưa có dòng đơn hàng với ngày tạo hợp lệ.")
    return {"data_rows": len(data), "period_start": days[0], "period_end": days[-1], "exported_at": exported_at_from_name(filename),
            "stable_keys": all(str(r.get("Order Line ID") or r.get("SKU ID") or "").strip() for r in data)}


# ---------------------------------------------------------------- sales speed

def shift_day(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def last_full_day(last_date: str | None, export_times: Iterable[datetime]) -> str | None:
    """Drop the newest day when the file holding it was exported during that day before 23:55 (Vietnam time)."""
    if not last_date:
        return None
    for at in export_times:
        local = at.astimezone(VN_TZ)
        if local.date().isoformat() <= last_date and local.strftime("%H:%M") < FULL_DAY_CUTOFF:
            return shift_day(last_date, -1)
    return last_date


def trend_signal(r2: float, r7: float) -> str:
    ratio, diff = (r2 / r7 if r7 else 0), r2 - r7
    if r2 <= 0 and r7 <= 0:
        return "Chưa rõ"
    if r7 <= 0 and r2 > 0:
        return "Tăng trưởng"
    if ratio >= 1.2 and diff >= 0.5:
        return "Tăng trưởng"
    if ratio <= 0.8 and diff <= -0.5:
        return "Giảm sút"
    return "Duy trì"


def rates(daily: dict[str, int], last_day: str) -> dict[str, Any]:
    """``daily`` {iso date: units} of one SKU. The 2- and 7-day averages always divide by 2 and 7."""
    window = lambda n: sum(q for d, q in daily.items() if shift_day(last_day, 1 - n) <= d <= last_day)  # noqa: E731
    q2, q7 = window(2), window(7)
    r2, r7 = q2 / 2, q7 / 7
    return {"day1": daily.get(shift_day(last_day, -1), 0), "day2": daily.get(last_day, 0), "q2": q2, "q7": q7, "r2": r2, "r7": r7,
            "signal": trend_signal(r2, r7), "viral": r7 > 0 and r2 / r7 > 2}


# ---------------------------------------------------------------- stock-count sheet (export of the team's inventory base)

STOCK_ALIASES: dict[str, list[str]] = {
    "sku": ["Mã sản phẩm", "Mã SP", "ma_sp", "Mã hàng", "SKU", "Mã"],
    "color": ["Màu", "Màu sắc", "mau", "Phối màu", "Màu / phối màu"],
    "date": ["Ngày kiểm", "Ngày kiểm kho", "Ngày", "ngay_kiem"],
    **{s: [s, f"Size {s}", f"# {s}", f"#{s}", f"Tồn {s}"] for s in SIZES},
}


def map_stock_columns(headers: list[str], override: dict[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """field -> header. Retired-size columns are never mapped (XXL is not read as XL)."""
    by_norm = {norm(h): h for h in headers if h}
    mapping: dict[str, str] = {}
    errors: list[str] = []
    for field, aliases in STOCK_ALIASES.items():
        wanted = (override or {}).get(field)
        if wanted is not None:
            if not wanted:
                continue
            if norm(wanted) not in by_norm:
                errors.append(f"Cột ánh xạ '{wanted}' không có trong file.")
                continue
            if re.sub(r"^#\s*", "", norm(wanted)) in RETIRED_SIZES:
                errors.append("Không ánh xạ cột size đã ngừng kinh doanh.")
                continue
            mapping[field] = by_norm[norm(wanted)]
            continue
        for a in aliases:
            if norm(a) in by_norm:
                mapping[field] = by_norm[norm(a)]
                break
    for field, label in (("sku", "mã sản phẩm"), ("color", "màu"), ("date", "ngày kiểm")):
        if field not in mapping:
            errors.append(f"Không tìm thấy cột {label}.")
    if not any(s in mapping for s in SIZES):
        errors.append("Cần ít nhất một cột size S/M/L/XL.")
    if len(set(mapping.values())) != len(mapping):
        errors.append("Không ánh xạ một cột vào nhiều trường.")
    return mapping, errors


def stock_day(v: Any) -> str:
    s = str(v if v is not None else "").strip()
    if re.fullmatch(r"\d{12,13}", s):  # epoch milliseconds, read in Vietnam time
        return datetime.fromtimestamp(int(s) / 1000, VN_TZ).date().isoformat()
    if re.fullmatch(r"\d{5}(\.\d+)?", s):  # Excel serial
        return to_iso_date(float(s))
    return to_iso_date(v)


def normalize_inventory(records: list[dict[str, Any]], mapping: dict[str, str], blank_as_zero: bool, today: date) -> dict[str, Any]:
    """Keep only the newest stock-count date of each code + colour; two rows on that date block the whole import."""
    errors: list[str] = []
    warnings: list[str] = []
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    older = blank_cells = 0
    for n, rec in enumerate(records, 2):
        code = code_of(rec.get(mapping["sku"]))
        color = nfc(rec.get(mapping["color"])).strip()
        raw_date = rec.get(mapping["date"])
        if not code and not color and raw_date in (None, ""):
            continue
        day = stock_day(raw_date)
        if not code or not color or not day or len(code) > 90 or len(color) > 200:
            errors.append(f"Dòng {n}: thiếu hoặc sai mã, màu, ngày kiểm.")
            continue
        if day > today.isoformat():
            errors.append(f"{code} / {color}: ngày kiểm nằm trong tương lai.")
            continue
        key = (code, color_key(color))
        g = groups.get(key)
        if g is None or day > g["date"]:
            if g is not None:
                older += len(g["records"])
            groups[key] = {"sku": code, "color": color, "date": day, "records": [(n, rec)]}
        elif day == g["date"]:
            g["records"].append((n, rec))
        else:
            older += 1
    rows: list[dict[str, Any]] = []
    for g in groups.values():
        if len(g["records"]) != 1:
            errors.append(f"{g['sku']} / {g['color']}: trùng {len(g['records'])} dòng ở ngày mới nhất {g['date']}; cần đối soát.")
            continue
        n, rec = g["records"][0]
        for size in SIZES:
            if size not in mapping:
                continue
            raw = str(rec.get(mapping[size]) if rec.get(mapping[size]) is not None else "").strip()
            if not raw:
                blank_cells += 1
                if not blank_as_zero:
                    continue
                raw = "0"
            if re.fullmatch(r"\d+\.0+", raw):
                raw = raw.split(".")[0]
            if not re.fullmatch(r"\d+", raw) or int(raw) > 1_000_000_000:
                errors.append(f"{g['sku']} / {g['color']} / {size}: tồn phải là số nguyên không âm.")
                continue
            rows.append({"sku": g["sku"], "color": g["color"], "size": size, "stock": int(raw), "date": g["date"], "row": n})
    if older:
        warnings.append(f"Bỏ qua {older} dòng ngày kiểm cũ; chỉ lấy ngày mới nhất theo mã–màu.")
    if blank_cells:
        warnings.append(f"{blank_cells} ô size trống: " + ("được tính bằng 0 theo lựa chọn của bạn." if blank_as_zero else "bỏ qua, không đổi tồn."))
    stale = sum(1 for r in rows if (today - date.fromisoformat(r["date"])).days > 7)
    if stale:
        warnings.append(f"{stale} SKU có ngày kiểm cách hiện tại hơn 7 ngày. Kiểm tra kỳ tồn trước khi xác nhận.")
    return {"rows": rows, "errors": errors, "warnings": warnings, "read_rows": len(records)}


# ---------------------------------------------------------------- planner file

PLANNER_COLUMNS = ["ma_sp", "mau", "size", "ban_ngay_1", "ban_ngay_2", "ton_hien_tai", "hang_dang_ve", "trang_thai_san_pham",
                   "ngay_bat_thuong", "tb_chuan_thu_cong", "sl_test"]


def _amount(v: Any, label: str, integer: bool, maximum: float = 1e9) -> float:
    s = str(v if v is not None else "").strip()
    if not s:
        return 0
    try:
        n = float(s)
    except ValueError:
        raise ValueError(f"{label}: '{s}' không phải số (không dùng dấu phân cách hàng nghìn).")
    if n < 0 or n > maximum or (integer and not n.is_integer()):
        raise ValueError(f"{label}: cần {'số nguyên' if integer else 'số'} từ 0 đến {int(maximum)}.")
    return int(n) if integer else n


def parse_planner_row(r: dict[str, Any]) -> dict[str, Any]:
    code, color = code_of(r.get("ma_sp")), nfc(r.get("mau")).strip()
    if not code or len(code) > 90:
        raise ValueError("Thiếu mã sản phẩm.")
    if not color or len(color) > 200:
        raise ValueError("Thiếu màu.")
    size = str(r.get("size") or "").strip().upper()
    if not size:
        raise ValueError("Thiếu size (không tự mặc định size S).")
    if size not in SIZES:
        raise ValueError(f"Size '{size}' đã ngừng hoặc không hợp lệ; chỉ nhận S/M/L/XL.")
    stage = nfc(r.get("trang_thai_san_pham")).strip() or STAGES[0]
    if stage not in STAGES:
        raise ValueError(f"Vòng đời '{stage}' không hợp lệ ({', '.join(STAGES)}).")
    stock_raw = str(r.get("ton_hien_tai") if r.get("ton_hien_tai") is not None else "").strip()
    return {"product_code": code, "color": color, "size": size, "health": stage,
            "day1": _amount(r.get("ban_ngay_1"), "Bán ngày 1", False), "day2": _amount(r.get("ban_ngay_2"), "Bán ngày 2", False),
            "stock": None if not stock_raw else _amount(stock_raw, "Tồn hiện tại", True),
            "inbound": _amount(r.get("hang_dang_ve"), "Hàng đang về", True),
            "abnormal": norm(r.get("ngay_bat_thuong")) in ("1", "TRUE", "CO", "X"),
            "manual_rate": _amount(r.get("tb_chuan_thu_cong"), "TB chuẩn thủ công", False),
            "pilot_qty": _amount(r.get("sl_test"), "SL test", True, 100_000)}
