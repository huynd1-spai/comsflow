"""API tests, core of the production module: catalogue, forecast, orders, receipts, reconciliation, permissions."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app import models as m
from app.engines.production import vn_today
from app.models_inventory import StockMovement
from app.models_production import OrderRevision, Preview, Receipt, Variant
from tests.prd_helpers import approve_standard, into_production

P = "/api/production"


def ok(r, status=200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json() if r.content else None


@pytest.fixture()
def shop(client, auth):
    """MIU66 in two colours x S/M, and helpers."""
    ok(client.post(f"{P}/catalogue", headers=auth,
                   json={"mode": "new", "product_code": "miu66", "name": "Áo MIU66", "colors": ["Xám tiêu", "Trắng"],
                         "sizes": ["S", "M"], "goods_type": "In"}), 201)

    def skus(headers=auth):
        return {(v["color"], v["size"]): v for v in ok(client.get(f"{P}/forecast", headers=headers))["items"] if v["product_code"] == "MIU66"}

    def order(lines, headers=auth, expect=201, status="Đang sản xuất", **over):
        """Save a draft; unless it stays "Nháp", the owner locks the standards and confirms it (the production gate)."""
        body = {"supplier": "Xưởng Phú Thọ", "requested_by": "Lan", "status": "Nháp", "lines": lines, **over}
        res = ok(client.post(f"{P}/orders", headers=headers, json=body), expect)
        return into_production(client, auth, res, status) if expect == 201 else res

    def receive(o, quantities, headers=auth, key=None, status=201, day=None, note="", version=None):
        lines = [{"line_id": line_id, "qty": q} for line_id, q in quantities]
        return ok(client.post(f"{P}/orders/{o['id']}/receipts", headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex},
                              json={"version": o["version"] if version is None else version, "date": day or vn_today().isoformat(),
                                    "note": note, "lines": lines}), status)

    def get(oid):
        return ok(client.get(f"{P}/orders/{oid}", headers=auth))

    return type("Shop", (), {"skus": staticmethod(skus), "order": staticmethod(order), "receive": staticmethod(receive),
                             "get": staticmethod(get)})


def body_of(o, **over):
    """The edit payload that reproduces an order unchanged."""
    lines = [{"id": x["id"], "variant_id": x["variant_id"], "qty": x["qty"], "priority": x["priority"]} for x in o["lines"]]
    return {"code": o["code"], "ordered_at": o["ordered_at"], "supplier": o["supplier"], "delivery": o["delivery"],
            "requested_by": o["requested_by"], "notes": o["notes"], "status": o["status"], "lines": lines, **over}


def line(sku, qty, **over):
    return {"variant_id": sku["id"], "qty": qty, **over}


# ---------------------------------------------------------------- permissions & isolation

def test_permissions_per_action(client, auth, make_user, shop):
    manager, keeper = make_user("m@x.vn", "manager"), make_user("w@x.vn", "warehouse")
    accountant, viewer = make_user("a@x.vn", "accountant"), make_user("v@x.vn", "viewer")
    sku = shop.skus()[("Trắng", "S")]
    assert ok(client.get(f"{P}/lookups", headers=keeper))["permissions"] == {"plan": False, "order": False, "archive": False,
                                                                             "receive": True, "admin": False}
    for who in (manager, keeper, accountant):
        ok(client.get(f"{P}/forecast", headers=who))
    ok(client.get(f"{P}/forecast", headers=viewer), 403)
    for who in (keeper, accountant, viewer):
        shop.order([line(sku, 5)], headers=who, expect=403)
        ok(client.put(f"{P}/variants/{sku['id']}", headers=who, json={"version": sku["version"], "inbound": 1}), 403)
    o = shop.order([line(sku, 5)], headers=manager)
    shop.receive(o, [(o["lines"][0]["id"], 1)], headers=accountant, status=403)
    result = shop.receive(o, [(o["lines"][0]["id"], 2)], headers=keeper)
    ok(client.post(f"{P}/orders/{o['id']}/delete", headers=keeper, json={"version": 2, "reason": "thử xóa"}), 403)
    for who in (manager, keeper):  # reversing a receipt is for administrators only
        ok(client.post(f"{P}/receipts/{result['receipt_id']}/void", headers=who, json={"reason": "nhập nhầm"}), 403)
    ok(client.post(f"{P}/receipts/{result['receipt_id']}/void", headers=auth, json={"reason": "nhập nhầm"}))
    ok(client.get(f"{P}/forecast"), 401)


def test_tenant_isolation(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 5)])
    r = client.post("/api/auth/register", json={"email": "other@x.vn", "password": "another-pass-1", "workspace_name": "Khác"})
    other = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    assert ok(client.get(f"{P}/forecast", headers=other))["items"] == []
    assert ok(client.get(f"{P}/orders", headers=other)) == []
    ok(client.get(f"{P}/orders/{o['id']}", headers=other), 404)
    shop.receive(o, [(o["lines"][0]["id"], 1)], headers=other, status=404)
    ok(client.put(f"{P}/variants/{sku['id']}", headers=other, json={"version": 1, "inbound": 1}), 404)
    shop.order([line(sku, 5)], headers=other, expect=422)  # a foreign SKU id is not accepted


# ---------------------------------------------------------------- catalogue, policy, forecast

def test_catalogue_adds_missing_skus_only_and_creates_the_master_product(client, auth, shop, db_session):
    skus = shop.skus()
    assert len(skus) == 4 and skus[("Trắng", "S")]["stock"] is None and skus[("Trắng", "S")]["health"] == "Mở bán"
    assert skus[("Trắng", "S")]["goods_type"] == "In"
    with db_session() as s:
        assert s.scalar(select(m.Product.name).where(m.Product.code == "MIU66")) == "Áo MIU66"
    ok(client.post(f"{P}/catalogue", headers=auth, json={"mode": "new", "product_code": "MIU66", "colors": ["Đen"], "sizes": ["S"]}), 409)
    ok(client.put(f"{P}/variants/{skus[('Trắng', 'S')]['id']}", headers=auth, json={"version": 1, "stock": 9}))
    res = ok(client.post(f"{P}/catalogue", headers=auth,
                         json={"mode": "append", "product_code": "MIU66", "colors": ["trắng"], "sizes": ["S", "M", "L"]}), 201)
    assert (res["created"], res["skipped"]) == (1, 2)
    again = shop.skus()
    assert again[("Trắng", "S")]["stock"] == 9 and ("Trắng", "L") in again  # existing SKU untouched, colour spelling kept
    for size in ("XS", "XXL", "2XL"):
        ok(client.post(f"{P}/catalogue", headers=auth, json={"mode": "append", "product_code": "MIU66", "colors": ["Đỏ"], "sizes": [size]}), 422)


def test_identity_is_locked_once_used_and_bulk_stage(client, auth, shop):
    skus = shop.skus()
    used, free = skus[("Trắng", "S")], skus[("Trắng", "M")]
    shop.order([line(used, 3)])
    ok(client.put(f"{P}/variants/{used['id']}", headers=auth, json={"version": 1, "color": "Kem"}), 409)
    ok(client.delete(f"{P}/variants/{used['id']}?version=1", headers=auth), 409)
    ok(client.put(f"{P}/variants/{free['id']}", headers=auth, json={"version": 1, "color": "Kem"}))
    ok(client.delete(f"{P}/variants/{free['id']}?version=1", headers=auth), 409)  # stale version
    ok(client.delete(f"{P}/variants/{free['id']}?version=2", headers=auth), 204)
    assert ok(client.post(f"{P}/variants/bulk-stage", headers=auth, json={"product_code": "MIU66", "health": "Tăng trưởng"}))["changed"] == 3
    assert {v["health"] for v in shop.skus().values()} == {"Tăng trưởng"}


def test_inline_edit_validation_versions_and_stock_date(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    url = f"{P}/variants/{sku['id']}"
    for bad in ({"stock": -1}, {"inbound": -2}, {"pilot_qty": 100001}, {"health": "Khác"}, {"day1": -1}):
        ok(client.put(url, headers=auth, json={"version": 1, **bad}), 422)
    ok(client.put(url, headers=auth, json={"version": 1, "stock": 1.5}), 422)
    v = ok(client.put(url, headers=auth, json={"version": 1, "stock": 0}))
    assert (v["stock"], v["version"], v["inventory_date"]) == (0, 2, vn_today().isoformat())
    stale = ok(client.put(url, headers=auth, json={"version": 1, "stock": 5}), 409)
    assert stale["detail"]["current"]["stock"] == 0
    assert ok(client.put(url, headers=auth, json={"version": 2, "stock": None}))["stock"] is None


def test_forecast_uses_the_shared_policy_with_version_check(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    ok(client.put(f"{P}/variants/{sku['id']}", headers=auth,
                  json={"version": 1, "health": "Tăng trưởng", "day1": 20, "day2": 20, "stock": 30, "inbound": 10}))
    assert shop.skus()[("Trắng", "S")]["forecast"]["need"] == 70  # a typed "incoming" figure has no ETA, so it is not counted
    shop.order([line(sku, 10)], delivery=(vn_today() + timedelta(days=2)).isoformat())
    table = ok(client.get(f"{P}/forecast", headers=auth))
    assert table["policy"] == {"target_days": 5, "lead_days": 3, "safe_days": 0, "include_lead": False, "round_to": 1, "moq": 1,
                               "window_days": 2, "version": 0}
    assert shop.skus()[("Trắng", "S")]["forecast"]["need"] == 60
    policy = {"target_days": 5, "lead_days": 3, "safe_days": 0, "include_lead": True, "round_to": 1, "version": 0}
    assert ok(client.put(f"{P}/policy", headers=auth, json=policy))["version"] == 1
    assert shop.skus()[("Trắng", "S")]["forecast"]["need"] == 120
    ok(client.put(f"{P}/policy", headers=auth, json=policy), 409)
    ok(client.put(f"{P}/policy", headers=auth, json={**policy, "version": 1, "target_days": 46}), 422)


# ---------------------------------------------------------------- orders

def test_create_with_new_sku_codes_supplier_and_atomic_rollback(client, auth, shop, db_session):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 10), {"sku": "MIU70", "color": "Đen", "size": "L", "qty": 4, "priority": "CẤP BÁCH", "goods_type": None}])
    assert o["code"] == f"LSX-{vn_today():%Y%m%d}-01" and o["status"] == "Đang sản xuất" and o["priority"] == "CẤP BÁCH"
    assert [x["goods_type"] for x in o["lines"]] == ["In", None]  # product default, explicit "none"
    assert o["totals"]["placed"] == 14 and o["delivery"] is None and [r["action"] for r in o["revisions"]] == ["confirm", "create"]
    second = shop.order([line(sku, 1)], supplier="  xưởng phú thọ ")
    assert second["code"].endswith("-02") and second["supplier"] == "Xưởng Phú Thọ"
    partners = [p for p in ok(client.get("/api/master/partners", headers=auth)) if p["type"] == "supplier"]
    assert len(partners) == 1
    # a duplicate code rolls back the whole request, including the SKU typed inside the order
    shop.order([{"sku": "MIU99", "color": "Đỏ", "size": "S", "qty": 1}], code=o["code"].lower(), expect=409)
    with db_session() as s:
        assert s.scalar(select(Variant.id).where(Variant.product_code == "MIU99")) is None
    for bad in ([], [line(sku, 0)], [line(sku, 1_000_001)], [line(sku, 1), line(sku, 2)], [line(sku, 1, priority="GẤP")]):
        shop.order(bad, expect=422)
    shop.order([{"sku": "MIU66", "color": "Đen", "size": "XS", "qty": 1}], expect=422)
    shop.order([line(sku, 1)], supplier=" ", expect=422)
    shop.order([line(sku, 1)], expect=422, requested_by="")


def test_codes_stay_reserved_after_rename_and_soft_delete(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 5)], code="LSX-A")
    edited = ok(client.put(f"{P}/orders/{o['id']}", headers=auth,
                           json={"version": o["version"], "reason": "đổi mã lệnh", "order": body_of(o, code="LSX-B")}))
    assert edited["code"] == "LSX-B"
    shop.order([line(sku, 1)], code="lsx-a", expect=409)
    ok(client.post(f"{P}/orders/{o['id']}/delete", headers=auth, json={"version": edited["version"], "reason": "hủy chứng từ"}))
    shop.order([line(sku, 1)], code="LSX-B", expect=409)


def test_edit_any_status_with_reason_revision_and_received_line_locks(client, auth, shop):
    skus = shop.skus()
    a, b, c = skus[("Trắng", "S")], skus[("Trắng", "M")], skus[("Xám tiêu", "S")]
    approve_standard(client, auth, "MIU66", ["Xám tiêu"], ["S", "M"])
    o = shop.order([line(a, 100), line(b, 50)], expect=201)
    first = next(x for x in o["lines"] if x["variant_id"] == a["id"])
    shop.receive(o, [(first["id"], 40)])
    o = shop.get(o["id"])
    url = f"{P}/orders/{o['id']}"
    edit = lambda body, version=o["version"], reason="chỉnh lệnh", reopen=False: client.put(  # noqa: E731
        url, headers=auth, json={"version": version, "reason": reason, "reopen": reopen, "order": body})
    ok(edit(body_of(o), reason="ab"), 422)
    ok(edit(body_of(o), version=1), 409)
    base = body_of(o)
    by_variant = {x["variant_id"]: x for x in base["lines"]}
    ok(edit({**base, "lines": [by_variant[b["id"]]]}), 409)  # cannot drop a received line
    ok(edit({**base, "lines": [{**by_variant[a["id"]], "qty": 39}, by_variant[b["id"]]]}), 409)  # below received
    ok(edit({**base, "lines": [{**by_variant[a["id"]], "variant_id": c["id"]}, by_variant[b["id"]]]}), 409)  # SKU locked
    new_lines = [{**by_variant[a["id"]], "qty": 40}, {**by_variant[b["id"]], "variant_id": c["id"], "qty": 7},
                 {"variant_id": b["id"], "qty": 3}]
    after = ok(edit({**base, "lines": new_lines, "status": "Tạm dừng", "notes": "đổi"}))
    got = {x["variant_id"]: x for x in after["lines"]}
    assert (got[a["id"]]["qty"], got[a["id"]]["received"], got[c["id"]]["qty"], got[b["id"]]["qty"]) == (40, 40, 7, 3)
    assert got[c["id"]]["id"] == by_variant[b["id"]]["id"] and got[a["id"]]["id"] == first["id"]
    revision = after["revisions"][0]
    assert revision["action"] == "edit" and revision["reason"] == "chỉnh lệnh" and revision["actor"] == "Owner"
    assert revision["before"]["status"] == "Đang sản xuất" and revision["after"]["status"] == "Tạm dừng"
    assert {x["qty"] for x in revision["before"]["lines"]} == {100, 50}


def test_over_delivered_line_keeps_its_original_quantity_floor(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 10)])
    shop.receive(o, [(o["lines"][0]["id"], 25)])
    o = shop.get(o["id"])
    send = lambda qty: client.put(f"{P}/orders/{o['id']}", headers=auth, json={  # noqa: E731
        "version": o["version"], "reason": "sửa ưu tiên",
        "order": body_of(o, lines=[{"id": o["lines"][0]["id"], "variant_id": sku["id"], "qty": qty, "priority": "ƯU TIÊN"}])})
    ok(send(9), 409)
    assert ok(send(10))["lines"][0]["priority"] == "ƯU TIÊN"


def test_cancel_reopen_soft_delete_restore(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 100)])
    lid = o["lines"][0]["id"]
    shop.receive(o, [(lid, 30)])
    shift = o["version"] - 1  # confirmation added one version
    act = lambda name, version, status=200, reason="xưởng chốt không giao": ok(  # noqa: E731
        client.post(f"{P}/orders/{o['id']}/{name}", headers=auth, json={"version": version + shift, "reason": reason}), status)
    act("reopen", 2, 409)
    act("cancel", 2, 422, reason="x")
    cancelled = act("cancel", 2)  # allowed even though part was received
    assert cancelled["totals"]["pending"] == 0 and cancelled["totals"]["delivery_status"] == "Đã hủy phần còn lại"
    act("cancel", 3, 409)
    shop.receive(cancelled, [(lid, 1)], status=409)
    change = body_of(cancelled, lines=[{"id": lid, "variant_id": sku["id"], "qty": 120}])
    ok(client.put(f"{P}/orders/{o['id']}", headers=auth, json={"version": 3 + shift, "reason": "thêm số", "order": change}), 409)
    reopened = ok(client.put(f"{P}/orders/{o['id']}", headers=auth,
                             json={"version": 3 + shift, "reason": "mở lại và thêm số", "reopen": True, "order": change}))
    assert (reopened["cancelled"], reopened["totals"]["pending"]) == (False, 90)
    deleted = act("delete", 4)  # soft delete is allowed with receipts
    assert deleted["pending_at_deletion"] == 90 and deleted["deleted_by"] == "Owner" and len(deleted["receipts"]) == 1
    assert ok(client.get(f"{P}/orders", headers=auth)) == []
    assert [x["id"] for x in ok(client.get(f"{P}/orders?deleted=true", headers=auth))] == [o["id"]]
    shop.receive(deleted, [(lid, 1)], status=409)
    act("cancel", 5, 409)
    restored = act("restore", 5)
    assert restored["deleted_at"] is None and restored["lines"][0]["received"] == 30
    assert [r["action"] for r in restored["revisions"]][:2] == ["restore", "delete"]


def test_bulk_status_is_all_or_nothing(client, auth, shop):
    sku = shop.skus()[("Trắng", "S")]
    a, b, done = shop.order([line(sku, 5)]), shop.order([line(sku, 5)], status="Nháp"), shop.order([line(sku, 2)])
    same = shop.order([line(sku, 3)], status="Tạm dừng")
    shop.receive(done, [(done["lines"][0]["id"], 2)])
    done = shop.get(done["id"])
    send = lambda targets, status="Tạm dừng": client.post(f"{P}/orders/bulk-status", headers=auth, json={  # noqa: E731
        "orders": [{"id": o["id"], "version": v} for o, v in targets], "status": status, "reason": "xưởng nghỉ lễ"})
    ok(send([(a, a["version"]), (same, 99)]), 409)
    ok(send([(a, a["version"]), (done, done["version"])]), 409)  # fully delivered orders cannot be moved
    ok(send([(a, a["version"]), (b, b["version"])]), 409)  # an unconfirmed draft cannot skip the production gate
    assert shop.get(a["id"])["status"] == "Đang sản xuất"  # nothing was written
    assert shop.get(b["id"])["status"] == "Nháp"
    res = ok(send([(a, a["version"]), (same, same["version"])]))
    assert (res["changed"], res["unchanged"]) == (1, 1)
    assert shop.get(same["id"])["version"] == same["version"] and shop.get(a["id"])["revisions"][0]["batch_id"] == res["batch_id"]
    ok(send([(a, a["version"])]), 409)  # replaying the old payload conflicts instead of writing twice
    ok(send([(shop.get(a["id"]), shop.get(a["id"])["version"])], "Nháp"), 409)  # a confirmed order never goes back to draft


# ---------------------------------------------------------------- receipts

def test_over_receipt_progress_and_no_stock_effect(client, auth, shop, db_session):
    sku = shop.skus()[("Trắng", "S")]
    ok(client.put(f"{P}/variants/{sku['id']}", headers=auth, json={"version": 1, "stock": 12, "inbound": 1000}))
    o = shop.order([line(sku, 1000)], status="Nháp")  # a draft may receive: only deleted / cancelled orders are blocked
    lid = o["lines"][0]["id"]
    shop.receive(o, [(lid, 300)])
    shop.receive(shop.get(o["id"]), [(lid, 450)])
    o = shop.get(o["id"])
    assert (o["totals"]["received"], o["totals"]["pending"], o["totals"]["percent"]) == (750, 250, 75.0)
    shop.receive(o, [(lid, 400)])  # beyond the ordered quantity, no tolerance and no note required
    o = shop.get(o["id"])
    assert (o["totals"]["excess"], o["totals"]["delivery_status"], round(o["totals"]["percent"])) == (150, "Đã giao vượt", 115)
    shop.receive(o, [(lid, 5)])  # still possible after the order is complete
    after = shop.skus()[("Trắng", "S")]
    assert (after["stock"], after["inbound"]) == (12, 1000)  # receiving changes neither declared stock nor incoming
    with db_session() as s:
        assert s.scalars(select(StockMovement)).all() == []


def test_receipt_idempotency_version_validation_and_dates(client, auth, shop):
    skus = shop.skus()
    o = shop.order([line(skus[("Trắng", "S")], 10)])
    other = shop.order([line(skus[("Trắng", "M")], 10)])
    lid = o["lines"][0]["id"]
    first = shop.receive(o, [(lid, 4)], key="same-key-0001")
    replay = shop.receive(o, [(lid, 4)], key="same-key-0001", status=200)
    assert replay == first and shop.get(o["id"])["totals"]["received"] == 4
    shop.receive(o, [(lid, 5)], key="same-key-0001", status=409)  # same key, different content
    shop.receive(o, [(lid, 1)], status=409)  # stale version
    now = shop.get(o["id"])
    shop.receive(now, [(lid, 1)], key="short", status=422)
    shop.receive(now, [(other["lines"][0]["id"], 1)], status=409)
    shop.receive(now, [(lid, 0)], status=422)
    shop.receive(now, [(lid, 1), (lid, 2)], status=422)
    shop.receive(now, [], status=422)
    shop.receive(now, [(lid, 1)], day=(vn_today() + timedelta(days=1)).isoformat(), status=422)
    assert now["receipts"][0]["supplier"] == "Xưởng Phú Thọ" and now["receipts"][0]["lines"][0]["color"] == "Trắng"


def test_receipts_are_immutable_in_the_database_and_void_is_a_reversal(client, auth, shop, db_session):
    sku = shop.skus()[("Trắng", "S")]
    o = shop.order([line(sku, 10)])
    res = shop.receive(o, [(o["lines"][0]["id"], 6)])
    for statement in ("UPDATE prd_receipts SET note='x'", "DELETE FROM prd_receipt_lines", "UPDATE prd_order_revisions SET reason='x'"):
        with db_session() as s, pytest.raises(DBAPIError):
            s.execute(text(statement))
    url = f"{P}/receipts/{res['receipt_id']}/void"
    ok(client.post(url, headers=auth, json={"reason": "x"}), 422)
    voided = ok(client.post(url, headers=auth, json={"reason": "nhập nhầm lệnh"}))
    assert voided["void"]["reason"] == "nhập nhầm lệnh" and voided["total"] == 6
    ok(client.post(url, headers=auth, json={"reason": "nhập nhầm lệnh"}), 409)
    now = shop.get(o["id"])
    assert now["totals"]["received"] == 0 and now["revisions"][0]["action"] == "receipt_void"
    with db_session() as s:
        assert len(s.scalars(select(Receipt)).all()) == 1 and len(s.scalars(select(OrderRevision)).all()) == 4  # + confirm
    # once the receipt is reversed the wrong line can be corrected, but its SKU identity stays part of history
    other = shop.skus()[("Trắng", "M")]
    ok(client.put(f"{P}/orders/{o['id']}", headers=auth, json={"version": now["version"], "reason": "sửa SKU nhầm",
                                                               "order": body_of(now, lines=[line(other, 10)])}))
    ok(client.delete(f"{P}/variants/{sku['id']}?version=1", headers=auth), 409)


# ---------------------------------------------------------------- reconcile incoming

def test_inbound_reconcile_preview_then_confirm(client, auth, shop, db_session):
    skus = shop.skus()
    sku, idle = skus[("Trắng", "S")], skus[("Trắng", "M")]
    ok(client.put(f"{P}/variants/{sku['id']}", headers=auth,
                  json={"version": 1, "health": "Tăng trưởng", "day1": 40, "day2": 40, "stock": 30, "inbound": 999}))
    ok(client.put(f"{P}/variants/{idle['id']}", headers=auth, json={"version": 1, "inbound": 5}))
    soon = (vn_today() + timedelta(days=2)).isoformat()  # waiting goods only count with an ETA inside the cover window
    a = shop.order([line(sku, 100)], delivery=soon)
    late = shop.order([line(sku, 50)], status="Đã gửi xưởng")
    assert shop.skus()[("Trắng", "S")]["forecast"]["need"] == 40 * 5 - 30 - 100  # the second order has no date yet
    ok(client.put(f"{P}/orders/{late['id']}", headers=auth, json={"version": late["version"], "reason": "xưởng hẹn ngày giao",
                                                                  "order": body_of(late, delivery=soon)}))
    shop.order([line(sku, 7)], status="Nháp")
    shop.order([line(sku, 11)], status="Tạm dừng")
    gone = shop.order([line(sku, 13)])
    ok(client.post(f"{P}/orders/{gone['id']}/cancel", headers=auth, json={"version": gone["version"], "reason": "bỏ lệnh"}))
    shop.receive(a, [(a["lines"][0]["id"], 30)])
    request = lambda **kw: ok(client.post(f"{P}/inbound/preview", headers=auth, json={"ids": [sku["id"], idle["id"]], **kw}))  # noqa: E731
    preview = request()
    rows = {r["id"]: r for r in preview["rows"]}
    assert (rows[sku["id"]]["previous"], rows[sku["id"]]["inbound"], rows[idle["id"]]["inbound"]) == (999, 120, 0)
    assert sorted(x["reason"] for x in preview["ignored"]) == ["Nháp", "Tạm dừng", "Đã hủy phần còn lại"]
    assert {r["id"]: r["inbound"] for r in request(include_drafts=True, include_paused=True)["rows"]}[sku["id"]] == 138
    assert shop.skus()[("Trắng", "S")]["inbound"] == 999  # a preview writes nothing
    confirm = f"{P}/inbound/{preview['id']}/confirm"
    assert ok(client.post(confirm, headers=auth))["count"] == 2
    assert ok(client.post(confirm, headers=auth))["replayed"] is True
    after = shop.skus()
    assert (after[("Trắng", "S")]["inbound"], after[("Trắng", "M")]["inbound"]) == (120, 0)  # replaced, not added
    assert after[("Trắng", "S")]["forecast"]["need"] == 50  # 40 x 5 - 30 - 120
    # a receipt after the preview makes it stale
    stale = request()
    shop.receive(shop.get(a["id"]), [(a["lines"][0]["id"], 1)])
    ok(client.post(f"{P}/inbound/{stale['id']}/confirm", headers=auth), 409)
    old = request()
    with db_session() as s:
        s.execute(text("UPDATE prd_previews SET created_at = now() - interval '16 minutes' WHERE id = :i"), {"i": old["id"]})
        s.commit()
        assert s.get(Preview, uuid.UUID(old["id"])) is not None
    ok(client.post(f"{P}/inbound/{old['id']}/confirm", headers=auth), 409)
