"""Production data imports, all "preview -> check -> confirm": TikTok Shop order export (sales speed), the stock-count
sheet exported from the team's inventory base, and the planner file. No external API is called."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from .. import models as m
from ..core.deps import Ctx, audit
from ..engines import production as eng
from ..engines import production_sales as sales
from ..engines.common import norm
from ..models_production import SalesImport, SalesLine, Variant
from . import production as svc
from . import sheets, tiktok_sales, tiktok_shops, tiktoday
from .production import bad, conflict, user_name

COLOR_MAP_KEY = "production.color_maps"


# ---------------------------------------------------------------- file reading

def _records(data: bytes, filename: str, header_ok, keep: list[str] | None = None) -> tuple[list[dict], list[str], str]:
    """(records, headers, sheet name) of the first sheet with a header row accepted by ``header_ok``. With ``keep``, only
    those columns are held in the records."""
    if len(data) > sales.MAX_FILE_BYTES:
        bad(f"Tối đa {sales.MAX_FILE_BYTES // (1024 * 1024)} MB mỗi file; hãy chia nhỏ.", code=413)
    try:
        book = sheets.read_workbook(data, filename)
    except sheets.SheetError as e:
        bad(str(e))
    for sheet in book:
        for i, row in enumerate(sheet["rows"][:30]):
            headers = [str(c).strip() if c is not None else "" for c in row]
            if header_ok(headers):
                if keep is not None:
                    wanted = [c for c, h in enumerate(headers) if h in keep]
                    for j in range(i, len(sheet["rows"])):  # in place, so each wide row is freed as soon as it is narrowed
                        r = sheet["rows"][j]
                        sheet["rows"][j] = [r[c] if c < len(r) else None for c in wanted]
                records = sheets.to_records(sheet["rows"], i)
                if len(records) > sales.MAX_DATA_ROWS + 5:
                    bad(f"Tối đa {sales.MAX_DATA_ROWS:,} dòng mỗi file.".replace(",", "."), code=413)
                return records, headers, sheet["name"]
    return [], [str(c or "").strip() for c in book[0]["rows"][0]], book[0]["name"]


def _sales_records(data: bytes, filename: str) -> tuple[list[dict], str]:
    records, headers, sheet = _records(data, filename, lambda h: all(c in h for c in sales.REQUIRED_COLUMNS), keep=sales.SALES_COLUMNS)
    missing = [c for c in sales.REQUIRED_COLUMNS if c not in headers]
    if missing:
        bad("Không nhận diện được cột đơn hàng: thiếu " + ", ".join(missing) + ". Hãy dùng file xuất đơn hàng theo SKU của TikTok Shop.")
    for r in records:
        oid = r.get("Order ID")
        if isinstance(oid, float) or "E+" in str(oid or "").upper():
            bad("Mã đơn đang ở dạng số khoa học (file đã bị Excel làm hỏng). Hãy dùng file xuất trực tiếp.")
    return records, sheet


# ---------------------------------------------------------------- colour maps

def get_color_maps(db: Session, ws: uuid.UUID) -> dict:
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ws, m.Setting.key == COLOR_MAP_KEY))
    return row.value["maps"] if row else sales.DEFAULT_COLOR_MAPS


def set_color_maps(db: Session, ctx: Ctx, maps: dict[str, list[list[str]]]) -> dict:
    clean: dict[str, list[list[str]]] = {}
    for code, rules in maps.items():
        rows = []
        for rule in rules:
            if len(rule) != 2 or not sales.compact_key(rule[0]) or not str(rule[1]).strip() or len(str(rule[1])) > 200:
                bad(f"{code}: mỗi quy tắc gồm cách viết trên file và tên màu chuẩn.")
            rows.append([sales.compact_key(rule[0]), str(rule[1]).strip()])
        if rows:
            clean[eng.code_of(code)] = rows
    row = db.scalar(select(m.Setting).where(m.Setting.workspace_id == ctx.workspace_id, m.Setting.key == COLOR_MAP_KEY))
    if row:
        row.value = {"maps": clean}
    else:
        db.add(m.Setting(workspace_id=ctx.workspace_id, key=COLOR_MAP_KEY, value={"maps": clean}))
    audit(db, ctx, "production.color_maps", "settings", COLOR_MAP_KEY, {"maps": clean})
    return clean


# ---------------------------------------------------------------- sales: inspect / preview / confirm

def inspect_sales(data: bytes, filename: str) -> dict:
    records, sheet = _sales_records(data, filename)
    try:
        return {**sales.describe_sales_rows(filename, records), "sheet": sheet}
    except ValueError as e:
        bad(str(e))


def preview_sales(db: Session, ctx: Ctx, data: bytes, filename: str, period_start: date, period_end: date,
                  exported_at: datetime, mode: str) -> dict:
    if period_start > period_end:
        bad("Kỳ báo cáo không hợp lệ.")
    if mode not in ("replace", "append"):
        bad("Chọn 'Thay thế kỳ' hoặc 'Nhập bổ sung'.")
    if exported_at.tzinfo is None:
        exported_at = exported_at.replace(tzinfo=eng.VN_TZ)
    records, _ = _sales_records(data, filename)
    maps = get_color_maps(db, ctx.workspace_id)
    file_hash = svc.digest(data)
    errors: list[str] = []
    parsed: list[dict] = []
    keys: set[str] = set()
    duplicates = outside = 0
    for n, rec in enumerate(records, 1):
        if not sales.is_data_row(rec):
            continue
        try:
            if any(not str(rec.get(c) if rec.get(c) is not None else "").strip() for c in sales.REQUIRED_COLUMNS):
                raise ValueError("Thiếu cột TikTok bắt buộc")
            line = str(rec.get("Order Line ID") or rec.get("SKU ID") or "").strip()
            if mode == "append" and not line:
                raise ValueError("Nhập bổ sung cần Order Line ID hoặc SKU ID ổn định để chống trùng")
            key = svc.digest(f"{str(rec['Order ID']).strip()}|{line}" if line else f"{file_hash}|{n}")
            row = sales.parse_sales_row(rec, key, maps)
            if not period_start.isoformat() <= row["date"] <= period_end.isoformat():
                outside += 1
                continue
            if key in keys:
                duplicates += 1
                raise ValueError("Trùng định danh đơn/dòng trong file")
            keys.add(key)
            parsed.append(row)
        except ValueError as e:
            if len(errors) < 200:
                errors.append(f"Dòng dữ liệu {n}: {e}")
    if not parsed:
        errors.append("Không có dòng dữ liệu trong kỳ đã chọn. Kiểm tra kỳ báo cáo được nhận diện từ file.")
    warnings = []
    if outside:
        warnings.append(f"Có {outside} dòng ngoài kỳ đã chọn không được nhập; dữ liệu ngoài kỳ trong hệ thống được giữ nguyên.")
    if not any(rec.get("Order Line ID") or rec.get("SKU ID") for rec in records):
        warnings.append("File không có khóa dòng ổn định; chỉ hỗ trợ thay thế kỳ, không bổ sung.")
    synced = [SalesLine.workspace_id == ctx.workspace_id, SalesLine.active.is_(True), SalesImport.mode == tiktok_sales.SOURCE,
              SalesLine.sale_date >= period_start, SalesLine.sale_date <= period_end]
    from_tiktok = set(db.scalars(select(SalesLine.line_key).join(SalesImport, SalesImport.id == SalesLine.import_id).where(*synced)))
    if from_tiktok and not from_tiktok & {r["line_key"] for r in parsed}:
        warnings.append(f"Trong kỳ đã có {len(from_tiktok)} dòng đồng bộ từ TikTok không khớp dòng nào của file. "
                        "Nếu file này của cùng shop thì sẽ cộng trùng.")
    warnings.append("Kiểm tra danh sách bị loại (hủy/hoàn/chưa thanh toán) trước khi xác nhận. Ngày xuất chưa trọn vẹn không tính vào tốc độ bán.")
    summary: dict[str, int] = {"single": 0, "combo": 0, "unknown": 0, "excluded": 0}
    grouped: dict[tuple, dict] = {}
    for row in parsed:
        summary[row["kind"]] += row["qty"]
        if row["kind"] == "single" and row["qty"] > 0:
            g = grouped.setdefault((row["sku"], row["color"], row["size"]),
                                   {"sku": row["sku"], "color": row["color"], "size": row["size"], "name": row["name"], "qty": 0})
            g["qty"] += row["qty"]
    meta = {"filename": filename[:300], "file_hash": file_hash, "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(), "exported_at": exported_at.isoformat(), "mode": mode}
    p = svc.create_preview(db, ctx, "sales", {**meta, "rows": parsed, "errors": errors, "warnings": warnings})
    return {"id": str(p.id), **meta, "count": len(parsed), "errors": errors, "warnings": warnings, "duplicates": duplicates,
            "out_of_period": outside, "summary": summary, "sample": parsed[:100],
            "variants": sorted(grouped.values(), key=lambda g: (g["sku"], g["color"], g["size"]))}


def confirm_sales(db: Session, ctx: Ctx, preview_id: uuid.UUID) -> dict:
    p = svc.load_preview(db, ctx, preview_id, "sales")
    if p.status == "done":
        return {**p.body["result"], "replayed": True}
    body = p.body
    if body["errors"]:
        bad("Hãy sửa lỗi file trước khi nhập.", body["errors"][:50])
    ws = ctx.workspace_id
    svc.lock(db, f"prd-sales:{ws}")
    start, end = date.fromisoformat(body["period_start"]), date.fromisoformat(body["period_end"])
    if body["mode"] == "replace":  # deactivate, never delete: earlier source rows stay on record
        synced = select(SalesImport.id).where(SalesImport.workspace_id == ws, SalesImport.mode == tiktok_sales.SOURCE)
        db.execute(update(SalesLine).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.sale_date >= start,
                                           SalesLine.sale_date <= end, SalesLine.import_id.not_in(synced)).values(active=False))
        # orders read from TikTok stay (another shop's), except the very lines this file carries
        in_file = [r["line_key"] for r in body["rows"]]
        for i in range(0, len(in_file), 5000):
            db.execute(update(SalesLine).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.import_id.in_(synced),
                                               SalesLine.line_key.in_(in_file[i:i + 5000])).values(active=False))
    imp = SalesImport(id=uuid.uuid4(), workspace_id=ws, filename=body["filename"], file_hash=body["file_hash"], period_start=start,
                      period_end=end, exported_at=datetime.fromisoformat(body["exported_at"]), mode=body["mode"],
                      user_id=ctx.user.id, user_name=user_name(ctx))
    db.add(imp)
    db.flush()
    rows = body["rows"]
    previous: dict[str, SalesLine] = {}
    keys = [r["line_key"] for r in rows]
    for i in range(0, len(keys), 5000):
        for ln in db.scalars(select(SalesLine).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True),
                                                     SalesLine.line_key.in_(keys[i:i + 5000]))):
            previous[ln.line_key] = ln
    pending, skipped = [], 0
    for r in rows:
        old = previous.get(r["line_key"])
        if old is not None:
            if (old.qty, old.kind, old.sale_date.isoformat(), old.product_code, old.color, old.size) != \
                    (r["qty"], r["kind"], r["date"], r["sku"], r["color"], r["size"]):
                conflict("Có dòng đã nhập trước đó nay đổi nội dung. Hãy dùng 'Thay thế kỳ' để đối soát.")
            skipped += 1
            continue
        pending.append({"workspace_id": ws, "import_id": imp.id, "line_key": r["line_key"], "sale_date": date.fromisoformat(r["date"]),
                        "product_code": r["sku"][:90], "product_name": r["name"], "color": r["color"], "size": r["size"], "qty": r["qty"],
                        "kind": r["kind"], "variation": r["variation"], "reason": r["reason"], "active": True})
    for i in range(0, len(pending), 1000):
        db.execute(insert(SalesLine), pending[i:i + 1000])
    imp.rows_count, imp.skipped = len(pending), skipped
    result = {"import_id": str(imp.id), "added": len(pending), "skipped": skipped}
    p.status = "done"
    p.body = {**{k: v for k, v in body.items() if k != "rows"}, "result": result}  # the rows now live in prd_sales_lines
    audit(db, ctx, "production.sales_import", "sales_import", imp.id,
          {"filename": body["filename"], "mode": body["mode"], **result, "period_start": body["period_start"], "period_end": body["period_end"]})
    return {**result, "replayed": False}


# ---------------------------------------------------------------- sales report & transfer to the forecast

def _last_full_day(db: Session, ws: uuid.UUID) -> tuple[str | None, str | None]:
    last = db.scalar(select(func.max(SalesLine.sale_date)).where(SalesLine.workspace_id == ws, SalesLine.active.is_(True)))
    if last is None:
        return None, None
    exports = db.scalars(select(SalesImport.exported_at).join(SalesLine, SalesLine.import_id == SalesImport.id)
                         .where(SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.sale_date == last).distinct())
    return last.isoformat(), sales.last_full_day(last.isoformat(), exports)


def sales_variants(db: Session, ws: uuid.UUID, date_from: date | None = None, date_to: date | None = None) -> dict:
    """Single-item sales per code + colour + size: quantity in the viewed period and the standard 2/7-day speed (the
    viewed period never changes the speed window)."""
    last, full = _last_full_day(db, ws)
    base = (SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.kind == "single", SalesLine.qty > 0,
            SalesLine.size.in_(eng.SIZES))
    universe = db.execute(select(SalesLine.product_code, SalesLine.color, SalesLine.size, func.max(SalesLine.product_name))
                          .where(*base).group_by(SalesLine.product_code, SalesLine.color, SalesLine.size)).all()
    period = [*base]
    if date_from:
        period.append(SalesLine.sale_date >= date_from)
    if date_to:
        period.append(SalesLine.sale_date <= date_to)
    qty = {(a, b, c): int(n) for a, b, c, n in db.execute(select(SalesLine.product_code, SalesLine.color, SalesLine.size,
           func.sum(SalesLine.qty)).where(*period).group_by(SalesLine.product_code, SalesLine.color, SalesLine.size))}
    recent: dict[tuple, dict[str, int]] = {}
    if full:
        lo, hi = date.fromisoformat(sales.shift_day(full, -6)), date.fromisoformat(full)
        for a, b, c, day, n in db.execute(select(SalesLine.product_code, SalesLine.color, SalesLine.size, SalesLine.sale_date,
                                                 func.sum(SalesLine.qty)).where(*base, SalesLine.sale_date >= lo, SalesLine.sale_date <= hi)
                                          .group_by(SalesLine.product_code, SalesLine.color, SalesLine.size, SalesLine.sale_date)):
            recent.setdefault((a, b, c), {})[day.isoformat()] = int(n)
    rows = [{"sku": a, "color": b, "size": c, "name": name or "", "qty": qty.get((a, b, c), 0),
             **sales.rates(recent.get((a, b, c), {}), full)} for a, b, c, name in universe] if full else []
    rows.sort(key=lambda r: (-r["qty"], r["sku"], r["color"], r["size"]))
    daily = [{"date": day.isoformat(), "sku": code, "qty": int(n)} for day, code, n in db.execute(
        select(SalesLine.sale_date, SalesLine.product_code, func.sum(SalesLine.qty)).where(*period)
        .group_by(SalesLine.sale_date, SalesLine.product_code).order_by(SalesLine.sale_date, SalesLine.product_code))]
    return {"last_date": last, "last_full_day": full, "variants": rows, "daily": daily}


def issue_rows(db: Session, ws: uuid.UUID, date_from: date | None, date_to: date | None, limit: int | None = 500) -> tuple[list[dict], dict]:
    where = [SalesLine.workspace_id == ws, SalesLine.active.is_(True), SalesLine.kind != "single"]
    if date_from:
        where.append(SalesLine.sale_date >= date_from)
    if date_to:
        where.append(SalesLine.sale_date <= date_to)
    totals = {"combo": 0, "unknown": 0, "excluded": 0}
    for kind, n in db.execute(select(SalesLine.kind, func.sum(SalesLine.qty)).where(*where).group_by(SalesLine.kind)):
        totals[kind] = int(n)
    q = select(SalesLine).where(*where).order_by(SalesLine.sale_date.desc(), SalesLine.id)
    rows = [{"date": r.sale_date.isoformat(), "sku": r.product_code, "color": r.color, "size": r.size, "variation": r.variation,
             "qty": r.qty, "kind": r.kind, "reason": r.reason} for r in db.scalars(q.limit(limit) if limit else q)]
    return rows, totals


def sales_report(db: Session, ws: uuid.UUID, date_from: date | None, date_to: date | None) -> dict:
    data = sales_variants(db, ws, date_from, date_to)
    issues, totals = issue_rows(db, ws, date_from, date_to)
    imports = [{"id": str(i.id), "filename": i.filename, "period_start": i.period_start.isoformat(),
                "period_end": i.period_end.isoformat(), "exported_at": i.exported_at.isoformat(), "mode": i.mode, "rows": i.rows_count,
                "skipped": i.skipped, "by": i.user_name, "imported_at": i.imported_at.isoformat()}
               for i in db.scalars(select(SalesImport).where(SalesImport.workspace_id == ws).order_by(SalesImport.imported_at.desc()).limit(50))]
    return {**data, "issues": issues, "issue_totals": totals, "imports": imports, "source_note": svc.SALES_SOURCE_NOTE,
            "coverage_warning": "Trung bình chia cố định cho 2 và 7 ngày; hãy chắc chắn file bao phủ đủ cửa sổ, ngày thiếu không được nội suy."}


def sync_sales(db: Session, ctx: Ctx, mode: str, keys: list[dict] | None) -> dict:
    """Copy the sales speed into the forecast. Stock, incoming, lifecycle and test quantity are left alone."""
    if mode not in ("2", "7"):
        bad("Chọn tốc độ 2 ngày hoặc 7 ngày.")
    report = sales_variants(db, ctx.workspace_id)
    ident = lambda s: (eng.code_of(s["sku"]), eng.color_key(s["color"]), s["size"])  # noqa: E731
    wanted = None if keys is None else {ident(k) for k in keys}
    if wanted is not None and (not wanted or not wanted <= {ident(r) for r in report["variants"]}):
        bad("Chọn SKU có dữ liệu bán hợp lệ trước khi chuyển sang dự báo.")
    if not report["variants"]:
        bad("Chưa có dữ liệu bán hàng hợp lệ.")
    svc.lock(db, f"prd-catalog:{ctx.workspace_id}")
    existing = svc.variant_map(db, ctx.workspace_id)
    merged: dict[tuple, dict] = {}  # two spellings that differ only in letter case are one SKU
    for r in report["variants"]:
        k = ident(r)
        if wanted is not None and k not in wanted:
            continue
        if k not in merged:
            merged[k] = dict(r)
        else:
            for f in ("day1", "day2", "q7"):
                merged[k][f] += r[f]
            merged[k]["r7"] = merged[k]["q7"] / 7
    created = kept_manual = 0
    source = f"Doanh số TikTok {mode} ngày; đến {report['last_full_day']}"
    for k, r in merged.items():
        v = existing.get(k)
        if v is None:
            v = svc.create_variant(db, ctx, r["sku"], r["color"], r["size"], name=r["name"][:300])
            existing[k] = v
            created += 1
        before = svc.variant_dict(v)
        v.day1, v.day2, v.sales_source = r["day1"], r["day2"], source
        if mode == "7":
            v.abnormal, v.abnormal_by_sync, v.manual_rate = True, True, r["r7"]
        elif v.abnormal and v.abnormal_by_sync:
            v.abnormal, v.abnormal_by_sync = False, False  # undo the flag an earlier 7-day transfer set
        elif v.abnormal:
            kept_manual += 1  # a person marked this SKU as an abnormal day: keep their standard rate
        if svc.variant_dict(v) != before:
            v.version += 1
    db.flush()
    result = {"count": len(merged), "created": created, "kept_manual": kept_manual, "mode": mode}
    audit(db, ctx, "production.sales_sync", "production_sku", "", result)
    return result


# ---------------------------------------------------------------- stock-count sheet

def preview_stock(db: Session, ctx: Ctx, data: bytes, filename: str, blank_as_zero: bool, create_missing: bool,
                  scope: list[int] | None, mapping_override: dict[str, str] | None) -> dict:
    is_admin = "admin" in ctx.caps
    if scope is None and not is_admin:
        bad("Chọn SKU cần cập nhật tồn trong bảng Dự kiến sản xuất (chỉ quản trị viên được nhập toàn bộ file).", code=403)
    if create_missing and not is_admin:
        bad("Chỉ quản trị viên được bật tạo SKU còn thiếu.", code=403)
    if scope is not None and (not 1 <= len(scope) <= 2000 or len(set(scope)) != len(scope)):
        bad("Chọn từ 1 đến 2.000 SKU, không trùng.")

    def header_ok(headers: list[str]) -> bool:
        mapping, errs = sales.map_stock_columns(headers, mapping_override)
        return not errs and bool(mapping)

    records, headers, sheet = _records(data, filename, header_ok)
    mapping, errs = sales.map_stock_columns(headers, mapping_override)
    if errs:
        bad("Không đọc được cột tồn kho. Cần: mã sản phẩm, màu, ngày kiểm và các cột S/M/L/XL.", errs)
    parsed = sales.normalize_inventory(records, mapping, blank_as_zero, eng.vn_today())
    variants = svc.variant_map(db, ctx.workspace_id)
    by_id = {v.id: v for v in variants.values()}
    if scope is not None and any(i not in by_id for i in scope):
        conflict("SKU đã thay đổi; hãy tải lại dữ liệu.")
    rows, errors, warnings = [], list(parsed["errors"]), list(parsed["warnings"])
    for r in parsed["rows"]:
        v = variants.get((r["sku"], eng.color_key(r["color"]), r["size"]))
        if scope is not None and (v is None or v.id not in scope):
            continue
        older = bool(v and v.stock is not None and v.inventory_date and r["date"] < v.inventory_date.isoformat())
        action = "older" if older else "unknown" if v is None and not create_missing else "update" if v else "create"
        rows.append({**r, "id": v.id if v else None, "version": v.version if v else None, "previous": v.stock if v else None,
                     "action": action})
    if scope is not None:
        missing = set(scope) - {r["id"] for r in rows}
        if missing:
            warnings.append(f"{len(missing)} SKU được chọn không có số tồn phù hợp trong file: giữ nguyên, không tự đưa về 0.")
    unknown = sum(1 for r in rows if r["action"] == "unknown")
    older_n = sum(1 for r in rows if r["action"] == "older")
    if unknown:
        warnings.append(f"{unknown} SKU chưa có trong danh mục: bỏ qua. Quản trị viên có thể bật tạo SKU còn thiếu rồi xem trước lại.")
    if older_n:
        warnings.append(f"{older_n} SKU có tồn trong ứng dụng mới hơn ngày kiểm trong file: bỏ qua để bảo vệ dữ liệu mới.")
    count = sum(1 for r in rows if r["action"] in ("update", "create"))
    if not count:
        errors.append("Không có SKU đủ điều kiện cập nhật. Kiểm tra file, ngày kiểm, ô trống và danh mục.")
    body = {"filename": filename[:200], "sheet": sheet, "mapping": mapping, "rows": rows, "errors": errors, "warnings": warnings,
            "count": count, "read_rows": parsed["read_rows"], "blank_as_zero": blank_as_zero}
    p = svc.create_preview(db, ctx, "stock", body)
    return {"id": str(p.id), **body, "headers": [h for h in headers if h], "fetched_at": p.created_at.isoformat()}


def confirm_stock(db: Session, ctx: Ctx, preview_id: uuid.UUID) -> dict:
    p = svc.load_preview(db, ctx, preview_id, "stock")
    if p.status == "done":
        return {**p.body["result"], "replayed": True}
    body = p.body
    if body["errors"]:
        bad("Sửa lỗi file và xem trước lại trước khi cập nhật.", body["errors"][:50])
    svc.check_fresh(p, "Bản xem trước quá 15 phút; hãy xem trước lại.")
    svc.lock(db, f"prd-catalog:{ctx.workspace_id}")
    current = {v.id: v for v in db.scalars(select(Variant).where(Variant.workspace_id == ctx.workspace_id).order_by(Variant.id)
                                           .with_for_update().execution_options(populate_existing=True))}
    keys = {(v.product_code, v.color_key, v.size) for v in current.values()}
    apply = [r for r in body["rows"] if r["action"] in ("update", "create")]
    for r in apply:  # validate everything before writing anything
        if r["id"] is not None and (r["id"] not in current or current[r["id"]].version != r["version"]):
            conflict("SKU đã được người khác cập nhật; hãy xem trước lại.")
        if r["id"] is None and (r["sku"], eng.color_key(r["color"]), r["size"]) in keys:
            conflict("SKU mới đã được tạo trong lúc xem trước; hãy xem trước lại.")
    for r in apply:
        source = f"File tồn {body['filename']} / dòng {r['row']}"[:300]
        counted = date.fromisoformat(r["date"])
        if r["id"] is None:
            svc.create_variant(db, ctx, r["sku"], r["color"], r["size"], stock=r["stock"], inventory_date=counted, inventory_source=source)
        else:
            v = current[r["id"]]
            v.stock, v.inventory_date, v.inventory_source, v.version = r["stock"], counted, source, v.version + 1  # replaces
            svc.snapshot(db, ctx, v, source)
    result = {"count": len(apply)}
    svc.finish_preview(p, result)
    audit(db, ctx, "production.stock_import", "preview", p.id,
          {"filename": body["filename"], "count": len(apply),
           "rows": [{k: r[k] for k in ("sku", "color", "size", "previous", "stock", "date", "action")} for r in apply]})
    return {**result, "replayed": False}


# ---------------------------------------------------------------- planner file (adds new SKUs only)

def preview_planner(db: Session, ctx: Ctx, data: bytes, filename: str) -> dict:
    need = ["ma_sp", "mau", "size"]
    records, headers, _ = _records(data, filename, lambda h: all(c in [x.lower() for x in h] for c in need))
    if not all(c in [x.lower() for x in headers] for c in need):
        if all(c in headers for c in sales.REQUIRED_COLUMNS):
            bad("Đây là file xuất đơn hàng TikTok, không phải file kế hoạch. Hãy nhập ở trang Dữ liệu bán hàng.")
        bad("Không tìm thấy dòng tiêu đề. Cần các cột: " + ", ".join(sales.PLANNER_COLUMNS))
    existing = set(svc.variant_map(db, ctx.workspace_id))
    rows, errors, seen = [], [], set()
    for n, rec in enumerate(records, 2):
        try:
            row = sales.parse_planner_row({k.lower(): v for k, v in rec.items()})
            key = (row["product_code"], eng.color_key(row["color"]), row["size"])
            if key in seen:
                raise ValueError("Trùng SKU trong file.")
            if key in existing:
                raise ValueError(f"SKU {row['product_code']} / {row['color']} / {row['size']} đã có; file kế hoạch không ghi đè.")
            seen.add(key)
            rows.append(row)
        except ValueError as e:
            errors.append(f"Dòng {n}: {e}")
    if not rows and not errors:
        errors.append("File không có dòng dữ liệu.")
    body = {"filename": filename[:200], "rows": rows, "errors": errors[:200], "count": len(rows)}
    p = svc.create_preview(db, ctx, "planner", body)
    return {"id": str(p.id), **body, "rows": rows[:200]}


def confirm_planner(db: Session, ctx: Ctx, preview_id: uuid.UUID) -> dict:
    p = svc.load_preview(db, ctx, preview_id, "planner")
    if p.status == "done":
        return {**p.body["result"], "replayed": True}
    if p.body["errors"]:
        bad("File còn dòng lỗi, chưa lưu gì.", p.body["errors"][:50])
    svc.lock(db, f"prd-catalog:{ctx.workspace_id}")
    for row in p.body["rows"]:
        fields = {k: row[k] for k in ("health", "day1", "day2", "stock", "inbound", "abnormal", "manual_rate", "pilot_qty")}
        fields.update(inventory_source="Nhập file kế hoạch", sales_source="Nhập file kế hoạch",
                      inventory_date=eng.vn_today() if row["stock"] is not None else None)
        svc.create_variant(db, ctx, row["product_code"], row["color"], row["size"], **fields)
    result = {"count": len(p.body["rows"])}
    svc.finish_preview(p, result)
    audit(db, ctx, "production.planner_import", "preview", p.id, {"filename": p.body["filename"], **result})
    return {**result, "replayed": False}


# ---------------------------------------------------------------- TikTok Shop through TikToday (look only)

TIKTOK_MAX_PAGES = 5  # per shop, 100 orders a page; every page costs one unit of the TikToday quota


def _catalogue(db: Session, ws: uuid.UUID) -> set[tuple[str, str, str]]:
    found = db.execute(select(Variant.product_code, Variant.color, Variant.size).where(Variant.workspace_id == ws)).all()
    return {(v.product_code, sales.compact_key(v.color), v.size) for v in found}


def tiktok_orders(db: Session, ws: uuid.UUID, days: int) -> dict:
    """Orders of the workspace's shops, read with the sales-import rules. Nothing is written: a test shop must not reach the figures."""
    until = datetime.now(tiktoday.VN_TZ)
    since = (until - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    known, maps, mapping = _catalogue(db, ws), get_color_maps(db, ws), tiktok_shops.product_codes(db, ws)
    with tiktoday.connect() as client:
        def read(shop_id: str) -> dict:
            orders, complete = client.orders(shop_id, since, until, max_pages=TIKTOK_MAX_PAGES)
            return {"orders": len(orders), "complete": complete, "rows": tiktoday.preview_rows(orders, maps, known, mapping)}
        shops = tiktoday.read_each(tiktok_shops.active(db, ws), read)
        return {"since": since.date().isoformat(), "until": until.date().isoformat(), "shops": shops, "quota_left": client.quota_left}


def tiktok_products(db: Session, ws: uuid.UUID) -> dict:
    codes, mapping = tiktok_shops.catalogue_codes(db, ws), tiktok_shops.product_codes(db, ws)
    known_codes = {c["code"] for c in codes}
    with tiktoday.connect() as client:
        def read(shop_id: str) -> dict:
            data = client.products(shop_id)
            listed = data.get("products") or []
            return {"total": int(data.get("total_count") or len(listed)), "products": tiktoday.product_rows(listed, known_codes, mapping)}
        shops = tiktoday.read_each(tiktok_shops.active(db, ws), read)
        return {"shops": shops, "codes": codes, "quota_left": client.quota_left}


def tiktok_product(db: Session, ws: uuid.UUID, shop_id: str, product_id: str) -> dict:
    tiktok_shops.require(db, ws, shop_id)
    known, maps, mapping = _catalogue(db, ws), get_color_maps(db, ws), tiktok_shops.product_codes(db, ws)
    with tiktoday.connect() as client:
        data = client.product(shop_id, product_id)
        return {"variants": tiktoday.variant_rows(data, maps, known, mapping), "quota_left": client.quota_left}
