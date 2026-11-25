"""Returns module (Hàng hoàn / Reverse Operations): lifecycle, inspection invariants, restock idempotency, claims, import,
receiving, reconciliation, reports and permissions. Real PostgreSQL through the API."""
import io
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from openpyxl import Workbook

from app.models import FactRow
from app.models_inventory import StockMovement
from app.models_returns import ReturnCase

R = "/api/returns"
TODAY = date.today().isoformat()


def xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def cfg(client, auth):
    c = client.get(f"{R}/config", headers=auth).json()
    return {x["code"]: x["id"] for x in c["conditions"]}, {x["code"]: x["id"] for x in c["reasons"]}


def mk(client, auth, tracking="VN001", items=None, **kw):
    body = {"tracking_code": tracking, "order_channel": "shopee", "order_number": kw.pop("order_number", ""), "carrier": "SPX",
            "items": items if items is not None else [{"product_code": "miu25", "variation": "Đen M", "qty_expected": 2}], **kw}
    r = client.post(f"{R}/cases", headers=auth, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def case(client, auth, cid):
    r = client.get(f"{R}/cases/{cid}", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def receive(client, auth, code):
    r = client.post(f"{R}/receiving/scan", headers=auth, json={"code": code})
    assert r.status_code == 200, r.text
    return r.json()


def inspect_body(c, conds, *, good=None, damaged=0, missing=0, cond="nguyen_ven", item=0):
    it = c["items"][item]
    g = it["qty_expected"] - damaged - missing if good is None else good
    return {"version": c["version"], "items": [{"id": it["id"], "qty_received": g + damaged + missing, "qty_good": g, "qty_damaged": damaged,
                                                "qty_missing": missing, "condition_id": conds[cond]}]}


def to_inspected(client, auth, tracking="VN001", **kw):
    """expected -> received -> inspected (all good by default). Returns the case."""
    conds, _ = cfg(client, auth)
    c = mk(client, auth, tracking)
    receive(client, auth, tracking)
    c = case(client, auth, c["id"])
    r = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json=inspect_body(c, conds, **kw))
    assert r.status_code == 200, r.text
    return r.json()


def stock(client, auth, code="MIU25"):
    lv = {x["product_code"]: x["on_hand"] for x in client.get("/api/inventory/levels", headers=auth).json()}
    return lv.get(code, 0)


# ============================================================ configuration

def test_defaults_are_seeded_once_on_first_use(client, auth):
    c = client.get(f"{R}/config", headers=auth).json()
    labels = [x["label"] for x in c["conditions"]]
    assert labels == ["Nguyên vẹn", "Lỗi nhẹ", "Hư hỏng", "Thiếu hàng", "Sai hàng", "Mất kiện"]
    restock = {x["code"]: x["restockable"] for x in c["conditions"]}
    assert restock["nguyen_ven"] is True and restock["hu_hong"] is False and restock["mat_kien"] is False
    assert {"Khách đổi ý", "Sai size", "Lỗi sản xuất", "Giao thất bại", "Khách không nhận"} <= {x["label"] for x in c["reasons"]}
    assert {x["side"] for x in c["reasons"]} == {"customer", "seller", "carrier"}
    assert client.get(f"{R}/config", headers=auth).json()["conditions"] == c["conditions"]      # not seeded twice


def test_config_requires_manager_and_ops_can_read(client, auth, make_user):
    client.get(f"{R}/config", headers=auth)
    wh, mgr, acct = make_user("wh@example.com", "warehouse"), make_user("mgr@example.com", "manager"), make_user("acct@example.com", "accountant")
    body = {"code": "tra_ncc", "label": "Trả NCC", "restockable": False, "default_disposition": "supplier"}
    assert client.get(f"{R}/config", headers=wh).status_code == 200
    assert client.get(f"{R}/config", headers=acct).status_code == 200
    assert client.post(f"{R}/config/conditions", headers=wh, json=body).status_code == 403
    assert client.post(f"{R}/config/conditions", headers=acct, json=body).status_code == 403
    assert client.post(f"{R}/config/conditions", headers=mgr, json=body).status_code == 201


def test_condition_validation_conflicts_and_versions(client, auth):
    base = {"code": "tra_ncc", "label": "Trả NCC", "restockable": False, "default_disposition": "supplier"}
    ok = client.post(f"{R}/config/conditions", headers=auth, json=base)
    assert ok.status_code == 201 and ok.json()["version"] == 1
    assert client.post(f"{R}/config/conditions", headers=auth, json=base).status_code == 409                       # duplicate code
    assert client.post(f"{R}/config/conditions", headers=auth, json={**base, "code": "Bad Code"}).status_code == 422
    assert client.post(f"{R}/config/conditions", headers=auth, json={**base, "code": "x1", "default_disposition": "nope"}).status_code == 422
    r = client.post(f"{R}/config/conditions", headers=auth, json={**base, "code": "x2", "default_disposition": "restock", "restockable": False})
    assert r.status_code == 422 and "Nhập lại kho" in r.json()["detail"]["errors"][0]
    cid = ok.json()["id"]
    upd = client.put(f"{R}/config/conditions/{cid}", headers=auth, json={**base, "label": "Trả nhà cung cấp", "version": 1})
    assert upd.status_code == 200 and upd.json()["version"] == 2 and upd.json()["label"] == "Trả nhà cung cấp"
    stale = client.put(f"{R}/config/conditions/{cid}", headers=auth, json={**base, "version": 1})
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["version"] == 2
    off = client.put(f"{R}/config/conditions/{cid}", headers=auth, json={**base, "active": False, "version": 2})
    assert off.json()["active"] is False


def test_reason_crud_and_side_validation(client, auth):
    r = client.post(f"{R}/config/reasons", headers=auth, json={"code": "hang_gia", "label": "Nghi hàng giả", "side": "customer"})
    assert r.status_code == 201
    assert client.post(f"{R}/config/reasons", headers=auth, json={"code": "hang_gia", "label": "x", "side": "customer"}).status_code == 409
    assert client.post(f"{R}/config/reasons", headers=auth, json={"code": "abc", "label": "x", "side": "alien"}).status_code == 422
    up = client.put(f"{R}/config/reasons/{r.json()['id']}", headers=auth, json={"code": "hang_gia", "label": "Hàng giả", "side": "seller", "version": 1})
    assert up.status_code == 200 and up.json()["side"] == "seller"
    assert client.put(f"{R}/config/reasons/{r.json()['id']}", headers=auth, json={"code": "hang_gia", "label": "x", "side": "seller", "version": 1}).status_code == 409


def test_inactive_condition_cannot_be_chosen_in_inspection(client, auth):
    conds, _ = cfg(client, auth)
    cond = [c for c in client.get(f"{R}/config", headers=auth).json()["conditions"] if c["code"] == "loi_nhe"][0]
    client.put(f"{R}/config/conditions/{cond['id']}", headers=auth, json={**cond, "active": False})
    c = mk(client, auth)
    receive(client, auth, "VN001")
    c = case(client, auth, c["id"])
    r = client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=inspect_body(c, conds, cond="loi_nhe"))
    assert r.status_code == 422 and "ngừng sử dụng" in r.json()["detail"]["message"]


# ============================================================ cases & lifecycle

def test_create_case_numbers_and_duplicates(client, auth):
    a = mk(client, auth, "VN001")
    b = mk(client, auth, "VN002")
    prefix = f"RT-{date.today():%Y%m%d}-"
    assert (a["number"], b["number"]) == (prefix + "001", prefix + "002")
    assert a["status"] == "expected" and a["source"] == "manual" and a["version"] == 1
    assert a["items"][0]["product_code"] == "MIU25" and a["items"][0]["qty_expected"] == 2
    dup = client.post(f"{R}/cases", headers=auth, json={"tracking_code": " vn001 ", "items": []})
    assert dup.status_code == 409 and dup.json()["detail"]["current"]["number"] == a["number"]
    assert client.post(f"{R}/cases", headers=auth, json={"items": []}).status_code == 422
    assert client.post(f"{R}/cases", headers=auth, json={"tracking_code": "X", "warehouse_id": 999}).status_code == 422


