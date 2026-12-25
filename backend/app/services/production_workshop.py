"""Workshop stock sheet: finished goods in the workshop's warehouse and semi-finished goods at the sewing houses.

The workshop staff update a Google Sheet every evening at 22:00. This module reads that sheet (published as CSV by Google,
no account or key needed), keeps every read as a sync, and matches the rows to catalogue SKUs (code · colour · size).
Matching is reproduced from the stored rows on every read, so a colour mapping a planner saves applies at once.

A row that cannot be matched is never guessed: it is listed with the reason and a suggestion, and counts nowhere until
somebody confirms the mapping.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from ..core.deps import Ctx
from ..engines import production as eng
from ..models_production import Variant
from ..models_production_quality import ProductionSetting
from ..models_production_workshop import WorkshopColorMap, WorkshopStockLine, WorkshopStockSync
from . import production_base as base

DEFAULT_SHEET = {"sheet_id": "", "gid": "365531843"}
SETTING_KEY = "workshop_sheet"
MAX_BYTES = 4 * 1024 * 1024
ALLOWED_HOSTS = ("docs.google.com", "googleusercontent.com", "google.com")
SHEET_ID = re.compile(r"^[A-Za-z0-9_-]{20,90}$")
SHEET_SIZES = ("XS", "S", "M", "L", "XL", "2XL")
GARMENT = re.compile(r"^(ÁO|AO|QUẦN|QUAN)\s+(.+)$")
AUTO_AT = (22, 10)  # the workshop updates at 22:00; read it ten minutes later


# ---------------------------------------------------------------- reading the sheet

class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        host = urlparse(newurl).hostname or ""
        if urlparse(newurl).scheme != "https" or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
            raise urllib.error.URLError("Google chuyển hướng tới địa chỉ lạ, đã dừng.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def parse_link(link: str) -> dict[str, str]:
    """Accepts the sheet's address as copied from the browser (…/d/<id>/edit?gid=<tab>) or a bare id."""
    link = (link or "").strip()
    found = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", link)
    sheet_id = found.group(1) if found else link
    gid = re.search(r"[#?&]gid=(\d+)", link)
    if not SHEET_ID.fullmatch(sheet_id):
        base.bad("Chưa nhận ra địa chỉ Google Sheets. Dán nguyên đường dẫn của trang tính tồn kho.")
    return {"sheet_id": sheet_id, "gid": gid.group(1) if gid else "0"}


def config(db: Session, ws: uuid.UUID) -> dict[str, Any]:
    row = db.get(ProductionSetting, (ws, SETTING_KEY))
    if row is None:
        return {**DEFAULT_SHEET, "connected": False, "auto": False}
    v = row.value or {}
    return {"sheet_id": v.get("sheet_id", DEFAULT_SHEET["sheet_id"]), "gid": str(v.get("gid", "0")), "connected": True,
            "auto": bool(v.get("auto", True))}


def save_config(db: Session, ctx: Ctx, link: str, auto: bool) -> dict[str, Any]:
    parsed = parse_link(link)
    row = db.get(ProductionSetting, (ctx.workspace_id, SETTING_KEY))
    value = {**parsed, "auto": bool(auto)}
    if row is None:
        db.add(ProductionSetting(workspace_id=ctx.workspace_id, key=SETTING_KEY, value=value, updated_by=ctx.user.id))
    else:
        row.value, row.version, row.updated_by = value, row.version + 1, ctx.user.id
    db.flush()
    base.record(db, ctx, "workshop_stock", ctx.workspace_id, "connect", "", {"sheet_id": parsed["sheet_id"], "gid": parsed["gid"], "auto": auto})
    return config(db, ctx.workspace_id)


