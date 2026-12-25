"""Master Data + Orders modules: role matrix, uniqueness, cost linkage, unified order sync, wholesale/internal flow."""
import pytest

from tests.test_api import MIU25, MIU68, do_import, tiktok_file, xlsx


def add_user(client, auth, email, role):
    r = client.post("/api/auth/register", json={"email": email, "password": "another-pass-1"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": auth["X-Workspace-Id"]}
    assert client.post(f"/api/auth/workspaces/{auth['X-Workspace-Id']}/members", headers=auth, json={"email": email, "role": role}).status_code == 201
    return h, r.json()["me"]["id"]


def product(code="MIU25", **kw):
    return {"code": code, "name": "Bộ MIU25", "category": "Bộ", "skus": [{"sku_code": f"{code}-SET", "variation": "Set bộ", "list_price": 200000}], **kw}


# ------------------------------------------------------------------ permissions

def test_role_matrix(client, auth):
    viewer, _ = add_user(client, auth, "viewer@example.com", "viewer")
    acct, _ = add_user(client, auth, "acct@example.com", "accountant")
    mgr, _ = add_user(client, auth, "mgr@example.com", "manager")
    assert client.get("/api/master/products", headers=viewer).status_code == 200            # any member reads master data
    assert client.post("/api/master/products", headers=viewer, json=product()).status_code == 403
    assert client.post("/api/master/products", headers=acct, json=product()).status_code == 403
    assert client.post("/api/master/products", headers=mgr, json=product()).status_code == 201
    rng = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    assert client.get("/api/orders", params=rng, headers=viewer).status_code == 403          # no customer data for viewers
    assert client.get("/api/orders", params=rng, headers=acct).status_code == 200
    assert client.get("/api/pnl/overview", params=rng, headers=mgr).status_code == 403       # finance stays Owner/Admin only
    me = next(w for w in client.get("/api/auth/me", headers=mgr).json()["workspaces"] if w["id"] == auth["X-Workspace-Id"])
    assert {k: me["can"][k] for k in ("finance", "master_write", "orders_read", "orders_write")} == {
        "finance": False, "master_write": True, "orders_read": True, "orders_write": True}
    assert me["can"]["modules"]["wms"] == {"read": True, "write": True}
    assert me["can"]["modules"]["finance"] == {"read": False, "write": False}


def test_member_management_rules(client, auth):
    _, uid = add_user(client, auth, "mgr@example.com", "manager")
    owner_id = client.get("/api/auth/me", headers=auth).json()["id"]
    assert client.put(f"/api/master/members/{owner_id}", headers=auth, json={"role": "admin"}).status_code == 409   # last owner
    assert client.put(f"/api/master/members/{uid}", headers=auth, json={"role": "accountant"}).status_code == 200
    assert client.delete(f"/api/master/members/{owner_id}", headers=auth).status_code == 409
    assert client.delete(f"/api/master/members/{uid}", headers=auth).status_code == 204
    mgr, _ = add_user(client, auth, "m2@example.com", "manager")
    assert client.put(f"/api/master/members/{uid}", headers=mgr, json={"role": "admin"}).status_code == 403


# ------------------------------------------------------------------ master data

def test_product_crud_unique_codes_and_cost_status(client, auth):
    r = client.post("/api/master/products", headers=auth, json=product("miu25"))
    assert r.status_code == 201 and r.json()["code"] == "MIU25" and r.json()["cost_status"] == "none"
    assert client.post("/api/master/products", headers=auth, json=product("MIU25")).status_code == 409
    other = {"code": "MIU68", "name": "Áo", "skus": [{"sku_code": "MIU25-SET"}]}          # SKU code owned by another product
    assert client.post("/api/master/products", headers=auth, json=other).status_code == 409
    client.put("/api/costs/structures", headers=auth, json={"parent_code": "MIU25", "structure": MIU25})
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    client.post("/api/master/products", headers=auth, json={"code": "MIU88", "name": "Áo 88"})
    got = {p["code"]: p["cost_status"] for p in client.get("/api/master/products", headers=auth).json()}
    assert got == {"MIU25": "structure", "MIU88": "unit"}
    assert client.post("/api/master/products", headers=auth, json={"code": "bad code!", "name": "x"}).status_code == 422
    pid = client.get("/api/master/products", headers=auth, params={"q": "88"}).json()[0]["id"]
    assert client.delete(f"/api/master/products/{pid}", headers=auth).status_code == 204


def test_partner_types_and_delete_guard(client, auth):
    c = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH01", "name": "Cửa hàng An", "phone": "0909000111"})
    assert c.status_code == 201
    assert client.post("/api/master/partners", headers=auth, json={"type": "koc", "code": "KH01", "name": "Dup"}).status_code == 409
    assert client.post("/api/master/partners", headers=auth, json={"type": "alien", "code": "X1", "name": "x"}).status_code == 422
    wh = client.post("/api/master/warehouses", headers=auth, json={"code": "HN", "name": "Kho Hà Nội", "locations": [{"code": "A1"}, {"code": "A2"}]}).json()
    assert [x["code"] for x in wh["locations"]] == ["A1", "A2"]
    assert client.post("/api/master/warehouses", headers=auth, json={"code": "X", "name": "x", "locations": [{"code": "A"}, {"code": "a"}]}).status_code == 422
    body = {"order_type": "wholesale", "date": "2026-11-20", "partner_id": c.json()["id"], "warehouse_id": wh["id"],
            "lines": [{"product_code": "MIU88", "quantity": 10, "unit_price": 100000}]}
    assert client.post("/api/orders/sales", headers=auth, json=body).status_code == 201
    assert client.delete(f"/api/master/partners/{c.json()['id']}", headers=auth).status_code == 409
    assert client.delete(f"/api/master/warehouses/{wh['id']}", headers=auth).status_code == 409
    assert client.post("/api/master/shops", headers=auth, json={"channel": "tiktok", "code": "TT1", "name": "Shop TikTok"}).status_code == 201


# ------------------------------------------------------------------ orders

def test_unified_orders_sync_from_imports_and_unmapped_codes(client, auth):
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    _, commit = do_import(client, auth, tiktok_file())
    assert commit().status_code == 200
    rng = {"date_from": "2026-10-01", "date_to": "2026-10-31"}
    lst = client.get("/api/orders", params={**rng, "channel": "tiktok"}, headers=auth).json()
    assert lst["total"] == 2 and lst["total_revenue"] == 150000
    assert {i["number"] for i in lst["items"]} == {"9001", "9002"} and lst["items"][0]["status"] == "completed"
    s = client.get("/api/orders/summary", params=rng, headers=auth).json()
    tt = next(c for c in s["channels"] if c["channel"] == "tiktok")
    assert tt["orders"] == 2 and tt["synced_by"] == "import" and tt["last_import_at"]
    assert [u["code"] for u in s["unmapped_codes"]] == ["MIU88"]           # not in Master Data yet
    created = client.post("/api/master/products/from-codes", headers=auth, json={"codes": ["MIU88", "MIU88", "bad code"]}).json()
    assert created["created"] == ["MIU88"]
    assert client.get("/api/orders/summary", params=rng, headers=auth).json()["unmapped_codes"] == []
    d = client.get("/api/orders/detail/tiktok/9001", headers=auth).json()
    assert d["source"] == "imported" and len(d["rows"]) == 1
    assert client.get("/api/orders/detail/tiktok/nope", headers=auth).status_code == 404


def test_unified_list_includes_retail_and_filters(client, auth):
    client.put("/api/costs/structures", headers=auth, json={"parent_code": "MIU25", "structure": MIU25})
    client.post("/api/retail/orders", headers=auth, json={
        "date": "2026-11-20", "status": "completed", "customer_name": "Lan", "lines": [{"product_code": "MIU25", "variation": "Set bộ", "quantity": 1, "unit_price": 200000}]})
    rng = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    lst = client.get("/api/orders", params=rng, headers=auth).json()
    assert lst["total"] == 1 and lst["items"][0]["channel"] == "retail" and lst["items"][0]["revenue"] == 200000
    assert client.get("/api/orders", params={**rng, "q": "lan"}, headers=auth).json()["total"] == 1
    assert client.get("/api/orders", params={**rng, "status": "cancelled"}, headers=auth).json()["total"] == 0
    assert client.get("/api/orders", params={"date_from": "2026-12-05", "date_to": "2026-12-01"}, headers=auth).status_code == 422


def test_wholesale_lifecycle(client, auth):
    for code, st in (("MIU25", MIU25), ("MIU68", MIU68)):
        client.put("/api/costs/structures", headers=auth, json={"parent_code": code, "structure": st})
    partner = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH02", "name": "Đại lý Bình"}).json()
    body = {"order_type": "wholesale", "date": "2026-11-20", "partner_id": partner["id"],
            "lines": [{"product_code": "MIU25", "variation": "Set bộ", "quantity": 10, "unit_price": 180000, "discount_type": "percent", "discount_value": 5}],
            "shipping_charged": 30000, "paid_amount": 500000}
    o = client.post("/api/orders/sales", headers=auth, json=body).json()
    assert o["status"] == "draft" and o["number"].startswith("SI-20261120-") and o["partner_name"] == "Đại lý Bình"
    assert o["amounts"]["revenue"] == 10 * 180000 - 90000 + 30000 and o["amounts"]["cogs"] == 1_150_000
    assert o["lines"][0]["unit_cost"] == 115000
    # edit with stale version -> conflict
    ok = client.put(f"/api/orders/sales/{o['id']}", headers=auth, json={**body, "version": o["version"]})
    assert ok.status_code == 200
    assert client.put(f"/api/orders/sales/{o['id']}", headers=auth, json={**body, "version": o["version"]}).status_code == 409
    v = ok.json()["version"]
    # cannot jump draft -> completed
    assert client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "completed", "version": v}).status_code == 409
    c = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "confirmed", "version": v}).json()
    done = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "completed", "version": c["version"]}).json()
    assert done["status"] == "completed"
    assert client.put(f"/api/orders/sales/{o['id']}", headers=auth, json={**body, "version": done["version"]}).status_code == 409   # locked
    assert client.delete(f"/api/orders/sales/{o['id']}", headers=auth).status_code == 409
    cancelled = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "cancelled", "version": done["version"]}).json()
    assert cancelled["status"] == "cancelled"
    s = client.get("/api/orders/summary", params={"date_from": "2026-11-01", "date_to": "2026-11-30"}, headers=auth).json()
    assert next(c for c in s["channels"] if c["channel"] == "wholesale")["revenue"] == 0     # cancelled is not revenue


