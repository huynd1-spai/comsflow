"""Full order file for outbound (13 fields): preview, then commit valid orders (each order entirely or not at all).
Re-importing never touches scan or hand-over history; the product list of an order is replaced, not added up."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import wms_carriers
from ..engines import wms_orders_file as eng_file
from ..engines.returns_intake import text_of
from ..models_wms import ImportTemplate, OrderItem, Shipment
from . import sheets
from . import wms as svc
from .wms_prescan import lock_codes, pending_count, reconcile_prescans


def read_rows(data: bytes, filename: str, mapping: dict[str, str] | None) -> dict:
    try:
        book = sheets.read_workbook(data, filename)
    except sheets.SheetError as e:
        raise svc.invalid(str(e))
    for sheet in book:
        for hi, row in enumerate(sheet["rows"][:30]):
            headers = [text_of(h) for h in row]
            found = eng_file.auto_mapping(headers, mapping)
            if len(found) >= 5:  # enough known columns: the rest can be mapped by hand in the preview
                body = [(n, r) for n, r in enumerate(sheet["rows"][hi + 1:], start=hi + 2) if any(text_of(v) for v in r)]
                if not body:
                    raise svc.invalid("File có tiêu đề nhưng không có dòng dữ liệu.")
                if len(body) > eng_file.MAX_ROWS:
                    raise svc.invalid(f"File vượt {eng_file.MAX_ROWS:,} dòng; hãy tách nhỏ file.")
                return {"headers": [h for h in headers if h], "all_headers": headers, "mapping": found, "body": body}
    raise svc.invalid("Không nhận ra tiêu đề của file đơn hàng đầy đủ. Cần các cột: "
                      + ", ".join(eng_file.FIELDS[f][0] for f in eng_file.REQUIRED) + ".")


def _getter(headers: list[str], mapping: dict[str, str], row: list):
    index = {field: headers.index(header) for field, header in mapping.items() if header in headers}
    return lambda field: row[index[field]] if field in index and index[field] < len(row) else None


def plan(db: Session, ws: uuid.UUID, data: bytes, filename: str, mapping: dict[str, str] | None) -> dict:
    parsed = read_rows(data, filename, mapping)
    missing = [eng_file.FIELDS[f][0] for f in eng_file.REQUIRED if f not in parsed["mapping"]]
    base = {"headers": parsed["headers"], "mapping": parsed["mapping"], "missing_columns": missing,
            "fields": {k: v[0] for k, v in eng_file.FIELDS.items()}, "total_rows": len(parsed["body"])}
    if missing:
        return {**base, "orders": [], "errors": [], "catalog": None}
    getters = [(n, _getter(parsed["all_headers"], parsed["mapping"], r)) for n, r in parsed["body"]]
    valid, errors = eng_file.validate_rows(getters)
    warehouses = list(db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws)))
    wh_by = {}
    for w in warehouses:
        wh_by[wms_carriers.carrier_key(w.name)] = w.id
        wh_by[wms_carriers.carrier_key(w.code)] = w.id
    catalog = svc.carriers_for_inference(db, ws)
    orders: dict[tuple, list[tuple[int, dict]]] = {}
    for number, r in valid:
        orders.setdefault(eng_file.order_key(r), []).append((number, r))
    codes = sorted({r["tracking_code"] for _, r in valid})
    existing: dict[str, Shipment] = {}
    for i in range(0, len(codes), 2000):
        for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code.in_(codes[i:i + 2000]))
                            .order_by(Shipment.id).execution_options(populate_existing=True)):
            existing[s.tracking_code] = s
    out = []
    for key, lines in orders.items():
        channel, shop, order_id = key
        problem = ""
        parcels: dict[str, dict] = {}
        for _, r in lines:
            parcels.setdefault(r["tracking_code"], r)
        siblings = db.scalars(select(Shipment.tracking_code).where(Shipment.workspace_id == ws, Shipment.order_ref == order_id,
                                                                    Shipment.order_channel == channel, Shipment.shop == shop))
        if set(siblings) - set(parcels):
            problem = "File thiếu kiện của đơn đã tồn tại. Nhập đầy đủ mọi kiện và sản phẩm của đơn để tránh cập nhật một phần."
        resolved = {}
        for code, r in parcels.items():
            wid = wh_by.get(wms_carriers.carrier_key(r["warehouse"]))
            carrier = wms_carriers.match_name(r["carrier"], catalog)
            cid, cname = (carrier["id"], carrier["name"]) if carrier else (None, r["carrier"])
            s = existing.get(code)
            if wid is None:
                problem = problem or f"Kho “{r['warehouse']}” chưa có trong Master Data."
            elif s is not None and s.order_ref and (s.order_ref != order_id or (s.order_channel and s.order_channel != channel)
                                                    or (s.shop and s.shop != shop)):
                problem = problem or f"Mã vận đơn {code} đã thuộc đơn khác."
            elif s is not None and s.scanned_at is not None and (
                    (s.warehouse_id is not None and s.warehouse_id != wid)
                    or (s.carrier_name and wms_carriers.carrier_key(s.carrier_name) != wms_carriers.carrier_key(cname))
                    or r["status"] in ("cancelled", "blocked")):
                problem = problem or f"Đơn đã quét ({code}): thay đổi hãng/kho hoặc hủy/chặn phải xử lý ngoại lệ có lý do."
            resolved[code] = {"warehouse_id": wid, "carrier_id": cid, "carrier_name": cname, "row": r, "exists": s is not None}
        if problem:
            errors += [{"row": n, "code": r["tracking_code"], "message": problem} for n, r in lines]
            continue
        out.append({"key": key, "lines": lines, "parcels": resolved})
    errors.sort(key=lambda e: e["row"])
    return {**base, "orders": out, "errors": errors, "catalog": catalog, "existing": existing}


def summarize(db: Session, ws: uuid.UUID, p: dict, dry_run: bool) -> dict:
    parcels = [(code, v) for o in p["orders"] for code, v in o["parcels"].items()]
    preview = []
    for o in p["orders"][:100]:
        channel, shop, order_id = o["key"]
        preview.append({"order_id": order_id, "channel": channel, "shop": shop, "parcels": [
            {"tracking_code": c, "exists": v["exists"], "carrier_name": v["carrier_name"], "due_date": v["row"]["due_date"],
             "status": v["row"]["status"]} for c, v in o["parcels"].items()], "lines": len(o["lines"])})
    return {"dry_run": dry_run, "headers": p["headers"], "mapping": p["mapping"], "missing_columns": p["missing_columns"],
            "fields": p["fields"], "total_rows": p["total_rows"], "valid_rows": sum(len(o["lines"]) for o in p["orders"]),
            "orders": len(p["orders"]), "parcels": len(parcels), "new_parcels": sum(not v["exists"] for _, v in parcels),
            "existing_parcels": sum(v["exists"] for _, v in parcels), "errors": p["errors"][:500], "error_count": len(p["errors"]),
            "pending_prescans": pending_count(db, ws, [c for c, _ in parcels], None, None) if parcels else 0, "preview": preview}


def commit(db: Session, ctx: Ctx, data: bytes, filename: str, mapping: dict[str, str] | None) -> dict:
    ws = ctx.workspace_id
    parsed = read_rows(data, filename, mapping)
    getters = [(n, _getter(parsed["all_headers"], parsed["mapping"], r)) for n, r in parsed["body"]]
    if all(f in parsed["mapping"] for f in eng_file.REQUIRED):
        lock_codes(db, ws, [r["tracking_code"] for _, r in eng_file.validate_rows(getters)[0]])
    p = plan(db, ws, data, filename, mapping)
    if p["missing_columns"]:
        raise svc.invalid("Thiếu cột bắt buộc: " + ", ".join(p["missing_columns"]) + ". Chọn ánh xạ cột.")
    out = summarize(db, ws, p, False)
    codes: list[str] = []
    for order in p["orders"]:
        channel, shop, order_id = order["key"]
        for code, v in order["parcels"].items():
            r = v["row"]
            s = p["existing"].get(code)
            status = "cancelled" if r["status"] == "cancelled" else "created"
            hold = "blocked" if r["status"] == "blocked" else ""
            if s is None:
                s = Shipment(workspace_id=ws, tracking_code=code, status=status, hold=hold, hold_reason="Theo file đơn hàng" if hold else "",
                             source="file", note="", created_by=ctx.user.id, version=1)
                db.add(s)
            else:
                if s.scanned_at is None and s.handover_id is None:
                    s.status, s.hold, s.hold_reason = status, hold, "Theo file đơn hàng" if hold else ""
                s.version += 1
            if s.handover_id is None:
                s.carrier_id, s.carrier_name = v["carrier_id"], v["carrier_name"]
                s.warehouse_id = v["warehouse_id"]
            s.order_channel, s.shop, s.order_ref, s.order_number = channel, shop, order_id, order_id
            s.ship_date = date.fromisoformat(r["due_date"])
            codes.append(code)
        items: dict[tuple, dict[str, Any]] = {}
        for _, r in order["lines"]:
            k = (r["sku"], r["color"], r["size"])
            if k in items:
                items[k]["quantity"] += r["quantity"]
            else:
                items[k] = {"sku": r["sku"], "name": r["product_name"], "color": r["color"], "size": r["size"], "quantity": r["quantity"]}
        for old in db.scalars(select(OrderItem).where(OrderItem.workspace_id == ws, OrderItem.order_channel == channel,
                                                      OrderItem.shop == shop, OrderItem.order_ref == order_id)):
            db.delete(old)
        for item in items.values():
            db.add(OrderItem(workspace_id=ws, order_channel=channel, shop=shop, order_ref=order_id, **item))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Có vận đơn vừa được tạo ở nơi khác trong lúc nhập: hãy xem trước và nhập lại.")
    match = reconcile_prescans(db, ctx, codes)
    audit(db, ctx, "wms.orders.import", "wms_shipment", "", {"filename": filename, "orders": out["orders"], "parcels": out["parcels"],
                                                             "errors": out["error_count"]})
    db.commit()
    return {**out, "reconciled_scans": match["matched"], "reconciled_duplicates": match["duplicates"]}


def templates(db: Session, ws: uuid.UUID) -> list[dict]:
    return [{"id": t.id, "name": t.name, "mapping": t.mapping}
            for t in db.scalars(select(ImportTemplate).where(ImportTemplate.workspace_id == ws).order_by(ImportTemplate.name))]


def save_template(db: Session, ctx: Ctx, name: str, mapping: dict[str, str]) -> dict:
    name = name.strip()
    if len(name) < 2 or len(name) > 100:
        raise svc.invalid("Tên mẫu từ 2 đến 100 ký tự.")
    if not mapping or any(k not in eng_file.FIELDS or len(v) > 200 for k, v in mapping.items()):
        raise svc.invalid("Ánh xạ cột không hợp lệ.")
    t = db.scalar(select(ImportTemplate).where(ImportTemplate.workspace_id == ctx.workspace_id, ImportTemplate.name == name))
    if t is None:
        t = ImportTemplate(workspace_id=ctx.workspace_id, name=name, mapping=mapping)
        db.add(t)
    else:
        t.mapping = mapping
    db.flush()
    audit(db, ctx, "wms.template.save", "wms_template", t.id, {"name": name})
    db.commit()
    return {"id": t.id, "name": t.name, "mapping": t.mapping}
