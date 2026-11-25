"""Read uploaded XLSX / CSV files into plain row lists (FR-IMP-01)."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

MAX_ROWS = 400_000


class SheetError(ValueError):
    pass


def _cell(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return v


def read_workbook(data: bytes, filename: str) -> list[dict]:
    """Return [{name, rows}] for every non-empty worksheet. Raises SheetError on unreadable files."""
    name = (filename or "").lower()
    if name.endswith(".csv") or name.endswith(".txt"):
        text = None
        for enc in ("utf-8-sig", "utf-16", "cp1258", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise SheetError("Không đọc được mã hóa của file CSV.")
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
        rows = [r for r in rows if any(str(c).strip() for c in r)]
        if not rows:
            raise SheetError("File CSV không có dữ liệu.")
        return [{"name": "CSV", "rows": rows}]
    if not (name.endswith(".xlsx") or name.endswith(".xlsm")):
        raise SheetError("Chỉ hỗ trợ file .xlsx hoặc .csv.")
    try:
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # corrupt zip, wrong format...
        raise SheetError(f"Không mở được file Excel: {e}") from e
    sheets = []
    for ws in wb.worksheets:
        rows: list[list[Any]] = []
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            if i >= MAX_ROWS:
                raise SheetError(f"Sheet '{ws.title}' vượt {MAX_ROWS:,} dòng.")
            vals = [_cell(c) for c in r]
            if any(v is not None and str(v).strip() != "" for v in vals):
                rows.append(vals)
        if rows:
            sheets.append({"name": ws.title, "rows": rows})
    if not sheets:
        raise SheetError("Worksheet không có dữ liệu.")
    return sheets


def header_index(rows: list[list[Any]], must_have: list[str], norm) -> int:
    need = {norm(x) for x in must_have}
    for i, r in enumerate(rows[:30]):
        if need <= {norm(c) for c in r if c is not None}:
            return i
    return -1


def to_records(rows: list[list[Any]], header_row: int) -> list[dict[str, Any]]:
    """Header + body rows -> dicts. A duplicated header keeps its FIRST column (as the baseline does)."""
    headers = [str(h).strip() if h is not None else "" for h in rows[header_row]]
    out = []
    for r in rows[header_row + 1:]:
        if not any(v is not None and str(v).strip() != "" for v in r):
            continue
        rec: dict[str, Any] = {}
        for h, v in zip(headers, r):
            if h and h not in rec:
                rec[h] = v
        out.append(rec)
    return out
