"""Import of the team's standalone returns app ("V25", Lark Base export ``.base``) into the ERP returns module.

    parse_base(bytes)                          -> snapshot (tables of flat rows; ids stay strings, numbers stay exact)
    plan(db, ws, snapshot, warehouse_id, shop) -> report, writes NOTHING (runs the real pipeline inside a savepoint and rolls
                                                  it back, so the numbers are exactly what ``apply`` will produce)
    apply(db, ctx, snapshot, ...)              -> report; idempotent, safe to run again (see "Idempotency")

How a V25 row becomes ERP data
------------------------------
V25 stores one row per SKU line. ERP case = one return request (``Return_Order_ID``) or, for "Bom hàng / Giao thất bại",
one order (external id ``DF:<order>``). Lines of one case become items.

* Case, items, parcels, obligation, shipping state, money, reason group, primary state: built by the ERP's own pipeline
  (``returns_sources.apply_case_source`` fed with V25 rows in the shape ``engines/returns_intake`` produces, then
  ``returns.refresh_sharing``), so the derived fields follow the ERP rules, not V25's.
* Receipt: V25 ``Received_Date`` -> a ledger row (``ret2_receipts``, source ``scan``) linked to the parcel, parcel
  ``received_at`` set. DIRECT WRITE (historic time and actor-by-name cannot go through ``record_receipt``, which stamps "now"
  and the logged-in user). A tracking code shared by several cases is stored as ONE ambiguous receipt (ERP rule: a manager picks
  the case). A code with no tracking at all (order-level receipt) becomes an order-level receipt matched to its case.
* Inspection: V25 ``Inspected_At`` + ``Actual_Units`` -> one whole-case ``ret2_inspections`` row and the item counters
  (qty_received / good / damaged / missing / condition / disposition). DIRECT WRITE for the same reason (historic time).
* V25 quantity is a UNIT count: ``Expected_Units`` (shirts, "2 ÁO" combo = 2). That is what the ERP item ``qty_expected`` gets;
  the platform's own ``Quantity`` is kept in ``ret2_case_extras.v25_lines``.
* Everything V25 knew and the ERP has no column for goes to ``ret2_case_extras`` (+ the small reference tables).
* No stock movement is ever created ("Đã nhập lại tồn kho" is only a V25 label).

Status mapping (V25 -> ERP) - see ``CONDITION_MAP`` and ``line_condition``
------------------------------------------------------------------------
V25 Warehouse_Status / Processing_Stage          ERP
 Chờ hàng hoàn về / Chờ nhận kiện                 no receipt; primary state derived by ERP (needs_check, in_transit, ...)
 Hoàn tiền không trả hàng (Refund Only)           no receipt; ERP derives obligation not_required from the "Refund only" type
 Đã nhận kiện - Chưa kiểm / Đã nhận chưa kiểm     receipt + parcel received; inspection pending
 Kiểm xong - Cần tái xử lý   (rework)            inspected; line condition ``other`` (+ disposition ``repair``, units counted good)
 Đã nhận hoàn - Hàng nguyên vẹn (intact)          inspected; ``full``
 Đã nhận hoàn - Lỗi/Hư hỏng (damaged)             inspected; ``damaged`` (``swapped`` for quality "Bị tráo hàng")
 Kiểm xong - Thiếu hàng                           inspected; ``short`` (case condition ``short``)
 Đã nhập lại tồn kho                              not present in the data; would be treated as a label only (no stock move)

Idempotency
-----------
Key = (channel, shop, external id) of the case, exactly the ERP identity. A case that already has a ``ret2_case_extras`` row
with the same ``v25_hash`` is "unchanged"; with a different hash only the extras are refreshed ("updated"; warehouse work done
in the ERP afterwards is never overwritten). A case that exists but has no extras (the ERP got there first) is "linked":
extras are added and nothing else changes. Auxiliary tables key on their V25 ids (contact id, ticket id, event id, member key,
batch id, scope key). Re-running the same file therefore creates nothing.
"""
from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import json
import re
import uuid
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Iterable

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import returns as eng
from ..engines import returns_facts as facts
from ..engines import returns_intake as intake
from ..engines import wms as wms_eng
from ..models_returns import (ReturnCase, ReturnEvent, ReturnImport, ReturnInspection, ReturnItem, ReturnParcel, ReturnReceipt,
                              ReturnSourceVersion)
from ..models_returns_v25 import (AftersalesConfig, AftersalesHistory, AftersalesTicket, ReturnCaseExtras, ReturnDeliveryContact,
                                  ReturnDenominator, V25Audit, V25Batch, V25Config, V25Staff)
from . import returns as svc
from . import returns_receipts as receipts_svc
from . import returns_sources as sources

MAX_DECOMPRESSED = 120 * 1024 * 1024
CASE_TABLE_PREFIX = "Returns_And_Failed_Orders"
CAT_RETURN = "Trả hàng / Hoàn tiền"
CAT_FAILED = "Bom hàng / Giao thất bại"
PERSONAL_FIELDS = ("Customer_Name", "Buyer_Username", "Delivery_Courier_Phone", "Delivery_Branch_Phone")
DROP_FROM_EXTRA = PERSONAL_FIELDS + ("Inspection_Photos", "_id", "_table", "_ord")
IMPORT_KIND = "v25_import"
VN = wms_eng.VN_TZ
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# V25 quality label / class -> ERP condition code (the ERP has 12 fixed codes, see engines/returns.CONDITIONS)
CONDITION_MAP = {"Vẹn nguyên 100%": "full", "Có thể tái sử dụng": "other", "Hỏng": "damaged", "Bị tráo hàng": "swapped"}
CLASS_MAP = {"intact": "full", "rework": "other", "damaged": "damaged"}
CASE_CONDITION_PRIORITY = ("swapped", "damaged", "short", "other", "full")  # worst first

STAFF_TABLE, BATCH_TABLE, CONFIG_TABLE = "App_Employee_Accounts", "Import_Logs", "Warehouse_Status_Config"
KNOWN_TABLES = ("Returns_And_Failed_Orders", "Returns_And_Failed_Orders_02", CONFIG_TABLE, BATCH_TABLE, "Return_Delivery_Contacts",
                "Return_Delivery_History", "Refund_Classification_History", "After_Sales_Tickets", "After_Sales_Config",
                "After_Sales_History", STAFF_TABLE, "App_Employee_History", "Reporting_Denominators")


class V25ImportError(ValueError):
    """The file or the parameters cannot be used (the API answers 422)."""


# ============================================================================= parsing the .base container

def _decompress(raw: bytes) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(raw, MAX_DECOMPRESSED + 1)
    except zlib.error as e:
        raise V25ImportError("File .base không đọc được (gzip hỏng).") from e
    if len(out) > MAX_DECOMPRESSED or d.unconsumed_tail:
        raise V25ImportError("File .base giải nén vượt giới hạn cho phép.")
    return out


