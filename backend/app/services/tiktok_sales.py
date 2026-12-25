"""TikTok orders into the production sales lines, so the forecast no longer needs a file upload.

A line is keyed the way the file import keys it (order id | SKU id), so the same order line is never counted twice.
What a file already wrote is kept, except that an order cancelled since (or partly cancelled) lowers it: the file knows
about returns, the order API does not.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from ..core.deps import Ctx, audit
from ..engines import production_sales as sales
from ..models_production import SalesImport, SalesLine
from ..models_tiktok import TikTokSalesShop
from . import production as svc
from . import tiktok_shops, tiktoday
from .production import bad, user_name

SOURCE = "tiktok"  # SalesImport.mode of a sync; its file_hash holds the shop id
MAX_PAGES = 300  # 30 000 orders per shop and sync
FIRST_DAYS, OVERLAP_DAYS, MIN_DAYS, MAX_DAYS = 14, 3, 3, 31
_FIELDS = ("qty", "kind", "sale_date", "product_code", "color", "size")


def _today() -> date:
    return datetime.now(tiktoday.VN_TZ).date()


def counted(db: Session, ws: uuid.UUID) -> list[dict]:
    """Shops whose orders count as sales: switched on for data and for sales."""
    marks = {r.shop_id: r for r in db.scalars(select(TikTokSalesShop).where(TikTokSalesShop.workspace_id == ws))}
    return [{**s, "synced_at": marks[s["shop_id"]].synced_at} for s in tiktok_shops.active(db, ws) if s["shop_id"] in marks]


def _synced_lines(ws: uuid.UUID) -> list:
    return [SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesImport.mode == SOURCE]


def written(db: Session, ws: uuid.UUID) -> list[dict]:
    """Per shop, the lines a sync put into the figures and that are still counted."""
    found = db.execute(select(SalesImport.file_hash, func.max(SalesImport.filename), func.count())
                       .join(SalesLine, SalesLine.import_id == SalesImport.id).where(*_synced_lines(ws))
                       .group_by(SalesImport.file_hash))
    return [{"shop_id": shop_id, "name": name.removeprefix("TikTok Shop · "), "lines": n} for shop_id, name, n in found]


def status(db: Session, ws: uuid.UUID) -> dict:
    shops = counted(db, ws)
    gaps = [(_today() - s["synced_at"].astimezone(tiktoday.VN_TZ).date()).days if s["synced_at"] else None for s in shops]
    days = FIRST_DAYS if None in gaps or not gaps else min(MAX_DAYS, max(MIN_DAYS, max(gaps) + OVERLAP_DAYS))
    return {"shops": [{"shop_id": s["shop_id"], "name": s["name"], "synced_at": s["synced_at"].isoformat() if s["synced_at"] else None}
                      for s in shops],
            "days": days, "gap": any(g is not None and g + 1 > MAX_DAYS for g in gaps), "written": written(db, ws)}


def _existing(db: Session, ws: uuid.UUID, keys: list[str]) -> dict[str, tuple[SalesLine, str]]:
    found: dict[str, tuple[SalesLine, str]] = {}
    for i in range(0, len(keys), 5000):
        for line, mode in db.execute(select(SalesLine, SalesImport.mode).join(SalesImport, SalesImport.id == SalesLine.import_id)
                                     .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.line_key.in_(keys[i:i + 5000]))):
            found[line.line_key] = (line, mode)
    return found


def _stored(row: dict) -> dict:
    return {"line_key": row["line_key"], "sale_date": date.fromisoformat(row["date"]), "product_code": row["sku"][:90],
            "product_name": row["name"], "color": row["color"], "size": row["size"], "qty": row["qty"], "kind": row["kind"],
            "variation": row["variation"], "reason": row["reason"]}


def _plan(db: Session, ws: uuid.UUID, rows: list[dict]) -> dict:
    """What writing these rows would do. ``write`` holds (values, import to keep or None for the sync's own)."""
    old = _existing(db, ws, [r["line_key"] for r in rows])
    write: list[tuple[dict, uuid.UUID | None]] = []
    retire: list[int] = []
    again: list[int] = []  # unchanged lines of an earlier sync: read again now
    new = changed = same = 0
    for row in rows:
        values = _stored(row)
        hit = old.get(row["line_key"])
        if hit is None:
            write.append((values, None))
            new += 1
            continue
        line, mode = hit
        if mode == SOURCE:
            if all(getattr(line, f) == values[f] for f in _FIELDS):
                again.append(line.id)
                same += 1
                continue
            write.append((values, None))
        else:  # written by a file: only a cancellation may lower it
            kept = {f: getattr(line, f) for f in ("line_key", "sale_date", "product_code", "product_name", "color", "size", "qty",
                                                  "kind", "variation", "reason")}
            if row["kind"] == "excluded" and line.kind != "excluded":
                kept.update(kind="excluded", reason=row["reason"])
            elif line.kind != "excluded" and row["kind"] != "excluded" and row["qty"] < line.qty:
                kept.update(qty=row["qty"])
            else:
                same += 1
                continue
            write.append((kept, line.import_id))
        retire.append(line.id)
        changed += 1
    return {"write": write, "retire": retire, "again": again, "new": new, "changed": changed, "same": same}


def preview(db: Session, ctx: Ctx, days: int) -> dict:
    ws = ctx.workspace_id
    shops = counted(db, ws)
    if not shops:
        bad("Chưa có shop nào được tính số bán. Bật “Tính số bán” ở Kênh bán / Shop / Sàn.")
    from .production_imports import get_color_maps  # imported here: that module imports this one
    until = datetime.now(tiktoday.VN_TZ)
    since = (until - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    maps, mapping = get_color_maps(db, ws), tiktok_shops.product_codes(db, ws)
    read, errors = [], []
    with tiktoday.connect() as client:
        for shop in shops:
            orders, complete = client.orders(shop["shop_id"], since, until, max_pages=MAX_PAGES)
            if not complete:  # half a day of orders would read as a drop in sales
                bad(f"{shop['name']}: quá nhiều đơn cho một lần. Chọn ít ngày hơn.")
            rows = []
            for rec in tiktoday.sales_records(orders):
                try:
                    rows.append(sales.parse_sales_row(rec, svc.digest(f"{rec['Order ID']}|{rec['SKU ID']}"), maps,
                                                      mapping.get(rec["Product ID"], "")))
                except ValueError as e:
                    errors.append(f"Đơn {rec['Order ID']}: {e}")
            read.append({"shop_id": shop["shop_id"], "name": shop["name"], "orders": len(orders), "rows": rows})
        quota = client.quota_left
    if errors:
        bad("TikTok trả về dòng không đọc được.", errors[:50])

    every = [r for s in read for r in s["rows"]]
    plan = _plan(db, ws, every)
    summary = {"single": 0, "combo": 0, "unknown": 0, "excluded": 0}
    unknown: dict[str, int] = {}
    for r in every:
        summary[r["kind"]] += r["qty"]
        if r["kind"] == "unknown":
            unknown[r["name"]] = unknown.get(r["name"], 0) + r["qty"]
    warnings = []
    from_files = [SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.sale_date >= since.date(),
                  SalesImport.mode != SOURCE]
    in_window = db.scalar(select(func.count()).select_from(SalesLine).join(SalesImport, SalesImport.id == SalesLine.import_id).where(*from_files))
    if in_window and every and not any(mode != SOURCE for _, mode in _existing(db, ws, [r["line_key"] for r in every]).values()):
        warnings.append(f"Trong khoảng này đã có {in_window} dòng nhập từ file nhưng không dòng nào khớp đơn TikTok. "
                        "Nếu file đó là của cùng shop thì ghi tiếp sẽ cộng trùng.")
    read_at = until.isoformat()
    p = svc.create_preview(db, ctx, "tiktok_sales", {"since": since.date().isoformat(), "until": until.date().isoformat(),
                                                     "read_at": read_at, "shops": read})
    return {"id": str(p.id), "since": since.date().isoformat(), "until": until.date().isoformat(),
            "shops": [{"name": s["name"], "orders": s["orders"], "lines": len(s["rows"])} for s in read],
            "new": plan["new"], "changed": plan["changed"], "same": plan["same"], "summary": summary,
            "unknown": [{"name": n, "qty": q} for n, q in sorted(unknown.items(), key=lambda x: -x[1])[:20]],
            "warnings": warnings, "quota_left": quota}


def confirm(db: Session, ctx: Ctx, preview_id: uuid.UUID) -> dict:
    p = svc.load_preview(db, ctx, preview_id, "tiktok_sales")
    if p.status == "done":
        return {**p.body["result"], "replayed": True}
    ws, body = ctx.workspace_id, p.body
    svc.lock(db, f"prd-sales:{ws}")
    allowed = {s["shop_id"] for s in counted(db, ws)}
    if any(s["shop_id"] not in allowed for s in body["shops"]):
        raise HTTPException(409, "Danh sách shop tính số bán vừa thay đổi. Đọc đơn lại.")
    read_at = datetime.fromisoformat(body["read_at"])
    total = {"new": 0, "changed": 0, "same": 0}
    for shop in body["shops"]:
        plan = _plan(db, ws, shop["rows"])
        imp = SalesImport(id=uuid.uuid4(), workspace_id=ws, filename=f"TikTok Shop · {shop['name']}"[:300], file_hash=shop["shop_id"],
                          period_start=date.fromisoformat(body["since"]), period_end=date.fromisoformat(body["until"]),
                          exported_at=read_at, mode=SOURCE, rows_count=len(plan["write"]), skipped=plan["same"],
                          user_id=ctx.user.id, user_name=user_name(ctx))
        db.add(imp)
        db.flush()
        if plan["retire"]:  # deactivate, never delete: earlier rows stay on record
            db.execute(update(SalesLine).where(SalesLine.id.in_(plan["retire"])).values(active=False))
        for i in range(0, len(plan["again"]), 5000):
            db.execute(update(SalesLine).where(SalesLine.id.in_(plan["again"][i:i + 5000])).values(import_id=imp.id))
        values = [{**v, "workspace_id": ws, "import_id": keep or imp.id, "active": True} for v, keep in plan["write"]]
        for i in range(0, len(values), 1000):
            db.execute(insert(SalesLine), values[i:i + 1000])
        db.get(TikTokSalesShop, shop["shop_id"]).synced_at = read_at
        for k in total:
            total[k] += plan[k]
    p.status = "done"
    p.body = {"result": total}
    audit(db, ctx, "production.tiktok_sales", "sales_import", "", {**total, "since": body["since"], "until": body["until"]})
    return {**total, "replayed": False}


def undo(db: Session, ctx: Ctx, shop_id: str) -> dict:
    """Take a shop's synced lines out of the sales figures (kept on record). Lines that came from files stay."""
    ws = ctx.workspace_id
    if not any(s["shop_id"] == shop_id for s in written(db, ws)):
        raise HTTPException(404, "Không có số bán đồng bộ nào của shop này.")
    svc.lock(db, f"prd-sales:{ws}")
    ids = select(SalesImport.id).where(SalesImport.workspace_id == ws, SalesImport.mode == SOURCE, SalesImport.file_hash == shop_id)
    removed = db.execute(update(SalesLine).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.import_id.in_(ids))
                         .values(active=False)).rowcount
    mark = db.get(TikTokSalesShop, shop_id)
    if mark is not None and mark.workspace_id == ws:
        mark.synced_at = None
    audit(db, ctx, "production.tiktok_sales_undo", "tiktok_shop", shop_id, {"lines": removed})
    return {"removed": removed}
