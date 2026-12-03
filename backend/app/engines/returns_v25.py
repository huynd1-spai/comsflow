"""Pure rules taken from the team's returns app ("V25") that the ERP follows where the two differ: delivery reconciliation
statuses, redelivery, refund-only classification, report dates and the return ratio. No DB, no I/O.

Sources in the V25 code base: src/delivery-domain.mjs, server/delivery.mjs, src/redelivery-domain.mjs,
src/refund-classification.mjs, src/event-date.mjs, src/date-domain.mjs, src/reporting-domain.mjs.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

VN_TZ = timezone(timedelta(hours=7))

# ----------------------------------------------------------------------------- delivery reconciliation

PLATFORM_UNRECEIVED = "Sàn báo đã trả nhưng ĐVVC chưa trả"
REDELIVERED = "Phát lại hàng thành công"
RECEIVED_DELIVERY = "Đã nhận tại kho"
MANUAL_REDELIVERY_SOURCE = "Xác minh thủ công"
DELIVERY_STATUSES = ("Chưa xác minh", "Đang giao hoàn", "Cần xác minh kho vận", PLATFORM_UNRECEIVED, "Đã xác minh chưa nhận",
                     "Đang đòi đơn", "Hẹn giao lại", "Đang khiếu nại", REDELIVERED, "Đã bồi thường", "Đã đóng đối soát")
DEFAULT_DELIVERY_STATUS = DELIVERY_STATUSES[0]
TERMINAL_DELIVERY = ("Đã bồi thường", "Đã đóng đối soát", REDELIVERED)
FOLLOWUP_STATUSES = ("Cần xác minh kho vận", "Đã xác minh chưa nhận", "Đang đòi đơn", "Hẹn giao lại", "Đang khiếu nại")
LOGISTICS_RETURNING = "Đang trả lại cho người bán"

STAGES = ("waiting", "received_unchecked", "inspected", "redelivered", "not_required")
STAGE_LABEL = {"waiting": "Chờ nhận kiện", "received_unchecked": "Đã nhận chưa kiểm", "inspected": "Đã kiểm",
               "redelivered": REDELIVERED, "not_required": "Không cần nhận kho"}


class RuleError(ValueError):
    """A V25 rule is broken. ``status`` is the HTTP status the API answers with, ``code`` an optional machine code."""

    def __init__(self, message: str, status: int = 422, code: str = ""):
        super().__init__(message)
        self.status, self.code = status, code


def text(value: Any, name: str, maximum: int = 200) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > maximum:
        raise RuleError(f"{name}: tối đa {maximum} ký tự.")
    return value.strip()


def phone(value: Any, label: str) -> str:
    clean = text(value, label, 40)
    if clean and not re.fullmatch(r"[\d+().\s-]+", clean):
        raise RuleError(f"{label} chỉ gồm số và ký tự điện thoại.")
    return clean


def https_url(value: Any, name: str = "Link bằng chứng") -> str:
    clean = text(value, name, 2000)
    if clean:
        try:
            ok = urlparse(clean)
        except ValueError:
            ok = None
        if ok is None or ok.scheme != "https" or not ok.netloc:
            raise RuleError("Bằng chứng cần là liên kết HTTPS hợp lệ.")
    return clean


def parse_instant(value: Any, name: str) -> datetime | None:
    """ISO text (with or without offset; no offset = Vietnam time) -> aware datetime. Empty -> None."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=VN_TZ)
    if not isinstance(value, str):
        raise RuleError(f"{name} không hợp lệ.")
    s = value.strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        raise RuleError(f"{name} không hợp lệ.") from None
    return d if d.tzinfo else d.replace(tzinfo=VN_TZ)


def contact_key(carrier: str, courier: str, branch: str, courier_phone: str) -> str:
    """V25 contactKey: carrier|courier|branch|courier phone, lower-cased and trimmed."""
    return "|".join(str(x or "").lower().strip() for x in (carrier, courier, branch, courier_phone))


def delivery_status_options(*, received: bool, can_redeliver: bool) -> list[str]:
    if received:
        return [RECEIVED_DELIVERY]
    return [s for s in DELIVERY_STATUSES if can_redeliver or s != REDELIVERED]


# ----------------------------------------------------------------------------- refund-only classification

