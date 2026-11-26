"""API tests (real PostgreSQL) of the sample lifecycle, its linked internal order, legacy links and the SKU families."""
import uuid

from app import models_marketing as mk
from app.services import inventory
from tests.test_marketing import M, booking_now, other_tenant, setup
from tests.test_marketing_reference import mk_koc, mk_sample


def orders(client, h):
    return client.get("/api/orders/sales", headers=h, params={"order_type": "internal"}).json()


def set_status(client, h, s, to, code=200, **kw):
    r = client.post(f"{M}/samples/{s['id']}/status", headers=h, json={"status": to, "version": s["version"], **kw})
    assert r.status_code == code, r.text
    return r.json()


def test_sample_needs_no_booking_and_validates(client, auth):
    k, other = mk_koc(client, auth, "s.koc"), mk_koc(client, auth, "s.other")
    s = mk_sample(client, auth, k, ship_cost=20_000, packing_cost=3_000, other_cost=1_000, carrier="SPX", tracking="VN123")
    assert s["code"].startswith("SM-20261105-") and s["status"] == "Chờ duyệt" and s["booking_id"] is None and s["order"] is None
    assert (s["units"], s["goods_cost"], s["total_cost"], s["source_type"], s["origin"]) == (2, 80_000, 104_000, "ORGANIC", "manual")
    mk_sample(client, auth, k, code=422, items=[])
    mk_sample(client, auth, k, code=422, items=[{"product_code": "A", "qty": 0}])
    mk_sample(client, auth, k, code=422, items=[{"qty": 1}])
    mk_sample(client, auth, k, code=422, items=[{"product_code": "A", "qty": 1, "unit_cost": -1}])
    mk_sample(client, auth, k, code=422, ship_cost=-1)
    mk_sample(client, auth, k, code=422, status="Mới")
    mk_sample(client, auth, k, code=422, ship_date="2026-11-01")
    mk_sample(client, auth, k, code=422, warehouse_id=999999)
    b = client.post(f"{M}/bookings", headers=auth, json={"koc_partner_id": other["id"], "status": "confirmed"}).json()
    mk_sample(client, auth, k, code=422, booking_id=b["id"])                                  # booking of another KOC
    mk_sample(client, auth, other, code=422, booking_id=b["id"], source_type="AGENCY")         # source must match the booking
    assert mk_sample(client, auth, other, booking_id=b["id"])["source_type"] == "SHOP"


def test_sample_statuses_are_free_and_versioned(client, auth):
    k = mk_koc(client, auth, "free.koc")
    s = mk_sample(client, auth, k)
    for to in ("Đã giao thành công", "Chờ duyệt", "Hoàn hàng", "Đang vận chuyển", "Đã hủy", "Đã duyệt"):
        s = set_status(client, auth, s, to)
        assert s["status"] == to and s["warnings"] == []
    set_status(client, auth, s, "Sai", code=422)
    set_status(client, auth, {**s, "version": 1}, "Đã duyệt", code=409)
    s = set_status(client, auth, s, "Đã xuất kho", ship_date="2026-11-06", tracking="SPX1")
    assert s["ship_date"] == "2026-11-06" and s["tracking"] == "SPX1"