def test_full_happy_path_with_stock_restock(client, auth):
    conds, reasons = cfg(client, auth)
    c = mk(client, auth, "VN001", reason_id=reasons["khach_doi_y"])
    assert c["reason_label"] == "Khách đổi ý" and c["reason_side"] == "customer"
    scan = receive(client, auth, "VN001")
    assert scan["result"] == "matched" and scan["case"]["status"] == "received" and scan["case"]["received_at"]
    c = case(client, auth, c["id"])
    saved = client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=inspect_body(c, conds, good=2))
    assert saved.status_code == 200 and saved.json()["status"] == "inspecting"
    c = saved.json()
    done = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json={"version": c["version"]})
    assert done.status_code == 200
    c = done.json()
    assert c["status"] == "inspected" and c["inspected_at"] and c["items"][0]["disposition"] == "restock"      # default of the condition
    assert c["items"][0]["variance"] == 0 and c["items"][0]["restock_remaining"] == 2
    assert stock(client, auth) == 0
    rs = client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={})
    assert rs.status_code == 200 and rs.json()["restock"]["qty"] == 2
    assert stock(client, auth) == 2
    c = rs.json()["case"]
    assert c["items"][0]["restocked_qty"] == 2
    res = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": c["version"]})
    assert res.status_code == 200 and res.json()["status"] == "resolved"
    cl = client.post(f"{R}/cases/{c['id']}/close", headers=auth, json={"version": res.json()["version"]})
    assert cl.status_code == 200 and cl.json()["status"] == "closed" and cl.json()["closed_at"]
    actions = [e["action"] for e in cl.json()["events"]]
    assert actions[::-1] == ["create", "receive", "inspect_save", "inspect_complete", "restock", "resolve", "close"]


def test_restock_writes_ledger_movement_with_reference(client, auth, db_session):
    c = to_inspected(client, auth)
    client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={})
    with db_session() as s:
        mv = s.query(StockMovement).all()
    assert len(mv) == 1
    assert (mv[0].reason, mv[0].qty, mv[0].product_code, mv[0].ref_type, mv[0].ref_id) == ("return_restock", 2, "MIU25", "return_case", c["id"])
    assert mv[0].ref_key == f"return_restock:{c['items'][0]['id']}:2"
    assert "RT-" in mv[0].note


def test_forbidden_transitions(client, auth):
    conds, _ = cfg(client, auth)
    c = mk(client, auth)
    v = {"version": c["version"]}
    # expected: cannot inspect, resolve, close
    r = client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=inspect_body(c, conds))
    assert r.status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json=v).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json=v).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/close", headers=auth, json=v).status_code == 409
    # cannot receive twice manually
    ok = client.post(f"{R}/cases/{c['id']}/receive", headers=auth, json=v)
    assert ok.status_code == 200
    assert client.post(f"{R}/cases/{c['id']}/receive", headers=auth, json={"version": ok.json()["version"]}).status_code == 409
    # received: cannot resolve / set dispositions
    assert client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": ok.json()["version"]}).status_code == 409
    r = client.put(f"{R}/cases/{c['id']}/dispositions", headers=auth, json={"version": ok.json()["version"], "items": [{"id": c["items"][0]["id"], "disposition": "scrap"}]})
    assert r.status_code == 409


def test_cancel_needs_reason_and_blocks_after_inspection(client, auth):
    c = mk(client, auth)
    assert client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": 1, "note": ""}).status_code == 422
    cx = client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": 1, "note": "Khách báo nhầm"})
    assert cx.status_code == 200 and cx.json()["status"] == "cancelled" and "Khách báo nhầm" in cx.json()["note"]
    assert client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": 2, "note": "again"}).status_code == 409
    insp = to_inspected(client, auth, "VN002")
    assert client.post(f"{R}/cases/{insp['id']}/cancel", headers=auth, json={"version": insp["version"], "note": "muộn rồi"}).status_code == 409


def test_cancelled_case_scan_reports_not_receives(client, auth):
    c = mk(client, auth)
    client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": 1, "note": "hủy do trùng"})
    r = receive(client, auth, "VN001")
    assert r["result"] == "duplicate" and "Đã hủy" in r["message"]
    assert case(client, auth, c["id"])["status"] == "cancelled"


def test_version_conflict_returns_current_record(client, auth):
    c = mk(client, auth)
    ok = client.put(f"{R}/cases/{c['id']}", headers=auth, json={"version": 1, "carrier": "GHN"})
    assert ok.status_code == 200 and ok.json()["version"] == 2 and ok.json()["carrier"] == "GHN"
    stale = client.put(f"{R}/cases/{c['id']}", headers=auth, json={"version": 1, "carrier": "VTP"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["current"]["carrier"] == "GHN" and stale.json()["detail"]["current"]["version"] == 2
    assert client.put(f"{R}/cases/{c['id']}", headers=auth, json={"carrier": "VTP"}).status_code == 422       # version is mandatory


# ============================================================ inspection invariants

def test_inspection_invariant_good_damaged_missing_equal_received(client, auth):
    conds, _ = cfg(client, auth)
    c = mk(client, auth)
    receive(client, auth, "VN001")
    c = case(client, auth, c["id"])
    it = c["items"][0]
    bad = {"version": c["version"], "items": [{"id": it["id"], "qty_received": 3, "qty_good": 1, "qty_damaged": 1, "qty_missing": 0, "condition_id": conds["hu_hong"]}]}
    # saving progress is allowed with unfinished numbers, completing is not
    saved = client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=bad)
    assert saved.status_code == 200
    r = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json={"version": saved.json()["version"]})
    assert r.status_code == 422
    assert "phải bằng số thực nhận" in r.json()["detail"]["errors"][0] and "= 2" in r.json()["detail"]["errors"][0]
    assert case(client, auth, c["id"])["status"] == "inspecting"
    # good numbers complete it; variance vs expected (2) is physical 3 - 2 = +1
    c = saved.json()
    bad["items"][0].update(qty_good=2, qty_damaged=1)
    bad["version"] = c["version"]
    done = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json=bad)
    assert done.status_code == 200
    assert done.json()["items"][0]["variance"] == 1 and done.json()["totals"]["variance"] == 1


def test_inspection_rejects_negative_numbers_foreign_items_and_missing_condition(client, auth):
    conds, _ = cfg(client, auth)
    c = mk(client, auth)
    receive(client, auth, "VN001")
    c = case(client, auth, c["id"])
    it = c["items"][0]
    neg = {"version": c["version"], "items": [{"id": it["id"], "qty_received": 1, "qty_good": -1, "qty_damaged": 2, "qty_missing": 0, "condition_id": conds["hu_hong"]}]}
    assert client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=neg).status_code == 422
    alien = {"version": c["version"], "items": [{"id": 999999, "qty_received": 1, "qty_good": 1, "qty_damaged": 0, "qty_missing": 0}]}
    assert client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=alien).status_code == 422
    nocond = {"version": c["version"], "items": [{"id": it["id"], "qty_received": 2, "qty_good": 2, "qty_damaged": 0, "qty_missing": 0}]}
    r = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json=nocond)
    assert r.status_code == 422 and "chưa chọn tình trạng" in r.json()["detail"]["errors"][0]


def test_cannot_complete_inspection_without_lines(client, auth):
    c = mk(client, auth, "VN9", items=[])
    receive(client, auth, "VN9")
    c = case(client, auth, c["id"])
    r = client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json={"version": c["version"]})
    assert r.status_code == 422 and "chưa có dòng hàng" in r.json()["detail"]["errors"][0]