RETURN_WITH_GOODS, REGULAR_REFUND, SAMPLE_REFUND = "return_with_goods", "regular_refund", "sample_refund"
SAMPLE_MANUAL_REASON = "Đủ điều kiện hoàn tiền cho sản phẩm mẫu"
REFUND_REASON_OPTIONS = ({"code": "missing_items", "label": "Hoàn tiền không hoàn hàng do gửi thiếu hàng"},
                         {"code": "wrong_items", "label": "Hoàn tiền không hoàn hàng do gửi sai hàng"},
                         {"code": "other", "label": "Hoàn tiền do lý do khác"})
REFUND_REVIEW_OPTIONS = ({"code": "platform_rejected", "label": "Sàn không duyệt hoàn tiền"},
                         {"code": "platform_approved", "label": "Sàn đã phê duyệt hoàn tiền"},
                         {"code": "pending_review", "label": "Đơn chờ kiểm tra lại"})
REFUND_CHECK_LABEL = {"sample": "Đây là đơn mẫu có thể hoàn tiền", **{o["code"]: o["label"] for o in REFUND_REASON_OPTIONS},
                      **{o["code"]: o["label"] for o in REFUND_REVIEW_OPTIONS}}
CHECKED_LABEL, UNCHECKED_LABEL = "Đơn đã check", "Đơn chưa check"
GROUPS = ("refund_only", "sample", "source")  # input groups; "source" clears the manual choice
GROUP_LABEL = {RETURN_WITH_GOODS: "Trả hàng & hoàn tiền", REGULAR_REFUND: "Chỉ hoàn tiền, không trả hàng",
               SAMPLE_REFUND: "Hàng mẫu đủ điều kiện hoàn tiền"}
_REFUND_TYPES = {"refund only", "refundonly", "chỉ hoàn tiền", "hoàn tiền không trả hàng", "hoàn tiền không hoàn hàng",
                 "chỉ hoàn tiền không trả hàng"}


def _norm(value: Any) -> str:
    s = unicodedata.normalize("NFKC", str(value if value is not None else "")).strip().lower().replace("’", "'").replace("‘", "'")
    s = re.sub(r"[\s_()-]+", " ", s)
    return re.sub(r"[.!]+$", "", s).strip()


_SAMPLE_REASONS = {_norm(x) for x in ("Congrats on meeting your refundable sample criteria!", "Đủ điều kiện hoàn tiền cho sản phẩm mẫu",
                                      "Hàng mẫu đủ điều kiện hoàn tiền", "Đủ điều kiện hoàn tiền")}


def is_refund_only_type(sub_type: Any) -> bool:
    """V25 isRefundOnly: the SOURCE request type says so (a reason alone never cancels the obligation to return goods)."""
    return _norm(sub_type) in _REFUND_TYPES


def is_sample_reason(reason: Any) -> bool:
    return _norm(reason) in _SAMPLE_REASONS


def refund_kind(*, refund_only: bool, manual_group: str, manual_valid: bool, reason: str) -> str:
    """V25 returnCaseKind for ONE request. ``manual_group``: '' | 'sample' | 'ordinary'."""
    if not refund_only:
        return RETURN_WITH_GOODS
    if manual_valid:
        return SAMPLE_REFUND if manual_group == "sample" else REGULAR_REFUND
    return SAMPLE_REFUND if is_sample_reason(reason) else REGULAR_REFUND


def manual_is_valid(group: str, code: str, reason: str) -> bool:
    """V25 manualValue: 'sample' alone is enough; 'ordinary' needs a known reason code and a non-empty reason."""
    return group == "sample" or (group == "ordinary" and any(o["code"] == code for o in REFUND_REASON_OPTIONS) and bool(str(reason or "").strip()))


def effective_reason(*, refund_only: bool, manual_group: str, manual_code: str, manual_reason: str, source_reason: str) -> str:
    """V25 effectiveReturnReason: for a refund-only request the manager's choice replaces the platform's reason."""
    if not refund_only or not manual_is_valid(manual_group, manual_code, manual_reason):
        return source_reason or ""
    if manual_group == "sample":
        return SAMPLE_MANUAL_REASON
    option = next((o for o in REFUND_REASON_OPTIONS if o["code"] == manual_code), None)
    if manual_code == "other":
        return option["label"] + ": " + manual_reason
    return option["label"] if option else (source_reason or "")


