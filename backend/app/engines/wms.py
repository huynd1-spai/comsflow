"""Pure business rules of the WMS module (no DB, no I/O): code normalisation, carrier inference, scan decisions,
handover rules and small helpers used by reconcile / stats."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable

from .common import norm

VN_TZ = timezone(timedelta(hours=7))  # Vietnam has no DST
TZ_NAME = "Asia/Ho_Chi_Minh"

STATUS_LABEL = {"created": "Chờ quét", "scanned": "Đã tít đơn", "handed_over": "Đã bàn giao", "cancelled": "Đã hủy"}
HOLD_LABEL = {"blocked": "Chặn xuất kho", "review": "Cần kiểm tra"}
MAX_CODE_LEN = 80
# A tracking code is 4-80 printable ASCII characters. Anything else (typically a Vietnamese keyboard layout mangling a
# scanner's keystrokes) is refused instead of being stored.
TRACKING_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{3,79}$")
INVALID_CODE_MESSAGE = ("Mã vận đơn không hợp lệ: cần 4–80 ký tự A–Z, 0–9, dấu . _ - . "
                        "Nếu đang dùng súng quét, hãy chuyển bộ gõ (UniKey/EVKey) sang tiếng Anh.")

_WS = re.compile(r"\s+")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def normalize_code(raw: Any) -> str:
    """Scanner input -> canonical tracking code: a JSON QR payload is unwrapped (tracking_code / tracking_number, string
    only), control characters and whitespace are removed and ASCII input is upper-cased. Non-ASCII input is returned
    unchanged in case, so that validation rejects it."""
    s = str(raw if raw is not None else "").strip()
    if s.startswith("{"):
        try:
            payload = json.loads(s)
            value = payload.get("tracking_code") or payload.get("tracking_number")
        except (ValueError, AttributeError):
            return ""
        if not isinstance(value, str):
            return ""
        s = value
    s = _WS.sub("", _CTRL.sub("", s))
    return s.upper() if s.isascii() else s


def valid_code(code: str) -> str | None:
    """Error message for an unusable tracking code, else None."""
    if not code:
        return "Mã vận đơn trống."
    if len(code) > MAX_CODE_LEN:
        return f"Mã vận đơn dài quá {MAX_CODE_LEN} ký tự."
    if not TRACKING_RE.match(code):
        return INVALID_CODE_MESSAGE
    return None


def to_local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(VN_TZ)


def local_date(dt: datetime | None) -> date | None:
    d = to_local(dt)
    return d.date() if d else None


def day_bounds(d_from: date, d_to: date) -> tuple[datetime, datetime]:
    """[start, end) UTC-aware instants covering the local days d_from..d_to inclusive."""
    start = datetime.combine(d_from, time.min, tzinfo=VN_TZ)
    end = datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=VN_TZ)
    return start, end


# ---------------------------------------------------------------- carrier inference

def parse_prefixes(extra: dict | None) -> list[str]:
    """Partner.extra['tracking_prefixes'] (list of strings, or one comma/space separated string) -> normalised, non-empty."""
    raw = (extra or {}).get("tracking_prefixes")
    if isinstance(raw, str):
        raw = re.split(r"[,;\s]+", raw)
    if not isinstance(raw, (list, tuple)):
        return []
    return [p for p in (normalize_code(x) for x in raw) if p]


def infer_carrier(code: str, carriers: Iterable[dict]) -> dict | None:
    """carriers: [{id, name, prefixes: [..]}]. Longest matching prefix wins; a tie between carriers is ambiguous -> None."""
    best_len = 0
    best: list[dict] = []
    for c in carriers:
        for p in c.get("prefixes") or []:
            if p and code.startswith(p):
                if len(p) > best_len:
                    best_len, best = len(p), [c]
                elif len(p) == best_len and all(b["id"] != c["id"] for b in best):
                    best.append(c)
    return best[0] if len(best) == 1 else None


# ---------------------------------------------------------------- scan decision (reference order of checks)

SCAN_RESULTS = ("ok", "duplicate", "pending", "cancelled", "blocked", "warehouse_mismatch", "carrier_mismatch", "invalid")
ACCEPTED_RESULTS = ("ok", "ok_new")  # ok_new only exists in history written before unknown codes became "pending"
# results that open an exception for a person to look at
EXCEPTION_RESULTS = ("pending", "cancelled", "blocked", "warehouse_mismatch", "carrier_mismatch")
SCAN_MESSAGES = {
    "ok": "Quét đơn thành công.",
    "duplicate": "Đơn này đã được quét.",
    "pending": "Đã lưu — chờ file đối soát. Chưa tính là đã tít.",
    "cancelled": "Đơn đã hủy: không được xuất kho.",
    "blocked": "Đơn chưa đủ điều kiện xuất kho (đang chặn hoặc cần kiểm tra).",
    "warehouse_mismatch": "Vận đơn thuộc kho khác.",
    "carrier_mismatch": "Hãng vận chuyển không khớp.",
    "invalid": INVALID_CODE_MESSAGE,
}


def classify_scan(code: str, shipment: dict | None, warehouse_id: int | None, carrier_filter: Any = None) -> str:
    """shipment: {status, hold, scanned_at, warehouse_id, carrier_id} or None. The order of the checks is the rule: a parcel
    that was already scanned is a duplicate even if it was cancelled or held afterwards."""
    if valid_code(code):
        return "invalid"
    if shipment is None:
        return "pending"
    if shipment.get("scanned_at"):
        return "duplicate"
    if shipment.get("status") == "cancelled":
        return "cancelled"
    if shipment.get("status") != "created" or shipment.get("hold"):
        return "blocked"
    if shipment.get("warehouse_id") is not None and shipment["warehouse_id"] != warehouse_id:
        return "warehouse_mismatch"
    if carrier_filter and shipment.get("carrier_id") and str(shipment["carrier_id"]) != str(carrier_filter):
        return "carrier_mismatch"
    return "ok"


# ---------------------------------------------------------------- manual status adjustment

ADJUST_TARGETS = ("awaiting_scan", "scanned", "blocked", "review", "cancelled")


def adjust_error(target: str, *, scanned: bool, handed_over: bool, in_handover: bool) -> str | None:
    if target not in ADJUST_TARGETS:
        return "Trạng thái điều chỉnh không hợp lệ."
    if handed_over:
        return "Đơn đã bàn giao không thể điều chỉnh bằng thao tác này."
    if in_handover:
        return "Đơn đang thuộc phiếu bàn giao; không thể đổi trạng thái."
    if target == "scanned" and not scanned:
        return "Chưa có lịch sử quét hợp lệ."
    if target == "awaiting_scan" and scanned:
        return "Không thể xóa trạng thái đã quét. Lịch sử phải được bảo toàn."
    return None


def shift_window(day: date, start: time, end: time) -> tuple[datetime, datetime]:
    """Absolute window of a shift assigned on ``day`` (Vietnam time); end <= start means it ends the next day."""
    starts = datetime.combine(day, start, tzinfo=VN_TZ)
    ends = datetime.combine(day if end > start else day + timedelta(days=1), end, tzinfo=VN_TZ)
    return starts, ends


# ---------------------------------------------------------------- shipment rules

def can_cancel(status: str, in_handover: bool) -> str | None:
    if status == "cancelled":
        return "Vận đơn đã hủy."
    if status == "handed_over":
        return "Vận đơn đã bàn giao cho vận chuyển, không thể hủy."
    if in_handover:
        return "Vận đơn đang nằm trong phiếu bàn giao: hãy gỡ khỏi phiếu trước khi hủy."
    return None


def can_delete(status: str, scanned_at: datetime | None) -> str | None:
    if status != "created" or scanned_at is not None:
        return "Chỉ xóa được vận đơn mới tạo và chưa từng quét; vận đơn khác hãy Hủy để giữ lịch sử."
    return None


def same_carrier(a_id: Any, a_name: str, b_id: Any, b_name: str) -> bool:
    """Compatible carriers: both ids equal, or both names equal (accent-insensitive); a side with no carrier info is compatible."""
    if a_id and b_id:
        return str(a_id) == str(b_id)
    na, nb = norm(a_name or ""), norm(b_name or "")
    if na and nb:
        return na == nb
    return True


# ---------------------------------------------------------------- handover rules

def handover_add_error(handover: dict, shipment: dict) -> str | None:
    """Why ``shipment`` cannot join ``handover`` (None = can). Dict keys: handover {id, number, carrier_id, carrier_name,
    warehouse_id}, shipment {status, handover_id, handover_number, carrier_id, carrier_name, warehouse_id, tracking_code}."""
    st = shipment["status"]
    if shipment.get("hold"):
        return f"Vận đơn đang ở trạng thái “{HOLD_LABEL.get(shipment['hold'], shipment['hold'])}”."
    if st == "created":
        return "Vận đơn chưa được quét xuất kho."
    if st == "cancelled":
        return "Vận đơn đã bị hủy."
    if st == "handed_over":
        return f"Vận đơn đã bàn giao ({shipment.get('handover_number') or 'phiếu khác'})."
    hid = shipment.get("handover_id")
    if hid and str(hid) != str(handover["id"]):
        return f"Vận đơn đang nằm trong phiếu bàn giao {shipment.get('handover_number') or 'khác'}."
    sc_id, sc_name = shipment.get("carrier_id"), shipment.get("carrier_name") or ""
    if (sc_id or sc_name) and not same_carrier(handover.get("carrier_id"), handover.get("carrier_name") or "", sc_id, sc_name):
        return f"Vận đơn thuộc đơn vị vận chuyển khác ({sc_name or 'đã gán'}), không khớp với phiếu ({handover.get('carrier_name') or 'chưa rõ'})."
    sw, hw = shipment.get("warehouse_id"), handover.get("warehouse_id")
    if sw and hw and sw != hw:
        return "Vận đơn được quét ở kho khác với kho của phiếu bàn giao."
    return None


def handover_discrepancy(expected: int, carrier_count: int) -> int:
    return int(carrier_count) - int(expected)


def confirm_errors(expected: int, carrier_count: Any, note: str) -> list[str]:
    """The carrier's own count is optional (an extra check): when given and different, a reason is required."""
    errs: list[str] = []
    if expected < 1:
        errs.append("Phiếu bàn giao chưa có vận đơn nào.")
    if carrier_count is None:
        return errs
    if not isinstance(carrier_count, int) or isinstance(carrier_count, bool) or carrier_count < 0 or carrier_count > 1_000_000:
        errs.append("Số kiện vận chuyển thực nhận phải là số nguyên không âm.")
    elif carrier_count != expected and not (note or "").strip():
        errs.append("Số kiện thực nhận lệch với số kiện đã quét: bắt buộc ghi chú lý do chênh lệch.")
    return errs


def format_handover_number(d: date, seq: int) -> str:
    return f"BG-{d:%Y%m%d}-{seq:03d}"


# ---------------------------------------------------------------- stats helpers

def rate(num: float, den: float) -> float:
    """Fraction 0..1 rounded to 4 decimals; 0 when the denominator is 0."""
    return round(num / den, 4) if den else 0.0


def hours_between(a: datetime | None, b: datetime | None) -> float | None:
    if a is None or b is None:
        return None
    return round((b - a).total_seconds() / 3600, 2)