def test_lost_parcel_line_all_missing_and_default_disposition(client, auth):
    c = to_inspected(client, auth, good=0, missing=2, cond="mat_kien")
    it = c["items"][0]
    assert (it["qty_received"], it["qty_missing"], it["physical"], it["variance"]) == (2, 2, 0, -2)
    assert it["disposition"] == "claim"                                  # default disposition of "Mất kiện"


def test_damaged_condition_defaults_to_scrap_and_cannot_restock(client, auth):
    c = to_inspected(client, auth, good=0, damaged=2, cond="hu_hong")
    it = c["items"][0]
    assert it["disposition"] == "scrap"
    r = client.post(f"{R}/cases/{c['id']}/items/{it['id']}/restock", headers=auth, json={})
    assert r.status_code == 409                                         # disposition is scrap
    r = client.put(f"{R}/cases/{c['id']}/dispositions", headers=auth, json={"version": c["version"], "items": [{"id": it["id"], "disposition": "restock"}]})
    assert r.status_code == 422 and "không được phép nhập lại kho" in r.json()["detail"]["errors"][0]
    assert stock(client, auth) == 0


def test_add_and_remove_bench_lines(client, auth):
    c = mk(client, auth, "VN001")
    receive(client, auth, "VN001")
    c = case(client, auth, c["id"])
    added = client.post(f"{R}/cases/{c['id']}/items", headers=auth, params={"version": c["version"]}, json={"product_code": "man10", "qty_expected": 0})
    assert added.status_code == 201
    c = added.json()
    new = [i for i in c["items"] if i["product_code"] == "MAN10"][0]
    dup_expected = client.post(f"{R}/cases/{c['id']}/items", headers=auth, params={"version": c["version"]}, json={"product_code": "MIU25", "variation": "Đen M", "qty_expected": 1})
    assert dup_expected.status_code == 409
    # a line that was expected cannot be deleted, a bench line can
    exp = [i for i in c["items"] if i["product_code"] == "MIU25"][0]
    assert client.delete(f"{R}/cases/{c['id']}/items/{exp['id']}", headers=auth, params={"version": c["version"]}).status_code == 409
    rm = client.delete(f"{R}/cases/{c['id']}/items/{new['id']}", headers=auth, params={"version": c["version"]})
    assert rm.status_code == 200 and [i["product_code"] for i in rm.json()["items"]] == ["MIU25"]


def test_reopen_inspection_resets_dispositions_unless_restocked(client, auth):
    c = to_inspected(client, auth)
    r = client.post(f"{R}/cases/{c['id']}/inspection/reopen", headers=auth, json={"version": c["version"]})
    assert r.status_code == 200 and r.json()["status"] == "inspecting" and r.json()["items"][0]["disposition"] == "pending"
    c = to_inspected(client, auth, "VN002")
    client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={})
    c = case(client, auth, c["id"])
    r = client.post(f"{R}/cases/{c['id']}/inspection/reopen", headers=auth, json={"version": c["version"]})
    assert r.status_code == 409


# ============================================================ restock rules

def test_restock_is_idempotent_and_never_exceeds_good(client, auth):
    c = to_inspected(client, auth, good=2)
    iid = c["items"][0]["id"]
    url = f"{R}/cases/{c['id']}/items/{iid}/restock"
    over = client.post(url, headers=auth, json={"qty": 3})
    assert over.status_code == 422 and "Chỉ còn 2" in over.json()["detail"]["message"]
    assert client.post(url, headers=auth, json={"qty": 0}).status_code == 422
    first = client.post(url, headers=auth, json={})
    assert first.status_code == 200 and stock(client, auth) == 2
    again = client.post(url, headers=auth, json={})                     # double click / retry: nothing more moves
    assert again.status_code == 409 and stock(client, auth) == 2


def test_partial_restocks_use_distinct_keys_and_sum_up(client, auth, db_session):
    c = to_inspected(client, auth, good=2)
    iid = c["items"][0]["id"]
    url = f"{R}/cases/{c['id']}/items/{iid}/restock"
    assert client.post(url, headers=auth, json={"qty": 1}).status_code == 200
    assert stock(client, auth) == 1
    r = client.get(f"{R}/cases/{c['id']}", headers=auth).json()
    assert r["items"][0]["restocked_qty"] == 1 and r["items"][0]["restock_remaining"] == 1
    # cannot resolve while good units are still waiting
    res = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": r["version"]})
    assert res.status_code == 422 and "chưa nhập kho" in res.json()["detail"]["errors"][0]
    assert client.post(url, headers=auth, json={"qty": 1}).status_code == 200
    assert stock(client, auth) == 2
    with db_session() as s:
        keys = sorted(m.ref_key for m in s.query(StockMovement).all())
    assert keys == [f"return_restock:{iid}:1", f"return_restock:{iid}:2"]


def test_restock_idempotency_key_prevents_duplicate_ledger_rows(client, auth, db_session):
    """Even if restocked_qty were lost (e.g. a restored backup) a replay of the same key does not move stock twice."""
    c = to_inspected(client, auth, good=2)
    iid = c["items"][0]["id"]
    client.post(f"{R}/cases/{c['id']}/items/{iid}/restock", headers=auth, json={})
    with db_session() as s:                                              # simulate the counter being reset
        from app.models_returns import ReturnItem
        it = s.get(ReturnItem, iid)
        it.restocked_qty = 0
        s.commit()
    r = client.post(f"{R}/cases/{c['id']}/items/{iid}/restock", headers=auth, json={})
    assert r.status_code == 200 and stock(client, auth) == 2             # still 2, the replay was detected
    with db_session() as s:
        assert s.query(StockMovement).count() == 1


def test_restock_of_pending_item_sets_disposition_and_needs_good_units(client, auth):
    c = to_inspected(client, auth, good=0, missing=2, cond="thieu_hang")   # restockable condition but nothing good
    iid = c["items"][0]["id"]
    assert c["items"][0]["disposition"] == "pending"
    r = client.post(f"{R}/cases/{c['id']}/items/{iid}/restock", headers=auth, json={})
    assert r.status_code == 422 and "không có hàng tốt" in r.json()["detail"]["message"]


def test_restock_updates_warehouse_and_checks_ownership(client, auth):
    wh = client.post("/api/master/warehouses", headers=auth, json={"code": "KHO1", "name": "Kho chính"})
    assert wh.status_code in (200, 201), wh.text
    c = to_inspected(client, auth)
    r = client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={"warehouse_id": wh.json()["id"]})
    assert r.status_code == 200 and r.json()["case"]["warehouse_id"] == wh.json()["id"]
    assert client.post(f"{R}/cases/{c['id']}/items/999999/restock", headers=auth, json={}).status_code == 404


def test_resolve_requires_disposition_and_closed_is_immutable(client, auth):
    conds, _ = cfg(client, auth)
    c = to_inspected(client, auth, good=1, damaged=1, cond="sai_hang")     # "Sai hàng": default disposition pending
    it = c["items"][0]
    assert it["disposition"] == "pending"
    r = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": c["version"]})
    assert r.status_code == 422 and "chưa chọn hướng xử lý" in r.json()["detail"]["errors"][0]
    d = client.put(f"{R}/cases/{c['id']}/dispositions", headers=auth, json={"version": c["version"], "items": [{"id": it["id"], "disposition": "supplier", "note": "Trả NCC lô lỗi"}]})
    assert d.status_code == 200 and d.json()["items"][0]["disposition"] == "supplier" and d.json()["items"][0]["note"] == "Trả NCC lô lỗi"
    assert client.put(f"{R}/cases/{c['id']}/dispositions", headers=auth, json={"version": d.json()["version"], "items": [{"id": it["id"], "disposition": "pending"}]}).status_code == 422
    res = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": d.json()["version"]})
    assert res.status_code == 200
    closed = client.post(f"{R}/cases/{c['id']}/close", headers=auth, json={"version": res.json()["version"]}).json()
    v = closed["version"]
    assert client.put(f"{R}/cases/{c['id']}", headers=auth, json={"version": v, "note": "sửa"}).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/items", headers=auth, params={"version": v}, json={"product_code": "X"}).status_code == 409
    assert client.put(f"{R}/cases/{c['id']}/dispositions", headers=auth, json={"version": v, "items": [{"id": it["id"], "disposition": "scrap"}]}).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/claim", headers=auth, json={"version": v, "amount": 1000, "note": "x"}).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/reopen", headers=auth, json={"version": v}).status_code == 409
    assert client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": v, "note": "không được"}).status_code == 409
    assert case(client, auth, c["id"])["version"] == v                   # nothing changed