def check_state(code: str) -> dict:
    """V25 inhouseCheckState for one request. Not checked = no check status yet, or 'pending_review'."""
    known = code in REFUND_CHECK_LABEL
    checked = known and code != "pending_review"
    return {"code": code if known else "", "checked": checked, "label": CHECKED_LABEL if checked else UNCHECKED_LABEL,
            "status_label": REFUND_CHECK_LABEL.get(code, "")}


# ----------------------------------------------------------------------------- dates (Vietnam time, inclusive)

MAX_REPORT_DAYS = 366


def valid_day(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def range_days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days + 1 if valid_day(a) and valid_day(b) else 0


def range_error(a: str, b: str, *, required: bool = False, max_days: int = MAX_REPORT_DAYS) -> str:
    """The V25 messages (rangeError). Empty string = fine."""
    if required and (not a or not b):
        return "Chọn đủ ngày bắt đầu và kết thúc."
    if (a and not valid_day(a)) or (b and not valid_day(b)):
        return "Ngày lọc không hợp lệ."
    if a and b and a > b:
        return "Từ ngày phải trước hoặc bằng Đến ngày."
    if a and b and range_days(a, b) > max_days:
        return f"Chọn tối đa {max_days} ngày cho mỗi báo cáo."
    return ""


def day_of(value: datetime | None) -> str | None:
    return value.astimezone(VN_TZ).date().isoformat() if value is not None else None


def event_date_info(*, workflow: str, requested_at: datetime | None, cancelled_at: datetime | None, ordered_at: datetime | None,
                    date_source: str = "", logistics_group: str = "", sub_type: str = "", has_extras: bool = False) -> dict:
    """V25 sourceEventDate for an ERP case. Returns requests by the time the buyer asked (Time Requested); cancelled / failed
    orders by Cancelled Time, else the order's Created Time (flagged as a fallback), else - only for rows V25 itself could not
    date - nothing. Upload, import and receipt times are never used."""
    if workflow == "customer_return":
        d = day_of(requested_at)
        return {"day": d, "source": "Time Requested" if d else "missing", "fallback": False}
    if cancelled_at is not None:
        return {"day": day_of(cancelled_at), "source": "Cancelled Time", "fallback": False}
    if ordered_at is not None:
        return {"day": day_of(ordered_at), "source": "Created Time", "fallback": True}
    if date_source == "Created Time":
        return {"day": day_of(requested_at), "source": "Created Time", "fallback": True}
    if date_source == "missing" or "Vấn đề gửi hàng" in (logistics_group or "") or (sub_type or "").startswith("Kho vận"):
        return {"day": None, "source": "missing", "fallback": False}
    # V25 legacy: before the analytics fields existed the importer stored Cancelled Time in Created_At
    d = day_of(requested_at)
    return {"day": d, "source": "Cancelled Time" if d else "missing", "fallback": False}


DATE_SOURCE_LABEL = {"Time Requested": "Ngày yêu cầu hoàn", "Cancelled Time": "Ngày hủy",
                     "Created Time": "Ngày tạo đơn · chưa có ngày hủy", "missing": "Chưa có ngày đối chiếu"}


# ----------------------------------------------------------------------------- denominators and ratio

CHANNEL_SCOPES = ("all", "tiktok", "shopee", "lazada", "retail", "wholesale", "internal", "other")


def denominator_key(a: str, b: str, customer_key: str = "", channel: str = "tiktok") -> str:
    """V25 denominatorKey, byte for byte: JSON array, no spaces, no prefix for TikTok."""
    parts = [*([] if channel == "tiktok" else [channel]), "customer" if customer_key else "shop", a, b, customer_key]
    return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def channel_of_key(scope_key: str) -> str:
    try:
        parts = json.loads(scope_key)
    except ValueError:
        return ""
    return "tiktok" if parts and parts[0] in ("shop", "customer") else (parts[0] if parts else "")


def ratio(numerator: int, denominator: int | None, minimum: int | None = None) -> float | None:
    """V25 ratio: percent, only when the denominator is a positive integer that is not smaller than the orders it should
    contain (``minimum`` = every distinct order in scope)."""
    minimum = numerator if minimum is None else minimum
    if denominator is None or not isinstance(denominator, int) or denominator <= 0:
        return None
    if numerator < 0 or minimum > denominator or numerator > denominator:
        return None
    return numerator / denominator * 100
