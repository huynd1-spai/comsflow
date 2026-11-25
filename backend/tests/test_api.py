"""End-to-end API checks against PostgreSQL: auth gate, retail rules, import/delete, snapshots, overview."""
import io
import uuid

import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

MIU25 = {"variants": [
    {"key": "AO", "name": "Áo", "aliases": ["áo lẻ"], "amount": 49000, "shirts": 1},
    {"key": "QUAN", "name": "Quần", "aliases": ["quần lẻ", "lẻ quần"], "amount": 66000, "pants": 1},
    {"key": "SET", "name": "Set bộ", "aliases": ["set bộ"], "price_mode": "components",
     "components": [{"key": "AO", "qty": 1}, {"key": "QUAN", "qty": 1}]}]}
MIU68 = {"variants": [
    {"key": "COC", "name": "Cộc tay", "aliases": ["cộc tay"], "amount": 34000, "shirts": 1, "quantity_mode": "sku-shirts"},
    {"key": "DAI", "name": "Dài tay", "aliases": ["dài tay"], "amount": 40000, "shirts": 1, "quantity_mode": "sku-shirts"}],
    "legacy_policy": {"enabled": True, "price_per_shirt": 34000, "variant_key": "COC"}}


def order_body(**over):
    b = {"date": "2026-11-20", "status": "completed", "customer_name": "Khách A", "phone": "0901234567",
         "lines": [
             {"product_code": "MIU25", "variation": "Set bộ", "quantity": 1, "unit_price": 200000, "discount_type": "percent",
              "discount_value": 10},
             {"product_code": "MIU68", "variation": "Cộc tay 2 Áo", "quantity": 2, "unit_price": 100000, "discount_type": "amount",
              "discount_value": 10000}],
         "discount_type": "percent", "discount_value": 5, "shipping_charged": 20000, "shipping_cost": 25000, "other_cost": 5000,
         "paid_amount": 100000}
    b.update(over)
    return b


@pytest.fixture()
def costs(client, auth):
    for code, st in (("MIU25", MIU25), ("MIU68", MIU68)):
        r = client.put("/api/costs/structures", headers=auth, json={"parent_code": code, "structure": st})
        assert r.status_code == 200, r.text


# ------------------------------------------------------------------ auth

def test_unauthenticated_and_wrong_role_are_rejected(client, auth, db_session):
    assert client.get("/api/retail/orders").status_code == 401
    # second user is only a 'viewer' of the workspace -> no finance access (FR-AUTH-01)
    r = client.post("/api/auth/register", json={"email": "v@example.com", "password": "another-pass-1"})
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": auth["X-Workspace-Id"]}
    assert client.get("/api/retail/orders", headers=h).status_code == 403
    add = client.post(f"/api/auth/workspaces/{auth['X-Workspace-Id']}/members", headers=auth, json={"email": "v@example.com", "role": "viewer"})
    assert add.status_code == 201
    assert client.get("/api/retail/orders", headers=h).status_code == 403
    client.post(f"/api/auth/workspaces/{auth['X-Workspace-Id']}/members", headers=auth, json={"email": "v@example.com", "role": "admin"})
    assert client.get("/api/retail/orders", headers=h).status_code == 200


def test_bad_login(client):
    assert client.post("/api/auth/login", json={"email": "no@example.com", "password": "whatever-1"}).status_code == 401


# ------------------------------------------------------------------ retail

def test_reference_order_through_api(client, auth, costs):
    r = client.post("/api/retail/orders", headers=auth, json=order_body())
    assert r.status_code == 201, r.text
    o = r.json()
    a = o["amounts"]
    assert a["revenue"] == 371500 and a["cogs"] == 251000 and a["profit_before_allocation"] == 90500 and a["remaining"] == 271500
    assert o["phone"] == "0901234567"          # leading zero preserved
    assert o["number"].startswith("BL-20261120-")
    assert o["lines"][0]["unit_cost"] == 115000 and o["lines"][1]["unit_cost"] == 68000   # AC-01 / MIU68 combo of 2


def test_missing_cost_saves_draft_but_cannot_complete(client, auth, costs):                 # AC-08 / AC-09
    body = order_body()
    body["lines"].append({"product_code": "UNKNOWN9", "quantity": 1, "unit_price": 1000})
    assert client.post("/api/retail/orders", headers=auth, json=body).status_code == 422
    draft = client.post("/api/retail/orders", headers=auth, json={**body, "status": "draft"})
    assert draft.status_code == 201 and draft.json()["amounts"]["missing_cost"] is True


