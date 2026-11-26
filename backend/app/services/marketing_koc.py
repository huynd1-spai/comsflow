"""KOC CRM writes: profile create / update, username de-duplication, bulk edit and the Excel import (creation only)."""
from __future__ import annotations

import io
import re
import uuid
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models as m
from .. import models_marketing as mk
from ..core.deps import Ctx, audit
from ..engines import marketing_koc as eng
from ..engines.common import norm
from . import marketing as svc
from .marketing_data import Koc, agency_names, koc_directory, lock, username_index
from .sheets import SheetError, read_workbook

PROFILE_FIELDS = ("source_type", "owner_name", "crm_status", "followers", "city", "contact_name", "tiktok_url",
                  *eng.CHANNEL_NUMBERS, "channel_metrics_as_of", "channel_metrics_source_url")


def profile_dict(k: Koc, agencies: dict[str, str]) -> dict:
    """The full CRM record of one KOC (identity from Master Data + profile). Unknown channel numbers stay null, never 0."""
    p, pr = k.partner, k.profile
    period = eng.channel_period(pr.channel_metrics_as_of) if pr else None
    followers = pr.followers if pr and pr.followers is not None else (sum(a.followers for a in k.accounts if a.status == "active") or None)
    out = {"id": k.id, "code": p.code, "name": p.name, "username": k.username, "phone": p.phone, "email": p.email, "notes": p.note,
           "status": p.status, "has_profile": pr is not None, "version": pr.version if pr else 0,
           "source_type": k.source_type, "source_label": eng.SOURCE_LABEL.get(k.source_type, k.source_type),
           "agency_partner_id": k.agency_id, "agency_name": agencies.get(k.agency_id or ""), "owner_name": k.owner,
           "crm_status": pr.crm_status if pr else "", "followers": followers, "city": k.city,
           "contact_name": pr.contact_name if pr else "", "tiktok_url": pr.tiktok_url if pr else "",
           "channel_metrics_as_of": pr.channel_metrics_as_of.isoformat() if pr and pr.channel_metrics_as_of else None,
           "channel_period": {"from": period[0].isoformat(), "to": period[1].isoformat()} if period else None,
           "channel_metrics_source_url": pr.channel_metrics_source_url if pr else "",
           "accounts": [svc.account_dict(a, p) for a in k.accounts]}
    for key in eng.CHANNEL_NUMBERS:
        out[key] = getattr(pr, key) if pr else None
    return out


def get_koc(db: Session, ws: uuid.UUID, pid: uuid.UUID) -> Koc:
    k = koc_directory(db, ws, [pid]).get(str(pid))
    if k is None:
        raise HTTPException(404, "Không tìm thấy KOC.")
    return k


def ensure_username_free(db: Session, ws: uuid.UUID, username: str, partner_id: uuid.UUID | None = None) -> None:
    """A username (profile or alias) belongs to exactly one KOC."""
    directory = koc_directory(db, ws)
    others = username_index(directory).get(username, set()) - {str(partner_id)}
    taken = db.scalar(select(mk.KocAccount).where(mk.KocAccount.workspace_id == ws, mk.KocAccount.handle == username))
    if not others and taken is not None and taken.partner_id != partner_id:
        others = {str(taken.partner_id)}
    if others:
        k = directory.get(next(iter(others)))
        who = f"{k.partner.name} ({k.partner.code})" if k else "một đối tác khác"
        raise HTTPException(409, f"Username @{username} đã thuộc KOC {who}. Không thể dùng cho hồ sơ khác.")


def partner_code_for(db: Session, ws: uuid.UUID, username: str, taken: set[str] | None = None) -> str:
    base = "KOC-" + (re.sub(r"[^A-Z0-9]+", "-", username.upper()).strip("-")[:50] or "MOI")
    code, n = base, 1
    while (taken is not None and code in taken) or db.scalar(select(m.Partner.id).where(m.Partner.workspace_id == ws, m.Partner.code == code)):
        n += 1
        code = f"{base}-{n}"
    return code


def _check_agency(db: Session, ws: uuid.UUID, agency_id: uuid.UUID | None) -> None:
    if agency_id:
        p = svc.get_partner(db, ws, agency_id, "agency", "Agency")
        if p.status != "active":
            raise svc.fail([f"Agency '{p.name}' đang ngừng dùng."])


def _account_referenced(db: Session, ws: uuid.UUID, account: mk.KocAccount) -> bool:
    if svc.account_in_use(db, ws, account.id):
        return True
    S = mk.AffiliateSnapshot
    return db.scalar(select(S.id).where(S.workspace_id == ws, S.username_norm == account.handle).limit(1)) is not None