def test_wholesale_completion_requires_known_cost_and_internal_needs_purpose(client, auth):
    body = {"order_type": "wholesale", "date": "2026-11-20", "customer_name": "Khách lẻ tẻ",
            "lines": [{"product_code": "NOCOST", "quantity": 1, "unit_price": 1000}]}
    o = client.post("/api/orders/sales", headers=auth, json=body).json()            # draft is fine without cost
    c = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "confirmed", "version": o["version"]}).json()
    r = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": "completed", "version": c["version"]})
    assert r.status_code == 422 and "giá vốn" in str(r.json()["detail"])
    assert client.post("/api/orders/sales", headers=auth, json={"order_type": "wholesale", "date": "2026-11-20",
                                                               "lines": [{"product_code": "X", "quantity": 1, "unit_price": 1}]}).status_code == 422   # no customer
    internal = {"order_type": "internal", "date": "2026-11-20", "lines": [{"product_code": "MIU88", "quantity": 2, "unit_price": 0, "unit_cost": 30000, "cost_mode": "manual", "cost_note": "mẫu"}]}
    assert client.post("/api/orders/sales", headers=auth, json=internal).status_code == 422                     # purpose missing
    ok = client.post("/api/orders/sales", headers=auth, json={**internal, "purpose": "Gửi KOC"})
    assert ok.status_code == 201 and ok.json()["amounts"]["revenue"] == 0 and ok.json()["amounts"]["cogs"] == 60000
    assert ok.json()["number"].startswith("NB-")


