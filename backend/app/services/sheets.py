"""Read uploaded XLSX / CSV files into plain row lists (FR-IMP-01)."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any, Iterator

MAX_ROWS = 400_000


class SheetError(ValueError):
    pass


def _cell(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return v


def _sheet_rows(wb, ws) -> Iterator[list[Any]]:
    """Cell values of one read-only worksheet, tolerant of two defects seen in real marketplace exports:

    * a wrong ``<dimension ref="A1">``: ``ws.iter_rows`` trusts it and returns a single cell;
    * one logical row split over several ``<row r="N">`` elements: ``ws.iter_rows`` keeps only the first fragment.

    So parse the sheet XML with openpyxl's own parser and merge fragments by row number. The parser class is internal to
    openpyxl (version pinned in uv.lock); tests/test_sheets.py covers both defects.
    """
    from openpyxl.worksheet._reader import WorkSheetParser

    merged: dict[int, dict[int, Any]] = {}
    with ws._get_source() as src:
        parser = WorkSheetParser(src, ws._shared_strings, data_only=wb.data_only, epoch=wb.epoch,
                                 date_formats=wb._date_formats, timedelta_formats=wb._timedelta_formats)
        for index, cells in parser.parse():
            row = merged.get(index)
            if row is None:
                if len(merged) >= MAX_ROWS:
                    raise SheetError(f"Sheet '{ws.title}' vượt {MAX_ROWS:,} dòng.")
                row = merged[index] = {}
            for cell in cells:
                if cell["value"] is not None:
                    row[cell["column"]] = cell["value"]
    for index in sorted(merged):
        row = merged[index]
        if row:
            yield [row.get(col) for col in range(1, max(row) + 1)]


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
    # Shopee names its XLSX exports ".xls": accepted when the content really is an XLSX (a zip), never as the old binary format
    if not (name.endswith(".xlsx") or name.endswith(".xlsm") or (name.endswith(".xls") and data[:2] == b"PK")):
        raise SheetError("Chỉ hỗ trợ file .xlsx hoặc .csv.")
    try:
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # corrupt zip, wrong format...
        raise SheetError(f"Không mở được file Excel: {e}") from e
    sheets = []
    for ws in wb.worksheets:
        rows: list[list[Any]] = []
        try:
            for r in _sheet_rows(wb, ws):
                vals = [_cell(c) for c in r]
                if any(v is not None and str(v).strip() != "" for v in vals):
                    rows.append(vals)
        except SheetError:
            raise
        except Exception as e:  # malformed sheet XML
            raise SheetError(f"Không đọc được sheet '{ws.title}': {e}") from e
        if rows:
            # Pad to one width, as openpyxl did: parsers index columns by header position.
            width = max(len(r) for r in rows)
            sheets.append({"name": ws.title, "rows": [r + [None] * (width - len(r)) for r in rows]})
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
