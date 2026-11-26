"""The XLSX reader must cope with the defects of real marketplace exports (synthetic files, no real data)."""
import io
import re
import zipfile
from datetime import datetime

from openpyxl import Workbook

from app.services.sheets import read_workbook


def _xlsx(rows: list[list], rewrite=None) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    if rewrite is None:
        return out.getvalue()
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as src, zipfile.ZipFile(patched, "w") as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                body = rewrite(body.decode()).encode()
            dst.writestr(item, body)
    return patched.getvalue()


ROWS = [["Order ID", "Quantity", "Note"], ["A1", 2, "x"], ["A2", 0, None]]
EXPECTED = [["Order ID", "Quantity", "Note"], ["A1", 2, "x"], ["A2", 0, None]]


def test_plain_file_keeps_shape():
    assert read_workbook(_xlsx(ROWS), "a.xlsx")[0]["rows"] == EXPECTED


def test_wrong_dimension_metadata_is_ignored():
    data = _xlsx(ROWS, lambda xml: re.sub(r'<dimension ref="[^"]+"', '<dimension ref="A1"', xml))
    assert read_workbook(data, "a.xlsx")[0]["rows"] == EXPECTED


def test_row_split_over_several_row_elements_is_merged():
    def split(xml: str) -> str:
        def one_cell_per_row(m):
            number, cells = m.group(1), re.findall(r"<c [^>]*?(?:/>|>.*?</c>)", m.group(2))
            return "".join(f'<row r="{number}">{c}</row>' for c in cells)

        return re.sub(r'<row r="(\d+)"[^>]*>(.*?)</row>', one_cell_per_row, xml)

    data = _xlsx(ROWS, split)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.read("xl/worksheets/sheet1.xml").decode().count('<row r="2">') == 3  # the defect is really there
    assert read_workbook(data, "a.xlsx")[0]["rows"] == EXPECTED


def test_gaps_blank_rows_and_dates():
    data = _xlsx([["a", None, "c"], [], [None, datetime(2026, 11, 26, 8, 30)]])
    assert read_workbook(data, "a.xlsx")[0]["rows"] == [["a", None, "c"], [None, "2026-11-26 08:30:00", None]]