def test_sales_orders_tenant_isolation(client, auth):
    body = {"order_type": "internal", "date": "2026-11-20", "purpose": "mẫu", "lines": [{"product_code": "A", "quantity": 1, "unit_price": 0}]}
    oid = client.post("/api/orders/sales", headers=auth, json=body).json()["id"]
    r = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1", "workspace_name": "Other"})
    other = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    assert client.get(f"/api/orders/sales/{oid}", headers=other).status_code == 404
    assert client.get("/api/orders/sales", headers=other).json() == []


def test_editing_product_and_warehouse_with_unchanged_codes(client, auth):
    p = client.post("/api/master/products", headers=auth, json=product()).json()
    again = client.put(f"/api/master/products/{p['id']}", headers=auth, json={**product(), "name": "Đổi tên"})
    assert again.status_code == 200 and again.json()["skus"][0]["sku_code"] == "MIU25-SET"
    w = client.post("/api/master/warehouses", headers=auth, json={"code": "HN", "name": "Kho", "locations": [{"code": "A1"}]}).json()
    ok = client.put(f"/api/master/warehouses/{w['id']}", headers=auth, json={"code": "HN", "name": "Kho 2", "locations": [{"code": "A1"}, {"code": "A2"}]})
    assert ok.status_code == 200 and len(ok.json()["locations"]) == 2


def test_admin_cannot_grant_or_change_owner(client, auth):
    admin, _ = add_user(client, auth, "adm@example.com", "admin")
    other = client.post("/api/auth/register", json={"email": "x@example.com", "password": "another-pass-1"})
    assert other.status_code == 201
    ws = auth["X-Workspace-Id"]
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=admin, json={"email": "x@example.com", "role": "owner"}).status_code == 403
    owner_email = "owner@example.com"
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=admin, json={"email": owner_email, "role": "viewer"}).status_code == 403
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=auth, json={"email": owner_email, "role": "viewer"}).status_code == 409  # last owner


