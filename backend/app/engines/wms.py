"""Pure business rules of the WMS module (no DB, no I/O): code normalisation, carrier inference, scan decisions,
handover rules and small helpers used by reconcile / stats."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable

from .common import norm

VN_TZ = timezone(timedelta(hours=7))  # Vietnam has no DST
TZ_NAME = "Asia/Ho_Chi_Minh"

STATUS_LABEL = {"created": "Đã tạo", "scanned": "Đã quét xuất kho", "handed_over": "Đã bàn giao", "cancelled": "Đã hủy"}
MAX_CODE_LEN = 80

_WS = re.compile(r"\s+")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def normalize_code(raw: Any) -> str:
    """Scanner input -> canonical tracking code: control chars and whitespace removed, upper-case."""
    s = _CTRL.sub("", str(raw if raw is not None else ""))
    return _WS.sub("", s).upper()


def valid_code(code: str) -> str | None:
    """Error message for an unusable tracking code, else None."""
    if not code:
        return "Mã vận đơn trống."
    if len(code) > MAX_CODE_LEN:
        return f"Mã vận đơn dài quá {MAX_CODE_LEN} ký tự."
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


# ---------------------------------------------------------------- scan decision

def decide_scan(status: str | None, create_if_missing: bool) -> str:
    """Result code for scanning a tracking code whose current shipment status is ``status`` (None = unknown code)."""
    if status is None:
        return "ok_new" if create_if_missing else "not_found"
    if status == "created":
        return "ok"
    if status in ("scanned", "handed_over"):
        return "duplicate"
    return "rejected"  # cancelled (or anything unexpected)


SCAN_MESSAGES = {
    "ok": "Đã quét xuất kho.",
    "ok_new": "Vận đơn chưa có trong hệ thống: đã tạo mới và ghi nhận quét (chưa gắn đơn hàng).",
    "duplicate": "Vận đơn đã được quét trước đó.",
    "rejected": "Vận đơn đã bị hủy: không được xuất kho.",
    "not_found": "Không tìm thấy vận đơn trong hệ thống.",
}


def pick_shift(assignments: list[dict], now_local: datetime, warehouse_id: int | None = None) -> dict | None:
    """assignments of ONE staff on the local day: [{shift_id, start, end, warehouse_id}] (start/end are datetime.time).
    Prefer one whose window contains now (night shifts wrap midnight) and whose warehouse matches; else the first."""
    if not assignments:
        return None
    t = now_local.time()

    def inside(a: dict) -> bool:
        s, e = a["start"], a["end"]
        return s <= t < e if s < e else (t >= s or t < e)

    def score(a: dict) -> tuple[int, int]:
        wh = 0 if (warehouse_id is None or a.get("warehouse_id") in (None, warehouse_id)) else 1
        return (0 if inside(a) else 1, wh)

    return sorted(assignments, key=score)[0]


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
    errs: list[str] = []
    if expected < 1:
        errs.append("Phiếu bàn giao chưa có vận đơn nào.")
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
