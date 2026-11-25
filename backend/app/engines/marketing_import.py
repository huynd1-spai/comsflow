"""Pure parser of creator / content performance files exported from TikTok (XLSX / CSV rows -> normalised records).

There is no TikTok API connection: the user exports a file and uploads it. Header names are matched through accent-less aliases
(Vietnamese and English). Nothing here touches the database.
"""
from __future__ import annotations

import re
from typing import Any

from .common import norm, parse_num, to_iso_date

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "handle": ("handle", "tai khoan", "tai khoan tiktok", "creator", "creator name", "creator handle", "ten nguoi dung", "username",
               "user name", "unique id", "kenh", "account", "tiktok handle", "ten tai khoan", "nha sang tao", "id tai khoan"),
    "external_id": ("video id", "id video", "ma video", "content id", "id noi dung", "live id", "id live", "id", "post id", "ma noi dung",
                    "ma bai dang", "id bai dang"),
    "url": ("url", "link", "video url", "lien ket", "link video", "duong dan", "video link", "post url"),
    "post_date": ("ngay dang", "post date", "date", "ngay", "thoi gian dang", "publish date", "posted date", "ngay dang video", "ngay tao",
                  "create time", "publish time"),
    "views": ("luot xem", "views", "view", "video views", "so luot xem", "xem", "plays", "luot xem video"),
    "likes": ("thich", "luot thich", "likes", "like"),
    "comments": ("binh luan", "luot binh luan", "comments", "comment"),
    "shares": ("chia se", "luot chia se", "shares", "share"),
    "orders": ("don hang", "orders", "so don", "don", "sku orders", "items sold", "so don hang", "order", "don da ban"),
    "gmv": ("gmv", "doanh thu", "revenue", "gmv vnd", "doanh so", "doanh thu gmv", "gmv da ban"),
    "title": ("tieu de", "title", "mo ta", "caption", "ten video", "description", "noi dung"),
    "type": ("loai", "type", "content type", "loai noi dung", "hinh thuc", "format"),
}
METRIC_FIELDS = ("views", "likes", "comments", "shares", "orders", "gmv")
FIELD_LABEL = {"handle": "Tài khoản", "external_id": "ID video", "url": "URL", "post_date": "Ngày đăng", "views": "Lượt xem", "likes": "Thích",
               "comments": "Bình luận", "shares": "Chia sẻ", "orders": "Đơn hàng", "gmv": "GMV", "title": "Tiêu đề", "type": "Loại"}

_KEY_CLEAN = re.compile(r"[_\-()/.\[\]:]+")
_ALIAS_LOOKUP = {norm(a): f for f, al in FIELD_ALIASES.items() for a in al}
_URL_ID = re.compile(r"/(?:video|live|photo|v)/(\d{6,})", re.I)
_ANY_ID = re.compile(r"(?<!\d)(\d{15,25})(?!\d)")
_THOUSANDS = re.compile(r"^\d{1,3}([.,]\d{3})+$")
_SUFFIX = {"K": 1e3, "N": 1e3, "M": 1e6, "TR": 1e6, "B": 1e9, "TY": 1e9}

TYPE_WORDS = {"follow up": "followup", "followup": "followup", "follow": "followup", "tiep noi": "followup", "live": "live",
              "phat truc tiep": "live", "video": "video", "clip": "video"}  # order matters: "video follow-up" is a follow-up


def header_key(h: Any) -> str:
    return re.sub(r"\s+", " ", _KEY_CLEAN.sub(" ", norm(h))).strip()


def normalize_handle(h: Any) -> str:
    return re.sub(r"\s+", "", str(h or "")).lstrip("@").strip().lower()


def external_id_from_url(url: str) -> str | None:
    m = _URL_ID.search(url or "") or _ANY_ID.search(url or "")
    return m.group(1) if m else None


def content_type_of(v: Any) -> str | None:
    s = header_key(v).lower()
    if not s:
        return None
    for word, typ in TYPE_WORDS.items():
        if word in s:
            return typ
    return None


