"""Import centre: preview -> confirm -> commit, overlap-safe upserts, delete with tombstone (FR-IMP-*, FR-DEL-*)."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import date as date_cls, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .. import models as m
from ..core.config import get_settings
from ..core.db import get_db
from ..core.deps import Ctx, audit, finance_ctx
from ..engines import tiktok as tk
from ..engines.common import as_num, date_range, norm, to_iso_date
from ..services import sheets

router = APIRouter(prefix="/imports", tags=["imports"])

KINDS: dict[str, dict[str, Any]] = {
    "tiktok_settle": {"channel": "tiktok", "fact": "tiktokRows", "label": "TikTok - Sẽ quyết toán", "period": False},
    "tiktok_ads_video": {"channel": "tiktok", "fact": "campaignRows", "label": "TikTok ADS - VIDEO (GMV Max)", "period": True},
    "tiktok_ads_live": {"channel": "tiktok", "fact": "tiktokLiveRows", "label": "TikTok ADS - LIVE", "period": True},
    "shopee_orders": {"channel": "shopee", "fact": "shopeeRows", "label": "Shopee - Order.all", "period": False},
    "shopee_ads": {"channel": "shopee", "fact": "shopeeAds", "label": "Shopee - ADS", "period": True},
    "settlement": {"channel": "global", "fact": "settlementRows", "label": "Đối soát - Giao dịch quyết toán", "period": False},
    "payout": {"channel": "global", "fact": "payoutRows", "label": "Đối soát - Rút tiền (payout)", "period": False},
    "bank": {"channel": "global", "fact": "bankRows", "label": "Đối soát - Sao kê ngân hàng", "period": False},
}
GLOBAL_NEEDS_SOURCE = {"settlement", "payout"}
BATCH = 1000


def _stage_dir(ws: uuid.UUID) -> Path:
    p = Path(get_settings().upload_dir) / str(ws) / "stage"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _clean(v: Any) -> Any:
    if isinstance(v, float) and v != v:
        return None
    return v


def _rec_date(rec: dict, *names: str) -> str:
    for n in names:
        for k, v in rec.items():
            if norm(k) == norm(n):
                d = to_iso_date(v)
                if d:
                    return d
    return ""


def _find_sheet(kind: str, book: list[dict]) -> tuple[dict, int, list[str]]:
    """Pick the worksheet and header row that fit this import kind; raise with a specific message."""
    req = {
        "tiktok_settle": ["Số tiền quyết toán ước tính", "Tên sản phẩm", "Tên SKU"],
        "shopee_orders": ["Mã đơn hàng", "Ngày đặt hàng"],
    }.get(kind)
    for s in book:
        if kind in ("tiktok_ads_video",):
            for i, r in enumerate(s["rows"][:30]):
                hs = [str(x or "").strip() for x in r]
                if tk._header_index(hs, tk.CAMPAIGN_ALIASES["name"]) >= 0 and tk._header_index(hs, tk.CAMPAIGN_ALIASES["spend"]) >= 0:
                    return s, i, []
        elif req:
            i = sheets.header_index(s["rows"], req, norm)
            if i >= 0:
                return s, i, []
        else:
            for i, r in enumerate(s["rows"][:30]):
                if sum(1 for c in r if c is not None and str(c).strip()) >= 3:
                    return s, i, []
    if kind == "tiktok_settle":
        raise sheets.SheetError("Không tìm thấy dòng tiêu đề TikTok Shop (cần cột “Số tiền quyết toán ước tính”, “Tên sản phẩm”, “Tên SKU”).")
    if kind == "shopee_orders":
        raise sheets.SheetError("Không tìm thấy sheet Order.all (cần cột “Mã đơn hàng” và “Ngày đặt hàng”).")
    if kind == "tiktok_ads_video":
        raise sheets.SheetError("Không tìm thấy dòng tiêu đề file chiến dịch (cần “Tên chiến dịch” và “Chi phí”).")
    raise sheets.SheetError("Không tìm thấy dòng tiêu đề hợp lệ.")


def build_facts(kind: str, book: list[dict], period: tuple[str, str] | None, options: dict) -> dict:
    """Parse a workbook into fact rows: [{key, row_date, payload}], plus warnings and blocking needs."""
    sheet, hr, _ = _find_sheet(kind, book)
    rows = sheet["rows"]
    warnings: list[str] = []
    needs: list[str] = []
    facts: list[dict] = []
    cfg = KINDS[kind]

    if cfg["period"]:
        if not period or not period[0] or not period[1] or period[0] > period[1]:
            needs.append("period")
    if kind in GLOBAL_NEEDS_SOURCE and options.get("source_channel") not in ("tiktok", "shopee"):
        needs.append("source_channel")

    if kind == "tiktok_settle":
        recs = sheets.to_records(rows, hr)
        seen: dict[str, int] = {}
        bad_date = 0
        for rec in recs:
            typ = str(rec.get("Loại giao dịch") or "")
            if typ and norm(typ) != norm("Đơn hàng"):
                continue
            order = str(rec.get("ID đơn hàng/điều chỉnh") or rec.get("ID đơn hàng liên quan") or "")
            if "E+" in order.upper():
                raise sheets.SheetError(f"Mã đơn dạng khoa học (Excel làm hỏng số dài): {order}. Hãy xuất lại file dưới dạng văn bản.")
            d = _rec_date(rec, "Ngày tạo giao dịch")
            if not d:
                bad_date += 1
                continue
            base = f"{order}|{rec.get('Tên SKU')}|{rec.get('Tên sản phẩm')}"
            idx = seen.get(base, 0)
            seen[base] = idx + 1
            facts.append({"key": f"{base}|{idx}", "row_date": d, "payload": {k: _clean(v) for k, v in rec.items()}})
        if bad_date:
            warnings.append(f"{bad_date} dòng thiếu ngày hợp lệ đã bị bỏ qua.")
        if not facts:
            raise sheets.SheetError("Không có dòng đơn hàng hợp lệ trong file.")
    elif kind == "shopee_orders":
        recs = sheets.to_records(rows, hr)
        seen = {}
        bad = 0
        for rec in recs:
            order = str(rec.get("Mã đơn hàng") or "").strip()
            d = _rec_date(rec, "Ngày đặt hàng", "Ngày tạo đơn")
            if not order or not d:
                bad += 1
                continue
            base = f"{order}|{rec.get('SKU phân loại hàng')}|{rec.get('Tên phân loại hàng')}|{rec.get('Tên sản phẩm')}"
            idx = seen.get(base, 0)
            seen[base] = idx + 1
            facts.append({"key": f"{base}|{idx}", "row_date": d, "payload": {k: _clean(v) for k, v in rec.items()}})
        if bad:
            warnings.append(f"{bad} dòng thiếu mã đơn hoặc ngày đã bị bỏ qua.")
        if not facts:
            raise sheets.SheetError("Không có dòng đơn hợp lệ trong file.")
    elif kind == "tiktok_ads_video":
        parsed = tk.parse_campaign_rows(rows)
        ps, pe = (period or ("", ""))
        for c in parsed["campaigns"]:
            if not c["include"]:
                continue
            facts.append({"key": f"{ps}|{pe}|{c['name']}", "row_date": ps or None,
                          "payload": {**c, "periodStart": ps, "periodEnd": pe}})
        warnings += [w["reason"] + f" ({w['name']})" for w in parsed["warnings"][:20]]
        if not facts:
            warnings.append("Không có chiến dịch hợp lệ (đang chạy, có đúng một mã MIU/MAN).")
    elif kind == "tiktok_ads_live":
        recs = sheets.to_records(rows, hr)
        total = 0.0
        found = False
        for rec in recs:
            for k, v in rec.items():
                if norm(k) in {norm(x) for x in tk.CAMPAIGN_ALIASES["spend"]}:
                    total += max(0.0, as_num(v))
                    found = True
        if not found:
            raise sheets.SheetError("File LIVE cần cột “Chi phí”.")
        ps, pe = (period or ("", ""))
        facts.append({"key": f"{ps}|{pe}|live", "row_date": ps or None,
                      "payload": {"spend": total, "periodStart": ps, "periodEnd": pe, "rows": len(recs)}})
        warnings.append("ADS LIVE chỉ có kỳ xuất, không có chi phí từng ngày: được phân bổ đều theo kỳ đã nhập.")
    elif kind == "shopee_ads":
        recs = sheets.to_records(rows, hr)
        ps, pe = (period or ("", ""))
        for i, rec in enumerate(recs):
            name = str(rec.get("Tên Dịch vụ Hiển thị") or rec.get("Tên chiến dịch") or rec.get("Campaign") or "")
            facts.append({"key": f"{ps}|{pe}|{name}|{i}", "row_date": ps or None,
                          "payload": {"fields": {k: _clean(v) for k, v in rec.items()}, "periodStart": ps, "periodEnd": pe,
                                      "periodVerified": True}})
        if not facts:
            raise sheets.SheetError("File ADS Shopee không có dòng dữ liệu.")
    else:  # settlement / payout / bank
        recs = sheets.to_records(rows, hr)
        src = options.get("source_channel") or ""
        for i, rec in enumerate(recs):
            digest = hashlib.sha1(json.dumps(rec, sort_keys=True, default=str).encode()).hexdigest()[:16]
            d = ""
            for k, v in rec.items():
                if any(t in norm(k) for t in ("NGAY", "DATE", "THOI GIAN", "TIME")):
                    d = to_iso_date(v)
                    if d:
                        break
            facts.append({"key": f"{src}|{digest}|{i}", "row_date": d or None,
                          "payload": {"fields": {k: _clean(v) for k, v in rec.items()}, "source": src}})
        if not facts:
            raise sheets.SheetError("File không có dòng dữ liệu.")
    return {"sheet": sheet["name"], "header_row": hr, "facts": facts, "warnings": warnings, "needs": needs,
            "headers": [("" if h is None else str(h)) for h in rows[hr]][:14], "sample": [[_clean(c) for c in r][:14] for r in rows[hr + 1: hr + 6]]}


# ---------------------------------------------------------------------------------------------------

@router.get("/kinds")
def kinds(ctx: Ctx = Depends(finance_ctx)):
    return [{"id": k, "label": v["label"], "channel": v["channel"], "needs_period": v["period"],
             "needs_source_channel": k in GLOBAL_NEEDS_SOURCE} for k, v in KINDS.items()]


@router.post("/preview")
async def preview(
    kind: str = Form(...),
    file: UploadFile = File(...),
    period_start: str | None = Form(None),
    period_end: str | None = Form(None),
    source_channel: str | None = Form(None),
    ctx: Ctx = Depends(finance_ctx),
    db: Session = Depends(get_db),
):
    if kind not in KINDS:
        raise HTTPException(422, "Loại file không hợp lệ.")
    data = await file.read()
    limit = get_settings().max_upload_bytes
    if len(data) > limit:
        raise HTTPException(413, f"File vượt giới hạn {limit // (1024 * 1024)} MiB.")
    sha = hashlib.sha256(data).hexdigest()
    try:
        book = sheets.read_workbook(data, file.filename or "")
        built = build_facts(kind, book, (period_start or "", period_end or "") if period_start or period_end else None,
                            {"source_channel": source_channel})
    except (sheets.SheetError, ValueError) as e:
        raise HTTPException(422, str(e))
    dup = db.scalar(select(m.ImportRecord).where(m.ImportRecord.workspace_id == ctx.workspace_id, m.ImportRecord.file_sha256 == sha))
    stage_id = uuid.uuid4()
    d = _stage_dir(ctx.workspace_id)
    (d / f"{stage_id}.bin").write_bytes(data)
    (d / f"{stage_id}.json").write_text(json.dumps({
        "kind": kind, "filename": file.filename, "sha": sha, "period": [period_start, period_end], "source_channel": source_channel,
        "user": str(ctx.user.id)}))
    # overlap detection for period-based ADS (FR-IMP-04)
    overlaps = []
    if KINDS[kind]["period"] and period_start and period_end:
        overlaps = _overlaps(db, ctx.workspace_id, kind, period_start, period_end)
    return {
        "stage_id": str(stage_id), "kind": kind, "filename": file.filename, "sheet": built["sheet"], "headers": built["headers"],
        "sample": built["sample"], "rows": len(built["facts"]), "warnings": built["warnings"], "needs": built["needs"],
        "duplicate_of": str(dup.id) if dup else None, "overlaps": overlaps,
    }


def _overlaps(db: Session, ws: uuid.UUID, kind: str, ps: str, pe: str) -> list[dict]:
    fact = KINDS[kind]["fact"]
    rows = db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ws, m.FactRow.kind == fact))
    seen: dict[tuple, dict] = {}
    for r in rows:
        p = r.payload
        a, b = p.get("periodStart"), p.get("periodEnd")
        if not a or not b or (a, b) == (ps, pe):
            continue
        if a <= pe and b >= ps:
            seen[(a, b)] = {"from": a, "to": b, "upload_id": str(r.upload_id) if r.upload_id else None}
    return list(seen.values())


class CommitIn(BaseModel):
    stage_id: uuid.UUID
    replace_overlaps: bool = False
    allow_duplicate: bool = False
    net_settlement_confirmed: bool = False


@router.post("/commit")
def commit(body: CommitIn, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    d = _stage_dir(ctx.workspace_id)
    meta_p, bin_p = d / f"{body.stage_id}.json", d / f"{body.stage_id}.bin"
    if not meta_p.exists() or not bin_p.exists():
        raise HTTPException(404, "Phiên xem trước đã hết hạn; hãy chọn lại file.")
    meta = json.loads(meta_p.read_text())
    kind = meta["kind"]
    data = bin_p.read_bytes()
    period = tuple(meta["period"]) if meta["period"][0] and meta["period"][1] else None
    if kind == "tiktok_settle" and not body.net_settlement_confirmed:
        raise HTTPException(422, "Cần xác nhận cột “Số tiền quyết toán ước tính” là số quyết toán ròng trước khi ghi nhận.")
    try:
        built = build_facts(kind, sheets.read_workbook(data, meta["filename"]), period, {"source_channel": meta.get("source_channel")})
    except (sheets.SheetError, ValueError) as e:
        raise HTTPException(422, str(e))
    if built["needs"]:
        raise HTTPException(422, "Thiếu thông tin bắt buộc: " + ", ".join(built["needs"]))
    if db.scalar(select(m.ImportRecord.id).where(m.ImportRecord.workspace_id == ctx.workspace_id, m.ImportRecord.file_sha256 == meta["sha"])) \
            and not body.allow_duplicate:
        raise HTTPException(409, "File này đã được nhập (trùng hash). Xóa bản cũ hoặc xác nhận nhập lại.")

    cfg = KINDS[kind]
    overlaps = _overlaps(db, ctx.workspace_id, kind, *period) if cfg["period"] and period else []
    if overlaps and not body.replace_overlaps:
        raise HTTPException(409, {"message": "Kỳ ADS chồng với nguồn đã nhập; xác nhận thay thế để tiếp tục.", "overlaps": overlaps})

    upload_id = uuid.uuid4()
    if overlaps:
        for o in overlaps:  # replace: remove the rows of the overlapped periods
            for r in db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ctx.workspace_id, m.FactRow.kind == cfg["fact"])):
                if r.payload.get("periodStart") == o["from"] and r.payload.get("periodEnd") == o["to"]:
                    db.delete(r)
        db.flush()
    if kind in ("tiktok_ads_video", "shopee_ads", "tiktok_ads_live") and period:
        # same period re-imported => replace every old row of that period (avoid double-counted spend)
        for r in db.scalars(select(m.FactRow).where(m.FactRow.workspace_id == ctx.workspace_id, m.FactRow.kind == cfg["fact"])):
            if r.payload.get("periodStart") == period[0] and r.payload.get("periodEnd") == period[1]:
                db.delete(r)
        db.flush()

    new = upd = 0
    facts = built["facts"]
    for i in range(0, len(facts), BATCH):
        chunk = facts[i:i + BATCH]
        vals = [{"workspace_id": ctx.workspace_id, "channel": cfg["channel"], "kind": cfg["fact"], "key": f["key"][:500],
                 "row_date": date_cls.fromisoformat(f["row_date"]) if f["row_date"] else None, "payload": f["payload"],
                 "upload_id": upload_id} for f in chunk]
        stmt = pg_insert(m.FactRow).values(vals)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_fact_natural_key",
            set_={"payload": stmt.excluded.payload, "row_date": stmt.excluded.row_date, "upload_id": stmt.excluded.upload_id,
                  "updated_at": func.now()}).returning(text_xmax())
        res = db.execute(stmt).all()
        new += sum(1 for r in res if r[0])
        upd += sum(1 for r in res if not r[0])

    storage = Path(get_settings().upload_dir) / str(ctx.workspace_id) / cfg["channel"] / kind / str(upload_id)
    storage.mkdir(parents=True, exist_ok=True)
    safe = os.path.basename(meta["filename"] or "file.xlsx")
    (storage / safe).write_bytes(data)
    rec = m.ImportRecord(id=upload_id, workspace_id=ctx.workspace_id, channel=cfg["channel"], kind=kind, filename=safe,
                         file_sha256=meta["sha"], sheet=built["sheet"], rows_total=len(facts), rows_new=new, rows_updated=upd,
                         warnings=built["warnings"], meta={"source_channel": meta.get("source_channel"), "fact_kind": cfg["fact"]},
                         storage_path=str(storage / safe), created_by=ctx.user.id,
                         period_start=date_cls.fromisoformat(period[0]) if period else None,
                         period_end=date_cls.fromisoformat(period[1]) if period else None)
    db.add(rec)
    audit(db, ctx, "import.commit", "import", upload_id, {"kind": kind, "rows": len(facts), "new": new, "updated": upd})
    db.commit()
    meta_p.unlink(missing_ok=True)
    bin_p.unlink(missing_ok=True)
    return _rec(rec)


def text_xmax():
    from sqlalchemy import literal_column
    return literal_column("(xmax = 0)").label("inserted")


def _rec(r: m.ImportRecord) -> dict:
    return {"id": str(r.id), "channel": r.channel, "kind": r.kind, "label": KINDS.get(r.kind, {}).get("label", r.kind),
            "filename": r.filename, "sheet": r.sheet, "period_start": r.period_start, "period_end": r.period_end,
            "rows_total": r.rows_total, "rows_new": r.rows_new, "rows_updated": r.rows_updated, "warnings": r.warnings,
            "has_source_file": bool(r.storage_path and os.path.exists(r.storage_path)), "created_at": r.created_at}


@router.get("")
def list_imports(ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    rows = db.scalars(select(m.ImportRecord).where(m.ImportRecord.workspace_id == ctx.workspace_id).order_by(m.ImportRecord.created_at.desc()))
    pending = db.scalars(select(m.ImportDeletion).where(m.ImportDeletion.workspace_id == ctx.workspace_id,
                                                        m.ImportDeletion.storage_deleted_at.is_(None)))
    return {"imports": [_rec(r) for r in rows],
            "pending_storage_cleanup": [str(p.upload_id) for p in pending]}


@router.get("/coverage")
def coverage(date_from: str, date_to: str, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """Which days of the period have source rows, per channel (data completeness metric)."""
    days = date_range(date_from, date_to)
    out: dict[str, Any] = {}
    for ch, fact in (("tiktok", "tiktokRows"), ("shopee", "shopeeRows")):
        have = {r[0].isoformat() for r in db.execute(select(m.FactRow.row_date).where(
            m.FactRow.workspace_id == ctx.workspace_id, m.FactRow.kind == fact, m.FactRow.row_date >= date_cls.fromisoformat(date_from),
            m.FactRow.row_date <= date_cls.fromisoformat(date_to)).distinct()) if r[0]}
    # manual days count as coverage for TikTok
        if ch == "tiktok":
            have |= {r[0].isoformat() for r in db.execute(select(m.ManualPnlDay.date).where(
                m.ManualPnlDay.workspace_id == ctx.workspace_id, m.ManualPnlDay.enabled.is_(True),
                m.ManualPnlDay.date >= date_cls.fromisoformat(date_from), m.ManualPnlDay.date <= date_cls.fromisoformat(date_to)))}
        out[ch] = {"days": len(days), "covered": len(have & set(days)), "missing": [d for d in days if d not in have][:200]}
    return out


@router.delete("/{import_id}")
def delete_import(import_id: uuid.UUID, confirm: str = "", ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    """Delete the facts still owned by this file + metadata, keep a tombstone, then remove the stored file.

    Rows already re-owned by a newer file stay (AC-17). Snapshots, manual costs and expenses are untouched.
    """
    if confirm != "XOA":
        raise HTTPException(422, "Nhập đúng XOA để xác nhận xóa file.")
    rec = db.get(m.ImportRecord, import_id)
    if not rec or rec.workspace_id != ctx.workspace_id:
        existing = db.get(m.ImportDeletion, (ctx.workspace_id, import_id))
        if existing:  # idempotent repeat call
            return {"alreadyDeleted": True, "storage_deleted": existing.storage_deleted_at is not None}
        raise HTTPException(404, "Không tìm thấy file nhập.")
    path = rec.storage_path
    db.add(m.ImportDeletion(workspace_id=ctx.workspace_id, upload_id=import_id, storage_path=path, deleted_by=ctx.user.id))
    db.flush()
    n = db.execute(delete(m.FactRow).where(m.FactRow.workspace_id == ctx.workspace_id, m.FactRow.upload_id == import_id)).rowcount
    db.delete(rec)
    audit(db, ctx, "import.delete", "import", import_id, {"rows_deleted": n, "filename": rec.filename})
    db.commit()
    storage_deleted = _remove_file(db, ctx.workspace_id, import_id, path)
    return {"alreadyDeleted": False, "rows_deleted": n, "storage_deleted": storage_deleted}


def _remove_file(db: Session, ws: uuid.UUID, upload_id: uuid.UUID, path: str | None) -> bool:
    ok = True
    try:
        if path and os.path.exists(path):
            os.remove(path)
            try:
                os.rmdir(os.path.dirname(path))
            except OSError:
                pass
        ok = not (path and os.path.exists(path))
    except OSError:
        ok = False
    if ok:
        t = db.get(m.ImportDeletion, (ws, upload_id))
        if t:
            t.storage_deleted_at = datetime.now(timezone.utc)
            db.commit()
    return ok


@router.post("/deletions/{upload_id}/retry-cleanup")
def retry_cleanup(upload_id: uuid.UUID, ctx: Ctx = Depends(finance_ctx), db: Session = Depends(get_db)):
    t = db.get(m.ImportDeletion, (ctx.workspace_id, upload_id))
    if not t:
        raise HTTPException(404, "Không có bản ghi xóa này.")
    return {"storage_deleted": t.storage_deleted_at is not None or _remove_file(db, ctx.workspace_id, upload_id, t.storage_path)}
