"""Pure rules of the KOC CRM (reference flow of COMS-FLOW KOC HUB): usernames, profile and 30-day channel metrics, bulk edit and
the 20-column Excel import template. No DB, no I/O.

The ``channel_*`` numbers are typed by staff and describe the KOC's WHOLE TikTok channel over the 30 days ending on the "as of" date.
They are never added to, merged with or overwritten by the imported affiliate GMV (``engines/marketing_affiliate``).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import unquote, urlsplit

from .common import norm

SOURCE_TYPES = ("SHOP", "AGENCY", "ORGANIC")
SOURCE_LABEL = {"SHOP": "Shop booking", "AGENCY": "Agency booking", "ORGANIC": "Organic / Chưa phân loại"}
CRM_STATUSES = ("Mới", "Đang liên hệ", "Đang hợp tác", "Tạm dừng")
AGENCY_STATUSES = ("Đang hợp tác", "Đàm phán", "Ngừng hợp tác")
CHANNEL_NUMBERS = ("channel_gmv_30d", "channel_orders_30d", "channel_live_gmv_30d", "channel_video_gmv_30d", "channel_card_gmv_30d")
MAX_METRIC = 9_007_199_254_740_991  # largest integer a browser keeps exactly (16 digits)
BULK_FIELDS = ("source_type", "agency_partner_id", "owner_name", "crm_status")
BULK_LIMIT = 500

_USERNAME = re.compile(r"[a-z0-9._-]{2,80}")
_PROFILE_URL = re.compile(r"^(?:https?://)?(?:www\.)?tiktok\.com/@([^/?#]+)", re.I)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def extract_username(raw: Any) -> str:
    """Lower-case name without '@'; accepts a tiktok.com/@name URL. '' when it contains whitespace or is empty."""
    v = str(raw if raw is not None else "").strip()
    m = _PROFILE_URL.match(v)
    if m:
        v = unquote(m.group(1))
    v = v.lstrip("@").strip().lower()
    return "" if not v or re.search(r"\s", v) else v


def normalize_username(raw: Any) -> str:
    """Strict form used for profiles and imports: 2..80 of a-z 0-9 . _ - ; '' when invalid."""
    v = extract_username(raw)
    return v if _USERNAME.fullmatch(v) else ""


# ------------------------------------------------------------------ links
def url_error(value: str, label: str, https_only: bool = False) -> str | None:
    if not value:
        return None
    if re.search(r"\s", value):
        return f"{label} không được chứa khoảng trắng."
    try:
        u = urlsplit(value)
        ok = u.scheme in (("https",) if https_only else ("http", "https")) and bool(u.hostname) and not u.username and not u.password
    except ValueError:
        ok = False
    if ok:
        return None
    return f"{label} phải bắt đầu bằng {'https://' if https_only else 'https:// hoặc http://'} và không kèm thông tin đăng nhập."


# ------------------------------------------------------------------ profile
def validate_channel(d: dict) -> list[str]:
    """``channel_*`` are None (not entered) or non-negative integers; any number needs the 'as of' date."""
    errs: list[str] = []
    has = False
    for k in CHANNEL_NUMBERS:
        v = d.get(k)
        if v is None:
            continue
        has = True
        if not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > MAX_METRIC:
            errs.append("Chỉ số toàn kênh 30 ngày phải là số nguyên không âm (tối đa 16 chữ số).")
            break
    if has and not d.get("channel_metrics_as_of"):
        errs.append("Đã nhập GMV / số đơn toàn kênh thì phải có ngày chốt số liệu.")
    e = url_error(str(d.get("channel_metrics_source_url") or ""), "Link minh chứng số liệu", https_only=True)
    if e:
        errs.append(e)
    if len(str(d.get("channel_metrics_source_url") or "")) > 2048:
        errs.append("Link minh chứng quá dài.")
    return errs


def channel_period(as_of: date | None) -> tuple[date, date] | None:
    """The 30-day window the manual numbers describe: as_of-29 .. as_of."""
    return (as_of - timedelta(days=29), as_of) if as_of else None


def source_errors(source_type: str, has_agency: bool, who: str = "") -> list[str]:
    """Agency consistency, enforced on EVERY write path (single edit, bulk edit and import)."""
    tag = f"{who}: " if who else ""
    if source_type not in SOURCE_TYPES:
        return [f"{tag}Nguồn booking chỉ nhận SHOP, AGENCY hoặc ORGANIC."]
    if source_type == "AGENCY" and not has_agency:
        return [f"{tag}Nguồn Agency booking cần chọn Agency."]
    if source_type != "AGENCY" and has_agency:
        return [f"{tag}Nguồn Shop / Organic không được gán Agency."]
    return []


def validate_profile(d: dict) -> list[str]:
    errs: list[str] = []
    if not str(d.get("name") or "").strip():
        errs.append("Thiếu tên KOC.")
    if not normalize_username(d.get("username")):
        errs.append("TikTok username không hợp lệ (2–80 ký tự a-z, 0-9, dấu . _ -, không khoảng trắng).")
    errs += source_errors(d.get("source_type") or "ORGANIC", bool(d.get("agency_partner_id")))
    if (d.get("crm_status") or "Mới") not in CRM_STATUSES:
        errs.append("Trạng thái KOC không hợp lệ.")
    f = d.get("followers")
    if f is not None and (not isinstance(f, int) or isinstance(f, bool) or f < 0 or f > MAX_METRIC):
        errs.append("Followers phải là số nguyên không âm.")
    email = str(d.get("email") or "").strip()
    if email and not _EMAIL.fullmatch(email):
        errs.append("Email không hợp lệ.")
    url = str(d.get("tiktok_url") or "").strip()
    e = url_error(url, "Link TikTok")
    if e:
        errs.append(e)
    elif url and _PROFILE_URL.match(url):
        linked = normalize_username(url)
        if linked and linked != normalize_username(d.get("username")):
            errs.append("Link TikTok không khớp username.")
    return errs + validate_channel(d)


# ------------------------------------------------------------------ bulk edit
def validate_bulk_patch(patch: dict) -> list[str]:
    if not patch:
        return ["Hãy chọn ít nhất một trường cần cập nhật."]
    errs: list[str] = []
    bad = sorted(set(patch) - set(BULK_FIELDS))
    if bad:
        return [f"Chỉ được sửa hàng loạt nguồn booking, Agency, người phụ trách và trạng thái (không nhận: {', '.join(bad)})."]
    if "source_type" in patch and patch["source_type"] not in SOURCE_TYPES:
        errs.append("Nguồn booking không hợp lệ.")
    if "crm_status" in patch and patch["crm_status"] not in CRM_STATUSES:
        errs.append("Trạng thái KOC không hợp lệ.")
    if "owner_name" in patch and len(str(patch["owner_name"] or "")) > 120:
        errs.append("Tên người phụ trách tối đa 120 ký tự.")
    if patch.get("source_type") in ("SHOP", "ORGANIC") and patch.get("agency_partner_id"):
        errs.append("Nguồn Shop / Organic không được gán Agency.")
    return errs


def apply_bulk_patch(current: dict, patch: dict) -> dict:
    """current has source_type / agency_partner_id / owner_name / crm_status. Leaving AGENCY clears the agency."""
    out = {**current, **patch}
    if "owner_name" in patch:
        out["owner_name"] = str(patch["owner_name"] or "").strip()
    if "source_type" in patch and patch["source_type"] != "AGENCY":
        out["agency_partner_id"] = None
    if "agency_partner_id" in patch and not patch["agency_partner_id"]:
        out["agency_partner_id"] = None
    return out


# ------------------------------------------------------------------ Excel import (creation only)
IMPORT_LIMIT = 500
IMPORT_MAX_BYTES = 6 * 1024 * 1024
IMPORT_SHEET = "NHAP_KOC"
# (key, exact template header) in template order. Headers must stay identical so the team can reuse their files.
IMPORT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "Tên KOC (*)"),
    ("username", "TikTok username (*)"),
    ("source_type", "Nguồn booking"),
    ("agency", "Tên Agency"),
    ("owner_name", "Nhân viên phụ trách"),
    ("crm_status", "Trạng thái"),
    ("followers", "Followers"),
    ("phone", "Số điện thoại"),
    ("email", "Email"),
    ("city", "Tỉnh/Thành"),
    ("tiktok_url", "Link TikTok"),
    ("contact_name", "Người liên hệ"),
    ("channel_gmv_30d", "GMV toàn kênh 30 ngày (VND)"),
    ("channel_orders_30d", "Số đơn toàn kênh 30 ngày"),
    ("channel_live_gmv_30d", "GMV LIVE toàn kênh 30 ngày (VND)"),
    ("channel_video_gmv_30d", "GMV Video toàn kênh 30 ngày (VND)"),
    ("channel_card_gmv_30d", "GMV thẻ SP toàn kênh 30 ngày (VND)"),
    ("channel_metrics_as_of", "Ngày chốt GMV (YYYY-MM-DD)"),
    ("channel_metrics_source_url", "Link minh chứng GMV"),
    ("notes", "Ghi chú"),
)
IMPORT_LIMITS = {"name": 180, "agency": 200, "owner_name": 120, "crm_status": 30, "phone": 40, "email": 190, "city": 100,
                 "tiktok_url": 700, "contact_name": 180, "channel_metrics_source_url": 2048, "notes": 2000}
_BOOKING_WORDS = {
    "ORGANIC": ("", "ORGANIC", "CHUA RO", "CHUA PHAN LOAI", "KHONG RO"),
    "SHOP": ("SHOP", "SHOP BOOKING", "KOC SHOP BOOKING"),
    "AGENCY": ("AGENCY", "AGENCY BOOKING", "KOC AGENCY BOOKING"),
}


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def parse_booking_word(v: Any) -> str | None:
    key = norm(v)
    return next((code for code, words in _BOOKING_WORDS.items() if key in words), None)


def parse_whole(v: Any) -> tuple[int | None, bool]:
    """(value, ok). Empty -> (None, True). Plain digits or correctly grouped thousands ('.' or ',') only."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, True
    if isinstance(v, bool):
        return None, False
    if isinstance(v, (int, float)):
        ok = float(v).is_integer() and 0 <= v <= MAX_METRIC
        return (int(v), True) if ok else (None, False)
    s = re.sub(r"[\s ₫đ]", "", v)
    if not (re.fullmatch(r"\d+", s) or re.fullmatch(r"\d{1,3}(\.\d{3})+", s) or re.fullmatch(r"\d{1,3}(,\d{3})+", s)):
        return None, False
    n = int(re.sub(r"[.,]", "", s))
    return (n, True) if n <= MAX_METRIC else (None, False)


