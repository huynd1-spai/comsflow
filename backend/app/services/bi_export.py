"""CSV / JSON exports of workspace data and the full versioned backup.

Everything is written through a SpooledTemporaryFile in chunks (rows are fetched with ``yield_per``), so memory stays flat for
large tables; the router then streams the file to the client."""
from __future__ import annotations

import csv
import io
import json
import tempfile
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.db import Base
from ..engines.bi_export import csv_safe, jsonable

BACKUP_VERSION = 1
CHUNK = 1000
# Tables never exported: global user table (password hashes), the workspace/membership rows are written explicitly instead.
SKIP_TABLES = {"users", "workspaces", "members", "import_deletions"}
SENSITIVE_COLUMNS = {"password_hash", "key_hash", "storage_path"}


def _stream(db: Session, stmt) -> Iterator[Any]:
    yield from db.execute(stmt.execution_options(yield_per=CHUNK))


# ------------------------------------------------------------------ entity definitions (flat, spreadsheet-friendly)

def _products(db, ws):
    stmt = (select(m.Product, m.ProductSku).outerjoin(m.ProductSku, m.ProductSku.product_id == m.Product.id)
            .where(m.Product.workspace_id == ws).order_by(m.Product.code, m.ProductSku.sku_code))
    for p, s in _stream(db, stmt):
        yield {"code": p.code, "name": p.name, "category": p.category, "unit": p.unit, "status": p.status,
               "cost_parent_code": p.cost_parent_code, "note": p.note, "sku_code": s.sku_code if s else "", "variation": s.variation if s else "",
               "list_price": s.list_price if s else None, "barcode": s.barcode if s else "", "sku_status": s.status if s else ""}


def _partners(db, ws):
    for p, in _stream(db, select(m.Partner).where(m.Partner.workspace_id == ws).order_by(m.Partner.code)):
        yield {"type": p.type, "code": p.code, "name": p.name, "phone": p.phone, "email": p.email, "tax_code": p.tax_code,
               "address": p.address, "status": p.status, "note": p.note, "extra": p.extra}


def _shops(db, ws):
    for s, in _stream(db, select(m.Shop).where(m.Shop.workspace_id == ws).order_by(m.Shop.code)):
        yield {"channel": s.channel, "code": s.code, "name": s.name, "status": s.status, "note": s.note}


def _warehouses(db, ws):
    stmt = (select(m.Warehouse, m.WarehouseLocation).outerjoin(m.WarehouseLocation, m.WarehouseLocation.warehouse_id == m.Warehouse.id)
            .where(m.Warehouse.workspace_id == ws).order_by(m.Warehouse.code, m.WarehouseLocation.code))
    for w, loc in _stream(db, stmt):
        yield {"code": w.code, "name": w.name, "address": w.address, "status": w.status, "note": w.note,
               "location_code": loc.code if loc else "", "location_name": loc.name if loc else ""}


_ORDER_BASE = ("number", "date", "status", "customer_name", "phone", "address", "note", "discount_type", "discount_value",
               "shipping_charged", "shipping_cost", "other_cost", "paid_amount")


def _retail_orders(db, ws):
    for o, in _stream(db, select(m.RetailOrder).where(m.RetailOrder.workspace_id == ws).order_by(m.RetailOrder.date, m.RetailOrder.number)):
        yield {**{k: getattr(o, k) for k in _ORDER_BASE}, "source": o.source, "payment_method": o.payment_method, "created_at": o.created_at}


def _line_row(number, ln):
    return {"order_number": number, "position": ln.position + 1, "product_code": ln.product_code, "product_name": ln.product_name,
            "variation": ln.variation, "quantity": ln.quantity, "unit_price": ln.unit_price, "discount_type": ln.discount_type,
            "discount_value": ln.discount_value, "unit_cost": ln.unit_cost, "cost_origin": ln.cost_origin}


def _retail_lines(db, ws):
    stmt = (select(m.RetailOrder.number, m.RetailOrderLine).join(m.RetailOrderLine, m.RetailOrderLine.order_id == m.RetailOrder.id)
            .where(m.RetailOrder.workspace_id == ws).order_by(m.RetailOrder.date, m.RetailOrder.number, m.RetailOrderLine.position))
    for number, ln in _stream(db, stmt):
        yield _line_row(number, ln)


def _sales_orders(db, ws):
    stmt = (select(m.SalesOrder, m.Partner.code, m.Warehouse.code)
            .outerjoin(m.Partner, m.Partner.id == m.SalesOrder.partner_id).outerjoin(m.Warehouse, m.Warehouse.id == m.SalesOrder.warehouse_id)
            .where(m.SalesOrder.workspace_id == ws).order_by(m.SalesOrder.date, m.SalesOrder.number))
    for o, pcode, wcode in _stream(db, stmt):
        yield {**{k: getattr(o, k) for k in _ORDER_BASE}, "order_type": o.order_type, "partner_code": pcode or "", "warehouse_code": wcode or "",
               "purpose": o.purpose, "created_at": o.created_at}


