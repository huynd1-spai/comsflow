"""Production module API: settings, forecast, order state machine, receipts + ledger, auto reorder, delivery history, roles, tenant isolation."""
import io
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models_inventory import StockMovement
from app.services import production_kpis

P = "/api/production"
TODAY = date.today()


def d(offset: int = 0) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


# ------------------------------------------------------------------ helpers

@pytest.fixture()
def world(client, auth):
    """A supplier, a second supplier, a warehouse and two master products."""
    s1 = client.post("/api/master/partners", headers=auth, json={"type": "supplier", "code": "NCC1", "name": "Xưởng Phú Thọ"}).json()
    s2 = client.post("/api/master/partners", headers=auth, json={"type": "supplier", "code": "NCC2", "name": "Xưởng Bình Dương"}).json()
    cust = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH1", "name": "Đại lý An"}).json()
    wh = client.post("/api/master/warehouses", headers=auth, json={"code": "HN", "name": "Kho Hà Nội"}).json()
    for code in ("MIU88", "MIU86"):
        assert client.post("/api/master/products", headers=auth, json={"code": code, "name": f"Áo {code}"}).status_code == 201
    return {"s1": s1["id"], "s2": s2["id"], "cust": cust["id"], "wh": wh["id"]}


def sell(client, auth, world, code, qty, days_ago=1):
    """Units sold through a confirmed wholesale order (counts in the shared units_sold ledger helper)."""
    body = {"order_type": "wholesale", "date": d(-days_ago), "partner_id": world["cust"], "warehouse_id": world["wh"],
            "lines": [{"product_code": code, "quantity": qty, "unit_price": 100000}]}
    o = client.post("/api/orders/sales", headers=auth, json=body)
    assert o.status_code == 201, o.text
    r = client.post(f"/api/orders/sales/{o.json()['id']}/status", headers=auth, json={"status": "confirmed", "version": o.json()["version"]})
    assert r.status_code == 200, r.text


def stock(client, auth, code, qty, wh=None):
    r = client.post("/api/inventory/adjust", headers=auth, json={"product_code": code, "qty": qty, "warehouse_id": wh, "note": "tồn đầu kỳ"})
    assert r.status_code == 201, r.text


def on_hand(client, auth, code):
    return next(x["on_hand"] for x in client.get("/api/inventory/levels", headers=auth).json() if x["product_code"] == code)