def detect_header(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    """First row (within the top 30) that contains a handle column and at least one other known column. (-1, {}) when none."""
    for i, row in enumerate(rows[:30]):
        cols: dict[str, int] = {}
        for j, cell in enumerate(row):
            if cell is None or str(cell).strip() == "":
                continue
            f = _ALIAS_LOOKUP.get(header_key(cell))
            if f and f not in cols:
                cols[f] = j
        if "handle" in cols and len(cols) >= 2:
            return i, cols
    return -1, {}


def parse_count(v: Any) -> tuple[int, str | None]:
    """Tolerant integer parser: '1.234', '1,234', '12,5K', '1.2M', '1.250.000 ₫'. Returns (value, error)."""
    if v is None or (isinstance(v, str) and v.strip() in ("", "-", "/")):
        return 0, None
    if isinstance(v, bool):
        return 0, "không phải số"
    if isinstance(v, (int, float)):
        n = float(v)
    else:
        s = re.sub(r"(?i)(vnđ|vnd|₫|đ)", "", str(v)).replace(" ", "")
        s = re.sub(r"\s+", "", s)
        mult = 1.0
        m = re.fullmatch(r"([\d.,\-]+)(tr|ty|k|n|m|b)", s, re.I)
        if m:
            s, mult = m.group(1), _SUFFIX[m.group(2).upper()]
        if not re.fullmatch(r"-?[\d.,]+", s):
            return 0, f"'{v}' không phải số"
        n = float(re.sub(r"[.,]", "", s)) if _THOUSANDS.match(s.lstrip("-")) else parse_num(s)
        n *= mult
    if n != n or n in (float("inf"), float("-inf")):
        return 0, "không phải số hợp lệ"
    if n < 0:
        return 0, f"{v} là số âm"
    return int(round(n)), None


def _clean_id(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = str(v).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    return s[:100] or None


def parse_rows(rows: list[list[Any]], default_type: str = "video") -> dict:
    """-> {header_row, columns, ignored_headers, records, errors}. ``records`` keep the 1-based sheet row in ``row``."""
    hi, cols = detect_header(rows)
    if hi < 0:
        return {"header_row": -1, "columns": {}, "ignored_headers": [], "records": [],
                "errors": [{"row": 0, "message": "Không tìm thấy dòng tiêu đề: file cần có cột tài khoản (handle / Tài khoản) và ít nhất một cột số liệu hoặc ID video."}]}
    if "external_id" not in cols and "url" not in cols:
        return {"header_row": hi + 1, "columns": {f: str(rows[hi][j]) for f, j in cols.items()}, "ignored_headers": [], "records": [],
                "errors": [{"row": hi + 1, "message": "Thiếu cột ID video hoặc URL: không có khóa để cập nhật nội dung (không thể nhận diện video)."}]}
    used = set(cols.values())
    ignored = [str(c).strip() for j, c in enumerate(rows[hi]) if c is not None and str(c).strip() and j not in used]
    records: list[dict] = []
    errors: list[dict] = []

    def cell(r: list, f: str) -> Any:
        j = cols.get(f)
        return r[j] if j is not None and j < len(r) else None

    for k, r in enumerate(rows[hi + 1:], start=hi + 2):
        if not any(c is not None and str(c).strip() for c in r):
            continue
        errs: list[str] = []
        handle = normalize_handle(cell(r, "handle"))
        if not handle:
            errs.append("thiếu tài khoản (handle)")
        url = str(cell(r, "url") or "").strip()[:500]
        ext = _clean_id(cell(r, "external_id")) or external_id_from_url(url)
        if not ext:
            errs.append("thiếu ID video và không lấy được ID từ URL")
        raw_date = cell(r, "post_date")
        pdate = to_iso_date(raw_date) if raw_date not in (None, "") else ""
        if raw_date not in (None, "") and not pdate:
            errs.append(f"ngày đăng '{raw_date}' không hợp lệ")
        rec: dict[str, Any] = {"row": k, "handle": handle, "external_id": ext, "url": url, "post_date": pdate or None,
                               "title": str(cell(r, "title") or "").strip()[:300],
                               "type": content_type_of(cell(r, "type")) or ("live" if "/live/" in url.lower() else default_type)}
        for f in METRIC_FIELDS:
            n, e = parse_count(cell(r, f))
            if e:
                errs.append(f"{FIELD_LABEL[f]}: {e}")
            rec[f] = n
        if errs:
            errors.append({"row": k, "handle": handle, "message": "; ".join(errs)})
        else:
            records.append(rec)
    return {"header_row": hi + 1, "columns": {f: str(rows[hi][j]).strip() for f, j in cols.items()}, "ignored_headers": ignored,
            "records": records, "errors": errors}


def plan_booking(candidates: list[dict], post_date: str | None) -> tuple[str, dict | None]:
    """Choose the booking a new content row belongs to. ``candidates`` are the open bookings of the KOC of the row's handle:
    {id, campaign_start, campaign_end, status}. Returns (outcome, booking): outcome in matched | no_booking | ambiguous."""
    if not candidates:
        return "no_booking", None
    pool = candidates
    if post_date:
        inside = [c for c in candidates if c["campaign_start"] <= post_date <= c["campaign_end"]]
        if inside:
            pool = inside
    if len(pool) == 1:
        return "matched", pool[0]
    return "ambiguous", None
