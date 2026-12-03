"""Pure parsing of return source files (follows the reference app the team already uses).

Three kinds of source:
  * customer_return   - platform "return / refund" export (one case per Return Order ID);
  * delivery_failed   - platform order export for parcels that failed to deliver (one case per order, request id DF:<order>);
  * warehouse_receipt - the warehouse's own list of parcels physically received (SaleWork style).

Columns are matched by their FULL name (accent / case / punctuation insensitive), never by substring: "Original Logistics
Tracking ID" must never be read as the return tracking code. Two columns with the same meaning are ambiguous and need a
manual mapping. A file with any invalid row is not imported at all.

V25 additions: Shopee files (Vietnamese headers, one case per "Mã số khiếu nại" or per cancelled order), the cancelled-order filter
of TikTok failed-delivery files, and the "Vấn đề gửi hàng và kho vận" source (see the bottom of this file).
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
    "request": ("Mã yêu cầu trả hàng", ("Return Order ID", "Return Request ID", "Mã yêu cầu trả hàng", "Mã yêu cầu hoàn", "Return ID",
                                        "Mã số khiếu nại")),
    "order": ("Mã đơn hàng", ("Order ID", "Mã đơn hàng", "Mã đơn", "Order Code", "Mã đơn hàng gốc")),
    "tracking": ("Mã vận đơn", ("Return Logistics Tracking ID", "Return Tracking Number", "Mã vận đơn hoàn trả", "Mã vận đơn hoàn",
                                "Tracking ID", "Tracking Number", "Mã vận đơn", "Mã vận chuyển", "Mã vận đơn trả hàng")),
    "originalTracking": ("Vận đơn giao ban đầu", ("Original Logistics Tracking ID", "Mã vận đơn giao ban đầu", "Mã vận đơn giao hàng")),
    "carrier": ("Đơn vị vận chuyển", ("Return Logistics Provider", "Shipping Provider Name", "Shipping Provider", "Logistics Provider",
                                      "Carrier", "Đơn vị vận chuyển", "Hãng vận chuyển")),
    "requested": ("Ngày phát sinh hoàn", ("Time Requested", "Return Requested Time", "Return Time", "Ngày yêu cầu", "Ngày phát sinh hoàn", "Ngày hoàn",
                                          "Thời gian khiếu nại")),
    "orderedAt": ("Ngày tạo đơn", ("Created Time", "Order Created Time", "Ngày tạo đơn", "Ngày đặt hàng")),  # Shopee: Ngày đặt hàng
    "cancelledAt": ("Ngày hủy", ("Cancelled Time", "Canceled Time", "Cancel Time", "Ngày hủy", "Thời gian hủy", "Ngày hủy thành công")),
    "platformUpdated": ("Thời gian cập nhật trạng thái", ("Return Updated Time", "Updated Time", "Update Time", "Thời gian cập nhật trạng thái", "Ngày cập nhật")),
    "status": ("Trạng thái trên sàn", ("Return Status", "Order Status", "Trạng thái đơn hàng", "Trạng thái đơn", "Trạng thái trả hàng", "Trạng thái",
                                       "Trạng thái Trả hàng/Hoàn tiền")),
    "substatus": ("Trạng thái chi tiết", ("Return Sub Status", "Order Substatus", "Order Sub Status", "Trạng thái chi tiết")),
    "shippingStatus": ("Trạng thái vận chuyển", ("Shipping Status", "Logistics Status", "Delivery Status", "Trạng thái vận chuyển", "Trạng thái giao hàng")),
    "type": ("Loại yêu cầu", ("Return Type", "Refund Type", "Loại yêu cầu", "Loại hoàn", "Loại trả hàng", "Phương án")),
    "reason": ("Lý do hoàn", ("Return Reason", "Cancel Reason", "Cancellation Reason", "Lý do hủy", "Lý do hoàn", "Lý do trả hàng",
                              "Lí do Trả hàng/Hoàn tiền", "Lý do Trả hàng/Hoàn tiền")),
    "sku": ("Mã sản phẩm / SKU", ("SKU ID", "Product ID", "Mã sản phẩm", "Mã SKU", "SKU", "SKU sản phẩm")),
    "sellerSku": ("SKU của shop", ("Seller SKU", "Seller SKU ID", "SKU phân loại", "SKU người bán", "SKU phân loại hàng")),
    "name": ("Tên sản phẩm", ("Product Name", "Tên sản phẩm", "Tên hàng")),
    "variant": ("Phân loại", ("SKU Name", "Variation", "Phân loại", "Tên phân loại", "Phân loại hàng", "Tên phân loại hàng")),
    "lineId": ("Mã dòng sản phẩm", ("Order Line ID", "Return Line ID", "Mã dòng sản phẩm")),
    "color": ("Màu", ("Color", "Colour", "Màu", "Màu sắc")),
    "size": ("Size", ("Size", "Kích cỡ", "Kích thước")),
    "quantity": ("Số lượng", ("Return Quantity", "Quantity", "Số lượng yêu cầu trả", "Số lượng", "SL", "Số lượng Hoàn")),
    "unitAmount": ("Đơn giá sản phẩm", ("Return unit price", "Unit Price", "SKU Unit Original Price", "Đơn giá", "Giá sản phẩm", "Đơn Giá")),
    "orderAmount": ("Giá trị đơn hàng", ("Order Amount", "Order Value", "Tổng tiền đơn hàng", "Giá trị đơn hàng", "Giá trị đơn", "Tổng Giá Trị",
                                         "Tổng giá trị đơn hàng (VND)")),
    "refundAmount": ("Tiền đã hoàn cho khách", ("Refund Amount", "Actual Refund Amount", "Số tiền thực tế hoàn", "Số tiền đã hoàn", "Tiền đã hoàn",
                                               "Tổng số tiền Hoàn trả")),
    "returnValue": ("Giá trị hàng hoàn", ("Return Product Amount", "Return Value", "Giá trị hàng hoàn")),
    "approvedAt": ("Ngày phê duyệt", ("Return Approved Time", "Approved Time", "Ngày phê duyệt")),
    "refundTime": ("Ngày hoàn tiền", ("Refund Time", "Ngày hoàn tiền")),
    "shippedAt": ("Ngày vận chuyển", ("Shipped Time", "Return Shipped Time", "Ngày gửi hàng hoàn", "Ngày vận chuyển", "Thời gian giao hàng",
                                      "Ngày xuất hàng")),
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


def analyze(rows: list[list[Any]], kind: str, manual: dict[str, str] | None = None, options: dict | None = None) -> dict:
    """Parse one sheet. Never raises for bad data: file level problems are returned in ``fatal``, row problems in ``errors``,
    rows that are deliberately not imported (V25 failed-order rules) in ``excluded``."""
    out: dict[str, Any] = {"fatal": "", "headers": [], "mapping": {}, "ambiguous": {}, "rows": [], "errors": [], "warnings": [],
                           "duplicates": 0, "total": 0, "tiktok": False, "shopee": "", "excluded": [], "options": {}}
    try:
        opts = import_options(options)
    except ValueError as e:
        out["fatal"] = str(e)
        return out
    out["options"] = opts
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
    shopee = detect_shopee(headers)
    if shopee:  # Shopee exports repeat a few headers (two "Trạng thái trả hàng"): the repeats are kept as name__2, name__3
        headers = unique_shopee_headers(headers)
    if not headers or len(headers) > MAX_COLUMNS or any(not h for h in headers) or len(set(headers)) != len(headers):
        out["fatal"] = f"Tiêu đề cột phải duy nhất, không trống, tối đa {MAX_COLUMNS} cột."
        return out
    if shopee and shopee != ("returns" if kind == "customer_return" else "failed" if kind == "delivery_failed" else shopee):
        out["fatal"] = ("File là danh sách Trả hàng/Hoàn tiền của Shopee; hãy chọn loại nguồn “Trả hàng – Hoàn tiền”." if shopee == "returns" else
                        "File là danh sách đơn hủy / giao không thành công của Shopee; hãy chọn loại nguồn “Đơn giao thất bại”.")
        return out
    if not body:
        out["fatal"] = "File có tiêu đề nhưng không có dòng dữ liệu."
        return out
    if len(body) > MAX_ROWS:
        out["fatal"] = f"File vượt {MAX_ROWS:,} dòng; hãy tách nhỏ file."
        return out
    mapping, ambiguous = resolve_mapping(headers, manual, kind)
    out.update(headers=headers, mapping=mapping, ambiguous=ambiguous, total=len(body), shopee=shopee,
               tiktok=all(any(fold(h) == fold(m) for h in headers) for m in TIKTOK_MARKERS))
    group_label = LOGISTICS_GROUPS[opts["logistics_group"]] if opts["source_mode"] == "logistics" else ""
    tiktok_filter = kind == "delivery_failed" and not shopee and not group_label and all(k in mapping for k in ("status", "reason", "shippedAt"))
    parsed: list[dict] = []
    for n, r in body:
        raw = {h: (r[i] if i < len(r) else None) for h, i in zip(headers, keep)}
        shown = {h: text_of(v) for h, v in raw.items()}
        try:
            if shopee:
                row, warns, drop = normalize_shopee_row(raw, shopee, n, opts)
            else:
                drop = tiktok_failed_decision(raw, mapping) if tiktok_filter and not opts["include_excluded"] else None
                row, warns = (None, []) if drop else normalize_row(raw, mapping, ambiguous, kind, n)
            if drop:
                out["excluded"].append({"row": n, **drop})
                continue
            row["raw"] = shown
            if group_label:
                row["logistics_group"] = group_label
            elif row.get("override"):
                row["logistics_group"] = OVERRIDE_GROUP
            parsed.append(row)
            out["warnings"] += [{"row": n, "message": w} for w in warns]
        except ValueError as e:
            out["errors"].append({"row": n, "message": str(e), "raw": shown})
    shopee_bad: list[tuple[dict, str]] = []
    if shopee:
        parsed, shopee_bad = merge_shopee_units(parsed)
    kept, bad = _dedupe(parsed, kind)
    bad += shopee_bad
    out["duplicates"] = len(parsed) - len(kept)
    out["total"] = len(body)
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


# ============================================================================= V25 sources: options, Shopee, failed-order filters

LOGISTICS_GROUPS = {"mixed": "Nhiều vấn đề / cần xác minh", "returning": "Đang trả lại cho người bán", "returned": "Đã trả lại cho nhà bán hàng",
                    "delivery_failed": "Giao hàng đến khách hàng không thành công", "return_failed": "Trả hàng cho người bán không thành công",
                    "lost": "Gói hàng bị thất lạc", "damaged": "Gói hàng bị hư hỏng", "cancelled": "Kiện hàng đã hủy"}
OVERRIDE_GROUP = "Ngoài điều kiện · Cần xác minh"
SHOPEE_REPEATED = ("trangthaitrahang", "tinhthanhpho")  # headers Shopee prints twice


def import_options(raw: dict | None) -> dict:
    """V25 importOptions: ``source_mode`` standard | logistics ("Vấn đề gửi hàng và kho vận", needs ``logistics_confirmed``),
    ``logistics_group`` (a key of LOGISTICS_GROUPS) and ``include_excluded`` (also import failed-order rows the V25 filter drops)."""
    raw = raw or {}
    include = raw.get("include_excluded")
    if include is not None and not isinstance(include, bool):
        raise ValueError("Lựa chọn nhập bổ sung phải là ô xác nhận bật hoặc tắt.")
    mode = raw.get("source_mode") or "standard"
    if mode not in ("standard", "logistics"):
        raise ValueError("Chọn nguồn file TikTok hợp lệ.")
    if mode == "logistics" and raw.get("logistics_confirmed") is not True:
        raise ValueError("Xác nhận file xuất từ mục Vấn đề gửi hàng và kho vận trước khi nhập nhóm này.")
    group = (raw.get("logistics_group") or "mixed") if mode == "logistics" else "mixed"
    if group not in LOGISTICS_GROUPS:
        raise ValueError("Nhóm vấn đề kho vận không hợp lệ.")
    return {"source_mode": mode, "logistics_group": group, "logistics_confirmed": mode == "logistics", "include_excluded": include is True}


def detect_shopee(headers: list[str]) -> str:
    """'returns' | 'failed' | '' from the Vietnamese Shopee headers (V25 detectSource). A generic file with only the four common
    columns is not taken for Shopee: the failed-order layout needs one Shopee-only column."""
    names = {fold(h) for h in headers}
    if {"madonhang", "masokhieunai", "soluonghoan"} <= names:
        return "returns"
    if {"madonhang", "trangthaidonhang", "mavandon", "soluong"} <= names and names & {"makienghang", "ngayhuythanhcong", "skuphanloaihang"}:
        return "failed"
    return ""


def unique_shopee_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for h in headers:
        k = fold(h)
        seen[k] = seen.get(k, 0) + 1
        out.append(h if seen[k] == 1 or k not in SHOPEE_REPEATED or not h else f"{h}__{seen[k]}")
    return out


def tiktok_failed_decision(raw: dict[str, Any], mapping: dict[str, str]) -> dict | None:
    """V25 failedImportDecision for a TikTok order export of failed deliveries: only cancelled orders (Đã hủy) that either failed to
    deliver (reason "Giao gói hàng thất bại") or were handed to the carrier (Shipped Time) are goods that may come back."""
    def get(k: str) -> str:
        return text_of(raw.get(mapping[k]))
    status, sub, reason = get("status"), get("substatus") if "substatus" in mapping else "", get("reason")
    if status != "Đã hủy":
        return {"code": "not_cancelled", "status": status, "substatus": sub, "message": "Chưa có trạng thái Đã hủy; không đủ dữ liệu xác định đơn bom/hoàn về."}
    if reason != "Giao gói hàng thất bại" and not get("shippedAt"):
        return {"code": "cancelled_before_shipping", "status": status, "substatus": sub,
                "message": "Đơn hủy chưa có thời gian xuất kho hoặc lý do giao thất bại."}
    return None


def exclusion_summary(excluded: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for e in excluded:
        g = groups.setdefault((e["code"], e["status"], e["substatus"]), {"code": e["code"], "status": e["status"], "substatus": e["substatus"],
                                                                         "message": e["message"], "count": 0})
        g["count"] += 1
    return list(groups.values())


def shopee_money(value: Any) -> int | None:
    """Shopee prints money as text with two decimals ("300000.00"). Whole VND only: any other fraction is refused."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("Tiền phải là VND nguyên.")
        return money(int(value))
    s = str(value if value is not None else "").strip()
    if not s or s in ("-", "--", "N/A", "n/a"):
        return None
    m = re.fullmatch(r"(\d+)(?:[.,]0{1,2})?", re.sub(r"₫|VND|\s", "", s, flags=re.I))
    if m:
        return money(int(m.group(1)))
    return money(s)


