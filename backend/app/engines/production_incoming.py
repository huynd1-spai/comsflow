"""Incoming goods: FIFO allocation of received bags over open production orders, colour matching and the
warehouse-slip JSON format (pure functions).

Orders are plain dicts: {id, code, supplier, status, cancelled, deleted, version, time, created_at,
items: [{id, variant_id, sku, color, size, qty, received}]}.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .production import RETIRED_SIZES, SIZES, code_of, color_key, normalize_label

MAX_ALLOCATION_ORDERS = 200
MAX_ALLOCATION_LINES = 1000


class IncomingError(ValueError):
    pass


def _matching(order: dict, row: dict) -> dict | None:
    """The order line a received cell may go to: same code + size + colour (a manual pick with a SKU id trusts the id)."""
    trust_id = row.get("mode") != "auto" and row.get("variant_id") is not None
    for i in order["items"]:
        if row.get("variant_id") is not None and i["variant_id"] != row["variant_id"]:
            continue
        if i["size"] != row["size"] or i["size"] not in SIZES:
            continue
        if normalize_label(i["sku"]) != normalize_label(row["sku"]):
            continue
        if trust_id or normalize_label(i["color"]) == normalize_label(row["color"]):
            return i
    return None


def allocate(form: dict, orders: list[dict]) -> dict[str, Any]:
    """Propose how a slip is spread over orders. Nothing is written.

    Manual choices reserve capacity first. Automatic rows then fill only what is still outstanding, oldest order first.
    A surplus goes to an order only when the person picked it; everything else stays unallocated.
    """
    rows = form.get("rows") or []
    if any(r.get("qty") is None for r in rows):
        raise IncomingError("Điền số lượng cho tất cả dòng; nhập 0 nếu không có hàng.")
    if len({r["id"] for r in rows}) != len(rows):
        raise IncomingError("Trùng dòng nhập liệu.")
    positive = [r for r in rows if r["qty"] > 0]
    if not positive:
        raise IncomingError("Phải có ít nhất một dòng nhận hàng.")
    supplier = (form.get("supplier") or "").strip()
    active = [o for o in orders if not o["deleted"] and not o["cancelled"]]

    def eligible(o: dict) -> bool:
        return ((form.get("include_drafts") or o["status"] != "Nháp") and (form.get("include_paused") or o["status"] != "Tạm dừng")
                and (not supplier or o["supplier"] == supplier))

    fifo = sorted(active, key=lambda o: (o["time"], o["created_at"], o["code"], str(o["id"])))
    reserved: dict[Any, int] = {}
    allocations: list[dict] = []
    unallocated: list[dict] = []

    def left_on(item: dict) -> int:
        return item["qty"] - item["received"] - reserved.get(item["id"], 0)

    def add(o: dict, r: dict, qty: int) -> None:
        i = _matching(o, r)
        before = max(0, left_on(i))
        allocations.append({"row_id": r["id"], "order_id": o["id"], "code": o["code"], "supplier": o["supplier"], "line_id": i["id"],
                            "variant_id": i["variant_id"], "sku": i["sku"], "color": i["color"], "size": i["size"], "qty": qty,
                            "pending_before": before, "pending_after": max(0, before - qty), "excess": max(0, qty - before),
                            "standard": i.get("standard") or "", "standard_label": i.get("standard_label") or ""})
        reserved[i["id"]] = reserved.get(i["id"], 0) + qty

    def missing(r: dict, qty: int, reason: str, can_record: bool = True) -> None:
        unallocated.append({"row_id": r["id"], "sku": r["sku"], "color": r["color"], "size": r["size"], "qty": qty, "reason": reason,
                            "can_record_unmatched": can_record})

    for r in (r for r in positive if r.get("mode") not in ("auto", "unmatched")):
        o = next((o for o in active if o["id"] == r.get("order_id") and (not supplier or o["supplier"] == supplier)
                  and _matching(o, r)), None)
        if o:
            add(o, r, r["qty"])
        else:
            missing(r, r["qty"], "Chọn đúng lệnh nhận có cùng mã–màu–size và nhà xưởng.", False)

    for r in (r for r in positive if r.get("mode") == "auto"):
        candidates = [o for o in fifo if eligible(o) and _matching(o, r)]
        pending = [o for o in candidates if left_on(_matching(o, r)) > 0]
        if not supplier and len({o["supplier"] for o in pending}) > 1:
            missing(r, r["qty"], "SKU có lệnh ở nhiều xưởng. Chọn Nhà xưởng trả hàng trước khi tự động cộng dồn.", False)
            continue
        # standard-version guard: the same SKU produced against different locked samples is never merged by guessing
        versions = {_matching(o, r).get("standard") or "" for o in pending}
        if len(versions) > 1 and not (r.get("split_by_standard") or form.get("split_by_standard")):
            names = sorted({_matching(o, r).get("standard_label") or "chưa có chuẩn" for o in pending})
            missing(r, r["qty"], "SKU đang chờ ở các lệnh dùng chuẩn mẫu khác nhau (" + ", ".join(names) + "). Chọn lệnh cho từng "
                    "phần (tách dòng), xác nhận tách lô QC theo chuẩn, hoặc ghi 'chưa đối chiếu lệnh'.", False)
            continue
        left = r["qty"]
        for o in pending:
            take = min(left, max(0, left_on(_matching(o, r))))
            if take > 0:
                add(o, r, take)
                left -= take
            if not left:
                break
        if left and r.get("excess_order_id"):
            target = next((o for o in candidates if o["id"] == r["excess_order_id"]), None)
            if target:
                add(target, r, left)
                left = 0
        if left:
            missing(r, left, "Hàng về vượt tổng còn thiếu. Chọn lệnh nhận phần giao dư hoặc tách dòng nhận thủ công." if candidates
                    else "Không có lệnh phù hợp. Kiểm tra mã–màu–size, xưởng và tùy chọn Nháp/Tạm dừng.")

    for r in (r for r in positive if r.get("mode") == "unmatched"):
        missing(r, r["qty"], "Người nhập chọn ghi nhận chưa đối chiếu lệnh (hàng sửa / lô cũ / chưa có lệnh trên app).")

    ids = sorted({a["order_id"] for a in allocations}, key=str)
    if len(ids) > MAX_ALLOCATION_ORDERS or len(allocations) > MAX_ALLOCATION_LINES:
        raise IncomingError("Phiếu quá lớn. Chia thành các phiếu nhỏ hơn (tối đa 200 lệnh / 1.000 dòng phân bổ).")

    balances = []
    variant_ids = list(dict.fromkeys([r.get("variant_id") for r in positive] + [a["variant_id"] for a in allocations]))
    for vid in (v for v in variant_ids if v is not None):
        mine = [r for r in positive if r.get("variant_id") == vid
                or any(a["variant_id"] == vid and a["row_id"] == r["id"] for a in allocations)]
        related = [i for o in active
                   if (eligible(o) or any(r.get("mode") != "auto" and r.get("order_id") == o["id"] for r in mine))
                   and (not supplier or o["supplier"] == supplier)
                   for i in o["items"] if i["variant_id"] == vid]
        if related:
            balances.append({"variant_id": vid, "sku": related[0]["sku"], "color": related[0]["color"], "size": related[0]["size"],
                             "pending_before": sum(max(0, i["qty"] - i["received"]) for i in related),
                             "received_now": sum(a["qty"] for a in allocations if a["variant_id"] == vid),
                             "pending_after": sum(max(0, left_on(i)) for i in related)})
    return {"allocations": allocations, "unallocated": unallocated, "balances": balances,
            "pending_before": sum(b["pending_before"] for b in balances), "pending_after": sum(b["pending_after"] for b in balances),
            "orders": [{"id": oid, "version": next(o["version"] for o in active if o["id"] == oid)} for oid in ids],
            "entered": sum(r["qty"] for r in positive), "allocated": sum(a["qty"] for a in allocations),
            "remaining": sum(u["qty"] for u in unallocated), "excess": sum(a["excess"] for a in allocations)}


def allocation_snapshot(form: dict, orders: list[dict]) -> list[dict]:
    """Every order that could matter to this slip (also excluded, cancelled or deleted ones). Any change voids a preview."""
    rows = [r for r in form.get("rows") or [] if (r.get("qty") or 0) > 0]
    ids = {r.get("variant_id") for r in rows if r.get("variant_id") is not None}

    def relevant(o: dict) -> bool:
        return any(i["variant_id"] in ids or any(
            r["size"] == i["size"] and normalize_label(r["sku"]) == normalize_label(i["sku"])
            and normalize_label(r["color"]) == normalize_label(i["color"]) for r in rows) for i in o["items"])

    return [{"id": str(o["id"]), "version": o["version"], "supplier": o["supplier"], "status": o["status"], "cancelled": o["cancelled"],
             "deleted": o["deleted"], "time": str(o["time"]),
             "items": sorted(([str(i["id"]), i["variant_id"], i["qty"], i["received"], i["sku"], i["color"], i["size"],
                               i.get("standard") or ""] for i in o["items"]))}
            for o in sorted(orders, key=lambda o: str(o["id"])) if relevant(o)]


# ---------------------------------------------------------------- colour suggestions

UNREADABLE = ("", "chua ro", "unknown", "khong ro")


def match_color(sku: str, raw: str, variants: list[dict], aliases: list[dict]) -> tuple[str, str]:
    """(suggested colour, how it was found). Never guesses across product codes."""
    available = list(dict.fromkeys(v["color"] for v in variants if normalize_label(v["sku"]) == normalize_label(sku)))
    wanted = normalize_label(raw)
    if wanted in UNREADABLE:
        return "", "Cần chọn màu"
    exact = [c for c in available if normalize_label(c) == wanted]
    if len(exact) == 1:
        return exact[0], "Khớp danh mục"
    alias = next((a for a in aliases if normalize_label(a["sku"]) == normalize_label(sku) and a["raw_color"] == wanted), None)
    if alias and alias["color"] in available:
        return alias["color"], "Quy ước đã lưu"
    label = lambda v: re.sub(r"^mau ", "", normalize_label(v))  # noqa: E731
    tokens = label(raw).split()
    found = [c for c in available if tokens and label(c).split()[0] == tokens[0] and all(t in label(c).split() for t in tokens)]
    return (found[0], "Gợi ý theo mã — cần kiểm tra") if len(found) == 1 else ("", "Cần chọn màu")


# ---------------------------------------------------------------- warehouse slip JSON (comsflow.production.import.v1)

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


def _iso(v: str | None) -> str | None:
    if v is not None:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError("ngày phải theo dạng YYYY-MM-DD")
        date.fromisoformat(v)
    return v


class _Item(_Strict):
    sku: str = Field(min_length=1, max_length=90)
    color: str = Field(min_length=1, max_length=200)
    size: Literal["S", "M", "L", "XL", "XS", "XXL", "2XL"]
    quantity: int = Field(ge=0, le=1_000_000)
    source_row: int = Field(ge=1, le=1_000_000)
    bag_no: str = Field(default="", max_length=80)
    sku_source: str = Field(default="", max_length=100)
    needs_review: bool = False
    review_note: str = Field(default="", max_length=2000)


class _Document(_Strict):
    document_id: str = Field(min_length=1, max_length=150)
    document_type: Literal["WAREHOUSE_RECEIPT"]
    document_type_label: str | None = Field(default=None, max_length=200)
    receipt_date: str
    inspection_date: str | None = None
    receipt_number: str | None = Field(default=None, max_length=100)
    supplier: str = Field(min_length=1, max_length=200)
    supplier_review_required: bool = False
    checker: str = Field(default="", max_length=500)

    _dates = field_validator("receipt_date", "inspection_date")(_iso)


class _Slip(_Strict):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, populate_by_name=True)
    schema_: Literal["comsflow.production.import.v1"] = Field(alias="schema")
    import_mode: Literal["WAREHOUSE_RECEIPT"]
    document: _Document
    items: list[_Item] = Field(min_length=1, max_length=2000)
    notes: list[str] = Field(default_factory=list, max_length=100)


def parse_receipt_json(text: str) -> dict[str, Any]:
    if len(text) > 1_000_000:
        raise IncomingError("JSON tối đa 1.000.000 ký tự.")
    content = re.sub(r"^```(?:json)?\s*\n([\s\S]*?)\n```$", r"\1", text.strip().lstrip("﻿"), flags=re.I)
    try:
        raw = json.loads(content)
    except (json.JSONDecodeError, RecursionError):
        raise IncomingError("JSON không hợp lệ. Dán nguyên một đối tượng JSON, kiểm tra dấu phẩy và dấu ngoặc.")
    try:
        slip = _Slip.model_validate(raw)
    except ValidationError as e:
        details = " · ".join(f"{'.'.join(str(p) for p in x['loc'])}: {x['msg']}" for x in e.errors()[:5])
        raise IncomingError("Chỉ nhận JSON WAREHOUSE_RECEIPT theo comsflow.production.import.v1; không nhập JSON lệnh sản xuất. " + details)
    source = slip.model_dump(by_alias=True)
    lines: list[dict] = []
    groups: dict[tuple, dict] = {}
    ignored_zero = 0
    for index, item in enumerate(source["items"], 1):
        if not item["quantity"]:
            ignored_zero += 1
            continue
        if item["size"] in RETIRED_SIZES:
            raise IncomingError(f"Dòng {item['source_row']}: size {item['size']} đã ngừng; sửa nguồn trước khi nhập, không tự chuyển sang XL.")
        sku = code_of(item["sku"])
        key = (item["source_row"], item["bag_no"], sku, item["color"])
        line = groups.get(key)
        if line is None:
            line = groups[key] = {"key": str(len(lines) + 1), "source_row": item["source_row"], "bag": item["bag_no"], "sku": sku,
                                  "color": item["color"], "quantities": {s: 0 for s in SIZES}, "needs_review": False,
                                  "review_notes": [], "sku_sources": [], "source_items": []}
            lines.append(line)
        line["quantities"][item["size"]] += item["quantity"]
        if line["quantities"][item["size"]] > 1_000_000:
            raise IncomingError(f"Dòng {item['source_row']}: tổng size {item['size']} vượt 1.000.000.")
        line["needs_review"] = line["needs_review"] or item["needs_review"]
        for field, value in (("review_notes", item["review_note"]), ("sku_sources", item["sku_source"])):
            if value and value not in line[field]:
                line[field].append(value)
        line["source_items"].append(index)
    if not lines:
        raise IncomingError("JSON không có sản phẩm có số lượng dương.")
    if len(lines) > 250:
        raise IncomingError("Tối đa 250 dòng mã–màu mỗi phiếu (1.000 ô size). Chia chứng từ thành các phiếu có mã riêng.")
    return {"source": source, "lines": lines, "total": sum(sum(x["quantities"].values()) for x in lines), "ignored_zero": ignored_zero}


def document_key(document_id: str) -> str:
    return unicodedata.normalize("NFKC", document_id.strip()).upper()


def json_suggestions(lines: list[dict], variants: list[dict], aliases: list[dict]) -> list[dict]:
    out = []
    for line in lines:
        mine = [v for v in variants if code_of(v["sku"]) == code_of(line["sku"])]
        exact = list(dict.fromkeys(v["color"] for v in mine if color_key(v["color"]) == color_key(line["color"])))
        if len(exact) == 1:
            color, source = exact[0], "Khớp danh mục"
        else:
            color, source = match_color(line["sku"], line["color"], mine, aliases)
            if source == "Khớp danh mục":
                source = "Gợi ý chuẩn hóa — cần kiểm tra"
        out.append({**line, "suggested_sku": mine[0]["sku"] if mine else line["sku"], "suggested_color": color, "match_source": source,
                    "known_sku": bool(mine)})
    return out


def mapping_needs_review(suggestion: dict, mapping: dict) -> bool:
    exact = (code_of(mapping["sku"]) == code_of(suggestion["suggested_sku"]) and mapping["color"] == suggestion["suggested_color"]
             and suggestion["match_source"] in ("Khớp danh mục", "Quy ước đã lưu"))
    return suggestion["needs_review"] or mapping["keep_unmatched"] or not exact