def test_reopen_resolved_case_goes_back_to_inspected(client, auth):
    c = to_inspected(client, auth)
    client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={})
    c = case(client, auth, c["id"])
    res = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": c["version"]}).json()
    back = client.post(f"{R}/cases/{c['id']}/reopen", headers=auth, json={"version": res["version"]})
    assert back.status_code == 200 and back.json()["status"] == "inspected" and back.json()["resolved_at"] is None


# ============================================================ claims

def test_claim_workflow_file_approve_pay_and_close_guard(client, auth):
    c = to_inspected(client, auth, good=0, damaged=2, cond="hu_hong")
    url = f"{R}/cases/{c['id']}/claim"
    assert client.post(url, headers=auth, json={"version": c["version"], "amount": 0, "note": "x"}).status_code == 422          # amount
    assert client.post(url, headers=auth, json={"version": c["version"], "amount": 50000, "note": " "}).status_code == 422      # evidence note
    filed = client.post(url, headers=auth, json={"version": c["version"], "amount": 120000, "note": "Móp hộp, có ảnh", "evidence": "IMG_001, biên bản"})
    assert filed.status_code == 200
    f = filed.json()
    assert (f["claim_status"], f["claim_amount"], f["claim_evidence"]) == ("filed", 120000, "IMG_001, biên bản")
    assert client.post(url, headers=auth, json={"version": f["version"], "amount": 5, "note": "x"}).status_code == 409           # already filed
    assert client.post(f"{url}/paid", headers=auth, json={"version": f["version"]}).status_code == 409                             # not approved yet
    assert client.post(f"{url}/decision", headers=auth, json={"version": f["version"], "decision": "paid"}).status_code == 409
    ok = client.post(f"{url}/decision", headers=auth, json={"version": f["version"], "decision": "approved", "note": "SPX đồng ý"}).json()
    assert ok["claim_status"] == "approved"
    # resolve, but cannot close while the claim is not settled
    res = client.post(f"{R}/cases/{c['id']}/resolve", headers=auth, json={"version": ok["version"]}).json()
    assert res["status"] == "resolved"
    blocked = client.post(f"{R}/cases/{c['id']}/close", headers=auth, json={"version": res["version"]})
    assert blocked.status_code == 409 and "khiếu nại" in blocked.json()["detail"]["message"].lower()
    paid = client.post(f"{url}/paid", headers=auth, json={"version": res["version"], "paid_amount": 100000}).json()
    assert (paid["claim_status"], paid["claim_paid_amount"]) == ("paid", 100000)
    assert client.post(f"{R}/cases/{c['id']}/close", headers=auth, json={"version": paid["version"]}).json()["status"] == "closed"


def test_claim_rejected_can_be_refiled(client, auth):
    c = to_inspected(client, auth, good=0, damaged=2, cond="hu_hong")
    url = f"{R}/cases/{c['id']}/claim"
    f = client.post(url, headers=auth, json={"version": c["version"], "amount": 90000, "note": "n"}).json()
    rj = client.post(f"{url}/decision", headers=auth, json={"version": f["version"], "decision": "rejected", "note": "Thiếu ảnh"}).json()
    assert rj["claim_status"] == "rejected" and "Thiếu ảnh" in rj["claim_note"]
    again = client.post(url, headers=auth, json={"version": rj["version"], "amount": 90000, "note": "Bổ sung ảnh", "evidence": "IMG_2"})
    assert again.status_code == 200 and again.json()["claim_status"] == "filed"


# ============================================================ receiving

def test_scan_matches_duplicate_and_unmatched(client, auth):
    c = mk(client, auth, "VN001", order_number="2611ABC")
    r1 = receive(client, auth, "vn001 ")                                # case/space insensitive
    assert r1["result"] == "matched" and r1["case"]["id"] == c["id"]
    r2 = receive(client, auth, "VN001")
    assert r2["result"] == "duplicate" and "đã quét" in r2["message"] and r2["case"]["id"] == c["id"]
    r3 = receive(client, auth, "ZZ-NOPE")
    assert r3["result"] == "unmatched" and r3["case"]["unmatched"] is True and r3["case"]["status"] == "received" and r3["case"]["source"] == "scan"
    assert r3["case"]["items"] == []
    assert receive(client, auth, "ZZ-NOPE")["result"] == "duplicate"    # the unmatched parcel is not created twice
    assert client.post(f"{R}/receiving/scan", headers=auth, json={"code": "   "}).status_code == 422
    assert client.get(f"{R}/cases", headers=auth, params={"unmatched": "true"}).json()["total"] == 1


def test_scan_by_order_number_when_case_has_no_tracking(client, auth):
    mk(client, auth, "", order_number="2611ORDER1")
    r = receive(client, auth, "2611order1")
    assert r["result"] == "matched" and r["case"]["order_number"] == "2611ORDER1"


def test_pending_list_has_age_and_oldest_first(client, auth, db_session):
    a, b = mk(client, auth, "VN001"), mk(client, auth, "VN002")
    mk(client, auth, "VN003")
    receive(client, auth, "VN001")
    receive(client, auth, "VN002")
    with db_session() as s:
        s.get(ReturnCase, uuid.UUID(b["id"])).received_at = datetime.now(timezone.utc) - timedelta(days=5)
        s.commit()
    p = client.get(f"{R}/receiving/pending", headers=auth).json()
    assert [x["tracking_code"] for x in p["items"]] == ["VN002", "VN001"]
    assert [x["age_days"] for x in p["items"]] == [5, 0]
    assert p["expected_waiting"] == 1
    buckets = {x["bucket"]: x["count"] for x in p["ageing"]}
    assert buckets["0-3"] == 1 and buckets["4-7"] == 1
    recent = client.get(f"{R}/receiving/recent", headers=auth).json()
    assert [x["code"] for x in recent][:2] == ["VN002", "VN001"] and {x["result"] for x in recent} == {"matched"}
    assert a["id"]


def test_inspection_queue_lists_received_and_inspecting(client, auth):
    conds, _ = cfg(client, auth)
    c = mk(client, auth, "VN001")
    mk(client, auth, "VN002")
    receive(client, auth, "VN001")
    q = client.get(f"{R}/inspection/queue", headers=auth).json()["items"]
    assert [x["tracking_code"] for x in q] == ["VN001"]
    c = case(client, auth, c["id"])
    client.put(f"{R}/cases/{c['id']}/inspection", headers=auth, json=inspect_body(c, conds))
    assert [x["status"] for x in client.get(f"{R}/inspection/queue", headers=auth).json()["items"]] == ["inspecting"]
    assert client.get(f"{R}/inspection/queue", headers=auth, params={"q": "NOPE"}).json()["items"] == []


# ============================================================ import from a file

HEAD = ["Mã vận đơn", "Mã đơn hàng", "Kênh", "Lý do hoàn", "SKU", "Số lượng", "Ngày hoàn"]


def upload(client, auth, path, data, name="hoan.xlsx", **form):
    return client.post(f"{R}/import/file/{path}", headers=auth, data=form, files={"file": (name, data)})