def test_dashboard_counts_match_the_filtered_list(client, auth):
    """Every number on the overview dashboard must equal the list it opens."""
    def sales(day, *moves):
        o = client.post("/api/orders/sales", headers=auth, json={
            "order_type": "wholesale", "date": day, "customer_name": "Đại lý A",
            "lines": [{"product_code": "MIU25", "quantity": 1, "unit_price": 100000}]}).json()
        for status in moves:
            o = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": status, "version": o["version"]}).json()
        return o

    sales("2026-11-03")                              # draft  -> pending
    sales("2026-11-03", "confirmed")                 # confirmed -> pending
    sales("2026-11-04", "cancelled")                 # closed
    rng = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    s = client.get("/api/orders/summary", params=rng, headers=auth).json()
    groups = {"done": "completed", "pending": "draft,confirmed,processing", "closed": "cancelled,returned"}
    for group, statuses in groups.items():
        listed = client.get("/api/orders", params={**rng, "status": statuses}, headers=auth).json()["total"]
        assert sum(d[group] for d in s["daily"]) == listed, group
    assert sum(d["pending"] for d in s["daily"]) == 2 and sum(d["closed"] for d in s["daily"]) == 1
    assert sum(d["done"] + d["pending"] + d["closed"] for d in s["daily"]) == s["total_orders"]
    assert sum(d["revenue"] for d in s["daily"]) == s["total_revenue"]
    counted = client.get("/api/orders", params={**rng, "status": "completed,confirmed,processing"}, headers=auth).json()
    assert counted["total_revenue"] == s["total_revenue"]
    day = client.get("/api/orders", params={"date_from": "2026-11-03", "date_to": "2026-11-03"}, headers=auth).json()
    assert day["total"] == sum(d["done"] + d["pending"] + d["closed"] for d in s["daily"] if d["date"] == "2026-11-03")


def test_retail_detail_hides_cost_and_contact_without_finance_access(client, auth):
    client.put("/api/costs/structures", headers=auth, json={"parent_code": "MIU25", "structure": MIU25})
    client.post("/api/retail/orders", headers=auth, json={
        "date": "2026-11-20", "status": "completed", "customer_name": "Lan", "phone": "0900000000", "address": "12 Thử Nghiệm",
        "lines": [{"product_code": "MIU25", "variation": "Set bộ", "quantity": 1, "unit_price": 200000}]})
    ref = client.get("/api/orders", params={"date_from": "2026-11-01", "date_to": "2026-11-30"}, headers=auth).json()["items"][0]["ref"]

    full = client.get(f"/api/orders/detail/retail/{ref}", headers=auth).json()["order"]
    assert full["phone"] == "0900000000" and full["lines"][0]["unit_cost"] and full["amounts"]["profit"] is not None

    for role in ("manager", "accountant"):
        h, _ = add_user(client, auth, f"{role}@x.vn", role)
        seen = client.get(f"/api/orders/detail/retail/{ref}", headers=h).json()["order"]
        assert seen["finance_hidden"] and seen["customer_name"] == "Lan" and seen["amounts"]["revenue"] == 200000
        assert (seen["phone"], seen["address"]) == ("", "")
        assert seen["lines"][0]["unit_cost"] is None and seen["amounts"]["lines"][0]["cogs"] is None
        assert all(seen["amounts"][k] is None for k in ("cogs", "profit", "profit_before_allocation", "direct_other"))


def test_personal_production_rights_end_with_the_role(client, auth):
    h, uid = add_user(client, auth, "wh@x.vn", "warehouse")

    def me():
        return next(x for x in client.get("/api/production/permissions", headers=auth).json()["members"] if x["user_id"] == uid)

    def grant(capabilities):
        r = client.put(f"/api/production/permissions/{uid}", headers=auth,
                       json={"version": me()["version"], "capabilities": capabilities, "reason": "thử quyền"})
        assert r.status_code == 200, r.text

    def role(value):
        assert client.put(f"/api/master/members/{uid}", headers=auth, json={"role": value}).status_code == 200

    grant(["receive", "qc_approve"])
    role("warehouse")  # saving the same role keeps the personal list
    assert me()["custom"] and me()["capabilities"] == ["receive", "qc_approve"]
    role("viewer")
    assert not me()["custom"] and me()["capabilities"] == []

    role("warehouse")
    grant(["qc_approve"])
    grant(None)  # back to default: follows the role again, the version keeps counting
    assert not me()["custom"] and me()["capabilities"] == ["receive", "defect_handle"] and me()["version"] == 2

    grant(["order_approve"])
    ws = auth["X-Workspace-Id"]
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=auth, json={"email": "wh@x.vn", "role": "accountant"}).status_code == 201
    assert not me()["custom"] and me()["capabilities"] == []

    role("warehouse")
    grant(["order_approve"])
    assert client.delete(f"/api/master/members/{uid}", headers=auth).status_code == 204
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=auth, json={"email": "wh@x.vn", "role": "warehouse"}).status_code == 201
    assert not me()["custom"] and me()["capabilities"] == ["receive", "defect_handle"]