def _sales_lines(db, ws):
    stmt = (select(m.SalesOrder.number, m.SalesOrderLine).join(m.SalesOrderLine, m.SalesOrderLine.order_id == m.SalesOrder.id)
            .where(m.SalesOrder.workspace_id == ws).order_by(m.SalesOrder.date, m.SalesOrder.number, m.SalesOrderLine.position))
    for number, ln in _stream(db, stmt):
        yield _line_row(number, ln)


def _expenses(db, ws):
    for e, in _stream(db, select(m.Expense).where(m.Expense.workspace_id == ws).order_by(m.Expense.created_at)):
        yield {"kind": e.kind, "name": e.name, "category": e.category, "budget_purpose": e.budget_purpose, "channel": e.channel,
               "period_start": e.period_start, "period_end": e.period_end, "amount": e.amount, "status": e.status,
               "allocation_basis": e.allocation_basis, "vat_rate": e.vat_rate, "vat_included": e.vat_included, "note": e.note}


def _snapshots(db, ws):
    cols = (m.Snapshot.id, m.Snapshot.channel, m.Snapshot.period_start, m.Snapshot.period_end, m.Snapshot.revision, m.Snapshot.status,
            m.Snapshot.title, m.Snapshot.created_at, m.Snapshot.closed_at)
    for r in _stream(db, select(*cols).where(m.Snapshot.workspace_id == ws).order_by(m.Snapshot.created_at)):
        yield dict(r._mapping)


def _cash(db, ws):
    for c, in _stream(db, select(m.CashEntry).where(m.CashEntry.workspace_id == ws).order_by(m.CashEntry.date, m.CashEntry.created_at)):
        yield {"date": c.date, "direction": c.direction, "amount": c.amount, "category": c.category, "description": c.description, "channel": c.channel}