def parse_import_date(v: Any) -> tuple[date | None, bool]:
    """YYYY-MM-DD, DD/MM/YYYY or an Excel serial number; a date cell arrives as 'YYYY-MM-DD[ 00:00:00]'."""
    s = _text(v)
    if not s:
        return None, True
    try:
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T]00:00:00)?", s):
            return date(int(m[1]), int(m[2]), int(m[3])), True
        if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
            return date(int(m[3]), int(m[2]), int(m[1])), True
        if re.fullmatch(r"\d{4,5}(\.0+)?", s) and 20000 <= float(s) <= 80000:
            return date(1899, 12, 30) + timedelta(days=int(float(s))), True
    except ValueError:
        return None, False
    return None, False


def import_header(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    """Row (within the top 10) holding both required headers; compared accent-less. (-1, {}) when not found."""
    wanted = {norm(label): key for key, label in IMPORT_COLUMNS}
    for i, row in enumerate(rows[:10]):
        cols: dict[str, int] = {}
        for j, cell in enumerate(row):
            key = wanted.get(norm(cell))
            if key and key not in cols:
                cols[key] = j
        if "name" in cols and "username" in cols:
            return i, cols
    return -1, {}


def parse_import_row(cells: dict[str, Any]) -> tuple[dict, list[str]]:
    """One template row -> (record, errors). ``record['agency']`` stays a name / id for the caller to resolve."""
    errs: list[str] = []
    rec: dict[str, Any] = {}
    for key in ("name", "agency", "owner_name", "crm_status", "phone", "email", "city", "tiktok_url", "contact_name",
                "channel_metrics_source_url", "notes"):
        rec[key] = _text(cells.get(key))
        if len(rec[key]) > IMPORT_LIMITS[key]:
            errs.append(f"{dict(IMPORT_COLUMNS)[key]} dài quá {IMPORT_LIMITS[key]} ký tự.")
    rec["username"] = normalize_username(cells.get("username"))
    source = parse_booking_word(cells.get("source_type"))
    if source is None:
        errs.append("Nguồn booking chỉ nhận SHOP, AGENCY hoặc ORGANIC.")
    rec["source_type"] = source or "ORGANIC"
    rec["crm_status"] = next((s for s in CRM_STATUSES if norm(s) == norm(rec["crm_status"])), rec["crm_status"] or "Mới")
    for key in ("followers",) + CHANNEL_NUMBERS:
        value, ok = parse_whole(cells.get(key))
        if not ok:
            errs.append(f"{dict(IMPORT_COLUMNS)[key]} phải là số nguyên không âm.")
        rec[key] = value
    as_of, ok = parse_import_date(cells.get("channel_metrics_as_of"))
    if not ok:
        errs.append("Ngày chốt GMV phải có dạng YYYY-MM-DD.")
    rec["channel_metrics_as_of"] = as_of
    return rec, errs