def test_linked_internal_order_follows_status_and_is_the_only_stock_path(client, auth, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    k = mk_koc(client, auth, "stock.koc")

    def sold():
        with db_session() as db:
            return inventory.units_sold(db, ws, "2026-11-01", "2026-11-30").get("MIU88", 0)

    s = mk_sample(client, auth, k, create_order=True, ship_cost=25_000)
    o = s["order"]
    assert s["origin"] == "created" and o["number"].startswith("NB-20261105-") and o["status"] == "draft" and s["code"] in o["purpose"]
    full = orders(client, auth)[0]
    assert full["partner_id"] == k["id"] and full["lines"][0]["unit_cost"] == 40_000 and full["lines"][0]["unit_price"] == 0
    assert full["shipping_cost"] == 0 and sold() == 0                                         # costs are not copied; a draft takes no stock
    s = set_status(client, auth, s, "Đang vận chuyển")
    assert s["order"]["status"] == "confirmed" and s["warnings"] == [] and sold() == 2
    s = set_status(client, auth, s, "Chờ lấy hàng")
    assert s["order"]["status"] == "draft" and sold() == 0
    s = set_status(client, auth, s, "Đã giao thành công")
    assert s["order"]["status"] == "completed" and sold() == 2
    s = set_status(client, auth, s, "Giao thất bại")
    assert s["order"]["status"] == "completed" and "nhập lại kho" in s["warnings"][0]
    s = set_status(client, auth, s, "Đang đóng gói")
    assert s["status"] == "Đang đóng gói" and s["order"]["status"] == "completed" and s["warnings"]    # Orders cannot go back
    assert client.delete(f"{M}/samples/{s['id']}", headers=auth).status_code == 409                    # goods already left
    s = set_status(client, auth, s, "Đã hủy")
    assert s["order"]["status"] == "cancelled" and sold() == 0
    s = set_status(client, auth, s, "Đã duyệt")
    assert s["order"]["status"] == "cancelled" and "tạo đơn nội bộ mới" in s["warnings"][0]
    body = {**s, "create_order": True, "items": [{**s["items"][0], "qty": 3}]}
    r = client.put(f"{M}/samples/{s['id']}", headers=auth, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["order"]["status"] == "draft" and r.json()["order"]["qty"] == 3 and len(orders(client, auth)) == 2


def test_editing_lines_updates_the_created_order_and_missing_cost_blocks_completion(client, auth):
    k = mk_koc(client, auth, "edit.koc")
    s = mk_sample(client, auth, k, create_order=True, items=[{"product_code": "NOCOST", "qty": 1}])
    assert s["missing_cost"] and s["order"]["missing_cost"]
    s = set_status(client, auth, s, "Đã giao thành công")
    assert s["order"]["status"] == "confirmed" and "giá vốn" in s["warnings"][0]
    body = {**s, "items": [{"product_code": "NOCOST", "qty": 4, "unit_cost": 15_000}]}
    r = client.put(f"{M}/samples/{s['id']}", headers=auth, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["order"]["qty"] == 4 and r.json()["order"]["cogs"] == 60_000 and r.json()["items"][0]["cost_origin"] == "manual"
    assert client.put(f"{M}/samples/{s['id']}", headers=auth, json=body).status_code == 409


def test_archive_is_soft_and_cancels_a_draft_order(client, auth, db_session):
    k = mk_koc(client, auth, "arc.koc")
    s = mk_sample(client, auth, k, create_order=True)
    assert client.delete(f"{M}/samples/{s['id']}", headers=auth).status_code == 204
    assert client.get(f"{M}/samples", headers=auth).json()["items"] == [] and orders(client, auth)[0]["status"] == "cancelled"
    assert client.get(f"{M}/sample-report", headers=auth).json()["total_samples"] == 0
    with db_session() as db:
        assert db.get(mk.Sample, uuid.UUID(s["id"])).archived_at is not None
    assert client.delete(f"/api/master/partners/{k['id']}", headers=auth).status_code == 409


def test_link_existing_internal_order_rules(client, auth):
    koc, camp, b = setup(client, auth)
    line = {"product_code": "MIU88", "quantity": 1, "unit_price": 0}
    new = lambda **kw: client.post("/api/orders/sales", headers=auth, json={"order_type": "internal", "date": "2026-11-03", "lines": [line], **kw}).json()  # noqa: E731
    koc_order, gift = new(purpose="Quà tặng KOC Mai", shipping_cost=30_000), new(purpose="Dùng nội bộ")
    whole = client.post("/api/orders/sales", headers=auth, json={"order_type": "wholesale", "date": "2026-11-03", "customer_name": "Cửa hàng KOC",
                                                                  "purpose": "KOC", "lines": [{**line, "unit_price": 100000}]}).json()
    assert [a["id"] for a in client.get(f"{M}/samples/available-orders", headers=auth).json()] == [koc_order["id"]]
    link = lambda oid, h=auth, **kw: client.post(f"{M}/samples/link-order", headers=h, json={"order_id": oid, **kw})  # noqa: E731
    assert link(gift["id"], booking_id=b["id"]).status_code == 422 and link(whole["id"], booking_id=b["id"]).status_code == 422
    assert link(str(uuid.uuid4())).status_code == 404 and link(koc_order["id"], h=other_tenant(client)).status_code == 404
    assert link(koc_order["id"]).status_code == 422                                             # which KOC?
    ok = link(koc_order["id"], booking_id=b["id"])
    assert ok.status_code == 201, ok.text
    s = ok.json()
    assert s["origin"] == "linked" and s["order"]["number"] == koc_order["number"] and s["ship_cost"] == 30_000 and s["koc_id"] == koc
    assert link(koc_order["id"], booking_id=b["id"]).status_code == 409
    assert client.get(f"{M}/samples/available-orders", headers=auth).json() == []
    detail = client.get(f"{M}/bookings/{b['id']}", headers=auth).json()
    assert len(detail["samples"]) == 1 and detail["booking"]["samples"] == 1
    assert client.get(f"{M}/samples", headers=auth, params={"campaign_id": camp["id"]}).json()["totals"]["samples"] == 1
    # releasing the link keeps the order, which can be linked again
    assert client.delete(f"{M}/samples/{s['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/orders/sales/{koc_order['id']}", headers=auth).json()["status"] == "draft"
    again = link(koc_order["id"], booking_id=b["id"]).json()
    # deleting the draft order in Orders keeps the sample record
    assert client.delete(f"/api/orders/sales/{koc_order['id']}", headers=auth).status_code == 204
    rows = client.get(f"{M}/samples", headers=auth).json()["items"]
    assert [r["id"] for r in rows] == [again["id"]] and rows[0]["order"] is None
    assert booking_now(client, auth, b["id"])["status"] == "confirmed"


def test_old_links_are_adopted_explicitly_without_deleting_them(client, auth, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    koc, camp, b = setup(client, auth)
    o = client.post("/api/orders/sales", headers=auth, json={"order_type": "internal", "date": "2026-11-03", "purpose": "Gửi mẫu KOC",
                                                              "partner_id": koc, "lines": [{"product_code": "MIU88", "quantity": 2, "unit_price": 0}]}).json()
    with db_session() as db:
        db.add(mk.SampleLink(workspace_id=ws, booking_id=uuid.UUID(b["id"]), order_id=uuid.UUID(o["id"])))
        db.commit()
    before = client.get(f"{M}/samples", headers=auth).json()
    assert before["legacy_pending"] == 1 and before["items"] == []
    assert client.delete(f"{M}/bookings/{b['id']}", headers=auth).status_code == 409
    assert client.post(f"{M}/samples/adopt-legacy", headers=auth).json() == {"adopted": 1, "skipped": []}
    after = client.get(f"{M}/samples", headers=auth).json()
    assert after["legacy_pending"] == 0 and after["items"][0]["origin"] == "adopted" and after["items"][0]["booking_id"] == b["id"]
    assert client.post(f"{M}/samples/adopt-legacy", headers=auth).json()["adopted"] == 0
    with db_session() as db:
        assert db.query(mk.SampleLink).count() == 1


# ------------------------------------------------------------------ SKU families
def family(client, h, variants, code="MIU37", name="Áo kiểm thử", expect=200, **kw):
    r = client.post(f"{M}/products/bulk-upsert", headers=h, json={"product_code": code, "name": name, "variants": variants, **kw})
    assert r.status_code == expect, r.text
    return r.json()


def variant(sku, color="Đen", size="M", cost=None, version=0, lifecycle="Mở bán"):
    return {"sku_code": sku, "color": color, "size": size, "unit_cost": cost, "version": version, "lifecycle": lifecycle}


def test_sku_family_matrix_cost_prefill_and_snapshot(client, auth):
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU37", "cost": 32_400})
    m = client.post(f"{M}/products/matrix", headers=auth, json={"product_code": "miu37", "colors": "Đen:DEN, Trắng", "sizes": "S M"}).json()["variants"]
    assert len(m) == 4
    assert client.post(f"{M}/products/matrix", headers=auth, json={"product_code": "x", "colors": "a", "sizes": "s"}).status_code == 422
    done = family(client, auth, [variant(v["sku_code"], v["color"], v["size"], 49_000 if v["sku_code"].endswith("DEN-M") else None) for v in m])
    assert done == {"product_code": "MIU37", "created": 4, "updated": 0}
    items = client.get(f"{M}/products", headers=auth).json()["items"]
    skus = {v["sku_code"]: v for v in items[0]["variants"]}
    assert skus["MIU37-DEN-M"]["unit_cost"] == 49_000 and skus["MIU37-DEN-M"]["cost_origin"] == "sku"           # per-SKU override
    assert skus["MIU37-DEN-S"]["unit_cost"] == 32_400 and skus["MIU37-DEN-S"]["cost_origin"] == "unit-cost"      # cost structure
    master = client.get("/api/master/products", headers=auth).json()[0]
    assert len(master["skus"]) == 4 and {s["variation"] for s in master["skus"]} >= {"Đen, M", "Trắng, S"}
    k = mk_koc(client, auth, "sku.koc")
    s = mk_sample(client, auth, k, items=[{"sku_code": "miu37-den-m", "qty": 1}, {"sku_code": "MIU37-DEN-S", "qty": 2}])
    assert [(i["product_code"], i["color"], i["size"], i["unit_cost"], i["cost_origin"]) for i in s["items"]] == [
        ("MIU37", "Đen", "M", 49_000, "sku"), ("MIU37", "Đen", "S", 32_400, "unit-cost")]
    # changing the catalogue does not rewrite the snapshot on an existing sample
    family(client, auth, [variant("MIU37-DEN-M", cost=60_000, version=1)])
    assert client.get(f"{M}/samples/{s['id']}", headers=auth).json()["items"][0]["unit_cost"] == 49_000
    # Master Data re-creates SKU rows on edit: the attributes survive because they are keyed by SKU code
    body = {k_: master[k_] for k_ in ("code", "name", "category", "unit", "status", "cost_parent_code", "note")}
    body["skus"] = [{x: sk[x] for x in ("sku_code", "variation", "list_price", "barcode", "status")} for sk in master["skus"]]
    assert client.put(f"/api/master/products/{master['id']}", headers=auth, json=body).status_code == 200
    again = {v["sku_code"]: v for v in client.get(f"{M}/products", headers=auth).json()["items"][0]["variants"]}
    assert again["MIU37-DEN-M"]["override_cost"] == 60_000 and again["MIU37-DEN-M"]["version"] == 2


def test_sku_family_rules_are_all_or_nothing(client, auth):
    family(client, auth, [variant("MIU1-DEN-M")], code="MIU1")
    family(client, auth, [variant("MIU2-DEN-M"), variant("MIU1-DEN-M", version=1)], code="MIU2", expect=422)     # SKU cannot move
    family(client, auth, [variant("MIU2-A"), variant("miu2-a")], code="MIU2", expect=422)
    family(client, auth, [variant("MIU2-B", color="")], code="MIU2", expect=422)
    family(client, auth, [variant("MIU2-B", cost=-1)], code="MIU2", expect=422)
    family(client, auth, [variant("MIU2-B", lifecycle="x")], code="MIU2", expect=422)
    family(client, auth, [], code="MIU2", expect=422)
    family(client, auth, [variant("MIU1-DEN-M", version=0)], code="MIU1", expect=409)
    assert [f["code"] for f in client.get(f"{M}/products", headers=auth).json()["items"]] == ["MIU1"]
    assert client.get(f"{M}/products", headers=other_tenant(client)).json()["items"] == []
    family(client, other_tenant_headers(client), [variant("MIU1-DEN-M")], code="MIU1")


def other_tenant_headers(client):
    r = client.post("/api/auth/register", json={"email": "third@example.com", "password": "correct-horse-1", "full_name": "Third"})
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