_PRODUCT_CODE = re.compile(r"(?:MIU|MAN)\d{2,4}", re.I)


def shopee_product_code(primary: str, variant: str, name: str) -> tuple[str, str]:
    """V25 productCode: the product SKU; else a MIU/MAN code found in the variation SKU or the product name; else the variation SKU;
    else a stable temporary id made from the name (disclosed in the source label)."""
    if primary:
        return identifier(primary, True), "SKU sản phẩm"
    found = _PRODUCT_CODE.search(variant) or _PRODUCT_CODE.search(name)
    if found:
        return found.group(0).upper(), "SKU phân loại" if _PRODUCT_CODE.search(variant) else "Tên sản phẩm"
    if variant:
        return identifier(variant, True), "SKU phân loại"
    if not name:
        raise ValueError("Thiếu cả SKU và tên sản phẩm Shopee.")
    h = 2166136261
    for ch in name:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return f"Chưa có SKU · {h:x}", "Định danh tạm từ tên sản phẩm"


def normalize_shopee_row(raw: dict[str, Any], flavour: str, number: int, opts: dict) -> tuple[dict | None, list[str], dict | None]:
    """One row of a Shopee export -> (row, warnings, excluded). Mirrors V25 src/shopee-import.mjs.

    returns: one case per "Mã số khiếu nại"; refund-only (Phương án = Hoàn tiền ngay...) and rejected ("từ chối" / "yêu cầu đã hủy")
    requests are recognised and need no parcel. failed: one case per order (DF:<order>), only cancelled orders that were shipped
    (a tracking code and a shipping time) or whose status says delivery failed; other rows are listed as excluded unless the
    user asked to import them (``include_excluded``), then they wait for a manager's verification."""
    folded = {fold(h): h for h in raw}

    def get(*names: str) -> str:
        for n in names:
            h = folded.get(fold(n))
            if h is not None:
                v = text_of(raw[h])
                if v and v not in ("-", "--", "N/A", "n/a"):
                    return v
        return ""

    returns = flavour == "returns"
    order = identifier(get("Mã đơn hàng"), True)
    request = identifier(get("Mã số khiếu nại"), True) if returns else f"DF:{order}"
    status_src = get("Trạng thái Trả hàng/Hoàn tiền") if returns else get("Trạng Thái Đơn Hàng")
    tracking_out = identifier(get("Mã vận đơn giao hàng") if returns else get("Mã vận đơn")).upper()
    tracking_back = identifier(get("Mã vận đơn trả hàng")).upper() if returns else ""
    package = identifier(get("Mã Kiện Hàng")) if not returns else ""
    override = False
    if not returns:
        evidence = tracking_out and get("Thời gian giao hàng", "Ngày xuất hàng", "Ngày giao hàng nội địa")
        delivery_failed = re.search(r"giao.*(?:không thành công|thất bại)", status_src, re.I) is not None
        if not ((status_src == "Đã hủy" and evidence) or delivery_failed):
            drop = {"code": "shopee_not_failed", "status": status_src, "substatus": "",
                    "message": "Chưa có đủ dấu hiệu đơn Shopee giao không thành công hoặc đã gửi rồi hủy."}
            if not opts["include_excluded"]:
                return None, [], drop
            override = True
    name = get("Tên sản phẩm")
    variant = get("Phân loại hàng" if returns else "Tên phân loại hàng")[:300]
    variant_sku = get("SKU phân loại" if returns else "SKU phân loại hàng")
    code, code_source = shopee_product_code(get("SKU sản phẩm"), variant_sku, name)
    qty_text = get("Số lượng Hoàn" if returns else "Số lượng")
    qty = _whole(qty_text, 0, "Số lượng Shopee phải là số nguyên từ 0 đến 10.000.") if qty_text else 0
    if qty > 10_000:
        raise ValueError("Số lượng Shopee phải là số nguyên từ 0 đến 10.000.")
    ordered = parse_date(get("Ngày đặt hàng"))
    requested_src = parse_date(get("Thời gian khiếu nại")) if returns else None
    cancelled = None if returns else parse_date(get("Ngày hủy thành công"))
    method = get("Phương án")
    refund_only = returns and re.search(r"hoàn tiền ngay|chỉ hoàn tiền|hoàn tiền không", method, re.I) is not None and \
        re.search(r"trả hàng\s*[&và]", method, re.I) is None
    rejected = returns and re.search(r"từ chối|(?:hủy|huỷ).*yêu cầu|yêu cầu.*(?:hủy|huỷ)", status_src, re.I) is not None
    logistics = " · ".join(x for x in (get("Trạng thái trả hàng"), get("Trạng thái trả hàng__2")) if x) if returns else ""
    reported = bool(returns and not refund_only and re.search(r"giao hàng hoàn trả thành công|đã giao.*người bán", logistics, re.I))
    warnings: list[str] = []
    if refund_only and qty == 0:
        qty = 1
        warnings.append("Số lượng hoàn bằng 0 ở yêu cầu chỉ hoàn tiền: dùng 1 cho dòng hàng (không cần nhận kho).")
    if qty < 1:
        raise ValueError("Số lượng Shopee phải là số nguyên dương.")
    if returns:
        if requested_src is None:
            raise ValueError("Thiếu thời gian khiếu nại của yêu cầu Shopee.")
        requested, date_source = requested_src, "Time Requested"
    else:
        requested = cancelled or ordered
        date_source = "Cancelled Time" if cancelled else "Created Time" if ordered else "missing"
        if requested is None:
            raise ValueError("Thiếu cả ngày hủy và ngày đặt hàng của đơn Shopee.")
    if tracking_back and valid_code(tracking_back):
        raise ValueError("Mã vận đơn trả hàng phải có 4–80 ký tự hợp lệ.")
    if tracking_out and valid_code(tracking_out):
        raise ValueError("Mã vận đơn phải có 4–80 ký tự hợp lệ.")
    code_tracking = tracking_back or tracking_out  # V25: the return code added later wins over the outbound one
    if not code_tracking:
        warnings.append("Thiếu mã vận đơn; cần xác minh trước khi ghép nhận tự động.")
    elif returns and not tracking_back and not refund_only and not rejected:
        warnings.append("Chưa có mã vận đơn trả hàng: tạm dùng mã vận đơn giao hàng.")
    status = "Refund rejected" if rejected else "Completed" if refund_only else status_src
    sub = status_src if status != status_src else ""
    reason = get("Lí do Trả hàng/Hoàn tiền", "Lý do Trả hàng/Hoàn tiền") if returns else "Giao hàng không thành công"
    meta = {"ordered_at": ordered, "cancelled_at": cancelled, "shipped_at": None if returns else parse_date(get("Thời gian giao hàng", "Ngày xuất hàng")),
            "platform_updated": None, "approved_at": None, "refund_time": None, "handed_at": None,
            "refund_amount": shopee_money(get("Tổng số tiền Hoàn trả")) if returns else None, "return_value": None,
            "shipping_status": logistics[:500], "reason": reason[:500],
            "note": " ".join(x for x in (get("Ghi chú của Người mua khi trả hàng", "Nhận xét từ Người mua"), get("Ghi chú của Người bán", "Ghi chú")) if x)[:500],
            "color": "", "size": "", "original_tracking": tracking_out if tracking_back else "", "package": package}
    carrier = (get("Đơn vị vận chuyển trả hàng") or get("Đơn vị vận chuyển giao hàng")) if returns else (get("Đơn Vị Vận Chuyển") or get("Đơn vị vận chuyển giao hàng"))
    amount = shopee_money(get("Tổng Giá Trị") if returns else get("Tổng giá trị đơn hàng (VND)"))
    row = {"row": number, "request": request, "order": order, "sku": variant_sku and identifier(variant_sku) or "", "seller_sku": code,
           "name": name[:500] or "Chưa có tên sản phẩm", "variant": variant, "quantity": qty, "tracking": code_tracking, "requested": requested,
           "status": status[:150], "substatus": (sub or logistics)[:150],
           "type": ("Refund only" if refund_only else "Return and refund") if returns else "Giao hàng thất bại",
           "unit_amount": shopee_money(get("Đơn Giá")) if returns else None, "order_amount": amount, "source_carrier": carrier[:150], "meta": meta,
           "item_key": _digest([code, variant, package]), "warnings": warnings, "override": override,
           "v25": {"package_id": package, "buyer_username": get("Người Mua")[:150], "customer_name": "" if returns else get("Tên Người nhận")[:250],
                   "v25_import_source": ("Shopee · Trả hàng / Hoàn tiền" if returns else "Shopee · Nhập bổ sung theo xác nhận" if override
                                         else "Shopee · Giao hàng không thành công"),
                   "v25_return_sub_type": "Refund only" if refund_only else "Return and refund" if returns else "Giao hàng không thành công",
                   "product_code_source": code_source, "tracking_source": ("Shopee · Mã vận đơn giao hàng / Mã vận đơn trả hàng" if returns else "Shopee · Mã vận đơn"),
                   "v25_tracking_id": tracking_out[:80], "v25_return_tracking_id": tracking_back[:80], "reporting_date_source": date_source,
                   "reporting_date_fallback": date_source in ("Created Time", "missing"), "platform_return_status": status_src[:150] if returns else "",
                   "source_return_logistics_status": logistics[:200], "platform_return_reported": True if reported else None,
                   "platform_return_reported_at": parse_date(get("Thời gian hoàn trả hàng thành công")) if reported else None,
                   "delivery_status": ("Cần xác minh kho vận" if override else "Sàn báo đã trả nhưng ĐVVC chưa trả" if reported
                                       else "Đang giao hoàn" if returns and not refund_only and not rejected else "")}}
    return row, warnings, None


def merge_shopee_units(rows: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Shopee prints one row per unit: rows with the same case and line key are one line whose quantity is the sum (V25). Rows of one
    line that disagree on amount, status or tracking are refused, never merged."""
    merged: dict[tuple, dict] = {}
    bad: list[tuple[dict, str]] = []
    for r in rows:
        key = (r["request"], r["item_key"])
        old = merged.get(key)
        if old is None:
            merged[key] = dict(r)
            continue
        if any(old[k] != r[k] for k in ("order_amount", "status", "tracking", "order")):
            bad.append((r, "Các dòng cùng sản phẩm Shopee có giá trị/trạng thái/vận đơn mâu thuẫn. Kiểm tra file nguồn."))
            continue
        old["quantity"] += r["quantity"]
    return list(merged.values()), bad