def test_import_file_preview_then_commit_is_idempotent(client, auth):
    data = xlsx([["Báo cáo hoàn tháng 11"], HEAD,
                 ["SPX001", "2611A", "Shopee", "Khách đổi ý", "MIU25-SET", 2, "2026-11-05"],
                 ["SPX001", "2611A", "Shopee", "Khách đổi ý", "MIU68-COC", 1, "2026-11-05"],
                 ["SPX002", "2611B", "TikTok Shop", "Sai size", "MIU88", 1, "05/11/2026"],
                 ["SPX001", "2611A", "Shopee", "Khách đổi ý", "MIU25-SET", 2, "2026-11-05"],   # repeated line in the same file
                 [None, None, None, None, "MIU1", 1, None],                                     # no tracking and no order
                 ["SPX003", "2611C", "Shopee", "Khác", "MIU9", "abc", None]])                   # bad quantity
    prev = upload(client, auth, "preview", data)
    assert prev.status_code == 200, prev.text
    p = prev.json()
    assert p["header_row"] == 2 and p["rows"] == 6 and p["duplicate_rows"] == 1
    assert p["summary"] == {"new_cases": 2, "add_items_cases": 0, "existing_cases": 0, "new_units": 4, "new_items": 3}
    assert [e["row"] for e in p["errors"]] == [7, 8] and "Thiếu cả mã vận đơn" in p["errors"][0]["message"]
    assert client.get(f"{R}/cases", headers=auth).json()["total"] == 0          # preview never writes
    com = upload(client, auth, "commit", data)
    assert com.status_code == 200 and (com.json()["created"], com.json()["skipped_existing"]) == (2, 0)
    cases = client.get(f"{R}/cases", headers=auth, params={"order": "oldest"}).json()["items"]
    by = {c["tracking_code"]: c for c in cases}
    assert by["SPX001"]["source"] == "import" and by["SPX001"]["status"] == "expected" and by["SPX001"]["return_date"] == "2026-11-05"
    assert by["SPX001"]["reason_label"] == "Khách đổi ý" and by["SPX001"]["order_channel"] == "shopee"
    assert [(i["product_code"], i["qty_expected"]) for i in by["SPX001"]["items"]] == [("MIU25-SET", 2), ("MIU68-COC", 1)]
    assert by["SPX002"]["order_channel"] == "tiktok" and by["SPX002"]["return_date"] == "2026-11-05" and by["SPX002"]["reason_label"] == "Sai size"
    again = upload(client, auth, "commit", data).json()
    assert (again["created"], again["items_added"], again["skipped_existing"]) == (0, 0, 2)
    assert client.get(f"{R}/cases", headers=auth).json()["total"] == 2
    assert upload(client, auth, "preview", data).json()["summary"]["existing_cases"] == 2


def test_import_adds_new_lines_to_existing_expected_case_only(client, auth):
    first = xlsx([HEAD, ["SPX001", "2611A", "Shopee", "", "MIU25-SET", 2, "2026-11-05"]])
    upload(client, auth, "commit", first)
    more = xlsx([HEAD, ["SPX001", "2611A", "Shopee", "", "MIU25-SET", 2, "2026-11-05"], ["SPX001", "2611A", "Shopee", "", "MIU68-COC", 1, "2026-11-05"]])
    assert upload(client, auth, "preview", more).json()["summary"]["add_items_cases"] == 1
    r = upload(client, auth, "commit", more).json()
    assert (r["created"], r["items_added"]) == (0, 1)
    c = client.get(f"{R}/cases", headers=auth).json()["items"][0]
    assert [i["product_code"] for i in c["items"]] == ["MIU25-SET", "MIU68-COC"]
    receive(client, auth, "SPX001")                                      # once received, the file can no longer change the lines
    third = xlsx([HEAD, ["SPX001", "2611A", "Shopee", "", "MIU99", 1, "2026-11-05"]])
    r = upload(client, auth, "commit", third).json()
    assert (r["created"], r["items_added"], r["skipped_existing"]) == (0, 0, 1)


def test_import_matches_existing_case_by_order_number_when_tracking_differs(client, auth):
    mk(client, auth, "", order_number="2611A", items=[{"product_code": "MIU25", "variation": "", "qty_expected": 1}])
    r = upload(client, auth, "commit", xlsx([HEAD, ["NEWTRACK", "2611A", "Shopee", "", "MIU25", 1, None]]))
    assert r.json()["created"] == 0 and r.json()["skipped_existing"] == 1


def test_import_csv_semicolon_and_flexible_headers(client, auth):
    csv = "Tracking;Order ID;Platform;Reason;Product;Qty;Date\nT1;O1;Shopee;Sai size;MIU25;3;2026-11-07\n".encode("utf-8")
    r = upload(client, auth, "commit", csv, name="returns.csv")
    assert r.status_code == 200 and r.json()["created"] == 1
    c = client.get(f"{R}/cases", headers=auth).json()["items"][0]
    assert (c["tracking_code"], c["order_number"], c["items"][0]["qty_expected"], c["reason_label"]) == ("T1", "O1", 3, "Sai size")


def test_import_defaults_quantity_and_channel_and_handles_excel_numbers(client, auth):
    data = xlsx([["Mã vận đơn", "Sản phẩm"], [8800123456.0, "MIU25"]])
    r = upload(client, auth, "commit", data, default_channel="Shopee")
    assert r.status_code == 200
    c = client.get(f"{R}/cases", headers=auth).json()["items"][0]
    assert c["tracking_code"] == "8800123456" and c["order_channel"] == "shopee" and c["items"][0]["qty_expected"] == 1
    assert c["return_date"] == TODAY


def test_import_rejects_unreadable_or_headerless_files(client, auth):
    assert upload(client, auth, "preview", b"not a workbook", name="x.xlsx").status_code == 422
    assert upload(client, auth, "preview", b"hello", name="x.pdf").status_code == 422
    nohead = upload(client, auth, "preview", xlsx([["a", "b"], [1, 2]]))
    assert nohead.status_code == 422 and "Mã vận đơn" in nohead.json()["detail"]
    allbad = xlsx([HEAD, [None, None, None, None, "MIU1", 1, None]])
    r = upload(client, auth, "commit", allbad)
    assert r.status_code == 422


def test_import_requires_write_role(client, auth, make_user):
    acct = make_user("acct@example.com", "accountant")
    wh = make_user("wh@example.com", "warehouse")
    data = xlsx([HEAD, ["SPX1", "O1", "Shopee", "", "MIU25", 1, None]])
    assert upload(client, acct, "preview", data).status_code == 403
    assert upload(client, wh, "commit", data).status_code == 200


# ============================================================ import from orders

def add_facts(db_session, auth, kind, rows):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        for i, (d, payload) in enumerate(rows):
            s.add(FactRow(workspace_id=ws, channel="shopee" if kind == "shopeeRows" else "tiktok", kind=kind, key=f"{kind}-{i}-{d}",
                          row_date=date.fromisoformat(d), payload=payload))
        s.commit()


def shopee_row(order, status, title="Áo MIU25", qty=2, returned=0, ret="", sku="MIU25-SET", variation="Đen M", **extra):
    return {"Mã đơn hàng": order, "Trạng Thái Đơn Hàng": status, "Trạng thái Trả hàng/Hoàn tiền": ret, "Tên sản phẩm": title, "Tên phân loại hàng": variation,
            "SKU phân loại hàng": sku, "Số lượng": qty, "Số lượng sản phẩm được hoàn trả": returned, **extra}


