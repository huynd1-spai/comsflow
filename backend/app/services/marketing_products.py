"""Product family -> many SKUs (colour x size) on top of the Master Data catalogue (there is no second product table).

Colour, size, sample cost override and lifecycle live in ``mkt_sku_attributes`` keyed by sku_code. This service only ADDS Master Data
SKUs or edits fields it owns; it never removes one. Sample unit cost = per-SKU override, else the Finance cost structure.
"""
from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing_costs as eng
from ..routers.retail import resolve_line
from . import marketing as svc
from .marketing_data import lock

MAX_COST = 10**12


def variation_text(color: str, size: str) -> str:
    return ", ".join(p for p in (color, size) if p)


class CostBook:
    """Cached prefill of a sample unit cost for (SKU, product)."""

    def __init__(self, db: Session, ws: uuid.UUID):
        self.db, self.ws = db, ws
        self.attrs = {a.sku_code: a for a in db.scalars(select(mk.SkuAttribute).where(mk.SkuAttribute.workspace_id == ws))}
        self._cache: dict[tuple[str, str], tuple[int | None, str]] = {}

    def structure(self, code: str, variation: str) -> tuple[int | None, str]:
        key = (code, variation)
        if key not in self._cache:
            r = resolve_line(self.db, self.ws, code, variation) if code else {"status": "missing"}
            self._cache[key] = (r["unit_cost"], r["cost_origin"]) if r["status"] == "ok" else (None, "")
        return self._cache[key]

    def prefill(self, sku_code: str, product_code: str, cost_code: str, variation: str) -> tuple[int | None, str]:
        a = self.attrs.get(sku_code)
        if a is not None and a.unit_cost is not None:
            return a.unit_cost, "sku"
        return self.structure(cost_code or product_code, variation)


def sku_index(db: Session, ws: uuid.UUID) -> dict[str, tuple[m.ProductSku, m.Product]]:
    rows = db.execute(select(m.ProductSku, m.Product).join(m.Product, m.Product.id == m.ProductSku.product_id)
                      .where(m.ProductSku.workspace_id == ws))
    return {s.sku_code.upper(): (s, p) for s, p in rows}


def families(db: Session, ws: uuid.UUID, q: str = "", lifecycle: str = "") -> list[dict]:
    book = CostBook(db, ws)
    needle = q.strip().lower()
    out = []
    for p in db.scalars(select(m.Product).where(m.Product.workspace_id == ws).order_by(m.Product.code).limit(1000)):
        variants = []
        for s in p.skus:
            a = book.attrs.get(s.sku_code)
            color, size = (a.color, a.size) if a else ("", "")
            cost, origin = book.prefill(s.sku_code, p.code, p.cost_parent_code, s.variation)
            variants.append({"sku_code": s.sku_code, "variation": s.variation, "color": color, "size": size, "unit_cost": cost, "cost_origin": origin,
                             "override_cost": a.unit_cost if a else None, "lifecycle": a.lifecycle if a else "", "status": s.status,
                             "version": a.version if a else 0})
        if lifecycle and not any(v["lifecycle"] == lifecycle for v in variants):
            continue
        if needle and needle not in " ".join([p.code, p.name, *[f"{v['sku_code']} {v['color']} {v['size']} {v['variation']}" for v in variants]]).lower():
            continue
        variants.sort(key=lambda v: (v["color"], v["size"], v["sku_code"]))
        out.append({"product_id": str(p.id), "code": p.code, "name": p.name, "notes": p.note, "status": p.status,
                    "colors": sorted({v["color"] for v in variants if v["color"]}), "sizes": sorted({v["size"] for v in variants if v["size"]}),
                    "variants": variants})
    return out


def bulk_upsert(db: Session, ctx: Ctx, d: dict) -> dict:
    """One product and 1..200 SKUs, all or nothing. ``version`` = attribute version the client saw (0 = none yet)."""
    ws = ctx.workspace_id
    code, name = d["product_code"].strip().upper(), d["name"].strip()
    errs = []
    if not eng.PRODUCT_CODE_RE.fullmatch(code):
        errs.append("Mã sản phẩm cha: 2–40 ký tự A–Z, 0–9, dấu . _ -")
    if not 2 <= len(name) <= 160:
        errs.append("Tên sản phẩm cần 2–160 ký tự.")
    variants = d["variants"]
    if not 1 <= len(variants) <= eng.MATRIX_LIMIT:
        errs.append(f"Một lần lưu cần 1–{eng.MATRIX_LIMIT} SKU.")
    lock(db, ws, "sku")
    index = sku_index(db, ws)
    attrs = {a.sku_code: a for a in db.scalars(select(mk.SkuAttribute).where(mk.SkuAttribute.workspace_id == ws))}
    product = db.scalar(select(m.Product).where(m.Product.workspace_id == ws, m.Product.code == code))
    seen: set[str] = set()
    for v in variants:
        sku = v["sku_code"] = v["sku_code"].strip().upper()
        v["color"], v["size"] = v["color"].strip(), v["size"].strip().upper()
        if not eng.SKU_CODE_RE.fullmatch(sku):
            errs.append(f"SKU '{sku}' không hợp lệ (2–60 ký tự A–Z, 0–9, . _ -).")
            continue
        if sku in seen:
            errs.append(f"SKU trùng trong bảng: {sku}.")
        seen.add(sku)
        if v["lifecycle"] not in eng.LIFECYCLES:
            errs.append(f"{sku}: trạng thái SKU không hợp lệ.")
        if v["unit_cost"] is not None and not 0 <= v["unit_cost"] <= MAX_COST:
            errs.append(f"{sku}: giá vốn phải là số nguyên không âm.")
        existing = index.get(sku)
        if existing is None and (not v["color"] or not v["size"]):
            errs.append(f"SKU mới {sku} cần đủ màu và size.")
        if existing is not None and (product is None or existing[1].id != product.id):
            errs.append(f"SKU {sku} đã thuộc sản phẩm {existing[1].code}; không chuyển SKU sang sản phẩm khác.")
    if errs:
        raise svc.fail(errs[:30], "Chưa lưu SKU nào.")
    stale = [v["sku_code"] for v in variants if v["version"] != (attrs[v["sku_code"]].version if v["sku_code"] in attrs else 0)]
    if stale:
        raise HTTPException(409, {"message": f"SKU {', '.join(stale[:5])} đã được sửa ở nơi khác. Hãy tải lại trước khi lưu."})
    if product is None:
        product = m.Product(workspace_id=ws, code=code, name=name, note=d.get("notes") or "")
        db.add(product)
        db.flush()
    else:
        product.name = name
        if d.get("notes") is not None:
            product.note = d["notes"]
    created = updated = 0
    for v in variants:
        sku = v["sku_code"]
        if sku in index:
            row = index[sku][0]
            if not row.variation:
                row.variation = variation_text(v["color"], v["size"])
            updated += 1
        else:
            product.skus.append(m.ProductSku(workspace_id=ws, sku_code=sku, variation=variation_text(v["color"], v["size"])))
            created += 1
        a = attrs.get(sku)
        if a is None:
            a = mk.SkuAttribute(workspace_id=ws, sku_code=sku, version=0)
            db.add(a)
        a.color, a.size, a.unit_cost, a.lifecycle = v["color"], v["size"], v["unit_cost"], v["lifecycle"]
        a.version += 1
    audit(db, ctx, "marketing.sku.upsert", "product", code, {"created": created, "updated": updated, "skus": sorted(seen)[:200]})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Mã sản phẩm hoặc SKU bị trùng. Hãy tải lại và thử lại.")
    return {"product_code": code, "created": created, "updated": updated}