def _exact_text(v: Any) -> str:
    """A number that arrives in a TEXT cell is turned into digits without ever passing through a float."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v.normalize(), "f") if v != v.to_integral_value() else str(int(v))
    return str(v)


def _flat(value: Any, ftype: int, options: dict[str, str]) -> Any:
    if value is None:
        return None
    if ftype == 3:  # single select -> option name
        return options.get(value, value) if isinstance(value, str) else value
    if ftype == 4:  # multi select
        return [options.get(x, x) for x in value] if isinstance(value, list) else value
    if ftype == 7:
        return bool(value)
    if ftype in (2, 5):  # number / datetime (epoch ms): integers stay integers, never a float
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        return value
    if ftype == 17:  # attachment: names and sizes only (the files are not in the export)
        return [{k: x.get(k) for k in ("name", "size", "type") if k in x} if isinstance(x, dict) else x for x in value] if isinstance(value, list) else value
    if isinstance(value, list):
        if all(isinstance(x, dict) for x in value):
            if any("text" in x for x in value):
                s = "".join(str(x.get("text", "")) for x in value)
                return s if s != "" else None
            names = [str(x.get("name") or x.get("en_name") or x.get("id") or "") for x in value]
            return ", ".join(n for n in names if n) or None
        return value
    if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
        return _exact_text(value)  # text cell holding a number: keep the digits as a string
    if isinstance(value, str):
        return value if value != "" else None
    return value


def parse_base(data: bytes) -> dict:
    """Read the bytes of a Lark Base export. Returns
    ``{"tables": {name: {"fields": [{"name","type"}], "rows": [dict]}}, "counts": {name: n}, "file_hash": sha256, "bytes": n}``.
    Every row dict carries its record id as ``_id``. Raises V25ImportError when the file is not a readable export."""
    if not data:
        raise V25ImportError("File trống.")
    file_hash = hashlib.sha256(data).hexdigest()
    try:
        if data[:2] == b"\x1f\x8b":
            payload = _decompress(data)
        else:
            outer = json.loads(data, parse_float=Decimal)
            if isinstance(outer, dict) and outer.get("gzipSnapshot"):
                try:
                    payload = _decompress(base64.b64decode(outer["gzipSnapshot"], validate=False))
                except (binascii.Error, ValueError) as e:
                    raise V25ImportError("File .base không đọc được (base64 hỏng).") from e
            elif isinstance(outer, list):
                payload = None
                snapshot = outer
            else:
                raise V25ImportError("Đây không phải file .base xuất từ Lark Base (thiếu gzipSnapshot).")
        if payload is not None:
            snapshot = json.loads(payload, parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise V25ImportError("File .base không đọc được (JSON hỏng).") from e
    if not isinstance(snapshot, list) or not snapshot:
        raise V25ImportError("File .base không có bảng nào.")
    names: dict[str, str] = {}
    for t in snapshot:
        for tid, meta in ((t.get("schema") or {}).get("tableMap") or {}).items():
            names[tid] = meta.get("name") or tid
    tables: dict[str, dict] = {}
    for t in snapshot:
        try:
            sc = t["schema"]["data"]
            table, records = sc["table"], sc.get("recordMap") or {}
            tid = table["meta"]["id"]
            fmap = table["fieldMap"]
        except (KeyError, TypeError) as e:
            raise V25ImportError("File .base có cấu trúc bảng lạ.") from e
        name = names.get(tid) or table["meta"].get("name") or tid
        options = {fid: {o["id"]: o["name"] for o in ((f.get("property") or {}).get("options") or [])}
                   for fid, f in fmap.items() if f.get("type") in (3, 4)}
        rows = []
        for rid, rec in records.items():
            row: dict[str, Any] = {"_id": rid}
            for fid, f in fmap.items():
                cell = rec.get(fid)
                value = cell.get("value") if isinstance(cell, dict) else cell
                row[f["name"]] = _flat(value, f.get("type"), options.get(fid, {}))
            rows.append(row)
        tables[name] = {"fields": [{"name": f["name"], "type": f.get("type")} for f in fmap.values()], "rows": rows}
    if not any(n.startswith(CASE_TABLE_PREFIX) for n in tables):
        raise V25ImportError("File .base không có bảng Returns_And_Failed_Orders; không phải dữ liệu app hàng hoàn V25.")
    return {"tables": tables, "counts": {n: len(t["rows"]) for n, t in tables.items()}, "file_hash": file_hash, "bytes": len(data)}


# ============================================================================= small helpers

def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _dt(ms: Any) -> datetime | None:
    if ms in (None, ""):
        return None
    try:
        return EPOCH + timedelta(milliseconds=int(ms))
    except (TypeError, ValueError, OverflowError):
        return None


def _iso(ms: Any) -> str | None:
    d = _dt(ms)
    return d.astimezone(VN).isoformat() if d else None


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _int(v: Any) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _bool(v: Any) -> bool | None:
    return None if v is None else bool(v)


def expected_units(row: dict) -> int | None:
    """Port of V25 ``expectedUnits``: units to expect for a line ("2 ÁO" combos count 2 per piece; a set needs a person)."""
    q = row.get("Expected_Return_Quantity")
    q = q if q is not None else row.get("Quantity")
    if not isinstance(q, int) or isinstance(q, bool) or q < 0:
        return None
    variation = _s(row.get("Variation"))
    mt = re.search(r"(\d+)\s*ÁO(?=\W|$)", variation, re.I)
    if mt:
        n = int(mt.group(1))
        return q * n if 1 <= n <= 20 else None
    if re.search(r"\bSET\b|BỘ", variation, re.I):
        return None
    return q


def line_units(row: dict) -> tuple[int, str]:
    """(units the ERP item expects, how it was found): V25's own Expected_Units; else the V25 rule from the variation; else the
    platform quantity ("unconfirmed" combo / set); else 1 ("none")."""
    units = _int(row.get("Expected_Units"))
    if units is not None:
        return units, "v25"
    units = expected_units(row)
    if units is not None:
        return units, "rule"
    units = _int(row.get("Quantity"))
    if units is None:
        units = _int(row.get("Expected_Return_Quantity"))
    return (units, "unconfirmed") if units is not None else (1, "none")


def line_condition(quality: str, klass: str, actual: int, expected: int) -> str:
    """ERP condition code of one inspected line. V25's own quality label wins, then its class, then the count."""
    base = CONDITION_MAP.get(quality) or CLASS_MAP.get(klass) or ""
    if not base:
        return "short" if actual < expected else ("full" if actual == expected else "other")
    if base == "full" and actual < expected:
        return "short"
    if base == "full" and actual > expected:
        return "other"
    return base


def case_condition(codes: Iterable[str]) -> str:
    seen = set(codes)
    return next((c for c in CASE_CONDITION_PRIORITY if c in seen), "full")


def _channel(row: dict) -> str:
    return "shopee" if _s(row.get("Sales_Channel")).lower() == "shopee" else "tiktok"


# ============================================================================= report

@dataclass
class Report:
    tables: dict[str, dict] = field(default_factory=dict)
    anomalies: dict[str, dict] = field(default_factory=dict)
    cases: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def table(self, name: str, base_rows: int) -> dict:
        return self.tables.setdefault(name, {"base_rows": base_rows, "created": 0, "updated": 0, "unchanged": 0, "skipped": 0,
                                             "skipped_reasons": {}})

    def skip(self, name: str, reason: str, n: int = 1) -> None:
        t = self.tables[name]
        t["skipped"] += n
        t["skipped_reasons"][reason] = t["skipped_reasons"].get(reason, 0) + n

    def anomaly(self, code: str, message: str, example: str | None = None, n: int = 1) -> None:
        a = self.anomalies.setdefault(code, {"code": code, "message": message, "count": 0, "examples": []})
        a["count"] += n
        if example and len(a["examples"]) < 5:
            a["examples"].append(example)

    def as_dict(self) -> dict:
        return {"tables": self.tables, "cases": self.cases, "anomalies": sorted(self.anomalies.values(), key=lambda a: a["code"]),
                "notes": self.notes}


# ============================================================================= grouping V25 lines into cases

@dataclass
class Spec:
    channel: str
    workflow: str
    external_id: str
    order: str
    lines: list[dict]
    hash: str = ""
    duplicates: list[dict] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return self.channel, self.external_id


def _line_rank(r: dict) -> tuple:
    return (bool(r.get("Inspected_At")), bool(r.get("Received_Date")), r.get("Delivery_Updated_At") or 0, -r.get("_ord", 0))