def _set_primary(db: Session, k: Koc, profile: mk.KocProfile, username: str) -> None:
    """Change the main username. An account that history refers to (booking / affiliate row) is kept as an alias."""
    ws = k.partner.workspace_id
    found = next((a for a in k.accounts if a.handle == username), None)
    if found is None:
        current = k.primary
        if current is not None and not _account_referenced(db, ws, current):
            current.handle, current.version, found = username, current.version + 1, current
        else:
            found = mk.KocAccount(workspace_id=ws, partner_id=k.partner.id, handle=username, platform="tiktok")
            db.add(found)
            db.flush()
            k.accounts.append(found)
    found.status = "active"
    db.flush()
    profile.primary_account_id = found.id


def _apply_profile(profile: mk.KocProfile, d: dict) -> None:
    for key in PROFILE_FIELDS:
        value = d.get(key)
        if key in ("owner_name", "city", "contact_name", "tiktok_url", "channel_metrics_source_url"):
            value = str(value or "").strip()
        elif key == "source_type":
            value = value or "ORGANIC"
        elif key == "crm_status":
            value = value or "Mới"
        setattr(profile, key, value)
    profile.agency_partner_id = d.get("agency_partner_id")


def _snapshot(k: Koc) -> dict:
    d = profile_dict(k, {})
    for drop in ("accounts", "agency_name", "source_label", "channel_period", "version", "has_profile"):
        d.pop(drop, None)
    return d


def save_profile(db: Session, ctx: Ctx, d: dict, partner_id: uuid.UUID | None) -> uuid.UUID:
    """Create (partner_id None) or update a KOC. ``d`` is a full record; stale ``version`` -> 409."""
    ws = ctx.workspace_id
    lock(db, ws, "koc")
    errs = eng.validate_profile(d)
    if errs:
        raise svc.fail(errs, "Hồ sơ KOC không hợp lệ.")
    username = eng.normalize_username(d["username"])
    before: dict = {}
    k: Koc | None = None
    if partner_id:
        k = get_koc(db, ws, partner_id)
        current = k.profile.version if k.profile else 0
        if d.get("version") != current:
            raise HTTPException(409, {"message": "Hồ sơ KOC đã được thay đổi ở nơi khác. Hãy tải lại trước khi lưu.",
                                      "current": profile_dict(k, agency_names(db, ws))})
        before = _snapshot(k)
    ensure_username_free(db, ws, username, partner_id)
    agency_id = d.get("agency_partner_id")
    if agency_id and (k is None or k.agency_id != str(agency_id)):
        _check_agency(db, ws, agency_id)
    identity = {"name": d["name"].strip()[:200], "phone": str(d.get("phone") or "").strip()[:40],
                "email": str(d.get("email") or "").strip()[:255], "note": str(d.get("notes") or "")}
    if k is None:
        partner = m.Partner(workspace_id=ws, type="koc", code=partner_code_for(db, ws, username), extra={"tiktok_handle": username},
                            status=d.get("status") or "active", **identity)
        db.add(partner)
        db.flush()
        k = Koc(partner, None)
    else:
        for key, value in identity.items():
            setattr(k.partner, key, value)
        if d.get("status"):
            k.partner.status = d["status"]
        # keep the handle shown in Master Data in step with the primary username
        k.partner.extra = {**(k.partner.extra or {}), "tiktok_handle": username}
    profile = k.profile
    if profile is None:
        profile = mk.KocProfile(workspace_id=ws, partner_id=k.partner.id, version=1)
        _apply_profile(profile, d)
        _set_primary(db, k, profile, username)
        db.add(profile)
        k.profile = profile
    else:
        _apply_profile(profile, d)
        _set_primary(db, k, profile, username)
        profile.version += 1
    db.flush()
    after = _snapshot(k)
    changed = {key: [before.get(key), after[key]] for key in after if before.get(key) != after[key]} if before else {}
    audit(db, ctx, "marketing.koc.update" if before else "marketing.koc.create", "koc", k.partner.id,
          {"koc_id": k.id, "name": k.partner.name, "changes": changed} if before else {"koc_id": k.id, "name": k.partner.name, "username": username})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Username hoặc mã đối tác bị trùng (có người vừa tạo). Hãy tải lại và thử lại.")
    return k.partner.id


