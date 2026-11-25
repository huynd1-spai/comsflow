"""Pure parsing/validation of Master Data import files (products+SKUs, partners, shops, warehouses+locations).

Input is the list-of-rows produced by services.sheets.read_workbook. Output is normalised records plus row-level errors; nothing
here touches the database (services.bi_import compares the records with what exists)."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .common import norm, parse_num

MAX_ROWS = 20_000
CODE_RE = re.compile(r"^[A-Za-z0-9._\-/]{1,60}$")
STATUS_ALIASES = {"ACTIVE": "active", "HOAT DONG": "active", "DANG BAN": "active", "DANG DUNG": "active", "1": "active", "TRUE": "active",
                  "INACTIVE": "inactive", "NGUNG": "inactive", "NGUNG BAN": "inactive", "NGUNG HOAT DONG": "inactive", "0": "inactive",
                  "FALSE": "inactive", "KHONG HOAT DONG": "inactive"}
PARTNER_TYPES = {"KOC": "koc", "AGENCY": "agency", "NCC": "supplier", "SUPPLIER": "supplier", "NHA CUNG CAP": "supplier",
                 "DVVC": "carrier", "CARRIER": "carrier", "VAN CHUYEN": "carrier", "CUSTOMER": "customer", "KHACH HANG": "customer",
                 "KHACH SI": "customer"}
CHANNELS = {"TIKTOK": "tiktok", "SHOPEE": "shopee", "RETAIL": "retail", "BAN LE": "retail", "WHOLESALE": "wholesale", "BAN SI": "wholesale",
            "INTERNAL": "internal", "NOI BO": "internal", "OTHER": "other", "KHAC": "other"}

# canonical column -> accepted header names (compared accent-less, upper-case)
COLUMNS: dict[str, dict[str, list[str]]] = {
    "products": {"code": ["code", "ma", "ma sp", "ma san pham", "product code"], "name": ["name", "ten", "ten san pham"],
                 "category": ["category", "danh muc", "nhom"], "unit": ["unit", "don vi", "dvt"], "status": ["status", "trang thai"],
                 "cost_parent_code": ["cost parent code", "cost_parent_code", "ma gia von"], "note": ["note", "ghi chu"],
                 "sku_code": ["sku", "sku code", "sku_code", "ma sku"], "variation": ["variation", "phan loai", "bien the"],
                 "list_price": ["list price", "list_price", "gia niem yet", "gia ban"], "barcode": ["barcode", "ma vach"],
                 "sku_status": ["sku status", "sku_status", "trang thai sku"]},
    "partners": {"type": ["type", "loai", "loai doi tac"], "code": ["code", "ma", "ma doi tac"], "name": ["name", "ten"],
                 "phone": ["phone", "sdt", "dien thoai", "so dien thoai"], "email": ["email"], "tax_code": ["tax code", "tax_code", "ma so thue", "mst"],
                 "address": ["address", "dia chi"], "status": ["status", "trang thai"], "note": ["note", "ghi chu"]},
    "shops": {"channel": ["channel", "kenh", "kenh ban"], "code": ["code", "ma", "ma shop"], "name": ["name", "ten", "ten shop"],
              "status": ["status", "trang thai"], "note": ["note", "ghi chu"]},
    "warehouses": {"code": ["code", "ma", "ma kho"], "name": ["name", "ten", "ten kho"], "address": ["address", "dia chi"],
                   "status": ["status", "trang thai"], "note": ["note", "ghi chu"],
                   "location_code": ["location code", "location_code", "vi tri", "ma vi tri"], "location_name": ["location name", "location_name", "ten vi tri"]},
}
REQUIRED = {"products": ["code"], "partners": ["code"], "shops": ["code"], "warehouses": ["code"]}
TEMPLATES = {
    "products": ["code", "name", "category", "unit", "status", "cost_parent_code", "note", "sku_code", "variation", "list_price", "barcode"],
    "partners": ["type", "code", "name", "phone", "email", "tax_code", "address", "status", "note"],
    "shops": ["channel", "code", "name", "status", "note"],
    "warehouses": ["code", "name", "address", "status", "note", "location_code", "location_name"],
}
EXAMPLES = {
    "products": ["MIU99", "Bộ MIU99", "Bộ", "bộ", "active", "MIU99", "", "MIU99-SET", "Set bộ", "199000", ""],
    "partners": ["koc", "KOC001", "Nguyễn Văn A", "0901234567", "a@example.com", "", "", "active", ""],
    "shops": ["tiktok", "TT-MAIN", "Shop TikTok chính", "active", ""],
    "warehouses": ["HN", "Kho Hà Nội", "Số 1 Phố Huế", "active", "", "A1", "Kệ A1"],
}


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


_THOUSANDS = re.compile(r"^-?\d{1,3}([.,]\d{3})+$")


def parse_vnd(raw: str) -> float | None:
    """'199.000' / '199,000' / '1.234.567 ₫' are whole VND with thousand separators; otherwise normal number parsing.
    None when the text is not a number at all."""
    s = re.sub(r"[\s₫đĐ]|VND|vnd", "", raw)
    if _THOUSANDS.match(s):
        return float(re.sub(r"[.,]", "", s))
    if not re.match(r"^-?\d[\d.,]*$", s):
        return None
    return parse_num(s)


def _status(raw: str) -> tuple[str | None, str | None]:
    if not raw:
        return None, None
    s = STATUS_ALIASES.get(norm(raw))
    return (s, None) if s else (None, "Trạng thái phải là active/inactive (hoạt động/ngừng).")


def _code(raw: str) -> tuple[str | None, str | None]:
    c = raw.strip().upper()
    if not c:
        return None, "Thiếu mã."
    if not CODE_RE.match(c):
        return None, "Mã chỉ gồm chữ, số và . _ - / (tối đa 60 ký tự)."
    return c, None


def locate_header(rows: list[list[Any]], entity: str) -> tuple[int, dict[str, int]]:
    """Index of the header row and {canonical column: position}. Raises ValueError with a Vietnamese message."""
    spec = COLUMNS[entity]
    lookup = {norm(alias): canon for canon, aliases in spec.items() for alias in [canon, *aliases]}
    for i, r in enumerate(rows[:20]):
        found: dict[str, int] = {}
        for j, c in enumerate(r):
            canon = lookup.get(norm(c)) if c is not None else None
            if canon and canon not in found:
                found[canon] = j
        if all(req in found for req in REQUIRED[entity]) and len(found) >= 2:
            return i, found
    need = ", ".join(REQUIRED[entity])
    raise ValueError(f"Không tìm thấy dòng tiêu đề hợp lệ: cần cột bắt buộc ({need}). Tải file mẫu để xem đúng tên cột.")


def parse(entity: str, rows: list[list[Any]]) -> dict[str, Any]:
    """-> {"records": [...], "errors": [{row, field, message}], "columns": [...], "ignored_columns": [...], "rows": n}"""
    hi, pos = locate_header(rows, entity)
    body = rows[hi + 1:]
    if len(body) > MAX_ROWS:
        raise ValueError(f"File có hơn {MAX_ROWS:,} dòng; hãy chia nhỏ file.")
    used = set(pos.values())
    ignored = [_cell(c) for j, c in enumerate(rows[hi]) if j not in used and _cell(c)]
    errors: list[dict] = []
    records: dict[str, dict] = {}
    order: list[str] = []
    nrows = 0

    def err(row, field, msg):
        errors.append({"row": row, "field": field, "message": msg})

    for off, r in enumerate(body):
        if not any(_cell(c) for c in r):
            continue
        nrows += 1
        n = hi + 2 + off  # spreadsheet row number (1-based, header included)
        g = {k: _cell(r[j]) if j < len(r) else "" for k, j in pos.items()}
        bad = False
        code, e = _code(g.get("code", ""))
        if e:
            err(n, "code", e)
            continue
        fields: dict[str, Any] = {}
        st, e = _status(g.get("status", ""))
        if e:
            err(n, "status", e)
            bad = True
        elif st:
            fields["status"] = st
        if entity == "products":
            for k in ("name", "category", "unit", "note"):
                if g.get(k):
                    fields[k] = g[k][:300] if k == "name" else g[k]
            if g.get("cost_parent_code"):
                fields["cost_parent_code"] = g["cost_parent_code"].strip().upper()
            sku = None
            if g.get("sku_code"):
                sc, e = _code(g["sku_code"])
                if e:
                    err(n, "sku_code", e)
                    bad = True
                else:
                    sku = {"sku_code": sc, "row": n}
                    if g.get("variation"):
                        sku["variation"] = g["variation"]
                    if g.get("barcode"):
                        sku["barcode"] = g["barcode"]
                    if g.get("list_price"):
                        price = parse_vnd(g["list_price"])
                        if price is None or price < 0 or price > 10**10 or (price != int(price)):
                            err(n, "list_price", "Giá niêm yết phải là số nguyên VND từ 0 trở lên.")
                            bad = True
                        else:
                            sku["list_price"] = int(price)
                    sst, e = _status(g.get("sku_status", ""))
                    if e:
                        err(n, "sku_status", e)
                        bad = True
                    elif sst:
                        sku["status"] = sst
            elif any(g.get(k) for k in ("variation", "barcode", "list_price")):
                err(n, "sku_code", "Có thông tin SKU nhưng thiếu mã SKU.")
                bad = True
            if bad:
                continue
            rec = records.get(code)
            if rec is None:
                rec = records[code] = {"code": code, "fields": {}, "skus": [], "rows": []}
                order.append(code)
            clash = [k for k, v in fields.items() if k in rec["fields"] and rec["fields"][k] != v]
            if clash:
                err(n, clash[0], f"Mã {code} có giá trị '{clash[0]}' khác nhau giữa các dòng của cùng sản phẩm; dòng này bị bỏ qua.")
                continue
            rec["fields"].update(fields)
            if sku and any(s["sku_code"] == sku["sku_code"] for s in rec["skus"]):
                err(n, "sku_code", f"Mã SKU {sku['sku_code']} bị lặp trong file; dòng này bị bỏ qua.")
                continue
            rec["rows"].append(n)
            if sku:
                rec["skus"].append(sku)
            continue
        if entity == "partners":
            t = g.get("type", "")
            ptype = PARTNER_TYPES.get(norm(t)) if t else None
            if t and not ptype:
                err(n, "type", "Loại đối tác phải là koc/agency/supplier(NCC)/carrier(DVVC)/customer(khách hàng).")
                bad = True
            elif ptype:
                fields["type"] = ptype
            for k in ("name", "phone", "email", "tax_code", "address", "note"):
                if g.get(k):
                    fields[k] = g[k]
            if fields.get("email") and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", fields["email"]):
                err(n, "email", "Email không hợp lệ.")
                bad = True
        elif entity == "shops":
            c = g.get("channel", "")
            ch = CHANNELS.get(norm(c)) if c else None
            if c and not ch:
                err(n, "channel", "Kênh phải là tiktok/shopee/retail/wholesale/internal/other.")
                bad = True
            elif ch:
                fields["channel"] = ch
            for k in ("name", "note"):
                if g.get(k):
                    fields[k] = g[k]
        elif entity == "warehouses":
            for k in ("name", "address", "note"):
                if g.get(k):
                    fields[k] = g[k]
        if bad:
            continue
        if code in records:
            if entity != "warehouses":
                err(n, "code", f"Mã {code} bị lặp trong file (dòng {records[code]['rows'][0]}).")
                continue
            rec = records[code]
            rec["rows"].append(n)
            for k, v in fields.items():
                rec["fields"].setdefault(k, v)
        else:
            rec = records[code] = {"code": code, "fields": fields, "rows": [n], **({"locations": []} if entity == "warehouses" else {})}
            order.append(code)
        if entity == "warehouses" and g.get("location_code"):
            lc, e = _code(g["location_code"])
            if e:
                err(n, "location_code", e)
            elif any(x["code"] == lc for x in rec["locations"]):
                err(n, "location_code", f"Vị trí {lc} bị lặp trong cùng kho.")
            else:
                rec["locations"].append({"code": lc, "name": g.get("location_name", ""), "row": n})
    return {"records": [records[c] for c in order], "errors": errors, "columns": sorted(pos), "ignored_columns": ignored, "rows": nrows}


def digest(entity: str, records: list[dict]) -> str:
    """Stable fingerprint of what a file would import (preview and commit must agree on it)."""
    return hashlib.sha256(json.dumps({"entity": entity, "records": records}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