# access: "bi" = any role allowed to read the BI module; "finance" = Owner/Admin only (costs, profit, customer finance data)
ENTITIES: dict[str, dict] = {
    "products": {"label": "Sản phẩm & SKU", "access": "bi", "fn": _products,
                 "columns": ["code", "name", "category", "unit", "status", "cost_parent_code", "note", "sku_code", "variation", "list_price", "barcode", "sku_status"]},
    "partners": {"label": "Đối tác", "access": "bi", "fn": _partners,
                 "columns": ["type", "code", "name", "phone", "email", "tax_code", "address", "status", "note", "extra"]},
    "shops": {"label": "Kênh bán / Shop", "access": "bi", "fn": _shops, "columns": ["channel", "code", "name", "status", "note"]},
    "warehouses": {"label": "Kho & vị trí", "access": "bi", "fn": _warehouses,
                   "columns": ["code", "name", "address", "status", "note", "location_code", "location_name"]},
    "sales_orders": {"label": "Đơn sỉ & nội bộ", "access": "bi", "fn": _sales_orders,
                     "columns": [*_ORDER_BASE, "order_type", "partner_code", "warehouse_code", "purpose", "created_at"]},
    "retail_orders": {"label": "Đơn bán lẻ", "access": "finance", "fn": _retail_orders,
                      "columns": [*_ORDER_BASE, "source", "payment_method", "created_at"]},
    "retail_order_lines": {"label": "Dòng đơn bán lẻ (có giá vốn)", "access": "finance", "fn": _retail_lines,
                           "columns": ["order_number", "position", "product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "unit_cost", "cost_origin"]},
    "sales_order_lines": {"label": "Dòng đơn sỉ & nội bộ (có giá vốn)", "access": "finance", "fn": _sales_lines,
                          "columns": ["order_number", "position", "product_code", "product_name", "variation", "quantity", "unit_price", "discount_type", "discount_value", "unit_cost", "cost_origin"]},
    "expenses": {"label": "Chi phí", "access": "finance", "fn": _expenses,
                 "columns": ["kind", "name", "category", "budget_purpose", "channel", "period_start", "period_end", "amount", "status", "allocation_basis", "vat_rate", "vat_included", "note"]},
    "snapshots": {"label": "Báo cáo đã lưu (danh sách, không kèm số liệu chi tiết)", "access": "finance", "fn": _snapshots,
                  "columns": ["id", "channel", "period_start", "period_end", "revision", "status", "title", "created_at", "closed_at"]},
    "cash_entries": {"label": "Sổ thu chi", "access": "finance", "fn": _cash,
                     "columns": ["date", "direction", "amount", "category", "description", "channel"]},
}


def allowed_entities(role: str) -> list[str]:
    fin = role in m.FINANCE_ROLES
    return [k for k, v in ENTITIES.items() if v["access"] == "bi" or fin]


def _spool() -> tempfile.SpooledTemporaryFile:
    return tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")


def rows_to_csv(columns: list[str], rows: Iterator[dict]) -> tuple[tempfile.SpooledTemporaryFile, int]:
    """UTF-8 (with BOM, so Excel shows Vietnamese correctly) CSV in a spooled temp file; formula-injection safe."""
    f = _spool()
    text = io.TextIOWrapper(f, encoding="utf-8-sig", newline="", write_through=True)
    w = csv.writer(text)
    w.writerow(columns)
    n = 0
    for row in rows:
        w.writerow([csv_safe(row.get(c)) for c in columns])
        n += 1
    text.flush()
    text.detach()
    f.seek(0)
    return f, n


def export_entity(db: Session, ws: uuid.UUID, entity: str, fmt: str) -> tuple[tempfile.SpooledTemporaryFile, int]:
    spec = ENTITIES[entity]
    columns = spec["columns"]
    if fmt == "csv":
        return rows_to_csv(columns, spec["fn"](db, ws))
    f = _spool()
    n = 0
    f.write(('{"entity":%s,"exportedAt":%s,"workspace":%s,"columns":%s,"rows":[' % (
        json.dumps(entity), json.dumps(_now()), json.dumps(str(ws)), json.dumps(columns))).encode())
    for row in spec["fn"](db, ws):
        f.write((("," if n else "") + json.dumps({c: jsonable(row.get(c)) for c in columns}, ensure_ascii=False)).encode())
        n += 1
    f.write(('],"count":%d}' % n).encode())
    f.seek(0)
    return f, n


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------ backup (generic over every workspace-scoped table)

def _scope(table: Table, ws: uuid.UUID, depth: int = 0):
    """WHERE clause limiting ``table`` to the workspace: directly via workspace_id, or through a foreign key to a scoped parent."""
    if "workspace_id" in table.c:
        return table.c.workspace_id == ws
    if depth >= 3:
        return None
    for fk in table.foreign_keys:
        parent = fk.column.table
        if parent is table or parent.name in ("users", "workspaces"):
            continue
        cond = _scope(parent, ws, depth + 1)
        if cond is not None:
            return table.c[fk.parent.name].in_(select(fk.column).where(cond))
    return None


def backup_tables(include_audit: bool) -> tuple[list[Table], list[str]]:
    """(tables that can be exported scoped to a workspace, names of tables that cannot be scoped and are therefore left out)."""
    ok: list[Table] = []
    skipped: list[str] = []
    probe = uuid.UUID(int=0)
    for t in Base.metadata.sorted_tables:
        if t.name in SKIP_TABLES or (t.name == "audit_logs" and not include_audit):
            continue
        (ok if _scope(t, probe) is not None else skipped).append(t if _scope(t, probe) is not None else t.name)  # type: ignore[arg-type]
    return ok, skipped


def export_backup(db: Session, ws: uuid.UUID, workspace_name: str, include_audit: bool = False) -> tuple[tempfile.SpooledTemporaryFile, dict]:
    tables, skipped = backup_tables(include_audit)
    f = _spool()
    counts: dict[str, int] = {}
    head = {"backupVersion": BACKUP_VERSION, "app": "comsflow", "exportedAt": _now(), "workspace": {"id": str(ws), "name": workspace_name}}
    f.write((json.dumps(head, ensure_ascii=False)[:-1] + ',"tables":{').encode())
    first_table = True

    def write_table(name: str, rows: Iterator[dict]) -> None:
        nonlocal first_table
        f.write((("" if first_table else ",") + json.dumps(name) + ":[").encode())
        first_table = False
        n = 0
        for r in rows:
            f.write((("," if n else "") + json.dumps(jsonable(r), ensure_ascii=False)).encode())
            n += 1
        f.write(b"]")
        counts[name] = n

    members = db.execute(select(m.Member.user_id, m.User.email, m.User.full_name, m.Member.role, m.Member.joined_at)
                         .join(m.User, m.User.id == m.Member.user_id).where(m.Member.workspace_id == ws).order_by(m.Member.joined_at))
    write_table("members", ({"user_id": u, "email": e, "full_name": n, "role": r, "joined_at": j} for u, e, n, r, j in members))
    for t in tables:
        cols = [c for c in t.c if c.name not in SENSITIVE_COLUMNS]
        stmt = select(*cols).where(_scope(t, ws))
        pk = list(t.primary_key.columns)
        if pk:
            stmt = stmt.order_by(*pk)
        write_table(t.name, (dict(r._mapping) for r in _stream(db, stmt)))
    tail = {"counts": counts, "skippedTables": skipped,
            "excluded": {"columns": sorted(SENSITIVE_COLUMNS), "tables": sorted(SKIP_TABLES | ({"audit_logs"} if not include_audit else set())),
                         "note": "Không có mật khẩu, hash khóa API hay dữ liệu của workspace khác. Khôi phục từ file này chưa được hỗ trợ."}}
    f.write(b"}," + json.dumps(tail, ensure_ascii=False)[1:].encode())
    f.seek(0)
    return f, counts