def test_create_expected_returns_from_orders_preview_commit_and_no_duplicates(client, auth, db_session):
    add_facts(db_session, auth, "shopeeRows", [
        ("2026-11-03", shopee_row("SH1", "Hoàn thành", qty=3, returned=2, ret="Đã chấp thuận yêu cầu", **{"Mã vận đơn": "SPXVN1", "Lý do trả hàng": "Sai size",
                                                                                                          "Đơn Vị Vận Chuyển": "SPX Express"})),
        ("2026-11-03", shopee_row("SH1", "Hoàn thành", title="Áo MAN10", qty=1, sku="MAN10-A", ret="Đã chấp thuận yêu cầu")),
        ("2026-11-04", shopee_row("SH2", "Hoàn thành", ret="Không")),                          # not a return
        ("2026-11-05", shopee_row("SH3", "Đã hủy", qty=1)),                                     # cancelled
    ])
    add_facts(db_session, auth, "tiktokRows", [
        ("2026-11-06", {"ID đơn hàng/điều chỉnh": "TT1", "Tổng doanh thu": 0, "Số lượng": 1, "Tên sản phẩm": "Áo MIU88", "Tên SKU": "Đen M",
                        "Tổng phụ của khoản hoàn tiền sau giảm giá của người bán": -90000}),
        ("2026-11-06", {"ID đơn hàng/điều chỉnh": "TT2", "Tổng doanh thu": 150000, "Số lượng": 1, "Tên sản phẩm": "Áo MIU88", "Tên SKU": "Trắng"}),
    ])
    q = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    prev = client.get(f"{R}/import/orders/preview", headers=auth, params=q).json()
    assert prev["total_orders"] == 2 and prev["summary"]["new_cases"] == 2 and "chưa có kết nối API" in prev["source"]
    g = {x["order_number"]: x for x in prev["groups"]}
    assert g["SH1"]["tracking_code"] == "SPXVN1" and g["SH1"]["carrier"] == "SPX Express" and g["SH1"]["reason_text"] == "Sai size"
    assert [(i["product_code"], i["qty"]) for i in g["SH1"]["items"]] == [("MAN10", 1), ("MIU25", 2)]       # returned qty column (2) wins over qty (3)
    assert g["TT1"]["order_channel"] == "tiktok" and g["TT1"]["items"][0]["product_code"] == "MIU88"
    with_cancel = client.get(f"{R}/import/orders/preview", headers=auth, params={**q, "include_cancelled": "true"}).json()
    assert with_cancel["total_orders"] == 3
    assert client.get(f"{R}/cases", headers=auth).json()["total"] == 0
    r = client.post(f"{R}/import/orders/commit", headers=auth, json=q)
    assert r.status_code == 200 and r.json()["created"] == 2
    cs = {c["order_number"]: c for c in client.get(f"{R}/cases", headers=auth).json()["items"]}
    assert cs["SH1"]["source"] == "orders" and cs["SH1"]["return_date"] == "2026-11-03" and cs["SH1"]["reason_label"] == "Sai size"
    assert cs["SH1"]["tracking_code"] == "SPXVN1"
    again = client.post(f"{R}/import/orders/commit", headers=auth, json=q).json()
    assert (again["created"], again["skipped_existing"]) == (0, 2)
    # scanning the Shopee tracking code matches the order-derived case
    assert receive(client, auth, "SPXVN1")["result"] == "matched"
    assert client.post(f"{R}/import/orders/commit", headers=auth, json={**q, "channels": ["shopee"], "keys": ["nope"]}).status_code == 422


def test_orders_import_selected_keys_and_period_validation(client, auth, db_session):
    add_facts(db_session, auth, "shopeeRows", [("2026-11-03", shopee_row("SH1", "Hoàn thành", ret="Đã hoàn tiền")),
                                               ("2026-11-04", shopee_row("SH9", "Hoàn thành", ret="Đã hoàn tiền"))])
    q = {"date_from": "2026-11-01", "date_to": "2026-11-30", "channels": ["shopee"]}
    r = client.post(f"{R}/import/orders/commit", headers=auth, json={**q, "keys": ["O:shopee:SH9"]})
    assert r.json()["created"] == 1
    assert [c["order_number"] for c in client.get(f"{R}/cases", headers=auth).json()["items"]] == ["SH9"]
    assert client.post(f"{R}/import/orders/commit", headers=auth, json={"date_from": "2026-12-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{R}/import/orders/preview", headers=auth, params={"date_from": "2025-01-01", "date_to": "2026-11-30"}).status_code == 422   # > 400 days


# ============================================================ reports & return rate

def seed_sales_and_returns(client, auth, db_session):
    """10 MIU88 sold on TikTok (2026-11-10) and 5 on Shopee (2026-11-11); MIU88 costs 30.000 per unit."""
    ws = uuid.UUID(auth["X-Workspace-Id"])
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 30000})
    add_facts(db_session, auth, "tiktokRows", [
        ("2026-11-10", {"ID đơn hàng/điều chỉnh": "TT1", "Tổng doanh thu": 500000, "Số lượng": 6, "Tên sản phẩm": "Áo MIU88", "Tên SKU": "Đen"}),
        ("2026-11-10", {"ID đơn hàng/điều chỉnh": "TT2", "Tổng doanh thu": 400000, "Số lượng": 4, "Tên sản phẩm": "Áo MIU88", "Tên SKU": "Trắng"})])
    add_facts(db_session, auth, "shopeeRows", [("2026-11-11", shopee_row("SH1", "Hoàn thành", title="Áo MIU88", qty=5, sku="MIU88-D"))])
    _, reasons = cfg(client, auth)
    a = mk(client, auth, "T1", order_channel="tiktok", reason_id=reasons["sai_size"], return_date="2026-11-12", carrier="GHN",
           items=[{"product_code": "MIU88", "variation": "Đen", "qty_expected": 2}])
    b = mk(client, auth, "T2", order_channel="shopee", reason_id=reasons["hu_hong_van_chuyen"], return_date="2026-11-19", carrier="SPX",
           items=[{"product_code": "MIU88-D", "variation": "", "qty_expected": 3}])
    mk(client, auth, "T3", order_channel="shopee", return_date="2026-12-20", carrier="SPX", items=[{"product_code": "MIU88", "qty_expected": 9}])   # outside the period
    assert ws
    return a, b


