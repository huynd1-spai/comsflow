"""Shared helpers for the pure-Python finance engines (no DB, no I/O)."""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Iterable

_COMBINING = re.compile(r"[̀-ͯ]")


def js_round(x: float) -> int:
    """Math.round semantics (half rounds toward +inf); the legacy engines rely on it."""
    return int(math.floor(float(x) + 0.5))


def strip_accents(s: Any) -> str:
    t = unicodedata.normalize("NFD", str(s if s is not None else ""))
    t = _COMBINING.sub("", t)
    return t.replace("Đ", "D").replace("đ", "d")


def norm(s: Any) -> str:
    """Accent-less, upper-case, single-spaced key used to compare Vietnamese labels."""
    return re.sub(r"\s+", " ", strip_accents(s).upper()).strip()


_NUM_CLEAN = re.compile(r"[^0-9,.\-]")


def as_num(v: Any) -> float:
    """Port of the legacy asNum(): tolerant parsing of spreadsheet cells ('1,234.5', '/', '')."""
    if v is None or v == "" or v == "/":
        return 0.0
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else 0.0
    s = _NUM_CLEAN.sub("", str(v)).replace(",", "")
    try:
        n = float(s)
    except ValueError:
        return 0.0
    return n if math.isfinite(n) else 0.0


def parse_num(v: Any) -> float:
    """Port of the Shopee engine's num(): understands both '1.234,5' and '1,234.5'."""
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else 0.0
    s = re.sub(r"\s", "", str(v if v is not None else "").strip())
    s = re.sub(r"[^\d,.\-]", "", s)
    if not s or s == "-":
        return 0.0
    # Vietnamese thousands grouping: '30.000' / '1.234.567' (dots) or '30,000' / '1,234,567' (commas) are integers
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", s):
        return float(s.replace(".", ""))
    if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+", s):
        return float(s.replace(",", ""))
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".", 1)
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".", 1)
    try:
        return float(s)
    except ValueError:
        return 0.0


_ISO = re.compile(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})")
_DMY = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})")


def to_iso_date(raw: Any) -> str:
    """Normalise a cell (str / date / datetime / Excel serial) to YYYY-MM-DD, '' when unknown."""
    if raw is None or raw == "":
        return ""
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and 20000 < float(raw) < 80000:
        return (date(1899, 12, 30) + timedelta(days=int(raw))).isoformat()
    s = str(raw).strip()
    m = _ISO.search(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = _DMY.search(s)
        if not m:
            return ""
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ""


def date_range(start: str, end: str, limit: int = 3700) -> list[str]:
    if not start or not end or start > end:
        return []
    d0 = date.fromisoformat(start)
    d1 = date.fromisoformat(end)
    out: list[str] = []
    while d0 <= d1 and len(out) < limit:
        out.append(d0.isoformat())
        d0 += timedelta(days=1)
    return out


def ssum(rows: Iterable[dict], key: str) -> float:
    return sum(float(r.get(key) or 0) for r in rows)