def collect_specs(snapshot: dict, rep: Report) -> list[Spec]:
    """V25 rows -> one Spec per ERP case. Blank rows, duplicate keys and overlaps between the two tables are reported."""
    tables = snapshot["tables"]
    order_tables = sorted(n for n in tables if n.startswith(CASE_TABLE_PREFIX))
    kept: dict[str, dict] = {}
    dup_notes: dict[str, list[dict]] = defaultdict(list)
    overlap = Counter()
    ordinal = 0
    for name in order_tables:
        tbl = rep.table(name, len(tables[name]["rows"]))
        for row in tables[name]["rows"]:
            ordinal += 1
            row = {**row, "_table": name, "_ord": ordinal}
            if not row.get("Import_Key") and not row.get("Order_ID"):
                rep.skip(name, "blank_row")
                rep.anomaly("blank_row", "Dòng trống (không có Import_Key và Order_ID) bị bỏ qua.", row["_id"])
                continue
            if not row.get("Import_Key"):
                row["Import_Key"] = json.dumps([row.get("Category_Type") or "", _s(row.get("Order_ID")), _s(row.get("Return_Order_ID")),
                                                _s(row.get("SKU_ID") or row.get("Seller_SKU")), _s(row.get("Variation"))], ensure_ascii=False)
                rep.anomaly("missing_import_key", "Dòng thiếu Import_Key: tạo khóa từ đơn / yêu cầu / SKU / phân loại.", row["_id"])
            key = row["Import_Key"]
            if key in kept:
                old = kept[key]
                comparable = lambda r: {k: v for k, v in r.items() if k not in ("_id", "_table", "_ord") and v is not None}  # noqa: E731
                same = comparable(old) == comparable(row)
                cross = old["_table"] != row["_table"]
                overlap["keys_in_both_tables" if cross else "keys_repeated_in_one_table"] += 1
                overlap["identical" if same else "conflicting"] += 1
                winner, loser = (row, old) if _line_rank(row) > _line_rank(old) else (old, row)
                rep.skip(name, "duplicate_import_key_same" if same else "duplicate_import_key_conflict")
                rep.anomaly("duplicate_key_" + ("same" if same else "conflict") + ("_across_tables" if cross else ""),
                            "Import_Key trùng " + ("hệt nhau" if same else "nhưng nội dung khác (giữ dòng đã xử lý nhiều hơn, dòng kia lưu trong v25_extra)")
                            + (" giữa hai bảng." if cross else " trong cùng bảng."), loser["_id"])
                if not same:
                    dup_notes[key].append({k: v for k, v in loser.items() if k not in DROP_FROM_EXTRA})
                kept[key] = winner
                continue
            kept[key] = row
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    meta: dict[tuple[str, str], tuple[str, str]] = {}
    for key, row in kept.items():
        channel = _channel(row)
        parsed = None
        try:
            parsed = json.loads(key)
        except (TypeError, ValueError):
            pass
        category = row.get("Category_Type") or next((x for x in (parsed or []) if x in (CAT_RETURN, CAT_FAILED)), "")
        order = _s(row.get("Order_ID"))
        if category == CAT_FAILED or (not category and not row.get("Return_Order_ID")):
            workflow, ext = "delivery_failed", f"DF:{order}"
        else:
            workflow, ext = "customer_return", _s(row.get("Return_Order_ID"))
            if not ext:
                ext = f"V25:{order}"
                rep.anomaly("return_without_request_id", "Dòng hoàn không có Return_Order_ID: dùng V25:<mã đơn> làm mã yêu cầu.", row["_id"])
        if not order:
            rep.anomaly("line_without_order", "Dòng không có Order_ID.", row["_id"])
        groups[(channel, ext)].append(row)
        meta[(channel, ext)] = (workflow, order)
    specs: list[Spec] = []
    for (channel, ext), rows in groups.items():
        workflow, order = meta[(channel, ext)]
        rows.sort(key=lambda r: r["_ord"])
        tables_in = {r["_table"] for r in rows}
        if len(tables_in) > 1:
            overlap["cases_with_lines_in_both_tables"] += 1
            rep.anomaly("case_split_across_tables", "Một hồ sơ có dòng ở cả hai bảng V25: gộp thành một hồ sơ.", ext)
        if len({(_s(r.get("Warehouse_Status")), bool(r.get("Received_Date")), bool(r.get("Inspected_At"))) for r in rows}) > 1:
            rep.anomaly("case_lines_disagree", "Các dòng của một hồ sơ có trạng thái kho / nhận / kiểm khác nhau: giữ từng dòng trong v25_lines.", ext)
        if len({_s(r.get("Order_ID")) for r in rows}) > 1:
            rep.anomaly("case_with_several_orders", "Một mã yêu cầu hoàn trỏ tới nhiều mã đơn.", ext)
        sp = Spec(channel, workflow, ext, order, rows, duplicates=[d for r in rows for d in dup_notes.get(r["Import_Key"], [])])
        sp.hash = _digest([{k: v for k, v in r.items() if k not in ("_ord",)} for r in rows])
        specs.append(sp)
    specs.sort(key=lambda s: s.lines[0]["_ord"])
    rep.cases["overlap_between_order_tables"] = {"keys_in_both_tables": overlap["keys_in_both_tables"],
                                                  "keys_repeated_in_one_table": overlap["keys_repeated_in_one_table"],
                                                  "duplicates_identical": overlap["identical"], "duplicates_conflicting": overlap["conflicting"],
                                                  "cases_with_lines_in_both_tables": overlap["cases_with_lines_in_both_tables"]}
    return specs


# ============================================================================= one case, in ERP terms

def _actor(v: Any) -> str:
    return _s(v)[:250]


def _tracking(row: dict, rep: Report) -> tuple[str, str]:
    """(parcel code, original code). The return tracking added later wins over the original (outbound) one."""
    original = wms_eng.normalize_code(row.get("Tracking_ID") or "")
    added = wms_eng.normalize_code(row.get("Return_Tracking_ID") or "")
    code = added or original
    if code and wms_eng.valid_code(code):
        rep.anomaly("invalid_tracking", "Mã vận đơn không hợp lệ theo quy tắc ERP: không tạo kiện (mã vẫn lưu trong v25_lines).", row["_id"])
        code = ""
    return code, original


def intake_lines(spec: Spec, rep: Report) -> list[dict]:
    """V25 rows in the shape ``engines/returns_intake.normalize_row`` outputs (what ``apply_case_source`` consumes)."""
    out: list[dict] = []
    used: set[str] = set()
    failed = spec.workflow == "delivery_failed"
    for r in spec.lines:
        sku = _s(r.get("SKU_ID")) or _s(r.get("Seller_SKU"))
        variant = _s(r.get("Variation"))[:300]
        item_key = intake._digest([sku, variant, ""])
        if item_key in used:  # two lines the ERP key would merge: keep both
            item_key = intake._digest([sku, variant, r["_id"]])
            rep.anomaly("item_key_collision", "Hai dòng cùng SKU + phân loại trong một hồ sơ: giữ riêng từng dòng.", spec.external_id)
        used.add(item_key)
        units, how = line_units(r)
        if how == "unconfirmed":
            rep.anomaly("units_need_confirmation", "Combo/set chưa xác nhận số áo: dùng số lượng của sàn.", r["_id"])
        elif how == "none":
            rep.anomaly("line_without_quantity", "Dòng không có số lượng: dùng 1.", r["_id"])
        code, original = _tracking(r, rep)
        requested = _iso(r.get("Created_At")) or _iso(r.get("Return_Requested_At")) or _iso(r.get("Cancelled_At")) \
            or _iso(r.get("Order_Created_At")) or _iso(r.get("Received_Date"))
        if requested is None:
            requested = datetime.now(VN).isoformat()
            rep.anomaly("line_without_date", "Dòng không có ngày phát sinh: dùng ngày nhập.", r["_id"])
        meta = {"ordered_at": _iso(r.get("Order_Created_At")), "cancelled_at": _iso(r.get("Cancelled_At")),
                "shipping_status": CAT_FAILED if failed else (_s(r.get("Platform_Return_Status")) or None),
                "reason": _s(r.get("Cancel_Reason") if failed else r.get("Return_Reason"))[:500],
                "color": "", "size": "", "original_tracking": original[:80]}
        out.append({
            "row": r["_ord"], "request": spec.external_id, "order": spec.order or _s(r.get("Order_ID")), "sku": sku,
            "seller_sku": _s(r.get("Seller_SKU")), "name": _s(r.get("Product_Name"))[:500] or "Chưa có tên sản phẩm", "variant": variant,
            "quantity": units, "tracking": code, "requested": requested, "status": _s(r.get("Platform_Status"))[:150],
            "substatus": (_s(r.get("Platform_Return_Status")) or _s(r.get("Platform_Order_Status")))[:150],
            "type": "Giao hàng thất bại" if failed else _s(r.get("Return_Sub_Type"))[:150], "unit_amount": None,
            "order_amount": _int(r.get("Order_Amount")), "source_carrier": _s(r.get("Shipping_Provider"))[:150], "meta": meta,
            "item_key": item_key, "warnings": [],
            "raw": {k: v for k, v in r.items() if k not in DROP_FROM_EXTRA and v is not None}})
    return out


def _latest(rows: list[dict], key: str) -> dict:
    return max(rows, key=lambda r: (r.get(key) or 0, -r["_ord"]))