# ------------------------------------------------------------------ bulk edit
def bulk_update(db: Session, ctx: Ctx, targets: list[tuple[uuid.UUID, int]], patch: dict) -> dict:
    """All-or-nothing update of the four classification fields. ``targets`` = [(partner id, profile version or 0)]."""
    ws = ctx.workspace_id
    ids = [t[0] for t in targets]
    if not (1 <= len(ids) <= eng.BULK_LIMIT) or len(set(ids)) != len(ids):
        raise svc.fail([f"Chọn từ 1 đến {eng.BULK_LIMIT} KOC, không trùng nhau."])
    errs = eng.validate_bulk_patch(patch)
    if errs:
        raise svc.fail(errs, "Nội dung thay đổi không hợp lệ.")
    lock(db, ws, "koc")
    directory = koc_directory(db, ws, ids)
    if len(directory) != len(ids):
        raise HTTPException(409, "Có KOC không còn tồn tại. Hãy tải lại danh sách rồi chọn lại.")
    stale = [directory[str(i)].partner.name for i, v in targets if (directory[str(i)].profile.version if directory[str(i)].profile else 0) != v]
    if stale:
        raise HTTPException(409, {"message": f"{len(stale)} hồ sơ đã được thay đổi ở nơi khác ({', '.join(stale[:3])}). Chưa có hồ sơ nào bị sửa; hãy tải lại."})
    if patch.get("agency_partner_id"):
        patch["agency_partner_id"] = str(patch["agency_partner_id"])
        _check_agency(db, ws, uuid.UUID(patch["agency_partner_id"]))
    plans, errs = [], []
    for i, _ in targets:
        k = directory[str(i)]
        current = {"source_type": k.source_type, "agency_partner_id": k.agency_id, "owner_name": k.owner,
                   "crm_status": k.profile.crm_status if k.profile else "Mới"}
        after = eng.apply_bulk_patch(current, patch)
        if "source_type" in patch or "agency_partner_id" in patch:
            errs += eng.source_errors(after["source_type"], bool(after["agency_partner_id"]), k.partner.name)
        plans.append((k, current, after))
    if errs:
        raise svc.fail(errs[:20], "Chưa cập nhật hồ sơ nào: nguồn booking và Agency không khớp.")
    operation = uuid.uuid4().hex[:12]
    for k, current, after in plans:
        profile = k.profile
        if profile is None:
            primary = k.primary
            profile = mk.KocProfile(workspace_id=ws, partner_id=k.partner.id, version=0, primary_account_id=primary.id if primary else None)
            db.add(profile)
        profile.source_type, profile.owner_name, profile.crm_status = after["source_type"], after["owner_name"], after["crm_status"]
        profile.agency_partner_id = uuid.UUID(after["agency_partner_id"]) if after["agency_partner_id"] else None
        profile.version += 1
        audit(db, ctx, "marketing.koc.bulk_update", "koc", k.partner.id,
              {"koc_id": k.id, "operation": operation, "changes": {key: [current[key], after[key]] for key in current if current[key] != after[key]}})
    db.commit()
    return {"updated": len(plans), "operation_id": operation}