def setting(client, auth, code, **kw):
    r = client.put(f"{P}/settings/{code}", headers=auth, json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def new_order(client, auth, world, lines=None, **kw):
    body = {"supplier_partner_id": world["s1"], "warehouse_id": world["wh"], "planned_start": d(0), "due_date": d(14),
            "lines": lines or [{"product_code": "MIU88", "qty_ordered": 100, "unit_cost": 30000}, {"product_code": "MIU86", "qty_ordered": 50, "unit_cost": 20000}], **kw}
    r = client.post(f"{P}/orders", headers=auth, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def status(client, auth, o, to, **kw):
    return client.post(f"{P}/orders/{o['id']}/status", headers=auth, json={"status": to, "version": o["version"], **kw})


def issue(client, auth, o, to_production=False):
    r = status(client, auth, o, "issued")
    assert r.status_code == 200, r.text
    o = r.json()
    if to_production:
        r = status(client, auth, o, "in_production")
        assert r.status_code == 200, r.text
        o = r.json()
    return o


def receive(client, auth, o, lines, **kw):
    """lines: {product_code: qty or (qty, rejected, note)}"""
    out = []
    for ln in o["lines"]:
        v = lines.get(ln["product_code"])
        if v is None:
            continue
        q, rej, note = v if isinstance(v, tuple) else (v, 0, "")
        out.append({"order_line_id": ln["id"], "product_code": ln["product_code"], "qty_received": q, "qty_rejected": rej, "note": note})
    return client.post(f"{P}/receipts", headers=auth, json={"production_order_id": o["id"], "lines": out, **kw})


def get_order(client, auth, o):
    return client.get(f"{P}/orders/{o['id']}", headers=auth).json()


# ------------------------------------------------------------------ roles & isolation

def test_role_matrix(client, auth, make_user, world):
    viewer = make_user("viewer@example.com", "viewer")
    ware = make_user("ware@example.com", "warehouse")
    acct = make_user("acct@example.com", "accountant")
    mgr = make_user("mgr@example.com", "manager")
    assert client.get(f"{P}/forecast", headers=viewer).status_code == 403                    # viewers have no access to production data
    assert client.get(f"{P}/forecast", headers=ware).status_code == 200                      # warehouse + accountant read
    assert client.get(f"{P}/orders", headers=acct).status_code == 200
    body = {"supplier_partner_id": world["s1"], "lines": [{"product_code": "MIU88", "qty_ordered": 10}]}
    assert client.post(f"{P}/orders", headers=ware, json=body).status_code == 403            # read-only roles cannot write
    assert client.post(f"{P}/orders", headers=acct, json=body).status_code == 403
    assert client.put(f"{P}/settings/MIU88", headers=ware, json={}).status_code == 403
    assert client.post(f"{P}/auto-reorder/run", headers=ware, json={}).status_code == 403
    assert client.post(f"{P}/orders/from-forecast", headers=viewer, json={"product_codes": ["MIU88"]}).status_code == 403
    assert client.post(f"{P}/orders", headers=mgr, json=body).status_code == 201             # manager writes
    me = next(w for w in client.get("/api/auth/me", headers=mgr).json()["workspaces"] if w["id"] == auth["X-Workspace-Id"])
    assert me["can"]["modules"]["production"] == {"read": True, "write": True}
    assert client.get(f"{P}/forecast").status_code == 401


def test_tenant_isolation(client, auth, world):
    o = new_order(client, auth, world)
    issue(client, auth, o)
    setting(client, auth, "MIU88", lead_time_days=5)
    other = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1"}).json()
    h2 = {"Authorization": f"Bearer {other['token']}", "X-Workspace-Id": other["me"]["workspaces"][0]["id"]}
    assert client.get(f"{P}/orders", headers=h2).json()["total"] == 0
    assert client.get(f"{P}/orders/{o['id']}", headers=h2).status_code == 404
    assert client.post(f"{P}/orders/{o['id']}/status", headers=h2, json={"status": "cancelled", "version": 2}).status_code == 404
    assert client.delete(f"{P}/orders/{o['id']}", headers=h2).status_code == 404
    assert client.get(f"{P}/settings", headers=h2).json()["items"] == []                             # no master products / settings of ours
    assert client.get(f"{P}/forecast", headers=h2).json()["items"] == []
    rec = receive(client, auth, get_order(client, auth, o), {"MIU88": 10}).json()
    assert client.get(f"{P}/receipts/{rec['id']}", headers=h2).status_code == 404
    assert client.post(f"{P}/receipts/{rec['id']}/void", headers=h2, json={"reason": "thử xem"}).status_code == 404
    assert client.get(f"{P}/receipts", headers=h2).json() == []
    # foreign ids cannot be referenced: other workspace's supplier / warehouse / order
    mine_sup = client.post("/api/master/partners", headers=h2, json={"type": "supplier", "code": "X", "name": "NCC lạ"}).json()["id"]
    assert client.post(f"{P}/orders", headers=auth, json={"supplier_partner_id": mine_sup, "lines": [{"product_code": "A", "qty_ordered": 1}]}).status_code == 422
    assert client.post(f"{P}/receipts", headers=h2, json={"production_order_id": o["id"], "lines": [{"product_code": "MIU88", "qty_received": 1}]}).status_code == 404
    assert client.put(f"{P}/settings/MIU88", headers=auth, json={"default_supplier_partner_id": mine_sup}).status_code == 422
    assert client.post(f"{P}/orders", headers=auth, json={"warehouse_id": 999999, "lines": [{"product_code": "A", "qty_ordered": 1}]}).status_code == 422


# ------------------------------------------------------------------ settings

def test_settings_defaults_validation_and_versions(client, auth, world):
    items = client.get(f"{P}/settings", headers=auth).json()["items"]
    m88 = next(x for x in items if x["product_code"] == "MIU88")
    assert m88["configured"] is False and m88["lead_time_days"] == 14 and m88["target_cover_days"] == 30 and m88["moq"] == 1   # defaults when missing
    s = setting(client, auth, "miu88", lead_time_days=10, safety_stock_units=20, target_cover_days=25, moq=50, batch_size=10,
                default_supplier_partner_id=world["s1"], planned_unit_cost=30000, auto_enabled=True)
    assert s["product_code"] == "MIU88" and s["version"] == 1 and s["default_supplier_name"] == "Xưởng Phú Thọ" and s["configured"]
    r = client.put(f"{P}/settings/MIU88", headers=auth, json={"lead_time_days": 11, "version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["moq"] == 1          # PUT replaces; omitted fields go back to defaults
    stale = client.put(f"{P}/settings/MIU88", headers=auth, json={"lead_time_days": 12, "version": 1})
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["lead_time_days"] == 11
    assert client.put(f"{P}/settings/MIU88", headers=auth, json={"lead_time_days": 12}).status_code == 409   # existing row needs its version
    for bad in ({"lead_time_days": -1}, {"lead_time_days": 400}, {"moq": 0}, {"batch_size": 0}, {"target_cover_days": 1000}, {"planned_unit_cost": -5}):
        r = client.put(f"{P}/settings/MIU86", headers=auth, json=bad)
        assert r.status_code == 422 and r.json()["detail"]["errors"], bad
    assert client.put(f"{P}/settings/MIU86", headers=auth, json={"default_supplier_partner_id": world["cust"]}).status_code == 422   # customer is not a supplier
    assert client.delete(f"{P}/settings/MIU88", headers=auth).status_code == 204                    # reset to defaults
    assert client.delete(f"{P}/settings/MIU88", headers=auth).status_code == 404


def test_settings_csv_import_export_roundtrip(client, auth, world):
    setting(client, auth, "MIU88", lead_time_days=10, moq=50, batch_size=10, default_supplier_partner_id=world["s1"], planned_unit_cost=31000, auto_enabled=True)
    exported = client.get(f"{P}/settings-export", headers=auth)
    assert exported.status_code == 200 and "attachment" in exported.headers["content-disposition"]
    lines = exported.text.lstrip("﻿").strip().splitlines()
    assert lines[0].startswith("product_code,lead_time_days") and lines[1].startswith("MIU88,10,0,30,50,10,NCC1,31000,1,1")
    csv_text = ("product_code,lead_time_days,safety_stock_units,target_cover_days,moq,batch_size,supplier_code,planned_unit_cost,auto_enabled,active\n"
                "MIU86,7,10,20,24,12,NCC2,25000,0,1\nMIU88,21,5,30,50,10,NCC1,32000,1,1\n")
    files = {"file": ("settings.csv", csv_text.encode(), "text/csv")}
    prev = client.post(f"{P}/settings-import", headers=auth, files=files).json()
    assert prev["committed"] is False and prev["summary"]["create"] == 1 and prev["summary"]["update"] == 1 and prev["errors"] == []
    assert next(x for x in client.get(f"{P}/settings", headers=auth).json()["items"] if x["product_code"] == "MIU86")["configured"] is False   # preview wrote nothing
    done = client.post(f"{P}/settings-import", headers=auth, params={"commit": True}, files={"file": ("settings.csv", csv_text.encode(), "text/csv")}).json()
    assert done["committed"]
    items = {x["product_code"]: x for x in client.get(f"{P}/settings", headers=auth).json()["items"]}
    assert items["MIU86"]["lead_time_days"] == 7 and items["MIU86"]["default_supplier_name"] == "Xưởng Bình Dương" and items["MIU88"]["lead_time_days"] == 21
    assert items["MIU88"]["version"] == 2
    # one bad row blocks the whole commit
    bad = ("product_code,lead_time_days,supplier_code\nMIU88,9999,NCC1\nMIU86,5,KHONGCO\n,5,NCC1\n").encode()
    r = client.post(f"{P}/settings-import", headers=auth, params={"commit": True}, files={"file": ("bad.csv", bad, "text/csv")})
    assert r.status_code == 422 and len(r.json()["detail"]["errors"]) >= 3
    assert next(x for x in client.get(f"{P}/settings", headers=auth).json()["items"] if x["product_code"] == "MIU88")["lead_time_days"] == 21   # untouched
    nohead = client.post(f"{P}/settings-import", headers=auth, files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert nohead.status_code == 422
    assert client.post(f"{P}/settings-import", headers=auth, files={"file": ("x.csv", csv_text.encode(), "text/csv")}).status_code == 200


# ------------------------------------------------------------------ forecast

def test_forecast_numbers_and_explanations(client, auth, world):
    sell(client, auth, world, "MIU88", 210, days_ago=2)            # 210 units in the last 7 days -> v7=30, v14=15, v30=7
    stock(client, auth, "MIU88", 200, world["wh"])
    setting(client, auth, "MIU88", lead_time_days=10, safety_stock_units=50, target_cover_days=20, moq=100, batch_size=50)
    f7 = client.get(f"{P}/forecast", headers=auth, params={"window": "7"}).json()
    it = next(x for x in f7["items"] if x["product_code"] == "MIU88")
    assert it["on_hand"] == 200 and it["incoming"] == 0
    assert it["velocity"]["used"] == 30 and it["velocity"]["v14"] == 15 and it["velocity"]["v30"] == pytest.approx(7)
    assert it["days_of_cover"] == pytest.approx(200 / 30) and it["reorder_point"] == 350            # 30*10 + 50
    assert it["raw_need"] == 700 and it["suggested_qty"] == 700 and it["status"] == "stockout-risk"  # 30*(10+20) - 200 ; 200 < 300
    assert len(it["explain"]) == 4 and any("350" in x for x in it["explain"])
    blend = next(x for x in client.get(f"{P}/forecast", headers=auth).json()["items"] if x["product_code"] == "MIU88")
    assert blend["velocity"]["used"] == pytest.approx(20.9)                                          # 0.5*30 + 0.3*15 + 0.2*7
    f30 = next(x for x in client.get(f"{P}/forecast", headers=auth, params={"window": "30"}).json()["items"] if x["product_code"] == "MIU88")
    assert f30["suggested_qty"] == 100 and f30["status"] == "ok"                                      # raw 10 -> batch 50 -> MOQ 100
    # zero velocity product: no cover, no suggestion
    z = next(x for x in f7["items"] if x["product_code"] == "MIU86")
    assert z["days_of_cover"] is None and z["suggested_qty"] == 0 and z["status"] == "ok"
    assert client.get(f"{P}/forecast", headers=auth, params={"window": "9"}).status_code == 422
    assert "TikTok" in " ".join(f7["notes"])                                                           # honest data-source note
    assert [x["product_code"] for x in client.get(f"{P}/forecast", headers=auth, params={"status": "stockout-risk"}).json()["items"]] == ["MIU88"]


def test_forecast_counts_incoming_but_not_drafts_and_skips_inactive(client, auth, world):
    sell(client, auth, world, "MIU88", 210, days_ago=2)
    stock(client, auth, "MIU88", 200, world["wh"])
    setting(client, auth, "MIU88", lead_time_days=10, safety_stock_units=50, target_cover_days=20, moq=100, batch_size=50)
    draft = new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 300}])
    it = next(x for x in client.get(f"{P}/forecast", headers=auth, params={"window": "7"}).json()["items"] if x["product_code"] == "MIU88")
    assert it["incoming"] == 0 and it["draft_qty"] == 300 and it["suggested_qty"] == 700 and it["suggested_after_drafts"] == 400
    issue(client, auth, draft)
    it = next(x for x in client.get(f"{P}/forecast", headers=auth, params={"window": "7"}).json()["items"] if x["product_code"] == "MIU88")
    # position 200 + 300 = 500: above the reorder point 350 and 16.7 days of cover (< 2 x 30) -> ok, but the target cover 30*30 = 900 still needs 400
    assert it["incoming"] == 300 and it["suggested_qty"] == 400 and it["status"] == "ok" and it["days_of_cover"] == pytest.approx(500 / 30)
    setting(client, auth, "MIU86", active=False)
    assert "MIU86" not in [x["product_code"] for x in client.get(f"{P}/forecast", headers=auth).json()["items"]]
    assert "MIU86" in [x["product_code"] for x in client.get(f"{P}/forecast", headers=auth, params={"include_inactive": True}).json()["items"]]


# ------------------------------------------------------------------ orders & state machine

def test_order_lifecycle_numbers_totals_and_history(client, auth, world):
    o = new_order(client, auth, world)
    assert o["number"] == f"PO-{TODAY:%Y%m%d}-001" and o["status"] == "draft" and o["version"] == 1 and o["editable"]
    assert o["totals"] == {"ordered": 4_000_000, "received": 0, "expected": 4_000_000}          # 100*30,000 + 50*20,000
    assert new_order(client, auth, world)["number"] == f"PO-{TODAY:%Y%m%d}-002"
    upd = client.put(f"{P}/orders/{o['id']}", headers=auth, json={"supplier_partner_id": world["s2"], "due_date": d(20), "note": "đổi xưởng",
                                                                  "lines": [{"product_code": "MIU88", "qty_ordered": 80, "unit_cost": 31000}], "version": 1})
    assert upd.status_code == 200 and upd.json()["version"] == 2 and upd.json()["totals"]["ordered"] == 2_480_000 and upd.json()["supplier_name"] == "Xưởng Bình Dương"
    assert client.put(f"{P}/orders/{o['id']}", headers=auth, json={"lines": [{"product_code": "MIU88", "qty_ordered": 1}], "version": 1}).status_code == 409   # stale
    o = upd.json()
    for to in ("received", "in_production", "partially_received", "closed"):                       # illegal from draft
        assert status(client, auth, o, to).status_code == 409, to
    o = issue(client, auth, o)
    assert o["status"] == "issued" and o["issued_on"] == d(0) and not o["editable"]
    assert status(client, auth, o, "draft").status_code == 409                                      # no way back to draft
    assert status(client, auth, o, "closed").status_code == 409
    assert status(client, auth, o, "received").status_code == 409                                   # only receipts move to received
    assert status(client, auth, {**o, "version": 1}, "in_production").status_code == 409             # stale version
    o = status(client, auth, o, "in_production").json()
    assert [e["action"] for e in o["events"]] == ["create", "edit", "status", "status"]
    assert o["events"][-1]["data"] == {"from": "issued", "to": "in_production"}
    assert client.get(f"{P}/orders", headers=auth, params={"status": "in_production"}).json()["total"] == 1
    assert client.get(f"{P}/orders", headers=auth, params={"q": "bình dương"}).json()["total"] == 1


def test_issue_requires_supplier_and_due_date_and_ranges(client, auth, world):
    o = new_order(client, auth, world, supplier_partner_id=None, due_date=None)
    r = status(client, auth, o, "issued")
    assert r.status_code == 422 and len(r.json()["detail"]["errors"]) == 2
    for bad in ([], [{"product_code": "MIU88", "qty_ordered": 0}], [{"product_code": "MIU88", "qty_ordered": 1}, {"product_code": "miu88", "qty_ordered": 1}]):
        assert client.post(f"{P}/orders", headers=auth, json={"lines": bad}).status_code == 422
    r = client.post(f"{P}/orders", headers=auth, json={"planned_start": d(5), "due_date": d(1), "lines": [{"product_code": "MIU88", "qty_ordered": 1}]})
    assert r.status_code == 422 and "Hạn giao" in r.json()["detail"]["errors"][0]


def test_issued_orders_only_allow_amend_with_history(client, auth, world):
    o = issue(client, auth, new_order(client, auth, world))
    assert client.put(f"{P}/orders/{o['id']}", headers=auth, json={"lines": [{"product_code": "MIU88", "qty_ordered": 1}], "version": o["version"]}).status_code == 409
    r = client.post(f"{P}/orders/{o['id']}/amend", headers=auth, json={"due_date": d(30), "note": "xưởng báo trễ", "reason": "NCC dời lịch", "version": o["version"]})
    assert r.status_code == 200 and r.json()["due_date"] == d(30) and r.json()["version"] == o["version"] + 1
    ev = r.json()["events"][-1]
    assert ev["action"] == "amend" and ev["data"]["due_date"] == {"from": d(14), "to": d(30)} and ev["data"]["reason"] == "NCC dời lịch"
    assert client.post(f"{P}/orders/{o['id']}/amend", headers=auth, json={"due_date": d(31), "version": o["version"]}).status_code == 409    # stale
    assert client.post(f"{P}/orders/{o['id']}/amend", headers=auth, json={"version": r.json()["version"]}).status_code == 422                # nothing to change
    draft = new_order(client, auth, world)
    assert client.post(f"{P}/orders/{draft['id']}/amend", headers=auth, json={"note": "x", "version": 1}).status_code == 409                  # drafts are edited, not amended


def test_delete_only_drafts_and_cancel_keeps_history(client, auth, world):
    d1 = new_order(client, auth, world)
    assert client.delete(f"{P}/orders/{d1['id']}", headers=auth).status_code == 204
    assert client.get(f"{P}/orders/{d1['id']}", headers=auth).status_code == 404
    o = issue(client, auth, new_order(client, auth, world))
    assert client.delete(f"{P}/orders/{o['id']}", headers=auth).status_code == 409
    c = status(client, auth, o, "cancelled", reason="đổi kế hoạch")
    assert c.status_code == 200 and c.json()["status"] == "cancelled" and c.json()["events"][-1]["data"]["reason"] == "đổi kế hoạch"
    assert client.get(f"{P}/orders/{o['id']}", headers=auth).status_code == 200                      # still there
    assert status(client, auth, c.json(), "issued").status_code == 409                               # cancelled is final
    assert client.delete(f"{P}/orders/{o['id']}", headers=auth).status_code == 409
    assert receive(client, auth, c.json(), {"MIU88": 5}).status_code == 409                           # nothing can be received on a cancelled order


def test_from_forecast_creates_one_draft_per_supplier_and_is_not_duplicated(client, auth, world):
    for code, sup, cost in (("MIU88", world["s1"], 30000), ("MIU86", world["s2"], 20000)):
        setting(client, auth, code, lead_time_days=10, safety_stock_units=0, target_cover_days=20, moq=10, batch_size=10, default_supplier_partner_id=sup, planned_unit_cost=cost)
        sell(client, auth, world, code, 70, days_ago=3)       # 70 in 7 days: v7=10 -> need 10*30 = 300
    sell(client, auth, world, "MIU77", 70, days_ago=3)         # not in master, no setting, no supplier -> goes to a "no supplier" draft
    body = {"product_codes": ["MIU88", "MIU86", "MIU77", "NOPE"], "window": "7"}
    r = client.post(f"{P}/orders/from-forecast", headers=auth, json=body)
    assert r.status_code == 201, r.text
    res = r.json()
    assert len(res["orders"]) == 3 and all(o["status"] == "draft" and o["source"] == "forecast" for o in res["orders"])
    by_sup = {o["supplier_name"]: o for o in res["orders"]}
    o88 = by_sup["Xưởng Phú Thọ"]
    assert o88["lines"][0]["product_code"] == "MIU88" and o88["lines"][0]["qty_ordered"] == 300 and o88["lines"][0]["unit_cost"] == 30000   # 10*(10+20) - 0
    assert o88["due_date"] == d(10) and o88["totals"]["ordered"] == 9_000_000 and o88["warehouse_id"] == world["wh"]     # single active warehouse is pre-selected
    assert None in by_sup and by_sup[None]["lines"][0]["product_code"] == "MIU77"
    assert res["skipped"] == [{"product_code": "NOPE", "reason": "Không có trong dự báo (sản phẩm tắt hoặc không tồn tại)."}]
    again = client.post(f"{P}/orders/from-forecast", headers=auth, json=body).json()               # same click twice: drafts already cover the need
    assert again["orders"] == [] and len(again["skipped"]) == 4
    over = client.post(f"{P}/orders/from-forecast", headers=auth, json={**body, "product_codes": ["MIU88"], "qty_overrides": {"MIU88": 40}}).json()
    assert over["orders"][0]["lines"][0]["qty_ordered"] == 40
    assert client.post(f"{P}/orders/from-forecast", headers=auth, json={"product_codes": []}).status_code == 422
    assert client.post(f"{P}/orders/from-forecast", headers=auth, json={"product_codes": ["MIU88"], "qty_overrides": {"MIU88": 0}}).status_code == 422


# ------------------------------------------------------------------ receipts & ledger

def test_receipt_updates_order_status_and_stock_ledger(client, auth, world, db_session):
    o = issue(client, auth, new_order(client, auth, world), to_production=True)        # MIU88 x100 @30,000 ; MIU86 x50 @20,000
    r1 = receive(client, auth, o, {"MIU88": 60, "MIU86": (20, 3, "3 cái lỗi đường may")})
    assert r1.status_code == 201, r1.text
    rc = r1.json()
    assert rc["number"] == f"GR-{TODAY:%Y%m%d}-001" and rc["qty_received"] == 80 and rc["qty_rejected"] == 3 and rc["value"] == 60 * 30000 + 20 * 20000
    assert rc["warehouse_id"] == world["wh"] and rc["order_number"] == o["number"]
    o1 = get_order(client, auth, o)
    assert o1["status"] == "partially_received" and o1["qty_received"] == 80 and o1["version"] > o["version"]
    assert o1["totals"]["received"] == 2_200_000 and o1["totals"]["expected"] == 40 * 30000 + 30 * 20000
    assert {x["product_code"]: (x["qty_received"], x["qty_rejected"], x["qty_remaining"]) for x in o1["lines"]} == {"MIU88": (60, 0, 40), "MIU86": (20, 3, 30)}
    assert on_hand(client, auth, "MIU88") == 60 and on_hand(client, auth, "MIU86") == 20           # rejected units never enter stock
    mv = client.get("/api/inventory/movements", headers=auth, params={"product_code": "MIU88"}).json()
    assert len(mv) == 1 and mv[0]["reason"] == "production_in" and mv[0]["ref_type"] == "production_receipt" and mv[0]["unit_cost"] == 30000
    assert mv[0]["warehouse_id"] == world["wh"]
    r2 = receive(client, auth, o1, {"MIU88": 40, "MIU86": 30})
    assert r2.status_code == 201 and r2.json()["number"].endswith("-002")
    o2 = get_order(client, auth, o)
    assert o2["status"] == "received" and o2["completed_on"] == d(0) and o2["totals"]["expected"] == 0
    assert [e["action"] for e in o2["events"]][-2:] == ["receipt", "receipt"] and o2["events"][-1]["data"]["to"] == "received"
    assert on_hand(client, auth, "MIU88") == 100
    assert receive(client, auth, o2, {"MIU88": 1}).status_code == 409                               # fully received orders accept nothing more
    assert [x["number"] for x in client.get(f"{P}/receipts", headers=auth, params={"order_id": o["id"]}).json()] == [r2.json()["number"], rc["number"]]
    assert len(client.get(f"{P}/receipts", headers=auth, params={"date_from": d(0), "date_to": d(0)}).json()) == 2     # period filter
    assert client.get(f"{P}/receipts", headers=auth, params={"date_from": "not-a-date"}).status_code == 422
    closed = status(client, auth, o2, "closed")
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    # ledger rows carry the idempotency keys gr:<receipt>:<line>
    with db_session() as s:
        keys = [k for (k,) in s.execute(select(StockMovement.ref_key).where(StockMovement.reason == "production_in"))]
    assert len(keys) == 4 and all(k.startswith("gr:") for k in keys) and len(set(keys)) == 4


def test_receipt_is_idempotent_per_client_key_and_ledger_key(client, auth, world, db_session):
    o = issue(client, auth, new_order(client, auth, world))
    body = {"production_order_id": o["id"], "client_key": "scan-0001", "lines": [{"order_line_id": o["lines"][0]["id"], "qty_received": 30}]}
    a = client.post(f"{P}/receipts", headers=auth, json=body)
    b = client.post(f"{P}/receipts", headers=auth, json=body)                                        # double click / retry
    assert a.status_code == 201 and b.status_code == 200 and a.json()["id"] == b.json()["id"]
    assert on_hand(client, auth, "MIU88") == 30 and get_order(client, auth, o)["lines"][0]["qty_received"] == 30
    with db_session() as s:
        assert s.scalar(select(func.count()).select_from(StockMovement)) == 1
    # the ledger itself is idempotent on ref_key as well
    from app.services import inventory as inv
    with db_session() as s:
        ws = s.scalar(select(StockMovement.workspace_id))
        key = s.scalar(select(StockMovement.ref_key))
        inv.add_movement(s, ws, "MIU88", 30, "production_in", ref_key=key)
        s.commit()
        assert s.scalar(select(func.count()).select_from(StockMovement)) == 1


def test_over_receipt_tolerance_and_note(client, auth, world):
    o = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 100, "unit_cost": 30000}]))
    assert receive(client, auth, o, {"MIU88": 106}).status_code == 422                               # limit is 100 + 5% = 105
    r = receive(client, auth, o, {"MIU88": 105})
    assert r.status_code == 422 and "ghi chú" in r.json()["detail"]["errors"][0]                      # within tolerance but over the order: note required
    ok = receive(client, auth, o, {"MIU88": (105, 0, "NCC giao dư 5 cái, đã đồng ý")})
    assert ok.status_code == 201 and ok.json()["has_over_receipt"] and ok.json()["lines"][0]["over_receipt"]
    assert get_order(client, auth, o)["status"] == "received" and on_hand(client, auth, "MIU88") == 105
    # per-workspace tolerance parameter
    o2 = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU86", "qty_ordered": 100, "unit_cost": 1}]))
    assert client.put(f"{P}/params", headers=auth, json={"receipt_tolerance_pct": 0}).status_code == 200
    assert receive(client, auth, o2, {"MIU86": (101, 0, "dư")}).status_code == 422
    assert client.put(f"{P}/params", headers=auth, json={"receipt_tolerance_pct": 10}).status_code == 200
    assert receive(client, auth, o2, {"MIU86": (110, 0, "dư")}).status_code == 201
    assert client.put(f"{P}/params", headers=auth, json={"receipt_tolerance_pct": 80}).status_code == 422