def _fetch(cfg: dict[str, Any]) -> str:
    url = f"https://docs.google.com/spreadsheets/d/{cfg['sheet_id']}/export?format=csv&gid={cfg['gid']}"
    opener = urllib.request.build_opener(_Redirect)
    req = urllib.request.Request(url, headers={"User-Agent": "comsflow-erp"})
    try:
        with opener.open(req, timeout=25) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise RuntimeError("Google không cho đọc file (mã %s). Cần mở quyền \"Bất kỳ ai có đường liên kết đều xem được\"." % e.code) from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"Không kết nối được Google Sheets: {e}") from e
    if len(raw) > MAX_BYTES:
        raise RuntimeError("File tồn kho lớn bất thường (trên 4 MB), đã dừng.")
    if "csv" not in ctype.lower():
        raise RuntimeError("Google trả về trang đăng nhập thay vì dữ liệu: file chưa được chia sẻ cho người có đường liên kết.")
    return raw.decode("utf-8-sig", errors="replace")


def _int(v: str) -> int | None:
    t = (v or "").strip().replace(",", "").replace(".", "")
    if not t:
        return None
    try:
        return int(t)
    except ValueError:
        return None


def normalise_code(raw: str) -> tuple[str, str]:
    """"ÁO MIU25" -> ("MIU25", "ao"), "MIU 07" -> ("MIU07", ""), "quần miu19" -> ("MIU19", "quan")."""
    t = eng.nfc(raw).strip().upper()
    garment = ""
    found = GARMENT.match(t)
    if found:
        garment = "quan" if found.group(1) in ("QUẦN", "QUAN") else "ao"
        t = found.group(2)
    return re.sub(r"\s+", "", t), garment


def color_label(raw: str) -> str:
    """Accent-less, lower-case, no punctuation: "Ghi tây (phối nâu)" -> "ghi tay phoi nau"."""
    return eng.normalize_label(raw)


