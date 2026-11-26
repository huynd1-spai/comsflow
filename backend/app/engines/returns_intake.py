"""Pure parsing of return source files (follows the reference app the team already uses).

Three kinds of source:
  * customer_return   - platform "return / refund" export (one case per Return Order ID);
  * delivery_failed   - platform order export for parcels that failed to deliver (one case per order, request id DF:<order>);
  * warehouse_receipt - the warehouse's own list of parcels physically received (SaleWork style).

Columns are matched by their FULL name (accent / case / punctuation insensitive), never by substring: "Original Logistics
Tracking ID" must never be read as the return tracking code. Two columns with the same meaning are ambiguous and need a
manual mapping. A file with any invalid row is not imported at all.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timedelta
from typing import Any

from .common import strip_accents
from .wms import VN_TZ, normalize_code, valid_code

KINDS = {"customer_return": "Trả hàng – Hoàn tiền", "delivery_failed": "Đơn giao thất bại",
         "warehouse_receipt": "Danh sách kho / SaleWork"}
MAX_ROWS = 50_000
MAX_COLUMNS = 150

FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "request": ("Mã yêu cầu trả hàng", ("Return Order ID", "Return Request ID", "Mã yêu cầu trả hàng", "Mã yêu cầu hoàn", "Return ID")),
    "order": ("Mã đơn hàng", ("Order ID", "Mã đơn hàng", "Mã đơn", "Order Code", "Mã đơn hàng gốc")),
    "tracking": ("Mã vận đơn", ("Return Logistics Tracking ID", "Return Tracking Number", "Mã vận đơn hoàn trả", "Mã vận đơn hoàn",
                                "Tracking ID", "Tracking Number", "Mã vận đơn", "Mã vận chuyển")),
    "originalTracking": ("Vận đơn giao ban đầu", ("Original Logistics Tracking ID", "Mã vận đơn giao ban đầu")),
    "carrier": ("Đơn vị vận chuyển", ("Return Logistics Provider", "Shipping Provider Name", "Shipping Provider", "Logistics Provider",
                                      "Carrier", "Đơn vị vận chuyển", "Hãng vận chuyển")),
    "requested": ("Ngày phát sinh hoàn", ("Time Requested", "Return Requested Time", "Return Time", "Ngày yêu cầu", "Ngày phát sinh hoàn", "Ngày hoàn")),
    "orderedAt": ("Ngày tạo đơn", ("Created Time", "Order Created Time", "Ngày tạo đơn", "Ngày đặt hàng")),
    "cancelledAt": ("Ngày hủy", ("Cancelled Time", "Canceled Time", "Cancel Time", "Ngày hủy", "Thời gian hủy")),
    "platformUpdated": ("Thời gian cập nhật trạng thái", ("Return Updated Time", "Updated Time", "Update Time", "Thời gian cập nhật trạng thái", "Ngày cập nhật")),
    "status": ("Trạng thái trên sàn", ("Return Status", "Order Status", "Trạng thái đơn hàng", "Trạng thái đơn", "Trạng thái trả hàng", "Trạng thái")),
    "substatus": ("Trạng thái chi tiết", ("Return Sub Status", "Order Substatus", "Order Sub Status", "Trạng thái chi tiết")),
    "shippingStatus": ("Trạng thái vận chuyển", ("Shipping Status", "Logistics Status", "Delivery Status", "Trạng thái vận chuyển", "Trạng thái giao hàng")),
    "type": ("Loại yêu cầu", ("Return Type", "Refund Type", "Loại yêu cầu", "Loại hoàn", "Loại trả hàng")),
    "reason": ("Lý do hoàn", ("Return Reason", "Cancel Reason", "Cancellation Reason", "Lý do hủy", "Lý do hoàn", "Lý do trả hàng")),
    "sku": ("Mã sản phẩm / SKU", ("SKU ID", "Product ID", "Mã sản phẩm", "Mã SKU", "SKU")),
    "sellerSku": ("SKU của shop", ("Seller SKU", "Seller SKU ID", "SKU phân loại", "SKU người bán")),
    "name": ("Tên sản phẩm", ("Product Name", "Tên sản phẩm", "Tên hàng")),
    "variant": ("Phân loại", ("SKU Name", "Variation", "Phân loại", "Tên phân loại")),
    "lineId": ("Mã dòng sản phẩm", ("Order Line ID", "Return Line ID", "Mã dòng sản phẩm")),
    "color": ("Màu", ("Color", "Colour", "Màu", "Màu sắc")),
    "size": ("Size", ("Size", "Kích cỡ", "Kích thước")),
    "quantity": ("Số lượng", ("Return Quantity", "Quantity", "Số lượng yêu cầu trả", "Số lượng", "SL")),
    "unitAmount": ("Đơn giá sản phẩm", ("Return unit price", "Unit Price", "SKU Unit Original Price", "Đơn giá", "Giá sản phẩm")),
    "orderAmount": ("Giá trị đơn hàng", ("Order Amount", "Order Value", "Tổng tiền đơn hàng", "Giá trị đơn hàng", "Giá trị đơn")),
    "refundAmount": ("Tiền đã hoàn cho khách", ("Refund Amount", "Actual Refund Amount", "Số tiền thực tế hoàn", "Số tiền đã hoàn", "Tiền đã hoàn")),
    "returnValue": ("Giá trị hàng hoàn", ("Return Product Amount", "Return Value", "Giá trị hàng hoàn")),
    "approvedAt": ("Ngày phê duyệt", ("Return Approved Time", "Approved Time", "Ngày phê duyệt")),
    "refundTime": ("Ngày hoàn tiền", ("Refund Time", "Ngày hoàn tiền")),
    "shippedAt": ("Ngày vận chuyển", ("Shipped Time", "Return Shipped Time", "Ngày gửi hàng hoàn", "Ngày vận chuyển")),
    "handedAt": ("Ngày bàn giao vận chuyển", ("Handover Time", "Collected Time", "Pickup Time", "Handed Over Time", "Ngày bàn giao vận chuyển", "Ngày lấy hàng")),
    "receivedAt": ("Ngày nhận kho thực tế", ("Received Time", "Ngày nhận", "Ngày nhận hàng", "Ngày về kho", "Thời gian nhận", "Thời gian nhập kho")),
    "employee": ("Nhân viên trong file", ("Received By", "Nhân viên ghi nhận", "Nhân viên nhận", "Nhân viên", "Người nhận", "Người tạo")),
    "courier": ("Nhân viên giao hoàn của ĐVVC", ("Courier Name", "Nhân viên giao hoàn", "Người giao hàng", "Nhân viên giao hàng")),
    "note": ("Ghi chú", ("Note", "Buyer Note", "Ghi chú", "Ghi chú kho")),
}
REQUIRED = {"customer_return": ("request", "order", "quantity", "requested", "status", "type"),
            "delivery_failed": ("order", "quantity", "status"),
            "warehouse_receipt": ("receivedAt",)}
TIKTOK_MARKERS = ("Return Order ID", "Return Logistics Tracking ID", "Return Sub Status")


def fold(header: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", strip_accents(header or "").lower())


def resolve_mapping(headers: list[str], manual: dict[str, str] | None = None, kind: str = "") -> tuple[dict[str, str], dict[str, list[str]]]:
    """field -> header. ``manual`` wins. Several headers with the same meaning are reported as ambiguous and left unmapped."""
    manual = manual or {}
    mapping: dict[str, str] = {}
    ambiguous: dict[str, list[str]] = {}
    for key, (_, aliases) in FIELDS.items():
        if manual.get(key):
            if manual[key] in headers:
                mapping[key] = manual[key]
            continue
        preferred = {("customer_return", "status"): "Return Status", ("delivery_failed", "status"): "Order Status",
                     ("customer_return", "substatus"): "Return Sub Status"}.get((kind, key))
        if preferred:
            exact = next((h for h in headers if fold(h) == fold(preferred)), None)
            if exact:
                mapping[key] = exact
                continue
        wanted = {fold(a) for a in aliases}
        found = [h for h in headers if fold(h) in wanted]
        if len(found) == 1:
            mapping[key] = found[0]
        elif len(found) > 1:
            ambiguous[key] = found
    return mapping, ambiguous


# ----------------------------------------------------------------------------- cell parsing

def identifier(value: Any, required: bool = False) -> str:
    """An order / request / SKU / tracking identifier exactly as written. Numbers that can no longer be exact and
    scientific notation are refused: digits are never reconstructed."""
    bad = "Mã thiếu/sai hoặc ở dạng số khoa học. Dùng dữ liệu gốc đầy đủ (định dạng văn bản); không tự phục hồi chữ số."
    if isinstance(value, bool):
        raise ValueError(bad)
    if isinstance(value, (int, float)):
        if (isinstance(value, float) and (not math.isfinite(value) or not value.is_integer())) or abs(value) >= 10 ** 15:
            raise ValueError("Ô số trong Excel đã làm mất chữ số của mã (quá 15 chữ số). Xuất lại file với cột mã ở dạng văn bản.")
        value = str(int(value))
    s = str(value if value is not None else "").strip()
    if not s and not required:
        return ""
    if not s or len(s) > 100 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", s) or re.fullmatch(r"\d+(?:[.,]\d+)?[eE][+-]?\d+", s):
        raise ValueError(bad)
    return s


def _vn_iso(y: int, mo: int, d: int, h: int = 0, mi: int = 0, se: int = 0) -> str:
    try:
        return datetime(y, mo, d, h, mi, se, tzinfo=VN_TZ).isoformat()
    except ValueError:
        raise ValueError("Ngày giờ không hợp lệ.") from None


def parse_date(value: Any, required: bool = False) -> str | None:
    """-> ISO-8601 with offset. dd/MM/yyyy[ HH:mm[:ss]] and ISO without zone are Vietnam time; Excel serials accepted."""
    s = str(value if value is not None else "").strip()
    if not s:
        if required:
            raise ValueError("Thiếu ngày trong nguồn.")
        return None
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if m:
        d, mo, y, h, mi, se = (int(x) if x else 0 for x in m.groups())
        return _vn_iso(y, mo, d, h, mi, se)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?", s)
    if m:
        y, mo, d, h, mi, se = (int(x) if x else 0 for x in m.groups())
        return _vn_iso(y, mo, d, h, mi, se)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", s):
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(VN_TZ).isoformat()
        except ValueError:
            raise ValueError("Ngày giờ không hợp lệ.") from None
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s) and 20000 <= float(s) <= 90000:  # Excel serial, only in mapped date columns
        return (datetime(1899, 12, 30, tzinfo=VN_TZ) + timedelta(seconds=round(float(s) * 86400))).isoformat()
    raise ValueError("Ngày phải theo dd/MM/yyyy HH:mm:ss hoặc ISO, giờ Việt Nam.")


def money(value: Any) -> int | None:
    """Whole VND; '.' groups thousands. A decimal or comma-grouped text is refused rather than guessed."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if (isinstance(value, float) and not value.is_integer()) or not 0 <= value <= 999_999_999_999:
            raise ValueError("Tiền phải là VND nguyên.")
        return int(value)
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    s = re.sub(r"₫|VND", "", s, flags=re.I).strip()
    if not re.fullmatch(r"\d+|\d{1,3}(?:\.\d{3})+", s):
        raise ValueError("Tiền phải là VND nguyên, dấu chấm phân cách nghìn.")
    n = int(s.replace(".", ""))
    if n > 999_999_999_999:
        raise ValueError("Số tiền vượt giới hạn.")
    return n