def test_receipt_validation_rules(client, auth, world):
    draft = new_order(client, auth, world)
    assert receive(client, auth, draft, {"MIU88": 5}).status_code == 409                            # draft orders cannot receive
    o = issue(client, auth, draft)
    bad_line = client.post(f"{P}/receipts", headers=auth, json={"production_order_id": o["id"], "lines": [{"order_line_id": 999999, "qty_received": 1}]})
    assert bad_line.status_code == 422
    for lines in ([], [{"order_line_id": o["lines"][0]["id"], "qty_received": 0, "qty_rejected": 0}], [{"order_line_id": o["lines"][0]["id"], "qty_received": -3}]):
        assert client.post(f"{P}/receipts", headers=auth, json={"production_order_id": o["id"], "lines": lines}).status_code == 422
    future = client.post(f"{P}/receipts", headers=auth, json={"production_order_id": o["id"], "received_at": d(30),
                                                              "lines": [{"order_line_id": o["lines"][0]["id"], "qty_received": 1}]})
    assert future.status_code == 422
    # receipt without an order (e.g. a top-up): product code required, no tolerance check
    free = client.post(f"{P}/receipts", headers=auth, json={"warehouse_id": world["wh"], "note": "nhập bổ sung", "lines": [{"product_code": "miu77", "qty_received": 12, "unit_cost": 5000}]})
    assert free.status_code == 201 and free.json()["production_order_id"] is None and on_hand(client, auth, "MIU77") == 12
    assert client.post(f"{P}/receipts", headers=auth, json={"lines": [{"qty_received": 3}]}).status_code == 422