def extras_values(spec: Spec, import_id: uuid.UUID | None = None) -> dict:
    rows = spec.lines
    first = rows[0]
    pick = lambda f: next((r.get(f) for r in rows if r.get(f) not in (None, "")), None)  # noqa: E731
    delivery = _latest(rows, "Delivery_Updated_At")
    inspected = [r for r in rows if r.get("Inspected_At")]
    insp = _latest(inspected, "Inspected_At") if inspected else None
    received = [r for r in rows if r.get("Received_Date")]
    top = _latest(received, "Received_Date") if received else first
    redeliv = [r for r in rows if r.get("Redelivery_Confirmed") is True]
    redo = redeliv[0] if redeliv else first
    refund = next((r for r in rows if r.get("Refund_Check_Status") or r.get("Refund_Manual_Group") or r.get("Refund_Updated_At")), first)
    status_row = max(rows, key=lambda r: (bool(r.get("Inspected_At")), bool(r.get("Received_Date")), -r["_ord"]))
    lines = []
    for r in rows:
        lines.append({k: v for k, v in {
            "record_id": r["_id"], "table": r["_table"], "import_key": r["Import_Key"], "sku_id": _s(r.get("SKU_ID")),
            "seller_sku": _s(r.get("Seller_SKU")), "variation": _s(r.get("Variation")), "platform_quantity": r.get("Quantity"),
            "expected_return_quantity": r.get("Expected_Return_Quantity"), "expected_units": r.get("Expected_Units"),
            "actual_units": r.get("Actual_Units"), "missing_units": r.get("Missing_Units"), "extra_units": r.get("Extra_Units"),
            "quality_status": _s(r.get("Quality_Status")), "condition_class": _s(r.get("Condition_Class")),
            "inspection_result": _s(r.get("Inspection_Result")), "tracking_id": _s(r.get("Tracking_ID")),
            "return_tracking_id": _s(r.get("Return_Tracking_ID")), "received_at": _iso(r.get("Received_Date")),
            "inspected_at": _iso(r.get("Inspected_At")), "warehouse_status": _s(r.get("Warehouse_Status")),
            "processing_stage": _s(r.get("Processing_Stage")), "order_amount": r.get("Order_Amount"),
            "warehouse_note": _s(r.get("Warehouse_Note"))}.items() if v not in ("", None)})
    v25_extra = {"cancel_reason": _s(pick("Cancel_Reason")), "return_reason": _s(pick("Return_Reason")),
                 "platform_status": _s(pick("Platform_Status")), "platform_order_status": _s(pick("Platform_Order_Status")),
                 "sales_channel": _s(pick("Sales_Channel")), "order_created_at": _iso(pick("Order_Created_At")),
                 "cancelled_at": _iso(pick("Cancelled_At")), "order_amount": pick("Order_Amount"), "duplicates": spec.duplicates}
    v25_extra = {k: v for k, v in v25_extra.items() if v not in ("", None, [])}
    notes = [n for n in dict.fromkeys(_s(r.get("Warehouse_Note")) for r in rows) if n]
    return {
        "v25_import_keys": [r["Import_Key"] for r in rows],
        "v25_source": {"tables": {t: [r["_id"] for r in rows if r["_table"] == t] for t in sorted({r["_table"] for r in rows})},
                       "lines": len(rows)},
        "v25_hash": spec.hash, "v25_category": _s(pick("Category_Type")), "v25_import_source": _s(pick("Import_Source")),
        "v25_return_sub_type": _s(pick("Return_Sub_Type")), "import_origin_batch": _s(pick("Import_Origin_Batch")),
        "last_batch_id": _s(pick("Last_Batch_ID")), "receipt_batch_id": _s(top.get("Receipt_Batch_ID")),
        "customer_name": _s(pick("Customer_Name")), "buyer_username": _s(pick("Buyer_Username")),
        "package_id": _s(pick("Package_ID")), "product_code_source": _s(pick("Product_Code_Source")),
        "tracking_source": _s(pick("Tracking_Source")), "v25_tracking_id": _s(pick("Tracking_ID"))[:80],
        "v25_return_tracking_id": _s(pick("Return_Tracking_ID"))[:80],
        "logistics_import_group": _s(pick("Logistics_Import_Group")), "reporting_date_source": _s(pick("Reporting_Date_Source")),
        "reporting_date_fallback": _s(pick("Reporting_Date_Source")) in ("Created Time", "missing")
        or (spec.workflow == "customer_return" and _s(pick("Reporting_Date_Source")) == "" and pick("Return_Requested_At") is None),
        "v25_event_at": _dt(first.get("Created_At")), "platform_return_status": _s(pick("Platform_Return_Status")),
        "source_return_logistics_status": _s(pick("Source_Return_Logistics_Status")),
        "platform_return_reported": _bool(pick("Platform_Return_Reported")),
        "platform_return_reported_at": _dt(pick("Platform_Return_Reported_At")),
        "v25_warehouse_status": _s(status_row.get("Warehouse_Status")), "v25_processing_stage": _s(status_row.get("Processing_Stage")),
        "receipt_confirmed": _bool(pick("Receipt_Confirmed")), "condition_class": _s((insp or {}).get("Condition_Class")),
        "quality_status": _s((insp or {}).get("Quality_Status")), "inspection_result": _s((insp or {}).get("Inspection_Result")),
        "inspection_revision": _int((insp or delivery).get("Inspection_Revision")) or 0,
        "inspection_photos_count": sum(len(r["Inspection_Photos"]) for r in rows if isinstance(r.get("Inspection_Photos"), list)),
        "warehouse_note": "\n".join(notes)[:5000], "processed_by_name": _actor((insp or top).get("Processed_By")),
        "inspected_by_name": _actor((insp or {}).get("Inspected_By")),
        "extra_units": sum(_int(r.get("Extra_Units")) or 0 for r in rows), "missing_units": sum(_int(r.get("Missing_Units")) or 0 for r in rows),
        "v25_lines": lines,
        "delivery_status": _s(delivery.get("Delivery_Status")), "delivery_carrier": _s(delivery.get("Delivery_Carrier")),
        "delivery_courier_name": _s(delivery.get("Delivery_Courier_Name")), "delivery_courier_phone": _s(delivery.get("Delivery_Courier_Phone")),
        "delivery_branch_name": _s(delivery.get("Delivery_Branch_Name")), "delivery_branch_phone": _s(delivery.get("Delivery_Branch_Phone")),
        "delivery_followup_at": _dt(delivery.get("Delivery_Followup_At")), "delivery_claim_no": _s(delivery.get("Delivery_Claim_No")),
        "delivery_evidence_url": _s(delivery.get("Delivery_Evidence_URL")), "delivery_note": _s(delivery.get("Delivery_Note")),
        "delivery_contact_id": _s(delivery.get("Delivery_Contact_ID")), "delivery_revision": _int(delivery.get("Delivery_Revision")) or 0,
        "delivery_updated_at": _dt(delivery.get("Delivery_Updated_At")), "delivery_updated_by_name": _actor(delivery.get("Delivery_Updated_By")),
        "redelivery_confirmed": all(r.get("Redelivery_Confirmed") is True for r in rows),
        "redelivery_confirmed_at": _dt(redo.get("Redelivery_Confirmed_At")), "redelivery_confirmed_by_name": _actor(redo.get("Redelivery_Confirmed_By")),
        "redelivery_delivered_at": _dt(redo.get("Redelivery_Delivered_At")), "redelivery_source": _s(redo.get("Redelivery_Source")),
        "refund_check_status": _s(refund.get("Refund_Check_Status")), "refund_manual_group": _s(refund.get("Refund_Manual_Group")),
        "refund_manual_reason": _s(refund.get("Refund_Manual_Reason")), "refund_reason_code": _s(refund.get("Refund_Reason_Code")),
        "refund_operation_id": _s(refund.get("Refund_Operation_ID")), "refund_revision": _int(refund.get("Refund_Revision")) or 0,
        "refund_updated_at": _dt(refund.get("Refund_Updated_At")), "refund_updated_by_name": _actor(refund.get("Refund_Updated_By")),
        "v25_extra": v25_extra}


# ============================================================================= tables other than cases

def _rows(snapshot: dict, name: str, rep: Report) -> list[dict]:
    t = snapshot["tables"].get(name)
    rows = t["rows"] if t else []
    rep.table(name, len(rows))
    return rows


def _json(text_: Any) -> Any:
    if text_ in (None, ""):
        return {}
    try:
        return json.loads(text_)
    except (TypeError, ValueError):
        return {"_raw": str(text_)}


def _sync(db: Session, ws: uuid.UUID, model, keys: tuple[str, ...], rows: list[dict], rep: Report, table: str, *, append_only: bool = False) -> dict:
    existing = {tuple(getattr(o, k) for k in keys): o for o in db.scalars(select(model).where(model.workspace_id == ws))}
    seen: set[tuple] = set()
    t = rep.table(table, rep.tables.get(table, {}).get("base_rows", len(rows)))
    for vals in rows:
        key = tuple(vals[k] for k in keys)
        if key in seen or any(k in (None, "") for k in key):
            rep.skip(table, "duplicate_or_empty_key")
            rep.anomaly(f"{table}_bad_key", f"{table}: khóa trống hoặc trùng, dòng bị bỏ qua.", str(vals.get("v25_record_id", "")))
            continue
        seen.add(key)
        o = existing.get(key)
        if o is None:
            db.add(model(workspace_id=ws, **vals))
            t["created"] += 1
        elif append_only:
            t["unchanged"] += 1
        else:
            changed = {k: v for k, v in vals.items() if getattr(o, k) != v}
            if changed:
                for k, v in changed.items():
                    setattr(o, k, v)
                t["updated"] += 1
            else:
                t["unchanged"] += 1
    db.flush()
    return {k: o for k, o in existing.items()}


