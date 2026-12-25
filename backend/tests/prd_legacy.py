"""Legacy fixtures: data exactly as the previous version of the module wrote it, i.e. only into the earlier prd_* tables.
No order meta, no binding, no receipt meta, no QC source. Synthetic values only."""
import hashlib
import uuid
from datetime import date, datetime

from sqlalchemy import select

from app import models as m
from app.engines.production import VN_TZ
from app.models_production import (IncomingDraft, InspectionImage, Order, OrderCode, OrderLine, OrderRevision, Receipt, ReceiptLine,
                                   UnmatchedReceipt, Variant)

OLD_PHOTO = b"\x89PNG\r\n\x1a\n" + b"legacy-inspection-slip-photo"


def _owner(s, ws):
    return s.scalar(select(m.Member.user_id).where(m.Member.workspace_id == ws, m.Member.role == "owner"))


def legacy_order(db_session, ws, lines, code="LSX-CU-01", supplier="Xưởng Cũ", status="Đang sản xuất",
                 ordered=date(2026, 11, 1), delivery=None) -> dict:
    """``lines`` [(variant id, qty)]."""
    ws = uuid.UUID(str(ws))
    with db_session() as s:
        user = _owner(s, ws)
        o = Order(id=uuid.uuid4(), workspace_id=ws, code=code, ordered_at=datetime(ordered.year, ordered.month, ordered.day, 8, tzinfo=VN_TZ),
                  supplier_name=supplier, requested_by="Người đặt cũ", notes="", status=status, cancelled=False, delivery=delivery,
                  deleted_by_name="", deleted_reason="", version=1, created_by=user)
        for variant_id, qty in lines:
            v = s.get(Variant, variant_id)
            o.lines.append(OrderLine(variant_id=v.id, product_code=v.product_code, color=v.color, size=v.size, qty=qty, received=0,
                                     priority="THƯỜNG", unit_cost=0))
        s.add(o)
        s.flush()
        s.add(OrderCode(workspace_id=ws, code_key=code.lower(), order_id=o.id))
        s.add(OrderRevision(workspace_id=ws, order_id=o.id, user_id=user, user_name="Cũ", action="create", reason=""))
        s.commit()
        return {"id": str(o.id), "code": code, "lines": [{"id": x.id, "variant_id": x.variant_id, "qty": x.qty} for x in o.lines]}


def legacy_receipt(db_session, ws, order, quantities, day=date(2026, 11, 5), number="GR-CU-001", photo=True) -> dict:
    """``quantities`` [(line id, qty)]; stores one old inspection photo on the receipt."""
    ws = uuid.UUID(str(ws))
    with db_session() as s:
        user = _owner(s, ws)
        o = s.get(Order, uuid.UUID(order["id"]))
        r = Receipt(id=uuid.uuid4(), workspace_id=ws, number=number, order_id=o.id, order_code=o.code, supplier_name=o.supplier_name,
                    received_date=day, note="phiếu cũ", idempotency_key=f"legacy-{number}", request_hash="0" * 64, response={},
                    user_id=user, user_name="Cũ")
        for line_id, qty in quantities:
            ln = next(x for x in o.lines if x.id == line_id)
            r.lines.append(ReceiptLine(order_line_id=ln.id, variant_id=ln.variant_id, product_code=ln.product_code, color=ln.color,
                                       size=ln.size, qty=qty, unit_cost=0))
            ln.received += qty
        o.version += 1
        s.add(r)
        s.flush()
        if photo:
            s.add(InspectionImage(id=uuid.uuid4(), workspace_id=ws, receipt_id=r.id, name="phieu-cu.png", mime="image/png",
                                  sha256=hashlib.sha256(OLD_PHOTO).hexdigest(), size_bytes=len(OLD_PHOTO), data=OLD_PHOTO, user_id=user,
                                  user_name="Cũ"))
        s.commit()
        return {"id": str(r.id), "number": number, "line_ids": [x.id for x in r.lines]}


def legacy_unmatched(db_session, ws, sku, color, size, qty, supplier="Xưởng Cũ", day=date(2026, 11, 6)) -> str:
    ws = uuid.UUID(str(ws))
    with db_session() as s:
        user = _owner(s, ws)
        d = IncomingDraft(id=uuid.uuid4(), workspace_id=ws, user_id=user, user_name="Cũ", version=2, state="confirmed",
                          form={"date": day.isoformat(), "rows": [], "supplier": supplier, "note": ""}, result={"received": qty, "receipts": []})
        s.add(d)
        s.flush()
        u = UnmatchedReceipt(id=uuid.uuid4(), workspace_id=ws, draft_id=d.id, source_row_id="r1", received_date=day, supplier_name=supplier,
                             product_code=sku, color=color, size=size, qty=qty, user_id=user, user_name="Cũ", reason="chưa có lệnh")
        s.add(u)
        s.commit()
        return str(u.id)