def test_void_receipt_reverses_ledger_and_order(client, auth, world):
    o = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 100, "unit_cost": 30000}]), to_production=True)
    rc = receive(client, auth, o, {"MIU88": 100}).json()
    assert get_order(client, auth, o)["status"] == "received" and on_hand(client, auth, "MIU88") == 100
    assert client.post(f"{P}/receipts/{rc['id']}/void", headers=auth, json={"reason": ""}).status_code == 422
    v = client.post(f"{P}/receipts/{rc['id']}/void", headers=auth, json={"reason": "nhập nhầm đơn"})
    assert v.status_code == 200 and v.json()["status"] == "void" and v.json()["void_reason"] == "nhập nhầm đơn"
    o2 = get_order(client, auth, o)
    assert on_hand(client, auth, "MIU88") == 0 and o2["status"] == "in_production" and o2["completed_on"] is None and o2["lines"][0]["qty_received"] == 0
    assert o2["events"][-1]["action"] == "receipt_void"
    mv = client.get("/api/inventory/movements", headers=auth, params={"product_code": "MIU88"}).json()
    assert sorted(x["qty"] for x in mv) == [-100, 100]                                              # original row kept + reversing row
    assert client.post(f"{P}/receipts/{rc['id']}/void", headers=auth, json={"reason": "lần hai"}).status_code == 409
    assert client.get(f"{P}/receipts/{rc['id']}", headers=auth).json()["status"] == "void"
    # a closed order's receipts can no longer be voided
    rc2 = receive(client, auth, o2, {"MIU88": 100}).json()
    closed = status(client, auth, get_order(client, auth, o), "closed")
    assert closed.status_code == 200
    assert client.post(f"{P}/receipts/{rc2['id']}/void", headers=auth, json={"reason": "thử"}).status_code == 409


