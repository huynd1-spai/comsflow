"""Quick shipment list import (columns: Mã vận đơn*, Mã đơn hàng, Đơn vị vận chuyển, Ngày cần xuất) with preview before
commit. The full 13-column order file is in ``wms_orders_import``; label PDFs are in ``wms_manifests``."""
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
from ..engines import wms as eng
from ..engines import wms_carriers
from ..engines.returns_intake import identifier
from ..engines.common import norm, to_iso_date
from ..models_wms import Shipment
from . import sheets
from . import wms as svc
from .wms_prescan import lock_codes, pending_count, reconcile_prescans

MAX_ROWS = 20_000
TEMPLATE_HEAD = ["Mã vận đơn", "Mã đơn hàng", "Đơn vị vận chuyển", "Ngày"]
ALIASES = {
    "code": ["Mã vận đơn", "Tracking", "Tracking code", "Mã vận chuyển", "Mã tracking"],
    "order": ["Mã đơn hàng", "Mã đơn", "Order ID", "Mã đơn hàng/số đơn"],
    "carrier": ["Đơn vị vận chuyển", "DVVC", "Đơn vị VC", "Carrier"],
    "date": ["Ngày cần xuất", "Ngày", "Ngày tạo", "Ngày gửi", "Date"],
}
TEMPLATE_ROWS = [["SPXVN012345678", "2600000001", "SPX Express", "2026-11-20"], ["GHN8800112233", "SI-20261120-001", "GHN", "2026-11-20"]]


def parse(data: bytes, filename: str) -> list[dict]:
    """File -> [{row, code, order, carrier, date_raw}] (row = spreadsheet row number). 422 for unreadable / headerless files."""
    try:
        book = sheets.read_workbook(data, filename)
    except sheets.SheetError as e:
        raise HTTPException(422, {"message": str(e), "errors": [str(e)]})
    for sh in book:
        for alias in ALIASES["code"]:
            hi = sheets.header_index(sh["rows"], [alias], norm)
            if hi < 0:
                continue
            headers = [norm(h) if h is not None else "" for h in sh["rows"][hi]]
            pos = {}
            for field, names in ALIASES.items():
                for nm in names:
                    if norm(nm) in headers:
                        pos[field] = headers.index(norm(nm))
                        break
            out = []
            for i, r in enumerate(sh["rows"][hi + 1:], start=hi + 2):
                if not any(v is not None and str(v).strip() != "" for v in r):
                    continue
                def cell(f: str) -> Any:
                    j = pos.get(f)
                    return r[j] if j is not None and j < len(r) else None
                out.append({"row": i, "code": cell("code"), "order": cell("order"), "carrier": cell("carrier"), "date_raw": cell("date")})
            if len(out) > MAX_ROWS:
                raise HTTPException(422, f"File vượt {MAX_ROWS:,} dòng; hãy tách nhỏ file.")
            if not out:
                raise HTTPException(422, "File có tiêu đề nhưng không có dòng dữ liệu.")
            return out
    raise HTTPException(422, {"message": "Không tìm thấy cột 'Mã vận đơn' trong file.",
                              "errors": [f"Cần có các cột: {', '.join(TEMPLATE_HEAD)} (chỉ 'Mã vận đơn' là bắt buộc)."]})