def parse_sheet(text_csv: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """-> (rows, issues). A row is one block line: kind, code, colour, sizes{size: qty}, stated total, sheet row number."""
    grid = list(csv.reader(io.StringIO(text_csv)))
    header = next((i for i, r in enumerate(grid) if sum(1 for c in r if c.strip().upper() == "MÃ HÀNG") >= 1), None)
    if header is None:
        raise RuntimeError("Không thấy dòng tiêu đề \"MÃ HÀNG\" trong tab này. Kiểm tra lại tab đã chọn.")
    head = grid[header]
    starts = [i for i, c in enumerate(head) if c.strip().upper() == "MÃ HÀNG"]
    title = " ".join(" ".join(r) for r in grid[max(0, header - 5):header]).upper()
    blocks: list[dict[str, Any]] = []
    for n, s in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(head)
        sizes = {head[c].strip().upper(): c for c in range(s + 2, end) if head[c].strip().upper() in SHEET_SIZES}
        total = next((c for c in range(s + 2, end) if head[c].strip().lower() == "tổng"), None)
        blocks.append({"start": s, "sizes": sizes, "total": total, "kind": "finished" if n == 0 else "semi"})
    if len(blocks) == 2 and title.find("BÁN THÀNH PHẨM") != -1 and title.find("THÀNH PHẨM") < title.find("BÁN THÀNH PHẨM"):
        blocks[0]["kind"], blocks[1]["kind"] = "finished", "semi"
    rows: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for idx in range(header + 1, len(grid)):
        r = grid[idx] + [""] * 40
        for b in blocks:
            code, colour = r[b["start"]].strip(), r[b["start"] + 1].strip()
            sizes = {sz: _int(r[col]) for sz, col in b["sizes"].items()}
            sizes = {sz: q for sz, q in sizes.items() if q}
            if not code and not colour:
                continue
            stated = _int(r[b["total"]]) if b["total"] is not None else None
            where = f"dòng {idx + 1}"
            if not code:
                if sizes:
                    issues.append({"row": idx + 1, "kind": "no_code", "text": f"{where}: có số lượng nhưng thiếu mã hàng (\"{colour}\")."})
                continue
            if not sizes:
                continue
            if any(q < 0 for q in sizes.values()):
                issues.append({"row": idx + 1, "kind": "negative", "text": f"{where} {code} {colour}: có số âm, bỏ qua dòng."})
                continue
            if stated is not None and stated != sum(sizes.values()):
                issues.append({"row": idx + 1, "kind": "total", "text": f"{where} {code} {colour}: cột Tổng ghi {stated} nhưng cộng các size ra {sum(sizes.values())}. Hệ thống dùng số từng size."})
            rows.append({"kind": b["kind"], "raw_code": code, "raw_color": colour, "sizes": sizes, "row": idx + 1})
    return rows, issues


def sync(db: Session, ws: uuid.UUID, ctx: Ctx | None, trigger: str = "manual") -> dict[str, Any]:
    """Read the sheet once and keep the result. A failed read is kept as a failed sync and changes nothing else."""
    base.lock(db, f"prd-workshop:{ws}")
    cfg = config(db, ws)
    if not cfg["sheet_id"]:
        base.bad("Chưa kết nối file tồn của xưởng.")
    source = f"{cfg['sheet_id']}#gid={cfg['gid']}"
    who = base.user_name(ctx) if ctx else "Tự động 22:10"
    sync_row = WorkshopStockSync(workspace_id=ws, source=source, status="failed", trigger=trigger, user_name=who)
    try:
        content = _fetch(cfg)
        rows, issues = parse_sheet(content)
    except RuntimeError as e:
        sync_row.error = str(e)[:500]
        db.add(sync_row)
        db.flush()
        return {"ok": False, "error": sync_row.error}
    digest = hashlib.sha256(content.encode()).hexdigest()
    seen: dict[tuple, int] = {}
    lines: list[WorkshopStockLine] = []
    totals = {"finished": 0, "semi": 0}
    for r in rows:
        code, garment = normalise_code(r["raw_code"])
        for size, qty in r["sizes"].items():
            totals[r["kind"]] += qty
            key = (r["kind"], garment, code, color_label(r["raw_color"]), size)
            seen[key] = seen.get(key, 0) + 1
            lines.append(WorkshopStockLine(workspace_id=ws, kind=r["kind"], garment=garment, raw_code=r["raw_code"][:120],
                                           raw_color=r["raw_color"][:200], product_code=code[:90], color_key=color_label(r["raw_color"])[:200],
                                           size=size, qty=qty, sheet_row=r["row"]))
    for (kind, garment, code, colour, size), n in seen.items():
        if n > 1:
            issues.append({"row": 0, "kind": "duplicate", "text": f"{code} {colour} size {size} xuất hiện {n} lần trong khối {'thành phẩm' if kind == 'finished' else 'bán thành phẩm'}; hệ thống cộng dồn. Kiểm tra xem có nhập trùng không."})
    sync_row.status, sync_row.content_hash, sync_row.rows_count = "ok", digest, len(lines)
    sync_row.finished_total, sync_row.semi_total, sync_row.issues = totals["finished"], totals["semi"], issues[:200]
    db.add(sync_row)
    db.flush()
    for ln in lines:
        ln.sync_id = sync_row.id
    db.add_all(lines)
    db.flush()
    # keep the newest 30 successful reads and every failure of the last week; older reads add nothing but size
    old = db.scalars(select(WorkshopStockSync.id).where(WorkshopStockSync.workspace_id == ws, WorkshopStockSync.status == "ok")
                     .order_by(WorkshopStockSync.at.desc()).offset(30)).all()
    if old:
        db.execute(delete(WorkshopStockSync).where(WorkshopStockSync.id.in_(old)))
    return {"ok": True, "id": str(sync_row.id), "rows": len(lines), "finished": totals["finished"], "semi": totals["semi"], "issues": len(issues)}


# ---------------------------------------------------------------- matching to the catalogue

def latest(db: Session, ws: uuid.UUID) -> WorkshopStockSync | None:
    return db.scalar(select(WorkshopStockSync).where(WorkshopStockSync.workspace_id == ws, WorkshopStockSync.status == "ok")
                     .order_by(WorkshopStockSync.at.desc()).limit(1))


def _tokens(label: str) -> set[str]:
    return {t for t in label.split() if t and t != "phoi"}


def match(db: Session, ws: uuid.UUID, variants: list[Variant]) -> dict[str, Any]:
    """-> {"by_variant": {id: {"finished": n, "semi": n}}, "unmatched": [...], "sync": WorkshopStockSync | None}."""
    sync_row = latest(db, ws)
    if sync_row is None:
        return {"by_variant": {}, "unmatched": [], "sync": None}
    lines = list(db.scalars(select(WorkshopStockLine).where(WorkshopStockLine.sync_id == sync_row.id).order_by(WorkshopStockLine.id)))
    maps = {(r.product_code, r.sheet_color_key): r.color_key for r in db.scalars(select(WorkshopColorMap).where(WorkshopColorMap.workspace_id == ws))}
    by_code: dict[str, list[Variant]] = defaultdict(list)
    for v in variants:
        by_code[re.sub(r"\s+", "", eng.searchable(v.product_code))].append(v)
    by_variant: dict[int, dict[str, int]] = {}
    unmatched: dict[tuple, dict[str, Any]] = {}

    def add_unmatched(ln: WorkshopStockLine, reason: str, suggestions: list[dict[str, Any]], choices: list[dict[str, str]] | None = None) -> None:
        k = (ln.kind, ln.garment, ln.product_code, ln.color_key)
        row = unmatched.setdefault(k, {"kind": ln.kind, "code": ln.product_code, "garment": ln.garment, "raw_code": ln.raw_code, "raw_color": ln.raw_color,
                                       "color_key": ln.color_key, "reason": reason, "suggestions": suggestions, "choices": choices or [], "sizes": {}, "qty": 0})
        row["sizes"][ln.size] = row["sizes"].get(ln.size, 0) + ln.qty
        row["qty"] += ln.qty

    for ln in lines:
        folded = re.sub(r"\s+", "", eng.searchable(ln.product_code))
        keys = [f"quan{folded}"] if ln.garment == "quan" else [folded, f"ao{folded}"]
        pool = [v for k in keys for v in by_code.get(k, [])]
        if not pool:
            add_unmatched(ln, "Chưa có mã này trong danh mục Đề xuất gối" + (" (quần)" if ln.garment == "quan" else "") + ": thêm bằng nút \"Thêm SKU / nhiều size\"", [])
            continue
        mapped = maps.get((ln.product_code, ln.color_key))
        if mapped == "":
            continue  # a planner said "ignore this colour"
        wanted = mapped if mapped is not None else None
        colours = {v.color_key: v for v in pool}
        hit = None
        if wanted is not None:
            hit = wanted if wanted in colours else None
        else:
            exact = [k for k in colours if color_label(k) == ln.color_key]
            if len(exact) == 1:
                hit = exact[0]
            elif not exact:
                loose = [k for k in colours if _tokens(color_label(k)) == _tokens(ln.color_key)]
                if len(loose) == 1:
                    hit = loose[0]
        if hit is None:
            have = {c: _tokens(color_label(c)) for c in colours}
            want = _tokens(ln.color_key)
            ranked = sorted(((len(want & t) / max(1, len(want | t)), c) for c, t in have.items()), reverse=True)
            sug = [{"color_key": c, "color": colours[c].color, "score": round(s, 2)} for s, c in ranked[:3] if s >= 0.34]
            add_unmatched(ln, "Màu chưa khớp với danh mục", sug, sorted(({"color_key": c, "color": v.color} for c, v in colours.items()), key=lambda x: x["color"]))
            continue
        target = next((v for v in pool if v.color_key == hit and v.size == ln.size), None)
        if target is None:
            add_unmatched(ln, f"Danh mục chưa có size {ln.size} của màu này" + (" (size đã ngừng kinh doanh)" if ln.size in eng.RETIRED_SIZES else ""), [])
            continue
        slot = by_variant.setdefault(target.id, {"finished": 0, "semi": 0})
        slot[ln.kind] += ln.qty
    return {"by_variant": by_variant, "unmatched": sorted(unmatched.values(), key=lambda r: (-r["qty"], r["code"])), "sync": sync_row}


def save_mapping(db: Session, ctx: Ctx, product_code: str, sheet_color_key: str, color_key: str) -> None:
    code = normalise_code(product_code)[0]
    if not code or not sheet_color_key:
        base.bad("Thiếu mã hoặc màu cần ghép.")
    if color_key:
        exists = db.scalar(select(func.count()).select_from(Variant).where(Variant.workspace_id == ctx.workspace_id, Variant.color_key == color_key))
        if not exists:
            base.bad("Màu chọn không có trong danh mục SKU.")
    row = db.scalar(select(WorkshopColorMap).where(WorkshopColorMap.workspace_id == ctx.workspace_id, WorkshopColorMap.product_code == code,
                                                    WorkshopColorMap.sheet_color_key == sheet_color_key))
    if row is None:
        db.add(WorkshopColorMap(workspace_id=ctx.workspace_id, product_code=code, sheet_color_key=sheet_color_key, color_key=color_key,
                                user_name=base.user_name(ctx)))
    else:
        row.color_key, row.user_name = color_key, base.user_name(ctx)
    db.flush()
    base.record(db, ctx, "workshop_stock", f"{code}|{sheet_color_key}", "map_color", "", {"to": color_key or "(bỏ qua)"})


def summary(db: Session, ws: uuid.UUID, variants: list[Variant] | None = None) -> dict[str, Any]:
    variants = variants if variants is not None else list(db.scalars(select(Variant).where(Variant.workspace_id == ws)))
    res = match(db, ws, variants)
    cfg = config(db, ws)
    last = db.scalar(select(WorkshopStockSync).where(WorkshopStockSync.workspace_id == ws).order_by(WorkshopStockSync.at.desc()).limit(1))
    s = res["sync"]
    return {"config": cfg,
            "last_ok": None if s is None else {"id": str(s.id), "at": s.at.isoformat(), "by": s.user_name, "trigger": s.trigger, "finished_total": s.finished_total,
                                               "semi_total": s.semi_total, "rows": s.rows_count, "issues": s.issues},
            "last_attempt": None if last is None else {"at": last.at.isoformat(), "status": last.status, "error": last.error},
            "matched": {"finished": sum(v["finished"] for v in res["by_variant"].values()), "semi": sum(v["semi"] for v in res["by_variant"].values())},
            "unmatched": res["unmatched"]}


# ---------------------------------------------------------------- the nightly read

def due(db: Session, ws: uuid.UUID, now: datetime | None = None) -> bool:
    """True when the 22:10 read of today (VN time) has not happened yet, or no good read exists for over a day; failed reads back off 30 min."""
    cfg = config(db, ws)
    if not (cfg["connected"] and cfg["auto"]):
        return False
    now = (now or datetime.now(eng.VN_TZ)).astimezone(eng.VN_TZ)
    last_any = db.scalar(select(func.max(WorkshopStockSync.at)).where(WorkshopStockSync.workspace_id == ws))
    if last_any is not None and now - last_any.astimezone(eng.VN_TZ) < timedelta(minutes=30):
        return False
    slot = now.replace(hour=AUTO_AT[0], minute=AUTO_AT[1], second=0, microsecond=0)
    if now < slot:
        slot -= timedelta(days=1)
    last_ok = db.scalar(select(func.max(WorkshopStockSync.at)).where(WorkshopStockSync.workspace_id == ws, WorkshopStockSync.status == "ok"))
    return last_ok is None or last_ok.astimezone(eng.VN_TZ) < slot


def run_due(session_factory) -> int:  # noqa: ANN001
    """Called from the background loop: read the sheet for every workspace that is due. Returns how many were read."""
    done = 0
    with session_factory() as db:
        ids = list(db.scalars(select(ProductionSetting.workspace_id).where(ProductionSetting.key == SETTING_KEY)))
    for ws in ids:
        with session_factory() as db:
            try:
                if due(db, ws):
                    sync(db, ws, None, "auto")
                    db.commit()
                    done += 1
            except Exception:  # noqa: BLE001  one workspace must never stop the loop
                db.rollback()
    return done