def test_cancel_blocked_after_receiving_close_instead(client, auth, world):
    o = issue(client, auth, new_order(client, auth, world))
    receive(client, auth, o, {"MIU88": 10})
    o = get_order(client, auth, o)
    assert o["status"] == "partially_received" and o["next_statuses"] == ["closed"]
    assert status(client, auth, o, "cancelled").status_code == 409
    c = status(client, auth, o, "closed")
    assert c.status_code == 200 and c.json()["completed_on"] == d(0)


# ------------------------------------------------------------------ cost suggestion (read-only vs Finance)

def test_cost_suggestion_shows_weighted_average_next_to_finance_cost_without_writing(client, auth, make_user, world):
    assert client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400}).status_code == 200
    o = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 200, "unit_cost": 30000}]))
    receive(client, auth, o, {"MIU88": 100})
    free = client.post(f"{P}/receipts", headers=auth, json={"lines": [{"product_code": "MIU88", "qty_received": 50, "unit_cost": 36000}]})
    assert free.status_code == 201
    cs = client.get(f"{P}/cost-suggestions", headers=auth).json()
    row = cs["items"][0]
    assert cs["link"] == "/finance/costs" and cs["finance_visible"] and "GỢI Ý" in cs["note"]
    assert row["product_code"] == "MIU88" and row["costed_qty"] == 150 and row["avg_received_cost"] == 32000      # (100*30,000 + 50*36,000)/150
    assert row["finance_cost"] == 32400 and row["diff"] == -400 and row["diff_pct"] == pytest.approx(-400 / 32400) and row["last_received_cost"] == 36000
    assert client.get("/api/costs/unit", headers=auth).json() == [{"key": "MIU88", "cost": 32400, "note": ""}]      # Finance untouched
    mgr = make_user("mgr@example.com", "manager")                                                                    # managers must not see Finance costs
    hidden = client.get(f"{P}/cost-suggestions", headers=mgr).json()
    assert hidden["finance_visible"] is False and hidden["items"][0]["finance_cost"] is None and hidden["items"][0]["avg_received_cost"] == 32000
    voided = client.post(f"{P}/receipts/{free.json()['id']}/void", headers=auth, json={"reason": "sai giá"})
    assert voided.status_code == 200
    assert client.get(f"{P}/cost-suggestions", headers=auth).json()["items"][0]["avg_received_cost"] == 30000      # voided receipts are ignored