# ------------------------------------------------------------------ Excel import
def template_xlsx() -> bytes:
    """The 20-column import template (same headers as the app the team already uses)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = eng.IMPORT_SHEET
    headers = [label for _, label in eng.IMPORT_COLUMNS]
    ws.append(headers)
    text_cols = {"username", "phone", "channel_metrics_as_of"}
    for j, (key, label) in enumerate(eng.IMPORT_COLUMNS, 1):
        letter = get_column_letter(j)
        ws.column_dimensions[letter].width = max(16, len(label) + 4)
        ws[f"{letter}1"].font = Font(bold=True)
        ws[f"{letter}1"].fill = PatternFill("solid", fgColor="FDE9D9")
        if key in text_cols:  # keeps leading zeros of phone numbers and the typed date
            for row in range(2, eng.IMPORT_LIMIT + 2):
                ws[f"{letter}{row}"].number_format = "@"
    ws.freeze_panes = "A2"
    for key, values in (("source_type", eng.SOURCE_TYPES), ("crm_status", eng.CRM_STATUSES)):
        letter = get_column_letter([k for k, _ in eng.IMPORT_COLUMNS].index(key) + 1)
        dv = DataValidation(type="list", formula1=f'"{",".join(values)}"', allow_blank=True)
        dv.add(f"{letter}2:{letter}{eng.IMPORT_LIMIT + 1}")
        ws.add_data_validation(dv)
    guide = wb.create_sheet("HUONG_DAN")
    for line in ("Điền sheet NHAP_KOC, mỗi KOC một dòng, bắt đầu từ dòng 2. Giữ nguyên dòng tiêu đề.",
                 "Bắt buộc: Tên KOC và TikTok username (có thể ghi @ten hoặc link kênh).",
                 "Nguồn booking: SHOP, AGENCY hoặc ORGANIC; để trống = ORGANIC. AGENCY phải ghi đúng tên (hoặc mã) Agency đã tạo.",
                 "Các cột GMV / số đơn là số TOÀN KÊNH của KOC trong 30 ngày, không phải GMV bán cho shop; có số thì phải có ngày chốt.",
                 "Link minh chứng GMV phải là https://.",
                 f"Tối đa {eng.IMPORT_LIMIT} KOC mỗi file. Mẫu chỉ dùng để TẠO MỚI: username đã có sẽ bị bỏ qua, không ghi đè.",
                 "Chỉ cần một dòng lỗi thì hệ thống không ghi dòng nào: sửa file rồi tải lại."):
        guide.append([line])
    guide.column_dimensions["A"].width = 120
    example = wb.create_sheet("VI_DU")
    example.append(headers)
    example.append(["KOC ví dụ", "@vidu.koc", "SHOP", "", "Nhân viên A", "Mới", 12000, "0900000000", "vidu@example.com", "Hà Nội",
                    "https://www.tiktok.com/@vidu.koc", "", 150000000, 900, 60000000, 70000000, 20000000, "2026-11-01",
                    "https://example.com/minh-chung", "Dòng ví dụ, không được nhập"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _agency_lookup(db: Session, ws: uuid.UUID):
    rows = list(db.scalars(select(m.Partner).where(m.Partner.workspace_id == ws, m.Partner.type == "agency", m.Partner.status == "active")))

    def find(value: str) -> tuple[uuid.UUID | None, str | None]:
        hits = [p for p in rows if value.strip().lower() in (str(p.id), p.code.lower())] or [p for p in rows if norm(p.name) == norm(value)]
        if not hits:
            return None, f'Không tìm thấy Agency "{value}" (hãy tạo Agency trước).'
        if len(hits) > 1:
            return None, f'Tên Agency "{value}" trùng nhiều đối tác; hãy ghi mã Agency.'
        return hits[0].id, None

    return find


def import_plan(db: Session, ws: uuid.UUID, filename: str, data: bytes) -> dict:
    """Preview of a template file: every row is ready / skip (duplicate) / error. Writes nothing."""
    if not filename.lower().endswith((".xlsx", ".csv")):
        raise HTTPException(422, "Chỉ nhận file .xlsx hoặc .csv.")
    if len(data) > eng.IMPORT_MAX_BYTES:
        raise HTTPException(413, "File lớn hơn 6 MB; hãy chia thành nhiều file.")
    try:
        sheets = read_workbook(data, filename)
    except SheetError as e:
        raise HTTPException(422, str(e))
    sheet = next((s for s in sheets if s["name"] == eng.IMPORT_SHEET), sheets[0])
    hi, cols = eng.import_header(sheet["rows"])
    if hi < 0:
        raise svc.fail(['Thiếu cột bắt buộc "Tên KOC (*)" hoặc "TikTok username (*)". Hãy dùng file mẫu.'], "File không đúng mẫu.")
    body = [r for r in sheet["rows"][hi + 1:] if any(c is not None and str(c).strip() for c in r)]
    if len(body) > eng.IMPORT_LIMIT:
        raise svc.fail([f"File có {len(body)} KOC, tối đa {eng.IMPORT_LIMIT} KOC mỗi file."], "File quá nhiều dòng.")
    if not body:
        raise svc.fail(["File chưa có dòng KOC nào."], "File trống.")
    existing = set(username_index(koc_directory(db, ws)))
    existing |= set(db.scalars(select(mk.KocAccount.handle).where(mk.KocAccount.workspace_id == ws)))
    find_agency = _agency_lookup(db, ws)
    seen: set[str] = set()
    items = []
    # ``row`` counts non-blank data rows after the header (blank spreadsheet rows are dropped by the reader).
    for n, cells in enumerate(body, start=hi + 2):
        values = {key: cells[j] if j < len(cells) else None for key, j in cols.items()}
        rec, errs = eng.parse_import_row(values)
        agency_id = None
        if rec["agency"]:
            agency_id, problem = find_agency(rec["agency"])
            if problem:
                errs.append(problem)
        record = {**rec, "agency_partner_id": agency_id}
        record.pop("agency")
        for msg in eng.validate_profile(record):
            if msg not in errs and not (msg.endswith("cần chọn Agency.") and rec["agency"]):
                errs.append(msg)
        name, username = rec["name"], rec["username"] or str(values.get("username") or "").strip()
        item = {"row": n, "name": name, "username": username, "status": "ready", "reason": "", "_record": record}
        if errs:
            item.update(status="error", reason=" ".join(errs))
        elif rec["username"] in seen:
            item.update(status="skip", reason="Trùng username với dòng trước trong file.")
        elif rec["username"] in existing:
            item.update(status="skip", reason="Username đã có ở một KOC trong hệ thống (kể cả tài khoản phụ); không ghi đè.")
        if item["status"] != "error":
            seen.add(rec["username"])
        items.append(item)
    counts = {k: sum(1 for i in items if i["status"] == k) for k in ("ready", "skip", "error")}
    return {"filename": filename, "total": len(items), **counts, "items": items, "can_commit": counts["error"] == 0 and counts["ready"] > 0}


def public_plan(plan: dict) -> dict:
    return {**plan, "items": [{k: v for k, v in i.items() if not k.startswith("_")} for i in plan["items"]]}


def import_commit(db: Session, ctx: Ctx, filename: str, data: bytes) -> dict:
    """One transaction: every ready row is created, or nothing at all. Re-sending the same file only skips."""
    ws = ctx.workspace_id
    lock(db, ws, "koc")
    plan = import_plan(db, ws, filename, data)
    if plan["error"]:
        raise svc.fail([f"Dòng {i['row']}: {i['reason']}" for i in plan["items"] if i["status"] == "error"][:50],
                       f"Còn {plan['error']} dòng lỗi: chưa ghi KOC nào.")
    operation = uuid.uuid4().hex[:12]
    codes: set[str] = set()
    created = 0
    for item in plan["items"]:
        if item["status"] != "ready":
            continue
        rec = item["_record"]
        code = partner_code_for(db, ws, rec["username"], codes)
        codes.add(code)
        partner = m.Partner(workspace_id=ws, type="koc", code=code, name=rec["name"], phone=rec["phone"], email=rec["email"],
                            note=rec["notes"], extra={"tiktok_handle": rec["username"]})
        db.add(partner)
        db.flush()
        account = mk.KocAccount(workspace_id=ws, partner_id=partner.id, handle=rec["username"], platform="tiktok")
        db.add(account)
        db.flush()
        profile = mk.KocProfile(workspace_id=ws, partner_id=partner.id, primary_account_id=account.id, version=1)
        _apply_profile(profile, rec)
        db.add(profile)
        audit(db, ctx, "marketing.koc.import", "koc", partner.id,
              {"koc_id": str(partner.id), "operation": operation, "file": filename, "row": item["row"], "username": rec["username"]})
        created += 1
    audit(db, ctx, "marketing.koc.import_file", "import", operation, {"file": filename, "created": created, "skipped": plan["skip"]})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Có username / mã bị tạo song song. Chưa ghi KOC nào; hãy tải lại file và thử lại.")
    return {"created": created, "skipped": plan["skip"], "operation_id": operation}


# ------------------------------------------------------------------ agencies
def agency_profile_dict(a: mk.AgencyProfile | None) -> dict:
    return {"contact_name": a.contact_name if a else "", "owner_name": a.owner_name if a else "",
            "coop_status": a.coop_status if a else "", "reference_fee": a.reference_fee if a else None,
            "contract": a.contract if a else "", "profile_version": a.version if a else 0}


def save_agency_profile(db: Session, ctx: Ctx, pid: uuid.UUID, d: dict) -> dict:
    ws = ctx.workspace_id
    partner = svc.get_partner(db, ws, pid, "agency", "Agency")
    row = db.scalar(select(mk.AgencyProfile).where(mk.AgencyProfile.workspace_id == ws, mk.AgencyProfile.partner_id == pid))
    if d["version"] != (row.version if row else 0):
        raise HTTPException(409, {"message": "Hồ sơ Agency đã được thay đổi ở nơi khác. Hãy tải lại.", "current": agency_profile_dict(row)})
    errs = []
    if d["coop_status"] not in eng.AGENCY_STATUSES:
        errs.append("Trạng thái hợp tác không hợp lệ.")
    fee = d.get("reference_fee")
    if fee is not None and not 0 <= fee <= eng.MAX_METRIC:
        errs.append("Phí tham chiếu phải là số nguyên không âm.")
    if errs:
        raise svc.fail(errs, "Hồ sơ Agency không hợp lệ.")
    if row is None:
        row = mk.AgencyProfile(workspace_id=ws, partner_id=partner.id, version=0)
        db.add(row)
    for key in ("contact_name", "owner_name", "coop_status", "reference_fee", "contract"):
        setattr(row, key, d.get(key))
    row.version += 1
    audit(db, ctx, "marketing.agency.profile", "agency", pid, {"coop_status": row.coop_status})
    db.commit()
    return agency_profile_dict(row)
