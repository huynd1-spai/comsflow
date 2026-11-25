"""WMS API: scan, shipments, import, handovers, staff & shifts, permissions, tenant isolation (real PostgreSQL)."""
import io
import threading
from datetime import datetime, timedelta, timezone

import pytest
from openpyxl import Workbook
from sqlalchemy import select, update

from app.models_wms import Handover, ScanLog, Shipment

B = "/api/wms"


# ---------------------------------------------------------------- helpers

def mk_carrier(client, h, code="SPX", name="SPX Express", prefixes=("SPX",)):
    r = client.post("/api/master/partners", headers=h, json={"type": "carrier", "code": code, "name": name, "extra": {"tracking_prefixes": list(prefixes)}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mk_wh(client, h, code="HN", name="Kho Hà Nội"):
    r = client.post("/api/master/warehouses", headers=h, json={"code": code, "name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def scan(client, h, code, **kw):
    r = client.post(f"{B}/scan", headers=h, json={"code": code, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def new_ship(client, h, code, **kw):
    r = client.post(f"{B}/shipments", headers=h, json={"tracking_code": code, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def upload(client, h, data, name="a.xlsx", dry_run=True):
    return client.post(f"{B}/shipments/import", headers=h, data={"dry_run": "true" if dry_run else "false"}, files={"file": (name, data)})


def backdate(db_session, code, hours):
    """Move a shipment's scan time into the past (simulates backlog)."""
    with db_session() as s:
        s.execute(update(Shipment).where(Shipment.tracking_code == code).values(scanned_at=datetime.now(timezone.utc) - timedelta(hours=hours)))
        s.commit()


# ---------------------------------------------------------------- scan

def test_scan_unknown_code_creates_unmatched_shipment(client, auth):
    r = scan(client, auth, "  spx 001 ")
    assert r["result"] == "ok_new" and r["code"] == "SPX001"
    s = r["shipment"]
    assert s["status"] == "scanned" and s["unmatched"] is True and s["source"] == "scan" and s["scanned_at"]
    assert r["counters"]["today"]["ok_new"] == 1 and r["counters"]["mine"]["accepted"] == 1


def test_scan_existing_created_shipment_becomes_scanned_then_duplicate_keeps_state(client, auth):
    s = new_ship(client, auth, "VN100")
    assert s["status"] == "created" and s["unmatched"] is False
    r1 = scan(client, auth, "vn100")
    assert r1["result"] == "ok" and r1["shipment"]["status"] == "scanned" and r1["shipment"]["version"] == s["version"] + 1
    r2 = scan(client, auth, "VN100")
    assert r2["result"] == "duplicate"
    assert r2["shipment"]["version"] == r1["shipment"]["version"]              # no state change
    assert r2["first_scan"]["scanned_at"] == r1["shipment"]["scanned_at"] and r2["first_scan"]["by"]
    assert "Đã quét lúc" in r2["message"]
    assert r2["counters"]["today"] == {"ok": 1, "ok_new": 0, "duplicate": 1, "rejected": 0, "not_found": 0, "accepted": 1, "total": 2}


def test_scan_cancelled_shipment_is_rejected(client, auth):
    s = new_ship(client, auth, "VN200")
    assert client.post(f"{B}/shipments/{s['id']}/cancel", headers=auth, json={"version": s["version"]}).status_code == 200
    r = scan(client, auth, "VN200")
    assert r["result"] == "rejected" and r["shipment"]["status"] == "cancelled"


def test_scan_not_found_when_create_if_missing_false(client, auth):
    r = scan(client, auth, "NOPE1", create_if_missing=False)
    assert r["result"] == "not_found" and r["shipment"] is None
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0
    assert r["counters"]["today"]["not_found"] == 1


def test_scan_empty_or_too_long_code_is_422(client, auth):
    assert client.post(f"{B}/scan", headers=auth, json={"code": "   \t "}).status_code == 422
    assert client.post(f"{B}/scan", headers=auth, json={"code": "A" * 90}).status_code == 422


def test_scan_infers_carrier_from_prefix(client, auth):
    cid = mk_carrier(client, auth)
    mk_carrier(client, auth, "GHN", "Giao Hàng Nhanh", ("GHN", "GH"))
    r = scan(client, auth, "spxvn0001")["shipment"]
    assert r["carrier_id"] == cid and r["carrier_name"] == "SPX Express"
    assert scan(client, auth, "GHN55")["shipment"]["carrier_name"] == "Giao Hàng Nhanh"
    assert scan(client, auth, "ZZZ1")["shipment"]["carrier_name"] == ""
    # an existing 'created' shipment without carrier also gets it on scan
    new_ship(client, auth, "ZZZ2")
    s = new_ship(client, auth, "SPXVN0002")
    assert s["carrier_id"] == cid                                             # inferred on manual create too
    assert scan(client, auth, "ZZZ2")["shipment"]["carrier_id"] is None


def test_scan_attributes_user_staff_and_todays_shift(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    wh = mk_wh(client, auth)
    st = client.post(f"{B}/staff", headers=auth, json={"code": "nv01", "name": "Nguyễn An", "user_id": me["id"]}).json()
    shift = client.post(f"{B}/shifts", headers=auth, json={"name": "Cả ngày", "start_time": "00:00", "end_time": "23:59"}).json()
    today = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    assert client.post(f"{B}/schedule", headers=auth, json={"date": today, "staff_id": st["id"], "shift_id": shift["id"], "warehouse_id": wh}).status_code == 201
    r = scan(client, auth, "ATT1", warehouse_id=wh)["shipment"]
    assert r["scanned_by_name"] == "Nguyễn An" and r["shift_name"] == "Cả ngày" and r["warehouse_id"] == wh and r["warehouse_name"] == "Kho Hà Nội"
    ctx = client.get(f"{B}/scan/context", headers=auth).json()
    assert ctx["staff"]["code"] == "NV01" and ctx["shift"]["name"] == "Cả ngày" and ctx["mine"]["accepted"] == 1
    rec = client.get(f"{B}/scan/recent", headers=auth, params={"limit": 5, "mine": True}).json()
    assert rec[0]["code"] == "ATT1" and rec[0]["by"] == "Nguyễn An"


def test_scan_without_staff_link_falls_back_to_user_name(client, auth):
    r = scan(client, auth, "NOSTAFF")["shipment"]
    assert r["scanned_by_name"] == "Owner" and r["shift_name"] is None


def test_scan_with_order_ref_links_new_and_existing_and_warns_on_mismatch(client, auth):
    r = scan(client, auth, "LNK1", order_ref="5001", order_channel="tiktok")["shipment"]
    assert r["unmatched"] is False and r["order_ref"] == "5001" and r["order_channel"] == "tiktok"
    new_ship(client, auth, "LNK2")
    s = scan(client, auth, "LNK2", order_ref="SI-1")["shipment"]
    assert s["order_ref"] == "SI-1" and s["order_number"] == "SI-1"
    new_ship(client, auth, "LNK3", order_ref="7000")
    w = scan(client, auth, "LNK3", order_ref="7001")
    assert w["result"] == "ok" and w["shipment"]["order_ref"] == "7000" and "7001" in w["warning"]
    assert client.post(f"{B}/scan", headers=auth, json={"code": "LNK4", "order_ref": "1", "order_channel": "alien"}).status_code == 422


def test_scan_rejects_foreign_warehouse(client, auth):
    other = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1"}).json()
    h2 = {"Authorization": f"Bearer {other['token']}", "X-Workspace-Id": other["me"]["workspaces"][0]["id"]}
    foreign = mk_wh(client, h2, "X1", "Kho khác")
    assert client.post(f"{B}/scan", headers=auth, json={"code": "FW1", "warehouse_id": foreign}).status_code == 422


def test_concurrent_scans_of_a_new_code_create_exactly_one_shipment(client, auth):
    results = []

    def go():
        results.append(client.post(f"{B}/scan", headers=auth, json={"code": "RACE1"}).json()["result"])

    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["duplicate", "duplicate", "duplicate", "ok_new"]
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 1


def test_scan_log_records_every_attempt(client, auth, db_session):
    scan(client, auth, "LOG1")
    scan(client, auth, "LOG1")
    scan(client, auth, "LOG2", create_if_missing=False)
    with db_session() as s:
        logs = s.scalars(select(ScanLog).order_by(ScanLog.id)).all()
    assert [(x.code, x.result) for x in logs] == [("LOG1", "ok_new"), ("LOG1", "duplicate"), ("LOG2", "not_found")]
    assert logs[0].user_id and logs[1].shipment_id == logs[0].shipment_id and logs[2].shipment_id is None


# ---------------------------------------------------------------- shipments

def test_shipment_create_validation_and_uniqueness(client, auth):
    s = new_ship(client, auth, " vn 1 ", order_number="DH-9", note=" ghi chú ")
    assert s["tracking_code"] == "VN1" and s["order_ref"] == "DH-9" == s["order_number"] and s["note"] == "ghi chú"
    assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": "vn1"}).status_code == 409
    assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": "  "}).status_code == 422
    assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": "A2", "carrier_id": "00000000-0000-0000-0000-000000000000"}).status_code == 422
    cust = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH1", "name": "KH"}).json()["id"]
    assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": "A3", "carrier_id": cust}).status_code == 422  # not a carrier


def test_shipment_update_cas_and_fields(client, auth):
    cid = mk_carrier(client, auth)
    s = new_ship(client, auth, "ED1")
    r = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": s["version"], "note": "ok", "carrier_id": cid, "order_ref": "99"})
    assert r.status_code == 200
    u = r.json()
    assert u["note"] == "ok" and u["carrier_name"] == "SPX Express" and u["order_ref"] == "99" and u["version"] == s["version"] + 1
    stale = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": s["version"], "note": "x"})
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["version"] == u["version"]
    # fields not sent stay untouched; explicit null clears the carrier
    r2 = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": u["version"], "carrier_id": None}).json()
    assert r2["carrier_id"] is None and r2["carrier_name"] == "" and r2["note"] == "ok" and r2["order_ref"] == "99"


def test_scan_created_shipment_with_order_link_cleared_on_unlink_flags_unmatched(client, auth):
    s = scan(client, auth, "UNL1", order_ref="1")["shipment"]
    assert s["unmatched"] is False
    r = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": s["version"], "order_ref": "", "order_number": ""}).json()
    assert r["unmatched"] is True and r["order_ref"] == ""


def test_shipment_cancel_and_delete_rules(client, auth):
    a = new_ship(client, auth, "DEL1")
    assert client.delete(f"{B}/shipments/{a['id']}", headers=auth).status_code == 204
    assert client.get(f"{B}/shipments/{a['id']}", headers=auth).status_code == 404
    b = new_ship(client, auth, "DEL2")
    sc = scan(client, auth, "DEL2")["shipment"]
    assert client.delete(f"{B}/shipments/{b['id']}", headers=auth).status_code == 409           # scanned -> history is kept
    c = client.post(f"{B}/shipments/{b['id']}/cancel", headers=auth, json={"version": sc["version"], "reason": "khách hủy"})
    assert c.status_code == 200 and c.json()["status"] == "cancelled" and "khách hủy" in c.json()["note"]
    assert client.delete(f"{B}/shipments/{b['id']}", headers=auth).status_code == 409           # cancelled can't be deleted either
    again = client.post(f"{B}/shipments/{b['id']}/cancel", headers=auth, json={"version": c.json()["version"]})
    assert again.status_code == 409
    upd = client.put(f"{B}/shipments/{b['id']}", headers=auth, json={"version": c.json()["version"], "note": "x"})
    assert upd.status_code == 409
    stale = client.post(f"{B}/shipments/{new_ship(client, auth, 'DEL3')['id']}/cancel", headers=auth, json={"version": 99})
    assert stale.status_code == 409 and "current" in stale.json()["detail"]


def test_shipment_list_filters_pagination_and_counts(client, auth):
    cid = mk_carrier(client, auth)
    wh = mk_wh(client, auth)
    new_ship(client, auth, "L1", order_ref="A1", carrier_id=cid)
    new_ship(client, auth, "L2")
    scan(client, auth, "L3", warehouse_id=wh)                       # unmatched, scanned
    scan(client, auth, "SPX9")                                       # carrier inferred
    got = client.get(f"{B}/shipments", headers=auth).json()
    assert got["total"] == 4 and got["by_status"] == {"created": 2, "scanned": 2}
    scanned_codes = {x["tracking_code"] for x in client.get(f"{B}/shipments", headers=auth, params={"status": "scanned"}).json()["items"]}
    assert scanned_codes == {"SPX9", "L3"}
    assert client.get(f"{B}/shipments", headers=auth, params={"carrier_id": cid}).json()["total"] == 2
    assert client.get(f"{B}/shipments", headers=auth, params={"warehouse_id": wh}).json()["total"] == 1
    assert client.get(f"{B}/shipments", headers=auth, params={"unlinked": True}).json()["total"] == 3
    assert client.get(f"{B}/shipments", headers=auth, params={"q": "a1"}).json()["total"] == 1                 # order ref, case-insensitive
    assert client.get(f"{B}/shipments", headers=auth, params={"q": " spx9 "}).json()["total"] == 1
    p1 = client.get(f"{B}/shipments", headers=auth, params={"limit": 3, "offset": 0}).json()
    p2 = client.get(f"{B}/shipments", headers=auth, params={"limit": 3, "offset": 3}).json()
    assert p1["total"] == p2["total"] == 4 and len(p1["items"]) == 3 and len(p2["items"]) == 1
    assert not {x["id"] for x in p1["items"]} & {x["id"] for x in p2["items"]}
    today = datetime.now(timezone(timedelta(hours=7))).date()
    assert client.get(f"{B}/shipments", headers=auth, params={"date_from": today.isoformat(), "date_to": today.isoformat()}).json()["total"] == 4
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert client.get(f"{B}/shipments", headers=auth, params={"date_from": tomorrow}).json()["total"] == 0
    assert client.get(f"{B}/shipments", headers=auth, params={"status": "weird"}).status_code == 422
    assert client.get(f"{B}/shipments", headers=auth, params={"date_from": tomorrow, "date_to": today.isoformat()}).status_code == 422


def test_shipment_detail_includes_scan_history(client, auth):
    new_ship(client, auth, "HIS1")
    scan(client, auth, "HIS1")
    scan(client, auth, "HIS1")
    sid = client.get(f"{B}/shipments", headers=auth, params={"q": "HIS1"}).json()["items"][0]["id"]
    d = client.get(f"{B}/shipments/{sid}", headers=auth).json()
    assert [x["result"] for x in d["scan_logs"]] == ["duplicate", "ok"]


# ---------------------------------------------------------------- import

HEAD = ["Mã vận đơn", "Mã đơn hàng", "Đơn vị vận chuyển", "Ngày"]


def test_import_dry_run_writes_nothing_and_reports_row_errors(client, auth):
    mk_carrier(client, auth)
    data = xlsx([HEAD, ["spx001", 2600000001, "SPX Express", "2026-11-20"], ["", "x", "", ""], ["GHN002", "", "Giao Hàng Nhanh", "20/11/2026"],
                 ["SPX001", "dup", "", ""], ["BAD1", "", "", "not a date"], ["A" * 100, "", "", ""]])
    r = upload(client, auth, data)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["dry_run"] is True and j["total_rows"] == 6
    assert (j["created"], j["updated"], j["skipped"], j["error_count"]) == (2, 0, 1, 3)
    assert {e["row"] for e in j["errors"]} == {3, 6, 7}
    assert any("Trùng mã" in p["message"] for p in j["preview"])
    assert "Giao Hàng Nhanh" in j["warnings"][0]                  # unknown carrier name is stored as text only
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0


def test_import_commit_creates_updates_and_never_downgrades(client, auth):
    cid = mk_carrier(client, auth)
    scan(client, auth, "SPX100")                                   # scanned (unmatched, carrier inferred)
    s2 = new_ship(client, auth, "SPX200")
    scan(client, auth, "SPX300")
    h = client.post(f"{B}/handovers", headers=auth, json={"carrier_id": cid}).json()
    client.post(f"{B}/handovers/{h['id']}/scan", headers=auth, json={"code": "SPX300"})
    h = client.get(f"{B}/handovers/{h['id']}", headers=auth).json()
    assert client.post(f"{B}/handovers/{h['id']}/confirm", headers=auth, json={"version": h["version"], "carrier_count": 1}).status_code == 200
    data = xlsx([HEAD, ["SPX100", "5001", "", "2026-11-01"], ["SPX200", "5002", "SPX Express", ""], ["SPX300", "5003", "", ""], ["SPX400", "5004", "", "2026-11-02"],
                 ["SPX200", "", "", ""]])
    j = upload(client, auth, data, dry_run=False).json()
    assert (j["created"], j["updated"], j["skipped"], j["error_count"]) == (1, 3, 1, 0)
    by = {x["tracking_code"]: x for x in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert by["SPX100"]["status"] == "scanned" and by["SPX100"]["order_ref"] == "5001" and by["SPX100"]["ship_date"] == "2026-11-01"
    assert by["SPX200"]["status"] == "created" and by["SPX200"]["order_ref"] == "5002" and by["SPX200"]["version"] == s2["version"] + 1
    assert by["SPX300"]["status"] == "handed_over" and by["SPX300"]["order_ref"] == "5003"
    assert by["SPX400"]["status"] == "created" and by["SPX400"]["source"] == "import" and by["SPX400"]["carrier_name"] == "SPX Express"
    # re-import of the same file changes nothing
    j2 = upload(client, auth, data, dry_run=False).json()
    assert j2["created"] == 0 and j2["updated"] == 0 and j2["skipped"] == 5


def test_import_resolves_native_order_numbers_and_skips_cancelled(client, auth):
    cust = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH1", "name": "Shop An"}).json()["id"]
    o = client.post("/api/orders/sales", headers=auth, json={"order_type": "wholesale", "date": "2026-11-20", "partner_id": cust,
                                                              "lines": [{"product_code": "MIU88", "quantity": 2, "unit_price": 100000}]}).json()
    c = new_ship(client, auth, "CAN1")
    client.post(f"{B}/shipments/{c['id']}/cancel", headers=auth, json={"version": c["version"]})
    j = upload(client, auth, xlsx([HEAD, ["W1", o["number"], "", ""], ["CAN1", "9", "", ""]]), dry_run=False).json()
    assert j["created"] == 1 and j["skipped"] == 1
    items = {x["tracking_code"]: x for x in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert items["W1"]["order_channel"] == "wholesale" and items["W1"]["order_ref"] == o["id"] and items["W1"]["order_number"] == o["number"]
    assert items["CAN1"]["status"] == "cancelled" and items["CAN1"]["order_ref"] == ""


def test_import_csv_and_bad_files(client, auth):
    csv = "Mã vận đơn;Mã đơn hàng\nC1;100\nC2;101\n".encode("utf-8-sig")
    j = upload(client, auth, csv, "t.csv", dry_run=False).json()
    assert j["created"] == 2
    assert upload(client, auth, xlsx([["Cột A", "Cột B"], [1, 2]])).status_code == 422                 # required column missing
    assert upload(client, auth, b"not an excel", "bad.xlsx").status_code == 422
    assert upload(client, auth, b"x", "bad.pdf").status_code == 422
    assert upload(client, auth, xlsx([HEAD])).status_code == 422                                      # header only


# ---------------------------------------------------------------- handovers

def open_handover(client, h, cid, **kw):
    r = client.post(f"{B}/handovers", headers=h, json={"carrier_id": cid, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def hscan(client, h, hid, code):
    r = client.post(f"{B}/handovers/{hid}/scan", headers=h, json={"code": code})
    assert r.status_code == 200, r.text
    return r.json()


def test_handover_full_flow_with_discrepancy(client, auth):
    cid = mk_carrier(client, auth)
    ho = open_handover(client, auth, cid, note="Chuyến chiều")
    assert ho["status"] == "open" and ho["number"].startswith("BG-") and ho["number"].endswith("-001") and ho["expected_count"] == 0
    for c in ("SPX1", "SPX2", "SPX3"):
        scan(client, auth, c)
    for c in ("SPX1", "SPX2", "SPX3"):
        assert hscan(client, auth, ho["id"], c)["result"] == "ok"
    d = client.get(f"{B}/handovers/{ho['id']}", headers=auth).json()
    assert d["expected_count"] == 3 and len(d["shipments"]) == 3
    # confirm with a different count needs a note
    bad = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": d["version"], "carrier_count": 2})
    assert bad.status_code == 422 and any("ghi chú" in e for e in bad.json()["detail"]["errors"])
    ok = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": d["version"], "carrier_count": 2, "note": "Thiếu 1 kiện, shipper xác nhận"})
    assert ok.status_code == 200, ok.text
    c = ok.json()
    assert c["status"] == "confirmed" and c["expected_count"] == 3 and c["carrier_count"] == 2 and c["discrepancy"] == -1
    assert c["confirmed_at"] and c["confirmed_by_name"] == "Owner"
    assert c["note"] == "Chuyến chiều" and c["confirm_note"] == "Thiếu 1 kiện, shipper xác nhận"
    assert {s["status"] for s in c["shipments"]} == {"handed_over"} and all(s["handed_over_at"] for s in c["shipments"])
    # immutable
    assert client.put(f"{B}/handovers/{ho['id']}", headers=auth, json={"version": c["version"], "note": "x"}).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/scan", headers=auth, json={"code": "SPX1"}).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": c["version"], "carrier_count": 3}).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": c["version"]}).status_code == 409
    sid = c["shipments"][0]["id"]
    assert client.delete(f"{B}/handovers/{ho['id']}/shipments/{sid}", headers=auth).status_code == 409
    # a handed-over parcel can't be cancelled, edited (carrier) or re-scanned into the handover
    ship = client.get(f"{B}/shipments/{sid}", headers=auth).json()
    assert client.post(f"{B}/shipments/{sid}/cancel", headers=auth, json={"version": ship["version"]}).status_code == 409
    assert client.put(f"{B}/shipments/{sid}", headers=auth, json={"version": ship["version"], "carrier_name": "X"}).status_code == 409
    assert scan(client, auth, "SPX1")["result"] == "duplicate"


def test_handover_exact_count_needs_no_note_and_empty_cannot_confirm(client, auth):
    cid = mk_carrier(client, auth)
    ho = open_handover(client, auth, cid)
    e = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": ho["version"], "carrier_count": 0})
    assert e.status_code == 422                                                                      # nothing to hand over
    scan(client, auth, "SPX10")
    r = hscan(client, auth, ho["id"], "SPX10")
    ok = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": r["handover"]["version"], "carrier_count": 1})
    assert ok.status_code == 200 and ok.json()["discrepancy"] == 0
    neg = open_handover(client, auth, cid)
    assert client.post(f"{B}/handovers/{neg['id']}/confirm", headers=auth, json={"version": neg["version"], "carrier_count": -1}).status_code == 422


def test_handover_scan_rejections(client, auth):
    cid = mk_carrier(client, auth)
    gid = mk_carrier(client, auth, "GHN", "GHN Express", ("GHN",))
    ho = open_handover(client, auth, cid)
    other = open_handover(client, auth, cid)
    new_ship(client, auth, "SPX_CREATED")                                    # never scanned out
    scan(client, auth, "GHN77")                                              # other carrier
    scan(client, auth, "SPX_OK")
    scan(client, auth, "SPX_CAN")
    can = client.get(f"{B}/shipments", headers=auth, params={"q": "SPX_CAN"}).json()["items"][0]
    client.post(f"{B}/shipments/{can['id']}/cancel", headers=auth, json={"version": can["version"]})
    res = {c: hscan(client, auth, ho["id"], c) for c in ("SPX_CREATED", "GHN77", "SPX_CAN", "NOPE", "SPX_OK")}
    assert {c: r["result"] for c, r in res.items()} == {"SPX_CREATED": "rejected", "GHN77": "rejected", "SPX_CAN": "rejected", "NOPE": "not_found", "SPX_OK": "ok"}
    assert "chưa được quét" in res["SPX_CREATED"]["message"] and "vận chuyển khác" in res["GHN77"]["message"]
    assert hscan(client, auth, ho["id"], "SPX_OK")["result"] == "duplicate"           # same handover
    r = hscan(client, auth, other["id"], "SPX_OK")                                    # parcel already sits in another open handover
    assert r["result"] == "rejected" and ho["number"] in r["message"]
    # a free-carrier parcel (no carrier known) adopts the handover's carrier
    scan(client, auth, "FREE1")
    assert hscan(client, auth, ho["id"], "FREE1")["shipment"]["carrier_name"] == "SPX Express"
    g = open_handover(client, auth, gid)
    assert hscan(client, auth, g["id"], "GHN77")["result"] == "ok"


def test_handover_warehouse_mismatch_rejected(client, auth):
    cid = mk_carrier(client, auth)
    w1, w2 = mk_wh(client, auth), mk_wh(client, auth, "HCM", "Kho HCM")
    scan(client, auth, "SPXW1", warehouse_id=w2)
    ho = open_handover(client, auth, cid, warehouse_id=w1)
    r = hscan(client, auth, ho["id"], "SPXW1")
    assert r["result"] == "rejected" and "kho khác" in r["message"]


def test_handover_remove_and_cancel_release_parcels(client, auth):
    cid = mk_carrier(client, auth)
    ho = open_handover(client, auth, cid)
    for c in ("SPX1", "SPX2"):
        scan(client, auth, c)
        hscan(client, auth, ho["id"], c)
    d = client.get(f"{B}/handovers/{ho['id']}", headers=auth).json()
    sid = next(s["id"] for s in d["shipments"] if s["tracking_code"] == "SPX1")
    r = client.delete(f"{B}/handovers/{ho['id']}/shipments/{sid}", headers=auth)
    assert r.status_code == 200 and r.json()["expected_count"] == 1
    assert client.get(f"{B}/shipments/{sid}", headers=auth).json()["handover_id"] is None
    assert client.delete(f"{B}/handovers/{ho['id']}/shipments/{sid}", headers=auth).status_code == 404       # no longer inside
    cur = r.json()
    stale = client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": d["version"]})
    assert stale.status_code == 409                                                                         # version moved on after removal
    c = client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": cur["version"], "reason": "nhầm hãng"})
    assert c.status_code == 200 and c.json()["status"] == "cancelled" and "nhầm hãng" in c.json()["note"]
    ships = client.get(f"{B}/shipments", headers=auth, params={"status": "scanned"}).json()
    assert ships["total"] == 2 and all(s["handover_id"] is None for s in ships["items"])
    # released parcels can join a new handover
    ho2 = open_handover(client, auth, cid)
    assert hscan(client, auth, ho2["id"], "SPX2")["result"] == "ok"
    assert ho2["number"].endswith("-002") and client.get(f"{B}/handovers/{ho['id']}", headers=auth).json()["number"].endswith("-001")


def test_confirm_with_stale_version_conflicts_when_someone_adds_parcels(client, auth):
    cid = mk_carrier(client, auth)
    ho = open_handover(client, auth, cid)
    scan(client, auth, "SPX1")
    scan(client, auth, "SPX2")
    v1 = hscan(client, auth, ho["id"], "SPX1")["handover"]["version"]
    hscan(client, auth, ho["id"], "SPX2")                                     # a colleague adds a parcel while the dialog is open
    r = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v1, "carrier_count": 1, "note": "x"})
    assert r.status_code == 409 and r.json()["detail"]["current"]["expected_count"] == 2


def test_handover_validation_and_listing(client, auth):
    cid = mk_carrier(client, auth)
    assert client.post(f"{B}/handovers", headers=auth, json={}).status_code == 422                            # carrier required
    assert client.post(f"{B}/handovers", headers=auth, json={"carrier_name": "Shipper tự do"}).status_code == 201
    assert client.post(f"{B}/handovers", headers=auth, json={"carrier_id": "00000000-0000-0000-0000-000000000000"}).status_code == 422
    a = open_handover(client, auth, cid)
    scan(client, auth, "SPX1")
    hscan(client, auth, a["id"], "SPX1")
    d = client.get(f"{B}/handovers/{a['id']}", headers=auth).json()
    client.post(f"{B}/handovers/{a['id']}/confirm", headers=auth, json={"version": d["version"], "carrier_count": 1})
    lst = client.get(f"{B}/handovers", headers=auth).json()
    assert lst["total"] == 2 and {x["status"] for x in lst["items"]} == {"open", "confirmed"}
    assert client.get(f"{B}/handovers", headers=auth, params={"status": "confirmed"}).json()["total"] == 1
    assert client.get(f"{B}/handovers", headers=auth, params={"carrier_id": cid}).json()["total"] == 1
    # edit note while open, CAS enforced
    o = [x for x in lst["items"] if x["status"] == "open"][0]
    ok = client.put(f"{B}/handovers/{o['id']}", headers=auth, json={"version": o["version"], "note": "ghi chú mới"})
    assert ok.status_code == 200 and ok.json()["note"] == "ghi chú mới"
    assert client.put(f"{B}/handovers/{o['id']}", headers=auth, json={"version": o["version"], "note": "stale"}).status_code == 409


# ---------------------------------------------------------------- staff, shifts, schedule

def test_staff_crud_rules(client, auth, make_user):
    me = client.get("/api/auth/me", headers=auth).json()
    s = client.post(f"{B}/staff", headers=auth, json={"code": "nv01", "name": " An ", "phone": "0909"})
    assert s.status_code == 201 and s.json()["code"] == "NV01" and s.json()["name"] == "An"
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "Dup"}).status_code == 409
    assert client.post(f"{B}/staff", headers=auth, json={"code": "bad code", "name": "x"}).status_code == 422
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV02", "name": "B", "user_id": "00000000-0000-0000-0000-000000000000"}).status_code == 422
    link = client.post(f"{B}/staff", headers=auth, json={"code": "NV03", "name": "C", "user_id": me["id"]})
    assert link.status_code == 201 and link.json()["user_email"] == "owner@example.com"
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV04", "name": "D", "user_id": me["id"]}).status_code == 409   # one staff per account
    j = s.json()
    up = client.put(f"{B}/staff/{j['id']}", headers=auth, json={"code": "NV01", "name": "An B", "status": "inactive", "version": j["version"]})
    assert up.status_code == 200 and up.json()["status"] == "inactive" and up.json()["version"] == j["version"] + 1
    assert client.put(f"{B}/staff/{j['id']}", headers=auth, json={"code": "NV01", "name": "x", "version": j["version"]}).status_code == 409
    assert client.get(f"{B}/staff", headers=auth).json()[0]["code"] == "NV01"
    assert client.delete(f"{B}/staff/{j['id']}", headers=auth).status_code == 204
    assert client.get(f"{B}/members", headers=auth).status_code == 200


def test_shift_rules(client, auth):
    r = client.post(f"{B}/shifts", headers=auth, json={"name": "Ca đêm", "start_time": "22:00", "end_time": "06:00"})
    assert r.status_code == 201 and r.json()["overnight"] is True
    assert client.post(f"{B}/shifts", headers=auth, json={"name": "Ca đêm", "start_time": "01:00", "end_time": "02:00"}).status_code == 409
    assert client.post(f"{B}/shifts", headers=auth, json={"name": "X", "start_time": "08:00", "end_time": "08:00"}).status_code == 422
    assert client.post(f"{B}/shifts", headers=auth, json={"name": "Y", "start_time": "25:99", "end_time": "08:00"}).status_code == 422
    assert client.post(f"{B}/shifts", headers=auth, json={"name": "Z", "start_time": "abc", "end_time": "08:00"}).status_code == 422
    j = r.json()
    up = client.put(f"{B}/shifts/{j['id']}", headers=auth, json={"name": "Ca đêm 2", "start_time": "21:00", "end_time": "05:00", "version": j["version"]})
    assert up.status_code == 200 and up.json()["start_time"] == "21:00"
    assert client.put(f"{B}/shifts/{j['id']}", headers=auth, json={"name": "x", "start_time": "21:00", "end_time": "05:00", "version": j["version"]}).status_code == 409


def test_schedule_assign_unassign_and_delete_guards(client, auth):
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "An"}).json()
    sh = client.post(f"{B}/shifts", headers=auth, json={"name": "Sáng", "start_time": "07:00", "end_time": "15:00"}).json()
    a = client.post(f"{B}/schedule", headers=auth, json={"date": "2026-11-23", "staff_id": st["id"], "shift_id": sh["id"]})
    assert a.status_code == 201 and a.json()["staff_name"] == "An" and a.json()["shift_name"] == "Sáng"
    assert client.post(f"{B}/schedule", headers=auth, json={"date": "2026-11-23", "staff_id": st["id"], "shift_id": sh["id"]}).status_code == 409
    got = client.get(f"{B}/schedule", headers=auth, params={"date_from": "2026-11-23", "date_to": "2026-11-29"}).json()
    assert len(got) == 1 and got[0]["id"] == a.json()["id"]
    assert client.get(f"{B}/schedule", headers=auth, params={"date_from": "2026-11-23", "date_to": "2027-11-29"}).status_code == 422
    assert client.delete(f"{B}/staff/{st['id']}", headers=auth).status_code == 409               # has schedule history
    assert client.delete(f"{B}/shifts/{sh['id']}", headers=auth).status_code == 409
    assert client.delete(f"{B}/schedule/{a.json()['id']}", headers=auth).status_code == 204
    assert client.delete(f"{B}/schedule/{a.json()['id']}", headers=auth).status_code == 404
    assert client.delete(f"{B}/shifts/{sh['id']}", headers=auth).status_code == 204
    inactive = client.put(f"{B}/staff/{st['id']}", headers=auth, json={"code": "NV01", "name": "An", "status": "inactive", "version": st["version"]}).json()
    sh2 = client.post(f"{B}/shifts", headers=auth, json={"name": "Chiều", "start_time": "15:00", "end_time": "23:00"}).json()
    assert inactive["status"] == "inactive"
    assert client.post(f"{B}/schedule", headers=auth, json={"date": "2026-11-23", "staff_id": st["id"], "shift_id": sh2["id"]}).status_code == 409


def test_staff_with_scan_history_cannot_be_deleted(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "An", "user_id": me["id"]}).json()
    scan(client, auth, "S1")
    assert client.delete(f"{B}/staff/{st['id']}", headers=auth).status_code == 409


# ---------------------------------------------------------------- carriers, tasks

def test_carrier_prefix_configuration_and_inference_uses_it(client, auth):
    cid = client.post("/api/master/partners", headers=auth, json={"type": "carrier", "code": "VTP", "name": "Viettel Post"}).json()["id"]
    assert scan(client, auth, "VTP1")["shipment"]["carrier_id"] is None
    r = client.put(f"{B}/carriers/{cid}/prefixes", headers=auth, json={"tracking_prefixes": ["vtp", " VTP ", "VT"]})
    assert r.status_code == 200 and r.json()["tracking_prefixes"] == ["VTP", "VT"]
    assert scan(client, auth, "vtp2")["shipment"]["carrier_name"] == "Viettel Post"
    assert [c["code"] for c in client.get(f"{B}/carriers", headers=auth).json()] == ["VTP"]
    assert client.put(f"{B}/carriers/{cid}/prefixes", headers=auth, json={"tracking_prefixes": ["X" * 30]}).status_code == 422
    other = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH", "name": "x"}).json()["id"]
    assert client.put(f"{B}/carriers/{other}/prefixes", headers=auth, json={"tracking_prefixes": ["A"]}).status_code == 422


def test_cancel_stale_imports_preview_then_confirm(client, auth, db_session):
    upload(client, auth, xlsx([HEAD, ["OLD1", "", "", "2026-01-01"], ["OLD2", "", "", "2026-01-02"], ["NEW1", "", "", ""], ["SCN1", "", "", "2026-01-01"]]), dry_run=False)
    scan(client, auth, "SCN1")                                                                      # scanned -> must be untouched
    new_ship(client, auth, "MAN1")                                                                  # manual, never imported -> untouched
    pv = client.post(f"{B}/tasks/cancel-stale-imports", headers=auth, json={"days": 30, "dry_run": True}).json()
    assert pv["count"] == 2 and {s["tracking_code"] for s in pv["sample"]} == {"OLD1", "OLD2"}
    assert client.get(f"{B}/shipments", headers=auth, params={"status": "cancelled"}).json()["total"] == 0           # preview wrote nothing
    assert client.post(f"{B}/tasks/cancel-stale-imports", headers=auth, json={"days": 30, "dry_run": False}).status_code == 422   # needs expected_count
    assert client.post(f"{B}/tasks/cancel-stale-imports", headers=auth, json={"days": 30, "dry_run": False, "expected_count": 5}).status_code == 409
    done = client.post(f"{B}/tasks/cancel-stale-imports", headers=auth, json={"days": 30, "dry_run": False, "expected_count": 2})
    assert done.status_code == 200 and done.json()["cancelled"] == 2
    st = {s["tracking_code"]: s["status"] for s in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert st == {"OLD1": "cancelled", "OLD2": "cancelled", "NEW1": "created", "SCN1": "scanned", "MAN1": "created"}
    assert client.post(f"{B}/tasks/cancel-stale-imports", headers=auth, json={"days": 0}).status_code == 422


def test_import_template_endpoint(client, auth):
    t = client.get(f"{B}/import/template", headers=auth).json()
    assert t["headers"] == HEAD and len(t["rows"]) == 2


# ---------------------------------------------------------------- permissions & tenant isolation

def test_role_matrix(client, auth, make_user):
    wh_user = make_user("kho@example.com", "warehouse")
    acct = make_user("acc@example.com", "accountant")
    mgr = make_user("mgr@example.com", "manager")
    viewer = make_user("view@example.com", "viewer")
    # warehouse: scans, creates shipments / handovers, but cannot manage staff
    assert client.post(f"{B}/scan", headers=wh_user, json={"code": "R1"}).status_code == 200
    assert client.post(f"{B}/shipments", headers=wh_user, json={"tracking_code": "R2"}).status_code == 201
    assert client.post(f"{B}/handovers", headers=wh_user, json={"carrier_name": "X"}).status_code == 201
    assert client.post(f"{B}/staff", headers=wh_user, json={"code": "A", "name": "A"}).status_code == 403
    assert client.post(f"{B}/shifts", headers=wh_user, json={"name": "A", "start_time": "01:00", "end_time": "02:00"}).status_code == 403
    assert client.post(f"{B}/tasks/cancel-stale-imports", headers=wh_user, json={"days": 5}).status_code == 403
    assert client.get(f"{B}/staff", headers=wh_user).status_code == 200
    # accountant: read only
    assert client.get(f"{B}/shipments", headers=acct).status_code == 200
    assert client.get(f"{B}/stats", headers=acct, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).status_code == 200
    assert client.get(f"{B}/reconcile", headers=acct, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).status_code == 200
    assert client.post(f"{B}/scan", headers=acct, json={"code": "R3"}).status_code == 403
    assert client.post(f"{B}/shipments", headers=acct, json={"tracking_code": "R4"}).status_code == 403
    assert client.post(f"{B}/handovers", headers=acct, json={"carrier_name": "X"}).status_code == 403
    assert upload(client, acct, xlsx([HEAD, ["R5", "", "", ""]])).status_code == 403
    # manager: manages staff
    assert client.post(f"{B}/staff", headers=mgr, json={"code": "A", "name": "A"}).status_code == 201
    # viewer: nothing
    for path in ("/shipments", "/handovers", "/staff", "/shifts", "/scan/context", "/carriers", "/warehouses"):
        assert client.get(f"{B}{path}", headers=viewer).status_code == 403, path
    assert client.post(f"{B}/scan", headers=viewer, json={"code": "R6"}).status_code == 403
    assert client.get(f"{B}/shipments").status_code == 401


def test_tenant_isolation(client, auth):
    cid = mk_carrier(client, auth)
    mine = scan(client, auth, "SPX_SHARED")["shipment"]
    ho = open_handover(client, auth, cid)
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "An"}).json()
    r = client.post("/api/auth/register", json={"email": "rival@example.com", "password": "another-pass-1"}).json()
    h2 = {"Authorization": f"Bearer {r['token']}", "X-Workspace-Id": r["me"]["workspaces"][0]["id"]}
    # not a member of workspace 1
    assert client.get(f"{B}/shipments", headers={**h2, "X-Workspace-Id": auth["X-Workspace-Id"]}).status_code == 403
    # ids of workspace 1 are invisible from workspace 2
    assert client.get(f"{B}/shipments/{mine['id']}", headers=h2).status_code == 404
    assert client.put(f"{B}/shipments/{mine['id']}", headers=h2, json={"version": 1, "note": "hack"}).status_code == 404
    assert client.post(f"{B}/shipments/{mine['id']}/cancel", headers=h2, json={"version": mine["version"]}).status_code == 404
    assert client.delete(f"{B}/shipments/{mine['id']}", headers=h2).status_code == 404
    assert client.get(f"{B}/handovers/{ho['id']}", headers=h2).status_code == 404
    assert client.post(f"{B}/handovers/{ho['id']}/scan", headers=h2, json={"code": "SPX_SHARED"}).status_code == 404
    assert client.put(f"{B}/staff/{st['id']}", headers=h2, json={"code": "NV01", "name": "x", "version": 1}).status_code == 404
    assert client.post(f"{B}/handovers", headers=h2, json={"carrier_id": cid}).status_code == 422                 # foreign carrier
    assert client.put(f"{B}/carriers/{cid}/prefixes", headers=h2, json={"tracking_prefixes": ["A"]}).status_code == 422
    assert client.get(f"{B}/shipments", headers=h2).json()["total"] == 0 and client.get(f"{B}/staff", headers=h2).json() == []
    assert client.get(f"{B}/scan/recent", headers=h2).json() == []
    # the same tracking code is independent in each workspace
    assert scan(client, h2, "SPX_SHARED")["result"] == "ok_new"
    assert scan(client, auth, "SPX_SHARED")["result"] == "duplicate"