# ------------------------------------------------------------------ auto reorder

def test_auto_reorder_run_is_idempotent_and_logged(client, auth, world):
    setting(client, auth, "MIU88", lead_time_days=10, safety_stock_units=0, target_cover_days=20, moq=10, batch_size=10,
            default_supplier_partner_id=world["s1"], planned_unit_cost=30000, auto_enabled=True)
    setting(client, auth, "MIU86", lead_time_days=10, safety_stock_units=0, target_cover_days=20, moq=10, batch_size=10,
            default_supplier_partner_id=world["s1"], planned_unit_cost=20000, auto_enabled=False)
    sell(client, auth, world, "MIU88", 70, days_ago=2)
    sell(client, auth, world, "MIU86", 70, days_ago=2)
    cands = client.get(f"{P}/auto-reorder", headers=auth, params={"window": "7"}).json()["items"]
    assert {c["product_code"] for c in cands} == {"MIU88", "MIU86"} and all(c["status"] == "stockout-risk" and c["suggested_qty"] == 300 for c in cands)
    run = client.post(f"{P}/auto-reorder/run", headers=auth, json={"window": "7"})                    # no codes -> only auto_enabled products
    assert run.status_code == 201, run.text
    res = run.json()
    assert len(res["orders"]) == 1 and res["orders"][0]["source"] == "auto" and [x["product_code"] for x in res["orders"][0]["lines"]] == ["MIU88"]
    assert res["run"]["candidates"] == 2 and res["run"]["created_orders"][0]["lines"] == [{"product_code": "MIU88", "qty": 300}]
    again = client.post(f"{P}/auto-reorder/run", headers=auth, json={"window": "7"}).json()           # nothing new: the draft already covers the need
    assert again["orders"] == [] and again["run"]["skipped"][0]["product_code"] == "MIU88" and "bao phủ" in again["run"]["skipped"][0]["reason"]
    manual = client.post(f"{P}/auto-reorder/run", headers=auth, json={"window": "7", "product_codes": ["MIU86", "KHONGCO"]}).json()
    assert [x["product_code"] for x in manual["orders"][0]["lines"]] == ["MIU86"] and manual["run"]["skipped"][0]["product_code"] == "KHONGCO"
    # issuing the first draft keeps it covered (as incoming), so a later run still creates nothing for MIU88
    issue(client, auth, res["orders"][0])
    third = client.post(f"{P}/auto-reorder/run", headers=auth, json={"window": "7", "product_codes": ["MIU88"]}).json()
    assert third["orders"] == []
    runs = client.get(f"{P}/auto-reorder/runs", headers=auth).json()
    assert len(runs) == 4 and runs[0]["id"] > runs[-1]["id"]
    assert client.get(f"{P}/orders", headers=auth, params={"q": "MIU88"}).json()["total"] == 1


