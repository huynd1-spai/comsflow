"""Master Data import (preview -> confirm): compares parsed records with the database and applies create/update only.
Nothing is ever deleted; existing values are only overwritten by the columns that the file actually fills in."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..engines import bi_import as eng
from . import sheets

ENTITY_LABEL = {"products": "Sản phẩm & SKU", "partners": "Đối tác", "shops": "Kênh bán / Shop", "warehouses": "Kho & vị trí"}


def read_rows(data: bytes, filename: str) -> list[list[Any]]:
    sheet = sheets.read_workbook(data, filename)[0]
    return sheet["rows"]


def _diff(obj, fields: dict) -> list[str]:
    return [k for k, v in fields.items() if getattr(obj, k) != v]


def plan(db: Session, ws: uuid.UUID, entity: str, parsed: dict) -> dict:
    """Row-level plan: action per record (create | update | unchanged | error) and the errors found against existing data."""
    errors = list(parsed["errors"])
    items: list[dict] = []

    def add(rec, action, changed=None, extra=None):
        items.append({"code": rec["code"], "row": rec["rows"][0], "action": action, "changed": changed or [], **(extra or {})})

    def fail(rec, field, msg):
        errors.append({"row": rec["rows"][0], "field": field, "message": msg})
        add(rec, "error", extra={"message": msg})

    if entity == "products":
        existing = {p.code: p for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
        sku_owner = {s.sku_code: s for s in db.scalars(select(m.ProductSku).where(m.ProductSku.workspace_id == ws))}
        pcode_by_id = {p.id: p.code for p in existing.values()}
        in_file: dict[str, str] = {}
        for rec in parsed["records"]:
            p = existing.get(rec["code"])
            if p is None and not rec["fields"].get("name"):
                fail(rec, "name", f"Sản phẩm mới {rec['code']} cần có tên.")
                continue
            bad = None
            sku_new = sku_upd = 0
            for s in rec["skus"]:
                cur = sku_owner.get(s["sku_code"])
                if in_file.setdefault(s["sku_code"], rec["code"]) != rec["code"]:
                    bad = (s["row"], f"SKU {s['sku_code']} bị gán cho hai sản phẩm khác nhau trong file ({in_file[s['sku_code']]} và {rec['code']}).")
                    break
                if cur is not None and pcode_by_id.get(cur.product_id) != rec["code"]:
                    bad = (s["row"], f"SKU {s['sku_code']} đã thuộc sản phẩm {pcode_by_id.get(cur.product_id, '?')}.")
                    break
                if cur is None:
                    sku_new += 1
                elif _diff(cur, {k: v for k, v in s.items() if k not in ("sku_code", "row")}):
                    sku_upd += 1
            if bad:
                errors.append({"row": bad[0], "field": "sku_code", "message": bad[1]})
                add(rec, "error", extra={"message": bad[1]})
                continue
            if p is None:
                add(rec, "create", list(rec["fields"]), {"skus_new": sku_new, "skus_updated": 0})
            else:
                changed = _diff(p, rec["fields"])
                add(rec, "update" if (changed or sku_new or sku_upd) else "unchanged", changed, {"skus_new": sku_new, "skus_updated": sku_upd})
    elif entity in ("partners", "shops"):
        model = m.Partner if entity == "partners" else m.Shop
        existing = {x.code: x for x in db.scalars(select(model).where(model.workspace_id == ws))}
        for rec in parsed["records"]:
            x = existing.get(rec["code"])
            f = rec["fields"]
            if x is None:
                missing = [k for k in (("type", "name") if entity == "partners" else ("channel", "name")) if not f.get(k)]
                if missing:
                    fail(rec, missing[0], f"Mới tạo {rec['code']} cần có: {', '.join(missing)}.")
                    continue
                add(rec, "create", list(f))
            elif entity == "partners" and f.get("type") and f["type"] != x.type:
                fail(rec, "type", f"Mã {rec['code']} đã tồn tại với loại '{x.type}'; không đổi loại bằng import.")
            else:
                changed = _diff(x, f)
                add(rec, "update" if changed else "unchanged", changed)
    elif entity == "warehouses":
        existing = {w.code: w for w in db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws))}
        for rec in parsed["records"]:
            w = existing.get(rec["code"])
            f = rec["fields"]
            if w is None:
                if not f.get("name"):
                    fail(rec, "name", f"Kho mới {rec['code']} cần có tên.")
                    continue
                add(rec, "create", list(f), {"locations_new": len(rec["locations"])})
            else:
                have = {loc.code: loc for loc in w.locations}
                new = [loc for loc in rec["locations"] if loc["code"] not in have]
                upd = [loc for loc in rec["locations"] if loc["code"] in have and loc["name"] and have[loc["code"]].name != loc["name"]]
                changed = _diff(w, f)
                add(rec, "update" if (changed or new or upd) else "unchanged", changed, {"locations_new": len(new), "locations_updated": len(upd)})
    bad_rows = {e["row"] for e in errors}
    counts = {a: sum(1 for i in items if i["action"] == a) for a in ("create", "update", "unchanged")}
    counts["error"] = len(bad_rows)  # distinct spreadsheet rows with a problem (parse errors and conflicts with existing data)
    return {"entity": entity, "label": ENTITY_LABEL[entity], "items": items, "errors": sorted(errors, key=lambda e: (e["row"], e["field"])),
            "counts": counts, "rows": parsed["rows"], "error_rows": len(bad_rows), "columns": parsed["columns"],
            "ignored_columns": parsed["ignored_columns"], "digest": eng.digest(entity, parsed["records"])}


def apply(db: Session, ws: uuid.UUID, entity: str, parsed: dict, pl: dict) -> dict:
    """Write create/update rows of ``pl`` (rows with errors are skipped). Returns counts. Caller commits."""
    ok = {i["code"]: i for i in pl["items"] if i["action"] in ("create", "update")}
    recs = [r for r in parsed["records"] if r["code"] in ok]
    done = {"created": 0, "updated": 0, "skus_created": 0, "skus_updated": 0, "locations_created": 0}
    if entity == "products":
        existing = {p.code: p for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws))}
        sku_by_code = {s.sku_code: s for s in db.scalars(select(m.ProductSku).where(m.ProductSku.workspace_id == ws))}
        for rec in recs:
            p = existing.get(rec["code"])
            if p is None:
                p = m.Product(workspace_id=ws, code=rec["code"], name=rec["fields"]["name"])
                db.add(p)
                db.flush()
                done["created"] += 1
            else:
                done["updated"] += 1
            for k, v in rec["fields"].items():
                setattr(p, k, v)
            if rec["code"] not in existing and not p.cost_parent_code:
                p.cost_parent_code = rec["code"]
            for s in rec["skus"]:
                cur = sku_by_code.get(s["sku_code"])
                vals = {k: v for k, v in s.items() if k not in ("sku_code", "row")}
                if cur is None:
                    db.add(m.ProductSku(workspace_id=ws, product_id=p.id, sku_code=s["sku_code"], **vals))
                    done["skus_created"] += 1
                else:
                    for k, v in vals.items():
                        setattr(cur, k, v)
                    done["skus_updated"] += 1
    elif entity in ("partners", "shops"):
        model = m.Partner if entity == "partners" else m.Shop
        existing = {x.code: x for x in db.scalars(select(model).where(model.workspace_id == ws))}
        for rec in recs:
            x = existing.get(rec["code"])
            if x is None:
                db.add(model(workspace_id=ws, code=rec["code"], **rec["fields"]))
                done["created"] += 1
            else:
                for k, v in rec["fields"].items():
                    setattr(x, k, v)
                done["updated"] += 1
    elif entity == "warehouses":
        existing = {w.code: w for w in db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws))}
        for rec in recs:
            w = existing.get(rec["code"])
            if w is None:
                w = m.Warehouse(workspace_id=ws, code=rec["code"], **rec["fields"])
                db.add(w)
                db.flush()
                done["created"] += 1
            else:
                for k, v in rec["fields"].items():
                    setattr(w, k, v)
                done["updated"] += 1
            have = {loc.code: loc for loc in w.locations}
            for loc in rec["locations"]:
                if loc["code"] in have:
                    if loc["name"]:
                        have[loc["code"]].name = loc["name"]
                else:
                    db.add(m.WarehouseLocation(workspace_id=ws, warehouse_id=w.id, code=loc["code"], name=loc["name"]))
                    done["locations_created"] += 1
    db.flush()
    return done