def reference_group(db: Session, ws: uuid.UUID, snapshot: dict, rep: Report) -> None:
    """Small reference tables: V25 staff, status config, import batches, delivery contacts, denominators."""
    rows = _rows(snapshot, STAFF_TABLE, rep)
    _sync(db, ws, V25Staff, ("member_key",), [{
        "member_key": _s(r.get("Member_Key")), "open_id": _s(r.get("Open_ID")), "display_name": _s(r.get("Display_Name")), "role": _s(r.get("Role")),
        "state": _s(r.get("State")), "tenant_key": _s(r.get("Tenant_Key")), "department_names": _s(r.get("Department_Names")),
        "department_ids": _json(r.get("Department_IDs_JSON")) if r.get("Department_IDs_JSON") else [], "join_source": _s(r.get("Join_Source")),
        "notes": _s(r.get("Notes")), "last_login_at": _dt(r.get("Last_Login_At")), "v25_created_at": _dt(r.get("Created_At")),
        "v25_updated_at": _dt(r.get("Updated_At")), "revision": _int(r.get("Revision")) or 1, "v25_record_id": r["_id"]} for r in rows],
          rep, STAFF_TABLE)
    rows = _rows(snapshot, CONFIG_TABLE, rep)
    _sync(db, ws, V25Config, ("kind", "name"), [{
        "kind": "quality" if _s(r.get("Config_Type")) == "quality" else "warehouse", "name": _s(r.get("Status_Name")),
        "sort_order": _int(r.get("Sort_Order")) or 0, "is_received_counted": bool(r.get("Is_Received_Counted")),
        "quality_class": _s(r.get("Quality_Class")), "badge_color": _s(r.get("Badge_Color")), "v25_record_id": r["_id"]} for r in rows],
          rep, CONFIG_TABLE)
    rows = _rows(snapshot, BATCH_TABLE, rep)
    _sync(db, ws, V25Batch, ("batch_id",), [{
        "batch_id": _s(r.get("Batch_ID")), "file_name": _s(r.get("File_Name"))[:300], "detected_type": _s(r.get("Detected_Type")),
        "sales_channel": _s(r.get("Sales_Channel")), "state": _s(r.get("State")), "total_rows": _int(r.get("Total_Rows")) or 0,
        "new_inserted": _int(r.get("New_Inserted")) or 0, "updated_rows": _int(r.get("Updated_Rows")) or 0,
        "data_date_from": _s(r.get("Data_Date_From"))[:10], "data_date_to": _s(r.get("Data_Date_To"))[:10],
        "data_date_basis": _s(r.get("Data_Date_Basis")), "date_coverage_origin": _s(r.get("Date_Coverage_Origin")),
        "date_coverage": _json(r.get("Date_Coverage_JSON")), "checksum": _s(r.get("Checksum")), "upload_by_name": _actor(r.get("Upload_By")),
        "uploaded_at": _dt(r.get("Upload_Time")), "closed_at": _dt(r.get("Closed_At")), "v25_record_id": r["_id"]} for r in rows],
          rep, BATCH_TABLE)
    rows = _rows(snapshot, "Return_Delivery_Contacts", rep)
    _sync(db, ws, ReturnDeliveryContact, ("contact_id",), [{
        "contact_id": _s(r.get("Contact_ID")), "carrier": _s(r.get("Carrier")), "branch_name": _s(r.get("Branch_Name")),
        "branch_phone": _s(r.get("Branch_Phone")), "courier_name": _s(r.get("Courier_Name")), "courier_phone": _s(r.get("Courier_Phone")),
        "contact_note": _s(r.get("Contact_Note")), "active": r.get("Active") is not False, "revision": _int(r.get("Revision")) or 1,
        "updated_by_name": _actor(r.get("Updated_By")), "v25_updated_at": _dt(r.get("Updated_At")), "v25_record_id": r["_id"]} for r in rows],
          rep, "Return_Delivery_Contacts")
    rows = _rows(snapshot, "Reporting_Denominators", rep)
    _sync(db, ws, ReturnDenominator, ("scope_key",), [{
        "scope_key": _s(r.get("Scope_Key"))[:300], "scope_type": _s(r.get("Scope_Type")), "sales_channel": _s(r.get("Sales_Channel")),
        "customer_key": _s(r.get("Customer_Key"))[:200], "start_date": _s(r.get("Start_Date"))[:10], "end_date": _s(r.get("End_Date"))[:10],
        "total_orders": _int(r.get("Total_Orders")) or 0, "note": _s(r.get("Note")), "revision": _int(r.get("Revision")) or 1,
        "updated_by_name": _actor(r.get("Updated_By")), "v25_updated_at": _dt(r.get("Updated_At")), "v25_record_id": r["_id"]} for r in rows],
          rep, "Reporting_Denominators")
    rows = _rows(snapshot, "After_Sales_Config", rep)
    _sync(db, ws, AftersalesConfig, ("config_id",), [{
        "config_id": _s(r.get("Config_ID")), "kind": _s(r.get("Kind")), "name": _s(r.get("Name")), "active": r.get("Active") is not False,
        "sort_order": _int(r.get("Sort_Order")) or 0, "revision": _int(r.get("Revision")) or 1, "updated_by_name": _actor(r.get("Updated_By")),
        "v25_updated_at": _dt(r.get("Updated_At")), "v25_record_id": r["_id"]} for r in rows], rep, "After_Sales_Config")


def event_group(db: Session, ws: uuid.UUID, snapshot: dict, case_ids: dict[tuple[str, str], uuid.UUID | None], rep: Report) -> None:
    """Tickets and the V25 event tables. ``case_ids``: (order id, return order id) -> ERP case id (None when ambiguous)."""
    by_order: dict[str, set[uuid.UUID]] = defaultdict(set)
    for (order, _ret), cid in case_ids.items():
        if cid is not None:
            by_order[order].add(cid)
    rows = _rows(snapshot, "After_Sales_Tickets", rep)
    tickets = []
    for r in rows:
        cands = by_order.get(_s(r.get("Order_ID")), set())
        if len(cands) > 1:
            rep.anomaly("ticket_order_matches_several_cases", "Phiếu hậu mãi: mã đơn có nhiều hồ sơ, không gắn hồ sơ nào.", r["_id"])
        tickets.append({
            "ticket_id": _s(r.get("Ticket_ID")), "request_key": _s(r.get("Request_Key")), "case_id": next(iter(cands)) if len(cands) == 1 else None,
            "order_id": _s(r.get("Order_ID")), "status": _s(r.get("Status")), "category_id": _s(r.get("Category_ID")),
            "category_name": _s(r.get("Category_Name")), "reason_id": _s(r.get("Reason_ID")), "reason_name": _s(r.get("Reason_Name")),
            "product_code": _s(r.get("Product_Code")), "product_name": _s(r.get("Product_Name"))[:500], "quantity": _int(r.get("Quantity")),
            "refund_amount": _int(r.get("Refund_Amount")), "customer_name": _s(r.get("Customer_Name")), "customer_phone": _s(r.get("Customer_Phone")),
            "bank_name": _s(r.get("Bank_Name")), "bank_account": _s(r.get("Bank_Account")), "account_holder": _s(r.get("Account_Holder")),
            "payment_reference": _s(r.get("Payment_Reference")), "notes": _s(r.get("Notes")), "assigned_to_name": _actor(r.get("Assigned_To")),
            "created_by_name": _actor(r.get("Created_By")), "updated_by_name": _actor(r.get("Updated_By")),
            "v25_created_at": _dt(r.get("Created_At")), "v25_updated_at": _dt(r.get("Updated_At")), "completed_at": _dt(r.get("Completed_At")),
            "revision": _int(r.get("Revision")) or 1, "v25_record_id": r["_id"]})
    _sync(db, ws, AftersalesTicket, ("ticket_id",), tickets, rep, "After_Sales_Tickets")
    rows = _rows(snapshot, "After_Sales_History", rep)
    _sync(db, ws, AftersalesHistory, ("event_id",), [{
        "event_id": _s(r.get("Event_ID")), "ticket_id": _s(r.get("Ticket_ID")), "action": _s(r.get("Action")), "state": _s(r.get("State")),
        "performed_by_name": _actor(r.get("Performed_By")), "performed_at": _dt(r.get("Performed_At")), "before": _json(r.get("Before_JSON")),
        "after": _json(r.get("After_JSON")), "v25_record_id": r["_id"]} for r in rows], rep, "After_Sales_History", append_only=True)
    audit_rows: list[dict] = []
    for table, key_field in (("Return_Delivery_History", "Event_Type"), ("Refund_Classification_History", "Action"), ("App_Employee_History", "Action")):
        rows = _rows(snapshot, table, rep)
        for r in rows:
            order, ret = _s(r.get("Order_ID")), _s(r.get("Return_Order_ID"))
            ret = "" if ret in ("None", "null") else ret
            cid = case_ids.get((order, ret)) if (order or ret) else None
            if cid is None and order and not ret:
                cands = by_order.get(order, set())
                cid = next(iter(cands)) if len(cands) == 1 else None
            if cid is None and table != "App_Employee_History":
                rep.anomaly(f"{table}_case_unresolved", f"{table}: sự kiện không gắn được hồ sơ (vẫn lưu).", r["_id"])
            audit_rows.append({
                "source_table": table, "event_id": _s(r.get("Event_ID")), "event_type": _s(r.get(key_field)), "case_id": cid,
                "case_key": _s(r.get("Case_Key")), "subject_key": _s(r.get("Member_Key")), "order_id": order, "return_order_id": ret,
                "tracking_id": _s(r.get("Tracking_ID"))[:80], "sales_channel": _s(r.get("Sales_Channel")), "state": _s(r.get("State")),
                "performed_by_name": _actor(r.get("Performed_By")), "performed_at": _dt(r.get("Performed_At")),
                "before": _json(r.get("Before_JSON")), "after": _json(r.get("After_JSON")), "v25_record_id": r["_id"]})
    existing = {(a.source_table, a.event_id) for a in db.execute(select(V25Audit.source_table, V25Audit.event_id).where(V25Audit.workspace_id == ws))}
    seen = set()
    for vals in audit_rows:
        key = (vals["source_table"], vals["event_id"])
        t = rep.tables[vals["source_table"]]
        if not vals["event_id"] or key in seen:
            rep.skip(vals["source_table"], "duplicate_or_empty_event_id")
        elif key in existing:
            t["unchanged"] += 1
        else:
            db.add(V25Audit(workspace_id=ws, **vals))
            t["created"] += 1
        seen.add(key)
    db.flush()