def _exact(v: Any) -> bool:
    """False for a numeric cell that can no longer hold every digit of a long code (or is not a whole number)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            identifier(v)
        except ValueError:
            return False
    return True


def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))  # Excel stores 2600000001 as a float
    return str(v).strip()


def plan(db: Session, ws: uuid.UUID, rows: list[dict], warehouse_id: int | None = None) -> dict:
    """Classify every row (create / update / skip / error) without writing anything."""
    codes = {eng.normalize_code(_s(r["code"])) for r in rows} - {""}
    existing: dict[str, Shipment] = {}
    code_list = sorted(codes)
    for i in range(0, len(code_list), 2000):
        for s in db.scalars(select(Shipment).where(Shipment.workspace_id == ws, Shipment.tracking_code.in_(code_list[i:i + 2000]))):
            existing[s.tracking_code] = s
    nums = {_s(r["order"]) for r in rows} - {""}
    native: dict[str, tuple[str, str]] = {}
    if nums:
        for o in db.scalars(select(m.RetailOrder).where(m.RetailOrder.workspace_id == ws, m.RetailOrder.number.in_(nums))):
            native[o.number] = ("retail", str(o.id))
        for o in db.scalars(select(m.SalesOrder).where(m.SalesOrder.workspace_id == ws, m.SalesOrder.number.in_(nums))):
            native[o.number] = (o.order_type, str(o.id))
    catalog = svc.carriers_for_inference(db, ws)

    seen: dict[str, int] = {}
    items: list[dict] = []
    unknown_carriers: set[str] = set()
    for r in rows:
        code = eng.normalize_code(_s(r["code"]))
        it = {"row": r["row"], "code": code, "order": _s(r["order"]), "carrier": _s(r["carrier"]), "date": "", "action": "error", "message": "",
              "_data": None}
        err = eng.valid_code(code)
        if not err and not (_exact(r["code"]) and _exact(r["order"])):
            err = "Ô số trong Excel đã làm mất chữ số của mã: xuất lại file với cột mã ở dạng văn bản."
        raw_date = r["date_raw"]
        if err:
            it["message"] = err
        elif code in seen:
            it.update(action="skip", message=f"Trùng mã trong file (đã xử lý ở dòng {seen[code]}).")
        else:
            d_iso = to_iso_date(raw_date)
            if raw_date not in (None, "") and not d_iso:
                it["message"] = f"Ngày không hợp lệ: {raw_date!r} (dùng YYYY-MM-DD hoặc DD/MM/YYYY)."
            else:
                it["date"] = d_iso
                seen[code] = r["row"]
                if it["carrier"] and not wms_carriers.match_name(it["carrier"], catalog):
                    unknown_carriers.add(it["carrier"])
                identity = wms_carriers.identify(code, catalog, it["carrier"])
                cid, cname = identity["carrier_id"], identity["carrier_name"]
                ref, num = it["order"], it["order"]
                channel = ""
                if it["order"] in native:
                    channel, ref = native[it["order"]]
                data = {"carrier_id": cid, "carrier_name": cname, "order_channel": channel, "order_ref": ref, "order_number": num,
                        "ship_date": date.fromisoformat(d_iso) if d_iso else None}
                s = existing.get(code)
                if s is None:
                    it.update(action="create", message="Tạo mới.", _data=data)
                elif s.status == "cancelled":
                    it.update(action="skip", message="Vận đơn đã hủy: giữ nguyên.")
                else:
                    changes = {}
                    if it["order"] and (s.order_ref, s.order_number) != (ref, num):
                        changes.update(order_channel=channel, order_ref=ref, order_number=num)
                    if (cid or cname) and not s.handover_id and (s.carrier_id, s.carrier_name) != (cid, cname) and (it["carrier"] or not (s.carrier_id or s.carrier_name)):
                        changes.update(carrier_id=cid, carrier_name=cname)
                    if data["ship_date"] and s.ship_date != data["ship_date"]:
                        changes["ship_date"] = data["ship_date"]
                    if changes:
                        it.update(action="update", message=f"Cập nhật ({', '.join(sorted(changes))}); trạng thái '{eng.STATUS_LABEL[s.status]}' được giữ nguyên.", _data=changes)
                    else:
                        it.update(action="skip", message="Không có thay đổi.")
        items.append(it)
    pending = pending_count(db, ws, [i["code"] for i in items if i["action"] != "error"], warehouse_id, None)
    return {"items": items, "unknown_carriers": sorted(unknown_carriers), "existing": existing, "warehouse_id": warehouse_id,
            "pending_prescans": pending}


def summarize(p: dict, dry_run: bool, filename: str = "") -> dict:
    items = p["items"]
    count = lambda a: sum(1 for i in items if i["action"] == a)  # noqa: E731
    errors = [{"row": i["row"], "code": i["code"], "message": i["message"]} for i in items if i["action"] == "error"]
    shown = [{k: v for k, v in i.items() if not k.startswith("_")} for i in items]
    warnings = []
    if p["unknown_carriers"]:
        warnings.append("Đơn vị vận chuyển chưa có trong Master Data (chỉ lưu tên): " + ", ".join(p["unknown_carriers"][:10]))
    return {"dry_run": dry_run, "filename": filename, "total_rows": len(items), "created": count("create"), "updated": count("update"),
            "skipped": count("skip"), "pending_prescans": p.get("pending_prescans", 0), "errors": errors[:500], "error_count": len(errors), "warnings": warnings, "preview": shown[:300]}


def commit(db: Session, ctx: Ctx, rows: list[dict], filename: str, warehouse_id: int | None = None) -> dict:
    ws = ctx.workspace_id
    codes = [c for c in (eng.normalize_code(_s(r["code"])) for r in rows) if c and not eng.valid_code(c)]
    lock_codes(db, ws, codes)  # before reading the parcels: a scan of one of these codes waits for this import
    p = plan(db, ws, rows, warehouse_id)
    for it in p["items"]:
        d = it["_data"]
        if it["action"] == "create":
            db.add(Shipment(workspace_id=ws, tracking_code=it["code"], status="created", source="import", created_by=ctx.user.id, version=1,
                            note="", hold="", hold_reason="", shop="", warehouse_id=warehouse_id,
                            **{**d, "order_channel": d["order_channel"] if d["order_ref"] else ""}))
        elif it["action"] == "update":
            s = p["existing"][it["code"]]
            for k, v in d.items():
                setattr(s, k, v)
            s.version += 1
    db.flush()
    match = reconcile_prescans(db, ctx, [i["code"] for i in p["items"] if i["action"] != "error"])
    out = {**summarize(p, False, filename), "reconciled_scans": match["matched"], "reconciled_duplicates": match["duplicates"]}
    audit(db, ctx, "wms.shipment.import", "wms_shipment", "", {"filename": filename, "created": out["created"], "updated": out["updated"],
                                                                "skipped": out["skipped"], "errors": out["error_count"]})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Có vận đơn vừa được tạo ở nơi khác trong lúc nhập: hãy xem trước và nhập lại.")
    return out