def test_return_rate_and_value_use_hand_computed_numbers(client, auth, db_session):
    a, b = seed_sales_and_returns(client, auth, db_session)
    conds, _ = cfg(client, auth)
    # case A: 2 good -> restocked; case B: 3 expected, 1 good (restock), 1 damaged, 1 missing
    receive(client, auth, "T1")
    receive(client, auth, "T2")
    ca = case(client, auth, a["id"])
    client.post(f"{R}/cases/{ca['id']}/inspection/complete", headers=auth, json=inspect_body(ca, conds, good=2))
    cb = case(client, auth, b["id"])
    it = cb["items"][0]
    body = {"version": cb["version"], "items": [{"id": it["id"], "qty_received": 3, "qty_good": 1, "qty_damaged": 1, "qty_missing": 1, "condition_id": conds["nguyen_ven"]}]}
    assert client.post(f"{R}/cases/{cb['id']}/inspection/complete", headers=auth, json=body).status_code == 200
    ca = case(client, auth, a["id"])
    client.post(f"{R}/cases/{ca['id']}/items/{ca['items'][0]['id']}/restock", headers=auth, json={})
    cb = case(client, auth, b["id"])
    client.post(f"{R}/cases/{cb['id']}/items/{cb['items'][0]['id']}/restock", headers=auth, json={})
    ov = client.get(f"{R}/reports/overview", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    t = ov["totals"]
    assert t["cases"] == 2 and t["returned_units"] == 5 and t["units_sold"] == 15
    assert t["return_rate"] == pytest.approx(5 / 15, abs=1e-4)
    assert t["inspected_physical_units"] == 2 + 2 and t["restocked_units"] == 3                       # B physical = good 1 + damaged 1
    assert t["recovery_rate"] == pytest.approx(3 / 4)
    assert (t["damaged_units"], t["missing_units"]) == (1, 1)
    assert t["value_lost_estimate"] == 2 * 30000 and t["value_recovered_estimate"] == 3 * 30000        # (1 damaged + 1 missing) x 30.000
    assert t["lines_without_cost"] == 0 and any("ước tính" in n for n in ov["notes"])
    ch = {r["name"]: r for r in ov["by_channel"]}
    assert (ch["tiktok"]["returned_units"], ch["tiktok"]["units_sold"], ch["tiktok"]["return_rate"]) == (2, 10, 0.2)
    assert (ch["shopee"]["returned_units"], ch["shopee"]["units_sold"], ch["shopee"]["return_rate"]) == (3, 5, 0.6)
    prod = {r["name"]: r for r in ov["by_product"]}
    assert (prod["MIU88"]["returned_units"], prod["MIU88"]["units_sold"]) == (5, 15)                     # MIU88-D is folded into the family
    reasons = {r["name"]: r for r in ov["by_reason"]}
    assert reasons["Sai size"]["returned_units"] == 2 and reasons["Sai size"]["share"] == pytest.approx(0.4)
    assert reasons["Hư hỏng khi vận chuyển"]["side"] == "carrier"
    car = {r["name"]: r for r in ov["by_carrier"]}
    assert car["GHN"]["returned_units"] == 2 and car["SPX"]["returned_units"] == 3 and car["SPX"]["lost_units"] == 2
    weeks = {w["week"]: w for w in ov["by_week"]}
    assert weeks["2026-11-09"]["units_sold"] == 15 and weeks["2026-11-09"]["returned_units"] == 2          # 12/11 is Thursday of the week of 09/11
    assert weeks["2026-11-16"]["returned_units"] == 3 and weeks["2026-11-16"]["return_rate"] is None     # nothing sold that week


def test_return_rate_is_none_without_sales_and_cost_gaps_are_counted(client, auth):
    c = mk(client, auth, "T1", items=[{"product_code": "NOCOST1", "qty_expected": 2}], return_date="2026-11-12")
    conds, _ = cfg(client, auth)
    receive(client, auth, "T1")
    c = case(client, auth, c["id"])
    client.post(f"{R}/cases/{c['id']}/inspection/complete", headers=auth, json=inspect_body(c, conds, good=0, damaged=2, cond="hu_hong"))
    t = client.get(f"{R}/reports/overview", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()["totals"]
    assert t["returned_units"] == 2 and t["units_sold"] == 0 and t["return_rate"] is None
    assert t["lines_without_cost"] == 1 and t["value_lost_estimate"] == 0


def test_report_excludes_cancelled_and_validates_period(client, auth):
    c = mk(client, auth, "T1", return_date="2026-11-12")
    client.post(f"{R}/cases/{c['id']}/cancel", headers=auth, json={"version": 1, "note": "nhập nhầm"})
    q = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    assert client.get(f"{R}/reports/overview", headers=auth, params=q).json()["totals"]["cases"] == 0
    assert client.get(f"{R}/reports/overview", headers=auth, params={"date_from": "2026-12-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{R}/reports/overview", headers=auth).status_code == 422


# ============================================================ reconcile

def test_reconcile_missing_unexpected_mismatch_and_ageing(client, auth, db_session):
    conds, _ = cfg(client, auth)
    old = (date.today() - timedelta(days=10)).isoformat()
    mk(client, auth, "LATE1", return_date=old)                                   # expected 10 days ago, never arrived
    mk(client, auth, "FRESH1", return_date=TODAY)                                # expected today: not overdue
    ok = mk(client, auth, "OK1", return_date=TODAY)
    short = mk(client, auth, "SHORT1", return_date=TODAY, items=[{"product_code": "MIU25", "qty_expected": 3}])
    receive(client, auth, "OK1")
    receive(client, auth, "SHORT1")
    receive(client, auth, "STRANGER")                                            # no expected record
    for c, kw in ((ok, {"good": 2}), (short, {"good": 2})):                      # SHORT1: 2 of 3 arrive
        cc = case(client, auth, c["id"])
        body = inspect_body(cc, conds, good=kw["good"])
        body["items"][0]["qty_received"] = body["items"][0]["qty_good"]
        assert client.post(f"{R}/cases/{cc['id']}/inspection/complete", headers=auth, json=body).status_code == 200
    q = {"date_from": (date.today() - timedelta(days=30)).isoformat(), "date_to": TODAY}
    rc = client.get(f"{R}/reconcile", headers=auth, params=q).json()
    s = rc["summary"]
    assert s["expected_cases"] == 4 and s["received_cases"] == 2 and s["receive_rate"] == 0.5
    assert [c["tracking_code"] for c in rc["missing"]] == ["LATE1"] and rc["missing"][0]["age_days"] == 10
    assert [c["tracking_code"] for c in rc["unexpected"]] == ["STRANGER"] and s["unexpected_cases"] == 1
    assert [(c["tracking_code"], c["variance"]) for c in rc["mismatch"]] == [("SHORT1", -1)] and s["short_units"] == 1 and s["excess_units"] == 0
    assert s["waiting_cases"] == 2 and s["inspected_physical_units"] == 4
    buckets = {b["bucket"]: b["count"] for b in rc["ageing_expected"]}
    assert buckets["8-14"] == 1 and buckets["0-3"] == 1
    # the param changes what is "missing"
    assert client.get(f"{R}/reconcile", headers=auth, params={**q, "overdue_days": 15}).json()["summary"]["missing_cases"] == 0
    assert client.get(f"{R}/reconcile", headers=auth, params={**q, "overdue_days": 0}).json()["summary"]["missing_cases"] == 1  # today is 0 days old (not > 0)


def test_reconcile_lists_returned_orders_without_a_case(client, auth, db_session):
    add_facts(db_session, auth, "shopeeRows", [("2026-11-03", shopee_row("SH1", "Hoàn thành", ret="Đã hoàn tiền")),
                                               ("2026-11-04", shopee_row("SH2", "Hoàn thành", ret="Đã hoàn tiền"))])
    mk(client, auth, "T1", order_number="SH1", return_date="2026-11-03")
    rc = client.get(f"{R}/reconcile", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    assert [o["order_number"] for o in rc["orders_without_case"]] == ["SH2"] and rc["summary"]["orders_without_case"] == 1


# ============================================================ KPIs & alerts

def test_kpis_and_alerts_on_empty_data_never_raise(client, auth, db_session):
    from app.services import returns_kpis
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        ks = returns_kpis.kpis(s, ws, "2026-11-01", "2026-11-30")
        assert {k["key"] for k in ks} >= {"return_rate", "return_open_cases", "return_uninspected", "return_avg_days_inspect",
                                          "return_recovery_rate", "return_open_claims_value"}
        assert all(k["module"] == "returns" and k["department"] == "Hàng hoàn" and k["unit"] in ("pct", "count", "days", "vnd") for k in ks)
        assert returns_kpis.alerts(s, ws, "2026-11-01", "2026-11-30") == []


def test_kpi_values_and_alerts(client, auth, db_session):
    from app.services import returns_kpis
    a, b = seed_sales_and_returns(client, auth, db_session)
    conds, _ = cfg(client, auth)
    mk(client, auth, "OLD1", return_date=(date.today() - timedelta(days=12)).isoformat())
    receive(client, auth, "T1")
    receive(client, auth, "T2")
    ca = case(client, auth, a["id"])
    client.post(f"{R}/cases/{ca['id']}/inspection/complete", headers=auth, json=inspect_body(ca, conds, good=2))
    ca = case(client, auth, a["id"])
    client.post(f"{R}/cases/{ca['id']}/items/{ca['items'][0]['id']}/restock", headers=auth, json={})
    cb = case(client, auth, b["id"])
    body = inspect_body(cb, conds, good=0, damaged=3, cond="hu_hong")                    # carrier-side reason, damaged, no claim yet
    client.post(f"{R}/cases/{cb['id']}/inspection/complete", headers=auth, json=body)
    cb = case(client, auth, b["id"])
    client.post(f"{R}/cases/{cb['id']}/claim", headers=auth, json={"version": cb["version"], "amount": 90000, "note": "n"})
    with db_session() as s:                                                              # one parcel received 3 days ago, still waiting
        c = s.get(ReturnCase, uuid.UUID(mk(client, auth, "WAIT1")["id"]))
        c.status, c.received_at = "received", datetime.now(timezone.utc) - timedelta(days=3)
        s.commit()
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        ks = {k["key"]: k for k in returns_kpis.kpis(s, ws, "2026-11-01", "2026-11-30")}
        assert ks["return_rate"]["value"] == pytest.approx(9 / 15 * 100, abs=0.01)             # A 2 + B 3 + OLD1 2 + WAIT1 2 returned, 15 sold
        assert ks["return_open_cases"]["value"] == 5 and ks["return_uninspected"]["value"] == 1           # T3, OLD1 expected; WAIT1 received; A and B inspected
        assert ks["return_open_claims_value"]["value"] == 90000
        assert ks["return_recovery_rate"]["value"] == pytest.approx(2 / 5 * 100, abs=0.01)                # restocked 2 / physical (2 + 3)
        codes = {a["code"]: a for a in returns_kpis.alerts(s, ws, "2026-11-01", "2026-11-30")}
        assert "returns-overdue" in codes and "returns-inspection-backlog" in codes and "returns-rate-high" in codes
        assert all(a["module"] == "returns" and a["severity"] in ("info", "warning", "danger") for a in codes.values())
        assert "returns-unclaimed-damage" not in codes                                                    # B already has a claim


def test_unclaimed_damage_alert(client, auth, db_session):
    from app.services import returns_kpis
    c = to_inspected(client, auth, good=0, damaged=2, cond="hu_hong")
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        al = [a for a in returns_kpis.alerts(s, ws, "2026-11-01", "2026-11-30") if a["code"] == "returns-unclaimed-damage"]
        assert len(al) == 1 and "1 hồ sơ" in al[0]["message"] and al[0]["link"] == "/returns/aftercare"
    client.post(f"{R}/cases/{c['id']}/claim", headers=auth, json={"version": c["version"], "amount": 50000, "note": "n"})
    with db_session() as s:
        assert not [a for a in returns_kpis.alerts(s, ws, "2026-11-01", "2026-11-30") if a["code"] == "returns-unclaimed-damage"]


# ============================================================ permissions & tenancy

def test_role_matrix(client, auth, make_user):
    c = mk(client, auth)
    wh, mgr = make_user("wh@example.com", "warehouse"), make_user("mgr@example.com", "manager")
    acct, viewer = make_user("acct@example.com", "accountant"), make_user("viewer@example.com", "viewer")
    for h in (auth, wh, mgr, acct):
        assert client.get(f"{R}/cases", headers=h).status_code == 200
        assert client.get(f"{R}/cases/{c['id']}", headers=h).status_code == 200
        assert client.get(f"{R}/reports/overview", headers=h, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).status_code == 200
    assert client.get(f"{R}/cases", headers=viewer).status_code == 403
    assert client.get(f"{R}/reports/overview", headers=viewer, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).status_code == 403
    for h in (acct, viewer):                                                   # accountant reads only
        assert client.post(f"{R}/cases", headers=h, json={"tracking_code": "Z1"}).status_code == 403
        assert client.post(f"{R}/receiving/scan", headers=h, json={"code": "VN001"}).status_code == 403
        assert client.put(f"{R}/cases/{c['id']}", headers=h, json={"version": 1, "note": "x"}).status_code == 403
        assert client.post(f"{R}/cases/{c['id']}/cancel", headers=h, json={"version": 1, "note": "xxx"}).status_code == 403
        assert client.post(f"{R}/cases/{c['id']}/claim", headers=h, json={"version": 1, "amount": 1, "note": "x"}).status_code == 403
    assert client.post(f"{R}/receiving/scan", headers=wh, json={"code": "VN001"}).status_code == 200      # warehouse operates
    assert client.post(f"{R}/cases", headers=mgr, json={"tracking_code": "Z2"}).status_code == 201
    assert client.get(f"{R}/cases").status_code == 401
    me = next(w for w in client.get("/api/auth/me", headers=acct).json()["workspaces"] if w["id"] == acct["X-Workspace-Id"])
    assert me["can"]["modules"]["returns"] == {"read": True, "write": False}


def test_tenant_isolation(client, auth):
    mine = mk(client, auth, "VN001")
    r = client.post("/api/auth/register", json={"email": "other@example.com", "password": "correct-horse-2", "full_name": "Other"})
    other = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    assert client.get(f"{R}/cases", headers=other).json()["total"] == 0
    assert client.get(f"{R}/cases/{mine['id']}", headers=other).status_code == 404
    assert client.put(f"{R}/cases/{mine['id']}", headers=other, json={"version": 1, "note": "x"}).status_code == 404
    assert client.post(f"{R}/cases/{mine['id']}/receive", headers=other, json={"version": 1}).status_code == 404
    # the same tracking code can exist in another workspace; scanning there does not touch my case
    assert receive(client, other, "VN001")["result"] == "unmatched"
    assert case(client, auth, mine["id"])["status"] == "expected"
    # foreign ids (condition / reason / warehouse) are rejected
    mconds, mreasons = cfg(client, auth)
    oconds, _ = cfg(client, other)
    assert client.post(f"{R}/cases", headers=other, json={"tracking_code": "Q1", "reason_id": mreasons["sai_size"]}).status_code == 422
    oc = mk(client, other, "Q2")
    receive(client, other, "Q2")
    oc = case(client, other, oc["id"])
    r = client.put(f"{R}/cases/{oc['id']}/inspection", headers=other, json=inspect_body(oc, mconds))
    assert r.status_code == 422                                           # my workspace's condition id
    assert client.put(f"{R}/cases/{oc['id']}/inspection", headers=other, json=inspect_body(oc, oconds)).status_code == 200
    assert client.get(f"{R}/summary", headers=other).json()["counts"]["expected"] == 0
    assert client.put(f"{R}/config/conditions/{mconds['nguyen_ven']}", headers=other, json={"code": "x1", "label": "x", "version": 1}).status_code == 404


# ============================================================ list filters, summary, audit

def test_list_filters_search_and_pagination(client, auth):
    mk(client, auth, "AAA1", order_number="O-1", order_channel="shopee")
    mk(client, auth, "BBB2", order_number="O-2", order_channel="tiktok", items=[{"product_code": "MAN10", "qty_expected": 1}])
    receive(client, auth, "BBB2")
    g = lambda **p: client.get(f"{R}/cases", headers=auth, params=p).json()
    assert g()["total"] == 2 and g(status="expected")["total"] == 1 and g(status="expected,received")["total"] == 2
    assert [c["tracking_code"] for c in g(q="bbb")["items"]] == ["BBB2"]
    assert [c["tracking_code"] for c in g(q="man10")["items"]] == ["BBB2"]                     # search in product codes
    assert [c["tracking_code"] for c in g(channel="shopee")["items"]] == ["AAA1"]
    assert g(limit=1)["total"] == 2 and len(g(limit=1)["items"]) == 1 and len(g(limit=1, offset=1)["items"]) == 1
    assert g()["counts"]["expected"] == 1 and g()["counts"]["received"] == 1
    s = client.get(f"{R}/summary", headers=auth).json()
    assert (s["open"], s["uninspected"], s["awaiting_decision"]) == (2, 1, 0)


def test_events_and_audit_trail(client, auth, db_session):
    from app.models import AuditLog
    c = to_inspected(client, auth)
    client.post(f"{R}/cases/{c['id']}/items/{c['items'][0]['id']}/restock", headers=auth, json={})
    full = case(client, auth, c["id"])
    ev = full["events"]
    assert [e["action"] for e in ev][:2] == ["restock", "inspect_complete"] and ev[0]["data"]["qty"] == 2 and ev[0]["user_id"]
    with db_session() as s:
        acts = {a.action for a in s.query(AuditLog).filter(AuditLog.action.like("returns.%"))}
    assert {"returns.create", "returns.receive", "returns.inspect_complete", "returns.restock"} <= acts