# ============================================================================= the cases group

def _conditions(db: Session, ws: uuid.UUID, seed: bool) -> dict[str, dict]:
    if seed:
        svc.ensure_defaults(db, ws)
    found = svc.conditions_by_code(db, ws)
    if found:
        return found
    return {code: {"code": code, "label": label, "restockable": rs, "default_disposition": disp, "version": 1}
            for code, label, rs, disp in eng.CONDITIONS}


def _event(ws: uuid.UUID, case_id: uuid.UUID, user_id, action: str, message: str, at: datetime | None = None, data: dict | None = None,
           code: str = "", parcel_id=None, receipt_id=None) -> ReturnEvent:
    e = ReturnEvent(workspace_id=ws, case_id=case_id, receipt_id=receipt_id, parcel_id=parcel_id, request_id="", user_id=user_id,
                    action=action, code=code[:120], message=message, data=data or {})
    if at is not None:
        e.at = at
    return e


def _set_extras(e: ReturnCaseExtras, vals: dict) -> None:
    for k, v in vals.items():
        setattr(e, k, v)


def cases_group(db: Session, ctx: Ctx, specs: list[Spec], rep: Report, *, warehouse_id: int, shop: str, file_hash: str, seed: bool) -> dict:
    """Create / link / refresh the ERP cases. Returns {(order, return id): case id} for the event tables."""
    ws = ctx.workspace_id
    conds = _conditions(db, ws, seed)
    if seed:
        svc.lock_returns(db, ws)  # ensure_defaults may have committed (and released the lock)
    reasons = svc.reasons_map(db, ws)
    catalog = svc.carriers_catalog(db, ws)
    stats = Counter()
    outcome: dict[tuple[str, str], str] = {}
    # --- what exists already
    existing: dict[tuple[str, str], ReturnCase] = {}
    for channel in {s.channel for s in specs}:
        for ext, c in sources._existing_cases(db, ws, channel, shop, [s.external_id for s in specs if s.channel == channel]).items():
            existing[(channel, ext)] = c
    extras_by_case = {e.case_id: e for e in db.scalars(select(ReturnCaseExtras).where(
        ReturnCaseExtras.case_id.in_([c.id for c in existing.values()] or [uuid.uuid4()])))} if existing else {}
    # --- the import record of this file (same file + shop + warehouse = same record, so a re-run adds nothing)
    identity = _digest([IMPORT_KIND, file_hash, str(ws), shop, warehouse_id])
    record = db.scalar(select(ReturnImport).where(ReturnImport.workspace_id == ws, ReturnImport.identity_hash == identity))
    reused_record = record is not None
    if record is None:
        record = ReturnImport(id=uuid.uuid4(), workspace_id=ws, kind=IMPORT_KIND, filename="V25 · Lark Base (.base)", file_hash=file_hash,
                              identity_hash=identity, order_channel="", shop=shop, warehouse_id=warehouse_id,
                              rows=sum(len(s.lines) for s in specs), summary={}, created_by=ctx.user.id)
        db.add(record)
        db.flush()
    new_specs = [s for s in specs if s.key not in existing]
    numbers = iter(svc.next_numbers(db, ws, len(new_specs)))
    # --- receipts that already exist for a code (the ERP got there first)
    all_codes = {code for s in new_specs for r in s.lines for code in [_tracking(r, Report())[0]] if code}
    taken: set[str] = set()
    code_list = sorted(all_codes)
    for i in range(0, len(code_list), 2000):
        taken |= set(db.scalars(select(ReturnReceipt.tracking_code).where(
            ReturnReceipt.workspace_id == ws, ReturnReceipt.warehouse_id == warehouse_id, ReturnReceipt.active,
            ReturnReceipt.tracking_code.in_(code_list[i:i + 2000]))))
    # a code received in several of the new cases: ONE ambiguous receipt, a manager decides
    received_by_code: dict[str, list[Spec]] = defaultdict(list)
    for s in new_specs:
        for code in {_tracking(r, Report())[0] for r in s.lines if r.get("Received_Date")}:
            if code:
                received_by_code[code].append(s)
    shared_codes = {c for c, ss in received_by_code.items() if len(ss) > 1}
    shared_done: set[str] = set()
    case_ids: dict[tuple[str, str], uuid.UUID | None] = {}
    touched_codes: list[str] = []
    new_case_ids: list[uuid.UUID] = []
    created: list[tuple[ReturnCase, Spec]] = []
    built: list[tuple[ReturnCase, Spec, list[dict]]] = []
    now = svc.now()

    def remember(spec: Spec, cid: uuid.UUID) -> None:
        for r in spec.lines:
            key = (_s(r.get("Order_ID")), _s(r.get("Return_Order_ID")))
            case_ids[key] = cid if case_ids.get(key, cid) == cid else None

    for spec in specs:
        vals = extras_values(spec)
        c = existing.get(spec.key)
        if c is not None:
            remember(spec, c.id)
            ex = extras_by_case.get(c.id)
            if ex is None:
                vals["linked_existing"] = True
                db.add(ReturnCaseExtras(case_id=c.id, workspace_id=ws, **vals))
                outcome[spec.key] = "linked"
                stats["linked"] += 1
                rep.anomaly("linked_existing_case", "Hồ sơ đã có trong ERP trước khi nhập V25: chỉ thêm dữ liệu bổ sung, không đổi hồ sơ.", spec.external_id)
            elif ex.v25_hash == spec.hash:
                outcome[spec.key] = "unchanged"
                stats["unchanged"] += 1
            else:
                _set_extras(ex, {k: v for k, v in vals.items() if k != "linked_existing"})
                ex.version += 1
                outcome[spec.key] = "updated"
                stats["updated"] += 1
            continue
        lines = intake_lines(spec, rep)
        c, _changes, _is_new = sources.apply_case_source(
            db, ctx, None, lines, workflow=spec.workflow, channel=spec.channel, shop=shop, warehouse_id=warehouse_id,
            import_id=record.id, number=next(numbers), catalog=catalog, reasons=reasons)
        remember(spec, c.id)
        outcome[spec.key] = "created"
        built.append((c, spec, lines))
    db.flush()  # cases, items and parcels first: receipts and inspections point at them
    for c, spec, lines in built:
        vals = extras_values(spec)
        by_key = {i.item_key: i for i in c.items}
        parcels = {p.tracking_code: p for p in c.parcels}
        # ---- facts the source rows cannot carry
        rows_by_key = {ln["item_key"]: r for ln, r in zip(lines, spec.lines)}
        if any(_s(r.get("Platform_Return_Status")) == "Đã hoàn tiền cho Người mua" for r in spec.lines):
            c.refund_paid = True
        received = [r for r in spec.lines if r.get("Received_Date")]
        receipts: list[ReturnReceipt] = []
        events: list[ReturnEvent] = []
        by_code: dict[str, list[dict]] = defaultdict(list)
        for ln, r in zip(lines, spec.lines):
            if r.get("Received_Date"):
                by_code[ln["tracking"]].append(r)
        for code, rs in by_code.items():
            first = min(rs, key=lambda r: r["Received_Date"])
            at, actor = _dt(first["Received_Date"]), _actor(first.get("Processed_By"))
            if code:
                touched_codes.append(code)
                if code in taken:
                    rep.anomaly("receipt_exists_for_code", "ERP đã có bản ghi nhận cho mã này: không tạo thêm, để ERP ghép.", code)
                    continue
                if code in shared_codes:
                    if code not in shared_done:
                        shared_done.add(code)
                        receipts.append(ReturnReceipt(
                            id=uuid.uuid4(), workspace_id=ws, warehouse_id=warehouse_id, shop=shop, tracking_code=code, order_code=spec.order,
                            carrier_name=parcels[code].carrier_name if code in parcels else "", carrier_id=parcels[code].carrier_id if code in parcels else None,
                            carrier_origin=parcels[code].carrier_origin if code in parcels else "unknown", case_id=None, parcel_id=None,
                            received_at=min(_dt(r["Received_Date"]) for s in received_by_code[code] for r in s.lines
                                            if r.get("Received_Date") and _tracking(r, Report())[0] == code),
                            recorded_by=None, employee_source=actor[:150], note="Nhập từ V25: mã vận đơn dùng chung nhiều hồ sơ, chờ quản lý xác minh.",
                            source="scan", sku_evidence=[], match_state="ambiguous", active=True, version=1))
                        rep.anomaly("shared_tracking_received", "Mã vận đơn đã nhận nhưng dùng chung nhiều hồ sơ: một bản ghi nhận 'cần xác minh', các hồ sơ chưa tính là đã nhận.", code)
                    events.append(_event(ws, c.id, None, "v25_receipt_ambiguous",
                                         f"V25 ghi nhận đã nhận kiện {code} nhưng mã dùng chung nhiều hồ sơ; cần quản lý xác minh.", at,
                                         {"actor": actor, "code": code}, code=code))
                    continue
                p = parcels.get(code)
                if p is not None:
                    p.received_at, p.received_by = at, None
                receipts.append(ReturnReceipt(
                    id=uuid.uuid4(), workspace_id=ws, warehouse_id=warehouse_id, shop=shop, tracking_code=code, order_code=spec.order,
                    carrier_id=p.carrier_id if p else None, carrier_name=p.carrier_name if p else "", carrier_origin=p.carrier_origin if p else "unknown",
                    case_id=c.id, parcel_id=p.id if p else None, received_at=at, recorded_by=None, employee_source=actor[:150],
                    note="Nhập từ V25.", source="scan", sku_evidence=[], match_state="matched", active=True, version=1))
                events.append(_event(ws, c.id, None, "v25_receipt", f"V25: đã nhận kiện {code} ({actor or 'không rõ người nhận'}).", at,
                                     {"actor": actor, "code": code, "receipt_batch_id": _s(first.get("Receipt_Batch_ID"))}, code=code,
                                     parcel_id=p.id if p else None))
            else:
                rep.anomaly("receipt_without_tracking", "V25 ghi đã nhận nhưng không có mã vận đơn: tạo bản ghi nhận theo mã đơn.", spec.external_id)
                receipts.append(ReturnReceipt(
                    id=uuid.uuid4(), workspace_id=ws, warehouse_id=warehouse_id, shop=shop, tracking_code="", order_code=spec.order,
                    case_id=c.id, parcel_id=None, received_at=at, recorded_by=None, employee_source=actor[:150],
                    note="Nhập từ V25: nhận theo mã đơn (V25 không có mã vận đơn).", source="scan", sku_evidence=[], match_state="matched",
                    active=True, version=1))
                events.append(_event(ws, c.id, None, "v25_receipt", f"V25: đã nhận hàng theo mã đơn ({actor or 'không rõ người nhận'}).", at,
                                     {"actor": actor, "order": spec.order}, code=spec.order))
        for rc in receipts:
            db.add(rc)
        # ---- inspection (whole case, only when every line was inspected)
        inspected = [r for r in spec.lines if r.get("Inspected_At")]
        if inspected and len(inspected) == len(spec.lines):
            plain = [{"id": by_key[ln["item_key"]].id, "qty_expected": by_key[ln["item_key"]].qty_expected,
                      "product_code": by_key[ln["item_key"]].product_code} for ln in lines]
            result_lines, codes = [], []
            for ln in lines:
                r, it = rows_by_key[ln["item_key"]], by_key[ln["item_key"]]
                actual = _int(r.get("Actual_Units"))
                if actual is None:
                    rep.anomaly("inspected_without_units", "Dòng đã kiểm nhưng không có Actual_Units: coi như 0.", r["_id"])
                    actual = 0
                code = line_condition(_s(r.get("Quality_Status")), _s(r.get("Condition_Class")), actual, it.qty_expected)
                cond = conds.get(code) or {"restockable": False, "default_disposition": "pending"}
                good_override = actual if _s(r.get("Condition_Class")) == "rework" else None
                good, damaged, missing = eng.stock_split(actual, it.qty_expected, bool(cond["restockable"]), good_override, False)
                it.qty_received, it.qty_good, it.qty_damaged, it.qty_missing, it.condition_code = actual, good, damaged, missing, code
                default = cond.get("default_disposition") or "pending"
                if default == "restock" and (not cond["restockable"] or good <= 0):
                    default = "pending"
                it.disposition = "repair" if _s(r.get("Condition_Class")) == "rework" else default
                extra = _int(r.get("Extra_Units")) or 0
                miss_v25 = _int(r.get("Missing_Units")) or 0
                bits = [f"thiếu {miss_v25}" if miss_v25 else "", f"thừa {extra}" if extra else "", _s(r.get("Quality_Status")),
                        _s(r.get("Warehouse_Note"))]
                it.note = ("V25 · " + " · ".join(b for b in bits if b))[:2000] if any(bits) else ""
                result_lines.append({"id": it.id, "quantity": actual, "condition": code, "qty_good": good})
                codes.append(code)
                if (miss_v25 != max(0, it.qty_expected - actual)) or (extra != max(0, actual - it.qty_expected)):
                    rep.anomaly("v25_missing_extra_mismatch", "Thiếu/thừa V25 không khớp phép tính Actual - Expected.", r["_id"])
            state = case_condition(codes)
            problems = eng.validate_inspection(plain, [{"id": x["id"], "quantity": x["quantity"], "condition": x["condition"],
                                                         "qty_good": x["qty_good"]} for x in result_lines], state, True)
            if problems:
                rep.anomaly("inspection_rule_violation", "Kết quả kiểm V25 không thoả quy tắc kiểm của ERP (vẫn nhập nguyên văn).", spec.external_id)
            when = max(_dt(r["Inspected_At"]) for r in inspected)
            actor = _actor(next((r.get("Inspected_By") for r in sorted(inspected, key=lambda r: -r["Inspected_At"]) if r.get("Inspected_By")), ""))
            note = "; ".join(dict.fromkeys(_s(r.get("Warehouse_Note")) for r in inspected if _s(r.get("Warehouse_Note")))) or "Nhập từ V25."
            db.add(ReturnInspection(workspace_id=ws, case_id=c.id, parcel_id=None, user_id=None, condition=state, items=result_lines,
                                    item_signature=eng.item_signature(plain), note=note[:2000], location="", at=when))
            c.inspection_status, c.inspection_partial, c.inspection_stale, c.inspected_at, c.inspected_by = state, False, False, when, None
            events.append(_event(ws, c.id, None, "v25_inspect", f"V25: kiểm hàng {eng.CONDITION_LABEL.get(state, state)} ({actor or 'không rõ người kiểm'}).",
                                 when, {"actor": actor, "status": state, "partial": False}))
            stats["inspections"] += 1
        elif inspected:
            rep.anomaly("partial_inspection_lines", "Chỉ một phần dòng của hồ sơ được kiểm trong V25: giữ ở v25_lines, ERP coi là chưa kiểm.", spec.external_id)
        if vals["redelivery_confirmed"] and not received:  # V25: delivered again to the customer, no goods come back
            c.no_physical_return = True
            c.note = "V25: phát lại thành công cho khách, không cần hoàn kho."
            stats["no_physical_return"] += 1
        elif any(r.get("Redelivery_Confirmed") is True for r in spec.lines):
            rep.anomaly("partial_redelivery", "Chỉ một phần dòng xác nhận phát lại thành công.", spec.external_id)
        db.add(ReturnCaseExtras(case_id=c.id, workspace_id=ws, **vals))
        db.add(ReturnSourceVersion(workspace_id=ws, case_id=c.id, import_id=record.id, rows=[ln["raw"] for ln in lines], changes=[]))
        events.insert(0, _event(ws, c.id, ctx.user.id, "import", "Nhập từ app hàng hoàn V25 (Lark Base).",
                                now, {"import_id": str(record.id), "v25_status": vals["v25_warehouse_status"], "lines": len(lines)}))
        db.add_all(events)
        new_case_ids.append(c.id)
        created.append((c, spec))
        stats["receipts"] += len(receipts)
        stats["events"] += len(events)
    db.flush()
    # ---- derived state by the ERP rules (shared codes are flagged here, also against cases that existed before)
    svc.refresh_sharing(db, ws, [p.tracking_code for c, _sp in created for p in c.parcels], new_case_ids)
    if taken & set(touched_codes):
        match = receipts_svc.reconcile_receipts(db, ctx, codes=sorted(taken & set(touched_codes)), warehouse_id=warehouse_id, limit=5000)
        stats["reconciled_existing_receipts"] = match.get("matched", 0)
    _state_checks(created, rep)
    for spec in specs:
        for r in spec.lines:
            t = rep.tables[r["_table"]]
            t[outcome[spec.key]] = t.get(outcome[spec.key], 0) + 1
    stats["created"] = len(created)
    stats["items"] = sum(len(c.items) for c, _ in created)
    stats["parcels"] = sum(len(c.parcels) for c, _ in created)
    record.summary = {"created": stats["created"], "linked": stats["linked"], "updated": stats["updated"], "unchanged": stats["unchanged"],
                      "cases": len(specs), "lines": sum(len(s.lines) for s in specs), "file_hash": file_hash}
    rep.cases.update({"groups": len(specs), "lines": sum(len(s.lines) for s in specs), "created": stats["created"], "linked_existing": stats["linked"], "updated_extras": stats["updated"],
                      "unchanged": stats["unchanged"], "items_created": stats["items"], "parcels_created": stats["parcels"],
                      "receipts_created": stats["receipts"], "inspections_created": stats["inspections"], "events_created": stats["events"],
                      "no_physical_return_set": stats["no_physical_return"], "import_record_reused": reused_record,
                      "by_workflow": dict(Counter(s.workflow for s in specs)), "by_channel": dict(Counter(s.channel for s in specs))})
    return case_ids