def test_price_change_does_not_touch_saved_order(client, auth, costs):                      # AC-10
    oid = client.post("/api/retail/orders", headers=auth, json=order_body()).json()["id"]
    changed = {**MIU25, "variants": [{**MIU25["variants"][0], "amount": 90000}] + MIU25["variants"][1:]}
    client.put("/api/costs/structures", headers=auth, json={"parent_code": "MIU25", "structure": changed})
    assert client.get(f"/api/retail/orders/{oid}", headers=auth).json()["lines"][0]["unit_cost"] == 115000
    now = client.post("/api/retail/resolve-cost", headers=auth, json={"product_code": "MIU25", "variation": "Set bộ"}).json()
    assert now["unit_cost"] == 156000          # explicit re-lookup shows the new price


def test_concurrent_edit_conflict(client, auth, costs):                                      # AC-12
    o = client.post("/api/retail/orders", headers=auth, json=order_body(status="draft")).json()
    ok = client.put(f"/api/retail/orders/{o['id']}", headers=auth, json={**order_body(status="draft"), "version": o["version"]})
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.put(f"/api/retail/orders/{o['id']}", headers=auth, json={**order_body(status="draft"), "version": o["version"]})
    assert stale.status_code == 409


def test_only_draft_can_be_deleted_cancel_keeps_history(client, auth, costs):
    done = client.post("/api/retail/orders", headers=auth, json=order_body()).json()
    assert client.delete(f"/api/retail/orders/{done['id']}", headers=auth).status_code == 409
    c = client.post(f"/api/retail/orders/{done['id']}/cancel", headers=auth, json={"version": done["version"]})
    assert c.json()["status"] == "cancelled"
    s = client.get("/api/retail/summary", params={"date_from": "2026-11-01", "date_to": "2026-11-30"}, headers=auth).json()
    assert s["kpi"]["orders"] == 0 and s["counts"]["cancelled"] == 1


def test_overview_retail_with_expenses(client, auth, costs):                                  # AC-07 + FR-EXP
    client.post("/api/retail/orders", headers=auth, json=order_body())
    client.post("/api/expenses", headers=auth, json={
        "kind": "fixed", "name": "Mặt bằng", "channel": "retail", "period_start": "2026-11-01", "period_end": "2026-11-20",
        "amount": 50000, "status": "approved", "allocation_basis": "days"})
    client.post("/api/expenses", headers=auth, json={"kind": "variable", "name": "Hoa hồng", "driver": "revenue", "rate_percent": 2,
                                                     "channels": ["retail"], "status": "approved"})
    client.post("/api/expenses", headers=auth, json={"kind": "fixed", "name": "Nháp", "channel": "retail", "period_start": "2026-11-20",
                                                     "amount": 99999, "status": "draft", "allocation_basis": "once"})
    ov = client.get("/api/pnl/overview", params={"date_from": "2026-11-20", "date_to": "2026-11-20", "channels": "retail"}, headers=auth).json()
    r = ov["channels"][0]
    assert r["profit_base"] == 90500
    # the fixed expense is spread over 20 days, one day in view = 2.500; variable 2% x 371.500 = 7.430; the draft is ignored
    assert round(r["additional_expense"]) == 2500 + 7430
    assert ov["total"]["profit"] == pytest.approx(90500 - 2500 - 7430)


def test_expense_share_validation(client, auth):
    bad = {"kind": "fixed", "name": "X", "period_start": "2026-11-01", "amount": 1000, "allocation_shares": {"tiktok": 50, "shopee": 30, "retail": 10}}
    assert client.post("/api/expenses", headers=auth, json=bad).status_code == 422


# ------------------------------------------------------------------ imports

HEAD = ["Loại giao dịch", "Ngày tạo giao dịch", "ID đơn hàng/điều chỉnh", "Số tiền quyết toán ước tính", "Số lượng",
        "Tên sản phẩm", "Tên SKU", "Tổng doanh thu", "Tổng phụ sau giảm giá của người bán",
        "Tổng phụ của khoản hoàn tiền sau giảm giá của người bán", "Phí giao dịch ước tính"]


def xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def tiktok_file(day="2026-10-01", gmv=100000):
    return xlsx([HEAD, ["Đơn hàng", f"{day} 10:00", "9001", 80000, 1, "Áo MIU88", "Đen M", gmv, gmv, 0, -2000],
                 ["Đơn hàng", f"{day} 11:00", "9002", 40000, 1, "Áo MIU88", "Trắng M", gmv // 2, gmv // 2, 0, -1000]])


def do_import(client, auth, data, kind="tiktok_settle", name="a.xlsx", **form):
    p = client.post("/api/imports/preview", headers=auth, data={"kind": kind, **form}, files={"file": (name, data)})
    assert p.status_code == 200, p.text
    return p.json(), lambda **kw: client.post("/api/imports/commit", headers=auth,
                                              json={"stage_id": p.json()["stage_id"], "net_settlement_confirmed": True, **kw})


def test_import_overlap_updates_not_duplicates_and_blocks_duplicate_file(client, auth):  # FR-IMP-03
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    prev, commit = do_import(client, auth, tiktok_file())
    assert prev["rows"] == 2
    c1 = commit()
    assert c1.status_code == 200 and c1.json()["rows_new"] == 2
    # same file again -> blocked as duplicate
    _, commit2 = do_import(client, auth, tiktok_file())
    assert commit2().status_code == 409
    # overlapping file with changed numbers -> updates, no additional rows
    _, commit3 = do_import(client, auth, tiktok_file(gmv=120000))
    c3 = commit3()
    assert c3.status_code == 200 and (c3.json()["rows_new"], c3.json()["rows_updated"]) == (0, 2)
    rep = client.get("/api/pnl/tiktok", params={"date_from": "2026-10-01", "date_to": "2026-10-01"}, headers=auth).json()
    assert rep["total"]["gmv"] == 180000        # 120000 + 60000, not summed with the first import


def test_settlement_column_must_be_confirmed(client, auth):
    prev, _ = do_import(client, auth, tiktok_file())
    r = client.post("/api/imports/commit", headers=auth, json={"stage_id": prev["stage_id"]})
    assert r.status_code == 422


def test_bad_file_gives_specific_error(client, auth):
    p = client.post("/api/imports/preview", headers=auth, data={"kind": "tiktok_settle"}, files={"file": ("x.xlsx", xlsx([["a", "b"], [1, 2]]))})
    assert p.status_code == 422 and "tiêu đề" in p.json()["detail"]
    p2 = client.post("/api/imports/preview", headers=auth, data={"kind": "tiktok_settle"}, files={"file": ("x.pdf", b"%PDF")})
    assert p2.status_code == 422


def test_delete_keeps_rows_owned_by_newer_file_and_blocks_recreate(client, auth, db_session):  # AC-17 / AC-18
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    _, c_old = do_import(client, auth, tiktok_file("2026-10-01"), name="old.xlsx")
    old = c_old().json()
    # newer file takes over order 9001/9002 of 2026-10-01 and adds a day
    both = xlsx([HEAD, ["Đơn hàng", "2026-10-01 10:00", "9001", 80000, 1, "Áo MIU88", "Đen M", 100000, 100000, 0, -2000],
                 ["Đơn hàng", "2026-10-02 10:00", "9003", 10000, 1, "Áo MIU88", "Đen M", 20000, 20000, 0, 0]])
    _, c_new = do_import(client, auth, both, name="new.xlsx")
    new = c_new().json()
    bad = client.delete(f"/api/imports/{old['id']}", headers=auth, params={"confirm": "no"})
    assert bad.status_code == 422
    d = client.delete(f"/api/imports/{old['id']}", headers=auth, params={"confirm": "XOA"})
    assert d.status_code == 200 and d.json()["rows_deleted"] == 1       # only 9002 was still owned by the old file
    rep = client.get("/api/pnl/tiktok", params={"date_from": "2026-10-01", "date_to": "2026-10-02"}, headers=auth).json()
    assert rep["total"]["gmv"] == 120000
    assert client.delete(f"/api/imports/{old['id']}", headers=auth, params={"confirm": "XOA"}).json()["alreadyDeleted"] is True
    # a stale client can never write facts of the deleted upload again (DB trigger)
    with db_session() as s:
        with pytest.raises(DBAPIError):
            s.execute(text("INSERT INTO fact_rows (workspace_id, channel, kind, key, payload, upload_id) "
                           "VALUES (:w,'tiktok','tiktokRows','zz','{}'::jsonb,:u)"),
                      {"w": auth["X-Workspace-Id"], "u": old["id"]})
            s.commit()
    assert new["rows_total"] == 2


def test_ads_period_overlap_needs_confirmation_and_replaces(client, auth):                     # FR-IMP-04
    camp = xlsx([["Tên chiến dịch", "Chi phí", "Trạng thái"], ["GMV Max MIU88", 1000, "Đang chạy"]])
    _, c1 = do_import(client, auth, camp, kind="tiktok_ads_video", name="v1.xlsx", period_start="2026-10-01", period_end="2026-10-10")
    assert c1().status_code == 200
    camp2 = xlsx([["Tên chiến dịch", "Chi phí", "Trạng thái"], ["GMV Max MIU88", 2000, "Đang chạy"]])
    p, c2 = do_import(client, auth, camp2, kind="tiktok_ads_video", name="v2.xlsx", period_start="2026-10-05", period_end="2026-10-15")
    assert p["overlaps"]
    assert c2().status_code == 409
    assert c2(replace_overlaps=True).status_code == 200
    rep = client.get("/api/pnl/tiktok", params={"date_from": "2026-10-05", "date_to": "2026-10-15"}, headers=auth).json()
    assert rep["ads"]["pool"] == pytest.approx(2000) and len(rep["ads"]["periods"]) == 1


# ------------------------------------------------------------------ manual days / snapshots

def test_manual_day_replaces_automatic_day(client, auth):                                       # AC-14
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    _, c = do_import(client, auth, tiktok_file())
    c()
    q = {"date_from": "2026-10-01", "date_to": "2026-10-01"}
    assert client.get("/api/pnl/tiktok", params=q, headers=auth).json()["total"]["gmv"] == 150000
    m = client.put("/api/pnl/manual-days", headers=auth, json={"date": "2026-10-01", "source_note": "Seller center", "gmv": 500000,
                                                               "settle": 400000, "cogs": 100000, "orders": 5})
    assert m.status_code == 200
    rep = client.get("/api/pnl/tiktok", params=q, headers=auth).json()
    assert rep["total"]["gmv"] == 500000 and rep["daily"][0]["source"] == "manual"
    client.put("/api/pnl/manual-days", headers=auth, json={"date": "2026-10-01", "enabled": False, "source_note": "tắt", "gmv": 500000,
                                                           "settle": 400000, "cogs": 100000, "version": m.json()["version"]})
    assert client.get("/api/pnl/tiktok", params=q, headers=auth).json()["total"]["gmv"] == 150000


def test_snapshot_is_frozen_and_closed_one_is_immutable(client, auth, costs, db_session):     # AC-13 / AC-20
    client.post("/api/retail/orders", headers=auth, json=order_body())
    q = {"channel": "retail", "date_from": "2026-11-01", "date_to": "2026-11-30"}
    s1 = client.post("/api/reports", headers=auth, json=q).json()
    assert s1["status"] == "saved" and s1["revision"] == 1
    client.post("/api/retail/orders", headers=auth, json=order_body(customer_name="B"))
    s2 = client.post("/api/reports", headers=auth, json=q).json()
    assert s2["revision"] == 2
    old = client.get(f"/api/reports/{s1['id']}", headers=auth).json()
    new = client.get(f"/api/reports/{s2['id']}", headers=auth).json()
    assert old["data"]["total"]["gmv"] == 371500 and new["data"]["total"]["gmv"] == 2 * 371500
    closed = client.post(f"/api/reports/{s1['id']}/close", headers=auth, json={})
    assert closed.json()["status"] == "closed"
    assert client.delete(f"/api/reports/{s1['id']}", headers=auth).status_code == 409
    with db_session() as s:        # even a raw SQL client is rejected by the trigger
        with pytest.raises(DBAPIError):
            s.execute(text("UPDATE snapshots SET title='hack' WHERE id=:i"), {"i": s1["id"]})
            s.commit()


def test_provisional_retail_or_shopee_report_cannot_be_closed(client, auth):
    s = client.post("/api/reports", headers=auth, json={"channel": "shopee", "date_from": "2026-11-01", "date_to": "2026-11-02"}).json()
    assert s["status"] == "provisional"
    assert client.post(f"/api/reports/{s['id']}/close", headers=auth, json={"acknowledge_provisional": True}).status_code == 409


def test_cashbook_is_independent_from_orders(client, auth, costs):                              # FR-FIN-01
    client.post("/api/retail/orders", headers=auth, json=order_body())
    assert client.get("/api/cashbook", headers=auth).json()["entries"] == []
    assert client.post("/api/cashbook", headers=auth, json={"date": "2026-11-20", "direction": "in", "amount": 100000, "channel": "retail"}).status_code == 201
    assert client.get("/api/cashbook", headers=auth).json()["net"] == 100000
