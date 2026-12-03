"""Import the V25 returns app data (Lark Base export, ``.base``) into the ERP returns module.

    cd backend
    .venv/bin/python scripts/import_v25_base.py --file "/path/COMS FLOW · DATA BASE APP HÀNG HOÀN.base" --workspace "ComsFlow Demo"
    .venv/bin/python scripts/import_v25_base.py --file ... --workspace <uuid|name> [--warehouse <id|code|name>] [--shop NAME] --apply

Default is a DRY RUN: the whole pipeline runs inside a transaction that is rolled back; nothing is written. ``--apply`` writes.
Uses DATABASE_URL (backend/.env) like the API. Idempotent: running it again creates nothing. The report never prints
personal data (customer names, phones, bank fields), counts only.
"""
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import models as m  # noqa: E402
from app.core.db import get_session_factory  # noqa: E402
from app.core.deps import Ctx  # noqa: E402
from app.main import init_db  # noqa: E402  (also registers every table)
from app.services import returns_v25_import as imp  # noqa: E402


def find_workspace(db, ref: str) -> m.Workspace:
    try:
        w = db.get(m.Workspace, uuid.UUID(ref))
        if w:
            return w
    except ValueError:
        pass
    found = list(db.scalars(select(m.Workspace).where(m.Workspace.name == ref)))
    if len(found) != 1:
        raise SystemExit(f"Workspace '{ref}': {'không thấy' if not found else 'có nhiều workspace cùng tên, dùng id'}.")
    return found[0]


def find_warehouse(db, ws: uuid.UUID, ref: str | None) -> int | None:
    if not ref:
        return None
    rows = list(db.scalars(select(m.Warehouse).where(m.Warehouse.workspace_id == ws)))
    for key in (lambda w: str(w.id), lambda w: w.code, lambda w: w.name):
        hit = [w for w in rows if key(w) == ref]
        if len(hit) == 1:
            return hit[0].id
    raise SystemExit(f"Kho '{ref}' không thấy (hoặc trùng tên) trong workspace.")


def table(title: str, header: list[str], rows: list[list]) -> None:
    print(f"\n== {title}")
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows)] if rows else [len(h) for h in header]
    print("  ".join(str(h).ljust(w) for h, w in zip(header, widths)))
    for r in rows:
        print("  ".join(str(x).ljust(w) for x, w in zip(r, widths)))


def show(rep: dict) -> None:
    print(f"Chế độ: {rep['mode']}  |  kho: {rep['warehouse']['name']} (id {rep['warehouse']['id']}, {rep['warehouse']['how']})  |  shop: {rep['shop']!r}")
    print(f"File sha256 {rep['file']['sha256'][:16]}…  {rep['file']['bytes']:,} byte")
    table("Bảng V25 -> ERP", ["Bảng V25", "Dòng Base", "Tạo", "Cập nhật", "Không đổi", "Liên kết", "Bỏ qua", "Lý do bỏ qua"],
          [[n, t["base_rows"], t["created"], t["updated"], t["unchanged"], t.get("linked", 0), t["skipped"], json.dumps(t["skipped_reasons"], ensure_ascii=False) if t["skipped_reasons"] else ""]
           for n, t in rep["tables"].items()])
    c = rep["cases"]
    table("Hồ sơ", ["Chỉ số", "Giá trị"], [[k, json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v] for k, v in c.items()])
    rec = rep["reconciliation"]
    matrix = rec["state_matrix"]
    states = sorted({s for row in matrix.values() for s in row})
    table("Trạng thái kho V25 (hàng) x trạng thái chính ERP (cột), số hồ sơ", ["V25 Warehouse_Status", *states, "Tổng"],
          [[v25, *[row.get(s, 0) for s in states], sum(row.values())] for v25, row in matrix.items()]
          + [["TỔNG", *[sum(row.get(s, 0) for row in matrix.values()) for s in states], sum(sum(r.values()) for r in matrix.values())]])
    u = rec["units"]
    table("Số lượng", ["Bên", *sorted({k for side in u.values() for k in side})],
          [[side, *[u[side].get(k, "") for k in sorted({k for s2 in u.values() for k in s2})]] for side in u])
    table("Tình trạng ERP của dòng hàng (đã kiểm)", ["Mã", "Số dòng"], [[k, v] for k, v in rec["conditions"].items()])
    table("Số dòng trong ERP sau lần chạy", ["Bảng", "Số dòng"], [[k, v] for k, v in rec["erp_counts"].items()])
    table("Bất thường / cảnh báo", ["Mã", "Số lượng", "Mô tả", "Ví dụ (id, không có dữ liệu cá nhân)"],
          [[a["code"], a["count"], a["message"], ", ".join(a["examples"][:3])] for a in rep["anomalies"]])
    for n in rep["notes"]:
        print("Ghi chú:", n)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, help="file .base xuất từ Lark Base")
    ap.add_argument("--workspace", required=True, help="id hoặc tên workspace")
    ap.add_argument("--warehouse", help="id / mã / tên kho nhận hoàn (mặc định: kho đang hoạt động đầu tiên)")
    ap.add_argument("--shop", default="", help="tên shop (V25 không có; mặc định để trống)")
    ap.add_argument("--user", help="email người thực hiện (mặc định: chủ workspace)")
    ap.add_argument("--dry-run", action="store_true", help="chạy thử (mặc định)")
    ap.add_argument("--apply", action="store_true", help="ghi vào database")
    ap.add_argument("--json", help="ghi báo cáo đầy đủ ra file JSON")
    a = ap.parse_args()
    if a.apply and a.dry_run:
        raise SystemExit("Chọn --dry-run hoặc --apply, không chọn cả hai.")
    data = Path(a.file).read_bytes()
    t0 = time.time()
    snapshot = imp.parse_base(data)
    print(f"Đã đọc {len(data):,} byte: " + ", ".join(f"{k}={v}" for k, v in snapshot["counts"].items()))
    init_db()  # create_all: adds the new ret2_* tables if missing, never alters existing ones
    db = get_session_factory()()
    try:
        ws = find_workspace(db, a.workspace)
        wid = find_warehouse(db, ws.id, a.warehouse)
        if a.apply:
            user = db.scalar(select(m.User).where(m.User.email == a.user)) if a.user else db.get(m.User, ws.owner_id)
            member = db.get(m.Member, (ws.id, user.id)) if user else None
            if not user or not member or member.role not in ("owner", "admin", "manager"):
                raise SystemExit("Người thực hiện phải là owner/admin/manager của workspace.")
            rep = imp.apply(db, Ctx(user=user, workspace_id=ws.id, role=member.role), snapshot, wid, a.shop)
        else:
            rep = imp.plan(db, ws.id, snapshot, wid, a.shop)
            db.rollback()
    except imp.V25ImportError as e:
        raise SystemExit(f"Lỗi: {e}")
    finally:
        db.close()
    show(rep)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
    print(f"\nXong trong {time.time() - t0:.1f}s ({'ĐÃ GHI' if a.apply else 'CHẠY THỬ, không ghi gì'}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