def _state_checks(created: list[tuple[ReturnCase, Spec]], rep: Report) -> None:
    """Where the ERP rules and V25's labels disagree (never hidden; the ERP state wins, V25's stays in the extras)."""
    for c, spec in created:
        got_receipt = any(r.get("Received_Date") for r in spec.lines)
        if got_receipt and not c.has_receipt:
            rep.anomaly("received_in_v25_not_in_erp", "V25 ghi đã nhận nhưng ERP chưa tính đã nhận (mã vận đơn dùng chung nhiều hồ sơ, chờ xác minh).", spec.external_id)
        if got_receipt and c.obligation == "not_required":
            rep.anomaly("received_but_not_required", "V25 đã nhận hàng nhưng nguồn nói không cần hoàn (ERP: cần xác minh).", spec.external_id)
        if c.obligation == "verify":
            rep.anomaly("obligation_needs_verification", "ERP không suy ra được nghĩa vụ nhận hàng từ trạng thái nguồn V25: 'Cần xác minh'.", spec.external_id)
        if c.financial_conflict:
            rep.anomaly("financial_conflict", "Giá trị đơn khác nhau giữa các dòng của cùng hồ sơ.", spec.external_id)
        if c.data_conflict and not (c.obligation == "verify" or c.financial_conflict):
            rep.anomaly("data_conflict_other", "Hồ sơ bị ERP gắn 'cần xác minh dữ liệu' (mã dùng chung hoặc nhiều hãng).", spec.external_id)


