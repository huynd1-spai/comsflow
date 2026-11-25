"""Pure helpers for exports: CSV cell hygiene and JSON-safe values."""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

_NUMERIC_LIKE = re.compile(r"^[+\-]?[\d\s.,()\-]+$")


def csv_safe(v: Any) -> Any:
    """Neutralise spreadsheet formula injection ('=', '@', and '+'/'-' followed by text) without touching numbers or
    phone-like strings. Everything is returned unchanged unless it is a dangerous string."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        v = json.dumps(jsonable(v), ensure_ascii=False)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (Decimal, uuid.UUID)):
        return str(v) if isinstance(v, uuid.UUID) else float(v) if v % 1 else int(v)
    if isinstance(v, str) and v and v[0] in "=@\t\r":
        return "'" + v
    if isinstance(v, str) and v and v[0] in "+-" and not _NUMERIC_LIKE.match(v):
        return "'" + v
    return v


def jsonable(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else None
    if isinstance(v, Decimal):
        return int(v) if v % 1 == 0 else float(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [jsonable(x) for x in v]
    if isinstance(v, (bytes, bytearray, memoryview)):
        return None
    return str(v)