# ------------------------------------------------------------------ history & delivery performance

def test_history_scorecard_overdue_and_timeline(client, auth, world, db_session):
    from app.models_production import ProductionOrder
    on_time = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 100, "unit_cost": 1}], due_date=d(5)))
    receive(client, auth, on_time, {"MIU88": 100})                                                   # received today <= due in 5 days: on time
    late = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU86", "qty_ordered": 100, "unit_cost": 1}], supplier_partner_id=world["s2"], due_date=d(5)))
    receive(client, auth, late, {"MIU86": 50})
    late = get_order(client, auth, late)
    status(client, auth, late, "closed")                                                              # closed short: 50 of 100
    with db_session() as s:                                                                           # age the due dates so the second order is 3 days late
        for o in s.scalars(select(ProductionOrder)):
            if o.number == late["number"]:
                o.due_date = TODAY - timedelta(days=3)
        s.commit()
    overdue = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 10, "unit_cost": 2000}], due_date=d(5)))
    with db_session() as s:
        s.get(ProductionOrder, __import__("uuid").UUID(overdue["id"])).due_date = TODAY - timedelta(days=9)
        s.commit()
    h = client.get(f"{P}/history", headers=auth, params={"date_from": d(-30), "date_to": d(0)}).json()
    assert h["overall"]["orders_completed"] == 2 and h["overall"]["on_time"] == 1 and h["overall"]["on_time_rate"] == 0.5
    assert h["overall"]["avg_delay_days"] == pytest.approx(1.5) and h["overall"]["fill_rate"] == pytest.approx(150 / 200) and h["overall"]["overdue_open"] == 1
    sup = {s["supplier_name"]: s for s in h["suppliers"]}
    assert sup["Xưởng Phú Thọ"]["on_time_rate"] == 1.0 and sup["Xưởng Phú Thọ"]["overdue_open"] == 1 and sup["Xưởng Phú Thọ"]["orders_open"] == 1
    assert sup["Xưởng Bình Dương"]["on_time_rate"] == 0.0 and sup["Xưởng Bình Dương"]["avg_delay_days"] == 3 and sup["Xưởng Bình Dương"]["fill_rate"] == 0.5
    assert h["overdue"][0]["number"] == overdue["number"] and h["overdue"][0]["days_overdue"] == 9 and h["overdue"][0]["value_remaining"] == 20000
    kinds = {(t["type"], t["action"]) for t in h["timeline"]}
    assert {("order", "create"), ("order", "status"), ("receipt", "receipt")} <= kinds
    assert client.get(f"{P}/history", headers=auth, params={"date_from": d(0), "date_to": d(-1)}).status_code == 422
    assert client.get(f"{P}/history", headers=auth, params={"date_from": d(-500), "date_to": d(0)}).status_code == 422


# ------------------------------------------------------------------ analysis