def _whole(value: Any, low: int, message: str) -> int:
    s = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value if value is not None else "").strip()
    if not s.isdigit() or not low <= int(s) <= 100_000:
        raise ValueError(message)
    return int(s)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def text_of(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


# ----------------------------------------------------------------------------- one row

def normalize_row(raw: dict[str, Any], mapping: dict[str, str], ambiguous: dict[str, list[str]], kind: str, number: int) -> tuple[dict, list[str]]:
    def cell(key: str) -> Any:
        h = mapping.get(key)
        return raw.get(h) if h else None

    def get(key: str) -> str:
        return text_of(cell(key))

    for key in REQUIRED[kind]:
        if key not in mapping:
            why = "Có nhiều cột cùng nghĩa" if key in ambiguous else "Thiếu cột"
            raise ValueError(f"{why} “{FIELDS[key][0]}”; hãy chọn ánh xạ cột.")
    order = identifier(cell("order"), kind != "warehouse_receipt")
    tracking = identifier(cell("tracking")).upper()
    if tracking and valid_code(tracking):
        raise ValueError("Mã vận đơn phải có 4–80 ký tự hợp lệ.")
    sku = identifier(cell("sku") if get("sku") else cell("sellerSku"))
    warnings: list[str] = []
    if kind == "warehouse_receipt":
        if not tracking and not order:
            raise ValueError("Cần mã vận đơn hoặc mã đơn hàng chính xác.")
        quantity = _whole(cell("quantity"), 0, "Số lượng nhận không hợp lệ.") if get("quantity") else None
        if not tracking:
            warnings.append("Chưa có vận đơn; chỉ ghép theo mã đơn khi có đúng một hồ sơ và SKU/số lượng đủ xác minh.")
        return {"row": number, "tracking": tracking, "order": order, "sku": sku, "quantity": quantity,
                "received_at": parse_date(cell("receivedAt"), True), "employee": get("employee")[:150], "courier": get("courier")[:200],
                "source_carrier": get("carrier")[:150], "note": get("note")[:2000]}, warnings
    quantity = _whole(cell("quantity"), 1, "Số lượng yêu cầu phải là số nguyên dương.")
    request = identifier(cell("request"), True) if kind == "customer_return" else f"DF:{order}"
    if not sku:
        warnings.append("Thiếu SKU; chưa thể đối soát đủ sản phẩm theo mã.")
    if not tracking:
        warnings.append("Thiếu mã vận đơn; cần xác minh trước khi ghép nhận tự động.")
    requested = parse_date(next((cell(k) for k in ("requested", "cancelledAt", "platformUpdated", "orderedAt") if get(k)), None), True)
    if not get("status") or (kind == "customer_return" and not get("type")):
        raise ValueError("Thiếu trạng thái / loại yêu cầu.")
    meta: dict[str, Any] = {}
    for key, out in (("orderedAt", "ordered_at"), ("cancelledAt", "cancelled_at"), ("platformUpdated", "platform_updated"),
                     ("approvedAt", "approved_at"), ("refundTime", "refund_time"), ("shippedAt", "shipped_at"), ("handedAt", "handed_at")):
        meta[out] = parse_date(cell(key))
    meta["refund_amount"] = money(cell("refundAmount"))
    meta["return_value"] = money(cell("returnValue"))
    for key, out in (("shippingStatus", "shipping_status"), ("reason", "reason"), ("note", "note"), ("color", "color"), ("size", "size")):
        meta[out] = get(key)[:500]
    meta["original_tracking"] = normalize_code(get("originalTracking"))[:80]
    seller_sku = identifier(cell("sellerSku"))
    variant = get("variant")[:300]
    line_id = identifier(cell("lineId"))
    row = {"row": number, "request": request, "order": order, "sku": sku, "seller_sku": seller_sku,
           "name": get("name")[:500] or "Chưa có tên sản phẩm", "variant": variant, "quantity": quantity, "tracking": tracking,
           "requested": requested, "status": get("status")[:150], "substatus": get("substatus")[:150],
           "type": get("type")[:150] if kind == "customer_return" else "Giao hàng thất bại",
           "unit_amount": money(cell("unitAmount")), "order_amount": money(cell("orderAmount")),
           "source_carrier": get("carrier")[:150], "meta": meta, "item_key": _digest([sku, variant, line_id]), "warnings": warnings}
    return row, warnings


# ----------------------------------------------------------------------------- a whole sheet

def find_header(rows: list[list[Any]], kind: str, manual: dict[str, str] | None) -> int:
    """Index of the first row (of the first 30) that names the most required fields (at least one)."""
    best, best_score = -1, 0
    for i, r in enumerate(rows[:30]):
        headers = [text_of(h) for h in r]
        mapping, ambiguous = resolve_mapping(headers, manual, kind)
        score = sum(1 for k in REQUIRED[kind] if k in mapping or k in ambiguous) * 10 + len(mapping)
        identifies = any(k in mapping or k in ambiguous for k in ("order", "tracking", "request"))
        if identifies and len(mapping) >= 2 and score > best_score:
            best, best_score = i, score
    return best


def analyze(rows: list[list[Any]], kind: str, manual: dict[str, str] | None = None) -> dict:
    """Parse one sheet. Never raises for bad data: file level problems are returned in ``fatal``, row problems in ``errors``."""
    out: dict[str, Any] = {"fatal": "", "headers": [], "mapping": {}, "ambiguous": {}, "rows": [], "errors": [], "warnings": [],
                           "duplicates": 0, "total": 0, "tiktok": False}
    if kind not in KINDS:
        out["fatal"] = "Loại nguồn không hợp lệ."
        return out
    hi = find_header(rows, kind, manual)
    if hi < 0:
        out["fatal"] = "Không tìm thấy dòng tiêu đề có mã đơn hàng / mã vận đơn trong 30 dòng đầu."
        return out
    headers = [text_of(h) for h in rows[hi]]
    body = [(n, r) for n, r in enumerate(rows[hi + 1:], start=hi + 2) if any(text_of(v) for v in r)]
    keep = [i for i, h in enumerate(headers) if h or any(i < len(r) and text_of(r[i]) for _, r in body)]
    headers = [headers[i] for i in keep]
    if not headers or len(headers) > MAX_COLUMNS or any(not h for h in headers) or len(set(headers)) != len(headers):
        out["fatal"] = f"Tiêu đề cột phải duy nhất, không trống, tối đa {MAX_COLUMNS} cột."
        return out
    if not body:
        out["fatal"] = "File có tiêu đề nhưng không có dòng dữ liệu."
        return out
    if len(body) > MAX_ROWS:
        out["fatal"] = f"File vượt {MAX_ROWS:,} dòng; hãy tách nhỏ file."
        return out
    mapping, ambiguous = resolve_mapping(headers, manual, kind)
    out.update(headers=headers, mapping=mapping, ambiguous=ambiguous, total=len(body),
               tiktok=all(any(fold(h) == fold(m) for h in headers) for m in TIKTOK_MARKERS))
    parsed: list[dict] = []
    for n, r in body:
        raw = {h: (r[i] if i < len(r) else None) for h, i in zip(headers, keep)}
        shown = {h: text_of(v) for h, v in raw.items()}
        try:
            row, warns = normalize_row(raw, mapping, ambiguous, kind, n)
            row["raw"] = shown
            parsed.append(row)
            out["warnings"] += [{"row": n, "message": w} for w in warns]
        except ValueError as e:
            out["errors"].append({"row": n, "message": str(e), "raw": shown})
    kept, bad = _dedupe(parsed, kind)
    out["duplicates"] = len(parsed) - len(kept)
    for row, message in bad:
        out["errors"].append({"row": row["row"], "message": message, "raw": row["raw"]})
    bad_rows = {r["row"] for r, _ in bad}
    out["rows"] = [r for r in kept if r["row"] not in bad_rows]
    out["errors"].sort(key=lambda e: e["row"])
    return out


def group_key(row: dict, kind: str) -> str:
    return f"{row['tracking']}|{row['order']}" if kind == "warehouse_receipt" else row["request"]


def _dedupe(rows: list[dict], kind: str) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Drop exact copies of a line; flag groups whose lines contradict each other (never merged or dropped silently)."""
    seen: set[str] = set()
    kept: list[dict] = []
    for r in rows:
        sig = _digest({k: v for k, v in r.items() if k not in ("row", "warnings")})
        if sig not in seen:
            seen.add(sig)
            kept.append(r)
    groups: dict[str, list[dict]] = {}
    for r in kept:
        groups.setdefault(group_key(r, kind), []).append(r)
    bad: list[tuple[dict, str]] = []
    for lines in groups.values():
        distinct = lambda k: len({x[k] for x in lines})  # noqa: E731, B023
        if kind == "warehouse_receipt":
            if distinct("received_at") > 1 or distinct("source_carrier") > 1 or distinct("sku") != len(lines):
                bad += [(x, "Bằng chứng nhận cùng mã có SKU hoặc giờ/hãng mâu thuẫn; xác minh trước khi nhập.") for x in lines]
        elif distinct("order") > 1 or distinct("item_key") != len(lines) or distinct("status") > 1 or distinct("type") > 1:
            bad += [(x, "Hồ sơ có dòng SKU, mã đơn hoặc trạng thái mâu thuẫn; cần mã dòng riêng và xác minh, không tự gộp.") for x in lines]
    return kept, bad


def clean_code(raw: Any) -> str:
    """Order codes read from already imported marketplace rows: whitespace removed, upper-case."""
    return re.sub(r"\s+", "", text_of(raw)).upper()