# ============================================================================= reconciliation (SQL, runs inside the transaction)

def reconciliation(db: Session, ws: uuid.UUID, specs: list[Spec]) -> dict:
    states = defaultdict(dict)
    for v25, state, n in db.execute(text(
            "select e.v25_warehouse_status, c.primary_state, count(*) from ret2_case_extras e join ret2_cases c on c.id = e.case_id "
            "where e.workspace_id = :ws group by 1, 2 order by 1, 2"), {"ws": ws}):
        states[v25 or "(trống)"][state] = n
    erp = db.execute(text(
        "select count(distinct c.id), coalesce(sum(i.qty_expected),0), coalesce(sum(i.qty_received),0), coalesce(sum(i.qty_good),0), "
        "coalesce(sum(i.qty_damaged),0), coalesce(sum(i.qty_missing),0), count(i.id) "
        "from ret2_case_extras e join ret2_cases c on c.id = e.case_id left join ret2_items i on i.case_id = c.id and i.active "
        "where e.workspace_id = :ws"), {"ws": ws}).one()
    conditions = dict(db.execute(text(
        "select i.condition_code, count(*) from ret2_case_extras e join ret2_items i on i.case_id = e.case_id where e.workspace_id = :ws "
        "and i.condition_code <> '' group by 1 order by 1"), {"ws": ws}).all())
    counts = {}
    for label, sql in (("cases_with_extras", "select count(*) from ret2_case_extras where workspace_id = :ws"),
                       ("receipts_from_v25", "select count(*) from ret2_receipts where workspace_id = :ws and note like 'Nhập từ V25%'"),
                       ("inspections_for_v25_cases", "select count(*) from ret2_inspections i join ret2_case_extras e on e.case_id = i.case_id where e.workspace_id = :ws"),
                       ("audit_rows", "select count(*) from ret2_v25_audit where workspace_id = :ws"),
                       ("delivery_contacts", "select count(*) from ret2_delivery_contacts where workspace_id = :ws"),
                       ("aftersales_tickets", "select count(*) from ret2_aftersales_tickets where workspace_id = :ws"),
                       ("aftersales_history", "select count(*) from ret2_aftersales_history where workspace_id = :ws"),
                       ("v25_staff", "select count(*) from ret2_v25_staff where workspace_id = :ws"),
                       ("v25_batches", "select count(*) from ret2_v25_batches where workspace_id = :ws")):
        counts[label] = db.scalar(text(sql), {"ws": ws})
    lines = [r for s in specs for r in s.lines]
    num = lambda f: sum(_int(r.get(f)) or 0 for r in lines)  # noqa: E731
    used = sum(line_units(r)[0] for r in lines)
    return {
        "state_matrix": {k: v for k, v in states.items()},
        "units": {"base": {"lines": len(lines), "platform_quantity": num("Quantity"), "units_expected_used": used,
                           "actual_units": num("Actual_Units"), "missing_units": num("Missing_Units"), "extra_units": num("Extra_Units")},
                  "erp": {"cases": erp[0], "qty_expected": int(erp[1]), "qty_received": int(erp[2]), "qty_good": int(erp[3]),
                          "qty_damaged": int(erp[4]), "qty_missing": int(erp[5]), "items": erp[6]}},
        "conditions": conditions, "erp_counts": counts}


# ============================================================================= entry points

def _resolve_warehouse(db: Session, ws: uuid.UUID, warehouse_id: int | None) -> tuple[int, dict]:
    if warehouse_id is not None:
        w = db.get(m.Warehouse, warehouse_id)
        if not w or w.workspace_id != ws:
            raise V25ImportError("Kho không tồn tại trong workspace này.")
        return w.id, {"id": w.id, "name": w.name, "code": w.code, "how": "chosen"}
    w = db.scalar(select(m.Warehouse).where(m.Warehouse.workspace_id == ws, m.Warehouse.status == "active").order_by(m.Warehouse.id).limit(1))
    if not w:
        raise V25ImportError("Workspace chưa có kho nào đang hoạt động; tạo kho trước khi nhập.")
    return w.id, {"id": w.id, "name": w.name, "code": w.code, "how": "default: first active warehouse"}


def _header(snapshot: dict, ws: uuid.UUID, warehouse: dict, shop: str, mode: str) -> dict:
    return {"mode": mode, "workspace_id": str(ws), "warehouse": warehouse, "shop": shop,
            "file": {"sha256": snapshot["file_hash"], "bytes": snapshot["bytes"], "base_rows": snapshot["counts"]}}


def _execute(db: Session, ctx: Ctx, snapshot: dict, warehouse_id: int | None, shop: str, *, write: bool) -> dict:
    ws = ctx.workspace_id
    shop = (shop or "").strip()
    if len(shop) > 120:
        raise V25ImportError("Tên shop tối đa 120 ký tự.")
    wid, wh = _resolve_warehouse(db, ws, warehouse_id)
    rep = Report()
    out = _header(snapshot, ws, wh, shop, "apply" if write else "dry-run")
    specs = collect_specs(snapshot, rep)
    # both modes run the same code; the dry run is rolled back by the caller's savepoint
    if write:
        svc.lock_returns(db, ws)
    reference_group(db, ws, snapshot, rep)
    if write:
        db.commit()
        svc.lock_returns(db, ws)
    case_ids = cases_group(db, ctx, specs, rep, warehouse_id=wid, shop=shop, file_hash=snapshot["file_hash"], seed=write)
    if write:
        db.commit()
        svc.lock_returns(db, ws)
    event_group(db, ws, snapshot, case_ids, rep)
    # tables that are in the file but not understood are reported, never silently ignored
    for name, tbl in snapshot["tables"].items():
        if name not in rep.tables:
            rep.table(name, len(tbl["rows"]))
            rep.skip(name, "unknown_table", len(tbl["rows"]))
            rep.anomaly("unknown_table", f"Bảng {name} không có trong V25 đã biết: không nhập.", name)
    # ERP-side effects of the cases pass anomalies the ERP rules raise (shared codes, verify states)
    rec = reconciliation(db, ws, specs)
    out.update(rep.as_dict())
    out["reconciliation"] = rec
    rep.notes.append("Ảnh kiểm hàng (Inspection_Photos) là tệp đính kèm Lark, không có trong file xuất: chỉ lưu số lượng ảnh.")
    out["notes"] = rep.notes
    if shop == "":
        out["notes"].append("Shop để trống (V25 không ghi shop): nếu sau này nhập file sàn với tên shop khác, hồ sơ cùng mã yêu cầu sẽ bị coi là hồ sơ khác.")
    if write:
        audit(db, ctx, "returns.v25_import", "return_import", "", {"file": snapshot["file_hash"], "cases": out["cases"], "shop": shop})
        db.commit()
    return out


def plan(db: Session, ws: uuid.UUID, snapshot: dict, warehouse_id: int | None = None, shop: str = "") -> dict:
    """DRY RUN: the full pipeline inside a savepoint that is always rolled back; nothing is written."""
    ctx = Ctx(user=SimpleNamespace(id=None), workspace_id=ws, role="owner")  # type: ignore[arg-type]
    sp = db.begin_nested()
    try:
        return _execute(db, ctx, snapshot, warehouse_id, shop, write=False)
    finally:
        sp.rollback()
        db.expire_all()


def apply(db: Session, ctx: Ctx, snapshot: dict, warehouse_id: int | None = None, shop: str = "") -> dict:
    """Write. Three transactions (reference tables, cases, events + tickets); each is idempotent so a failed run is resumed by
    running it again."""
    try:
        return _execute(db, ctx, snapshot, warehouse_id, shop, write=True)
    except Exception:
        db.rollback()
        raise