def test_sales_analysis_abc_channels_and_velocity(client, auth, world):
    sell(client, auth, world, "MIU88", 70, days_ago=1)
    sell(client, auth, world, "MIU88", 14, days_ago=9)          # previous 7-day window
    sell(client, auth, world, "MIU86", 16, days_ago=2)
    sell(client, auth, world, "MIU77", 6, days_ago=3)
    stock(client, auth, "MIU88", 30)
    res = client.get(f"{P}/analysis", headers=auth, params={"date_from": d(-29), "date_to": d(0)}).json()
    assert res["total_units"] == 106 and "chưa có kết nối API" in res["source_note"]
    rows = {r["product_code"]: r for r in res["products"]}
    assert rows["MIU88"]["units"] == 84 and rows["MIU88"]["abc"] == "A" and rows["MIU88"]["share"] == pytest.approx(84 / 106)
    assert rows["MIU86"]["abc"] == "A"                         # cumulative share before it: 84/106 = 79.2 % < 80 %
    assert rows["MIU77"]["abc"] == "B"                         # before it: 100/106 = 94.3 % < 95 %
    assert rows["MIU88"]["v7"] == pytest.approx(10.0) and rows["MIU88"]["v14"] == pytest.approx(6.0) and rows["MIU88"]["v30"] == pytest.approx(84 / 30)
    assert rows["MIU88"]["trend_pct"] == pytest.approx(4.0)    # (70 - 14) / 14
    assert rows["MIU88"]["channels"] == {"wholesale": 84} and rows["MIU88"]["on_hand"] == 30 and rows["MIU88"]["sell_through"] == pytest.approx(84 / 114)
    assert res["channels"] == [{"channel": "wholesale", "units": 106, "share": 1.0}]
    assert sum(w["units"] for w in res["weeks"]) == 106 and sum(x["units"] for x in res["days"]) == 106 and len(res["days"]) == 30
    assert res["abc_counts"] == {"A": 2, "B": 1, "C": 0}


# ------------------------------------------------------------------ stock page support (shared ledger)

def test_inventory_adjust_requires_note_and_sync_is_idempotent(client, auth, make_user, world):
    assert client.post("/api/inventory/adjust", headers=auth, json={"product_code": "MIU88", "qty": 5, "note": ""}).status_code == 422
    assert client.post("/api/inventory/adjust", headers=auth, json={"product_code": "MIU88", "qty": 0, "note": "không đổi"}).status_code == 422
    stock(client, auth, "MIU88", 100)
    sell(client, auth, world, "MIU88", 30, days_ago=1)
    body = {"date_from": d(-3), "date_to": d(0)}
    assert client.post("/api/inventory/sync-sales", headers=auth, json=body).json()["units"] == 30
    assert on_hand(client, auth, "MIU88") == 70
    assert client.post("/api/inventory/sync-sales", headers=auth, json=body).json()["units"] == 30    # day-level replacement, not doubled
    assert on_hand(client, auth, "MIU88") == 70
    ware = make_user("ware@example.com", "warehouse")
    assert client.get("/api/inventory/levels", headers=ware).status_code == 200
    assert client.post("/api/inventory/adjust", headers=ware, json={"product_code": "MIU88", "qty": 1, "note": "thử"}).status_code == 403


# ------------------------------------------------------------------ KPI provider

def test_kpis_and_alerts_never_fail_on_empty_and_report_real_numbers(client, auth, world, db_session):
    with db_session() as s:
        from app.models import Workspace
        ws = s.scalar(select(Workspace.id))
        assert production_kpis.alerts(s, ws, d(-30), d(0)) == []
        base = {k["key"]: k for k in production_kpis.kpis(s, ws, d(-30), d(0))}
        assert base["production.stockout_risk"]["value"] == 0 and "production.on_time_rate" not in base      # no fake 0 % delivery rate
    sell(client, auth, world, "MIU88", 70, days_ago=2)                                                     # selling with zero ledger stock
    setting(client, auth, "MIU88", lead_time_days=10, safety_stock_units=0, target_cover_days=20, moq=10, batch_size=10)
    o = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU86", "qty_ordered": 100, "unit_cost": 1000}], due_date=d(5)))
    receive(client, auth, o, {"MIU86": (105, 0, "dư 5")})
    o2 = issue(client, auth, new_order(client, auth, world, [{"product_code": "MIU88", "qty_ordered": 10, "unit_cost": 2000}], due_date=d(5)))
    with db_session() as s:
        from app.models import Workspace
        from app.models_production import ProductionOrder
        s.get(ProductionOrder, __import__("uuid").UUID(o2["id"])).due_date = TODAY - timedelta(days=2)
        s.commit()
        ws = s.scalar(select(Workspace.id))
        kp = {k["key"]: k for k in production_kpis.kpis(s, ws, d(-30), d(0))}
        al = {a["code"]: a for a in production_kpis.alerts(s, ws, d(-30), d(0))}
    assert kp["production.stockout_risk"]["value"] == 1 and kp["production.open_order_value"]["value"] == 10 * 2000
    assert kp["production.units_received"]["value"] == 105 and kp["production.overdue_orders"]["value"] == 1
    assert kp["production.on_time_rate"]["value"] == 100.0 and kp["production.fill_rate"]["value"] == 100.0 and kp["production.on_time_rate"]["unit"] == "pct"
    assert all(k["module"] == "production" and k["good_direction"] in ("up", "down") for k in kp.values())
    assert set(al) == {"production.below_reorder_point", "production.selling_without_stock", "production.overdue_orders", "production.over_receipts"}
    assert al["production.selling_without_stock"]["link"] == "/production/stock" and al["production.overdue_orders"]["severity"] == "warning"
    assert al["production.below_reorder_point"]["severity"] == "danger"
    # and the BI registry picks the provider up
    from app.services.kpi_registry import collect_kpis
    with db_session() as s:
        rows, errors = collect_kpis(s, ws, d(-30), d(0))
    assert not [e for e in errors if e["module"] == "production"] and any(r["key"] == "production.stockout_risk" for r in rows)
