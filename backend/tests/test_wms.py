"""WMS API: shifts, scan out, scan-first-file-later, parcels, three kinds of source files, handovers, staff and
schedule, permissions, tenant isolation (real PostgreSQL)."""
import io
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone

from openpyxl import Workbook
from sqlalchemy import select, update

from app.models_wms import ScanLog, ScanReconciliation, Shipment
from tests import pdf_fixture as fx

B = "/api/wms"
VN = timezone(timedelta(hours=7))


def today():
    return datetime.now(VN).date().isoformat()


# ---------------------------------------------------------------- helpers

def mk_carrier(client, h, code="SPX", name="SPX Express", prefixes=("SPX",)):
    r = client.post("/api/master/partners", headers=h, json={"type": "carrier", "code": code, "name": name, "extra": {"tracking_prefixes": list(prefixes)}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mk_wh(client, h, code="HN", name="Kho Hà Nội"):
    r = client.post("/api/master/warehouses", headers=h, json={"code": code, "name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def start_shift(client, h, wid):
    r = client.post(f"{B}/shifts/start-self", headers=h, json={"warehouse_id": wid})
    assert r.status_code == 200, r.text
    return r.json()


def floor(client, h, code="HN", name="Kho Hà Nội"):
    """A warehouse with the caller's own shift running."""
    wid = mk_wh(client, h, code, name)
    start_shift(client, h, wid)
    return wid


def scan(client, h, code, wid, **kw):
    r = client.post(f"{B}/scan", headers=h, json={"code": code, "warehouse_id": wid, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def new_ship(client, h, code, **kw):
    r = client.post(f"{B}/shipments", headers=h, json={"tracking_code": code, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def ship_and_scan(client, h, code, wid, **kw):
    new_ship(client, h, code, **kw)
    r = scan(client, h, code, wid)
    assert r["result"] == "ok", r
    return r["shipment"]


def find(client, h, code):
    items = client.get(f"{B}/shipments", headers=h, params={"q": code, "limit": 500}).json()["items"]
    return next(x for x in items if x["tracking_code"] == code)


def detail(client, h, sid):
    return client.get(f"{B}/shipments/{sid}", headers=h).json()


def adjust(client, h, s, target, reason="kiểm tra lại với khách"):
    return client.post(f"{B}/shipments/{s['id']}/adjust", headers=h, json={"version": s["version"], "target": target, "reason": reason})


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def upload(client, h, data, name="a.xlsx", dry_run=True, **form):
    return client.post(f"{B}/shipments/import", headers=h, data={"dry_run": "true" if dry_run else "false", **form},
                       files={"file": (name, data)})


def rival(client):
    r = client.post("/api/auth/register", json={"email": "rival@example.com", "password": "another-pass-1"}).json()
    return {"Authorization": f"Bearer {r['token']}", "X-Workspace-Id": r["me"]["workspaces"][0]["id"]}


def backdate(db_session, code, hours):
    """Move a parcel's scan time into the past (simulates backlog)."""
    with db_session() as s:
        s.execute(update(Shipment).where(Shipment.tracking_code == code).values(scanned_at=datetime.now(timezone.utc) - timedelta(hours=hours)))
        s.commit()


# ---------------------------------------------------------------- shifts

def test_scanning_needs_a_warehouse_and_an_active_shift(client, auth):
    wh = mk_wh(client, auth)
    assert client.post(f"{B}/scan", headers=auth, json={"code": "VN100001"}).status_code == 422
    r = client.post(f"{B}/scan", headers=auth, json={"code": "VN100001", "warehouse_id": wh})
    assert r.status_code == 409 and "ca" in r.json()["detail"]["message"]
    ctx = client.get(f"{B}/scan/context", headers=auth).json()
    assert ctx["shifts"] == [] and ctx["can_start_shift"] is True
    a = start_shift(client, auth, wh)
    assert start_shift(client, auth, wh)["id"] == a["id"]                    # opening again returns the running one
    other = mk_wh(client, auth, "HCM", "Kho HCM")
    assert client.post(f"{B}/scan", headers=auth, json={"code": "VN100001", "warehouse_id": other}).status_code == 409
    assert client.post(f"{B}/scan", headers=auth, json={"code": "VN100001", "warehouse_id": wh,
                                                        "shift_id": str(uuid.uuid4())}).status_code == 409
    assert scan(client, auth, "VN100001", wh, shift_id=a["id"])["result"] == "pending"
    assert client.get(f"{B}/shifts", headers=auth).json() == []              # quick shifts are not part of the shift list
    assert client.get(f"{B}/scan/context", headers=auth).json()["shifts"][0]["id"] == a["id"]


def test_warehouse_account_scans_only_in_a_shift_assigned_by_a_manager(client, auth, make_user):
    wh = mk_wh(client, auth)
    kho = make_user("kho@example.com", "warehouse")
    assert client.post(f"{B}/shifts/start-self", headers=kho, json={"warehouse_id": wh}).status_code == 403
    assert client.post(f"{B}/scan", headers=kho, json={"code": "VN100001", "warehouse_id": wh}).status_code == 409
    me = client.get("/api/auth/me", headers=kho).json()
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "Nguyễn An", "user_id": me["id"]}).json()
    sh = client.post(f"{B}/shifts", headers=auth, json={"name": "Cả ngày", "start_time": "00:00", "end_time": "23:59"}).json()
    assert client.post(f"{B}/schedule", headers=auth, json={"date": today(), "staff_id": st["id"], "shift_id": sh["id"],
                                                            "warehouse_id": wh}).status_code == 201
    new_ship(client, auth, "VN100001")
    r = scan(client, kho, "VN100001", wh)
    assert r["result"] == "ok" and r["employee"] == "Nguyễn An" and r["shift"] == "Cả ngày"
    assert r["shipment"]["scanned_by_name"] == "Nguyễn An" and r["shipment"]["shift_name"] == "Cả ngày"
    assert r["counters"]["today"] == r["counters"]["mine"]                   # a warehouse account only sees its own counts


# ---------------------------------------------------------------- scan out

def test_unknown_code_is_saved_as_pending_and_never_creates_a_parcel(client, auth, db_session):
    wh = floor(client, auth)
    r = scan(client, auth, " vn 9990001 ", wh, method="hid")
    assert r["result"] == "pending" and r["pending"] is True and r["shipment"] is None and r["code"] == "VN9990001"
    assert "chờ file đối soát" in r["message"]
    assert (r["counters"]["mine"]["pending"], r["counters"]["mine"]["accepted"], r["counters"]["mine"]["rejected"]) == (1, 0, 0)
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0
    ex = client.get(f"{B}/exceptions", headers=auth).json()
    assert ex["total"] == 1 and ex["items"][0]["kind"] == "pending" and ex["items"][0]["code"] == "VN9990001"
    with db_session() as s:
        log = s.scalars(select(ScanLog)).one()
    assert log.method == "hid" and log.warehouse_id == wh and log.staff_id and log.shift_id


def test_every_scan_result(client, auth):
    wh = floor(client, auth)
    other = mk_wh(client, auth, "HCM", "Kho HCM")
    spx, ghn = mk_carrier(client, auth), mk_carrier(client, auth, "GHN", "GHN", ())
    new_ship(client, auth, "SPXA0001", warehouse_id=wh)
    new_ship(client, auth, "CANCEL01")
    c = find(client, auth, "CANCEL01")
    assert client.post(f"{B}/shipments/{c['id']}/cancel", headers=auth, json={"version": c["version"]}).status_code == 200
    held = new_ship(client, auth, "HOLD0001")
    assert adjust(client, auth, held, "blocked").status_code == 200
    new_ship(client, auth, "OTHERWH1", warehouse_id=other)
    new_ship(client, auth, "CARRIER1", carrier_id=ghn)
    got = {code: scan(client, auth, code, wh, carrier_id=spx)["result"]
           for code in ("SPXA0001", "CANCEL01", "HOLD0001", "OTHERWH1", "CARRIER1", "NOSUCH01", "MÃ-SAI-01")}
    assert got == {"SPXA0001": "ok", "CANCEL01": "cancelled", "HOLD0001": "blocked", "OTHERWH1": "warehouse_mismatch",
                   "CARRIER1": "carrier_mismatch", "NOSUCH01": "pending", "MÃ-SAI-01": "invalid"}
    again = scan(client, auth, "spxa0001", wh)
    assert again["result"] == "duplicate" and again["first_scan"]["by"] and "đã được quét lúc" in again["message"]
    assert again["shipment"]["version"] == find(client, auth, "SPXA0001")["version"]
    mine = again["counters"]["mine"]
    assert (mine["ok"], mine["duplicate"], mine["pending"], mine["rejected"], mine["total"]) == (1, 1, 1, 5, 8)
    for code in ("CANCEL01", "HOLD0001", "OTHERWH1", "CARRIER1"):
        assert find(client, auth, code)["scanned_at"] is None
    kinds = sorted(x["kind"] for x in client.get(f"{B}/exceptions", headers=auth).json()["items"])
    assert kinds == ["blocked", "cancelled", "carrier_mismatch", "pending", "warehouse_mismatch"]
    assert [x["result"] for x in client.get(f"{B}/scans", headers=auth, params={"result": "duplicate"}).json()] == ["duplicate"]
    assert client.get(f"{B}/scans", headers=auth, params={"result": "weird"}).status_code == 422


def test_scan_accepts_qr_json_and_infers_nothing_for_unknown_codes(client, auth):
    wh = floor(client, auth)
    mk_carrier(client, auth)
    new_ship(client, auth, "SPXQR001")
    r = scan(client, auth, json.dumps({"tracking_code": "spxqr001"}), wh, method="camera")
    assert r["result"] == "ok" and r["code"] == "SPXQR001"
    p = scan(client, auth, "SPXUNKNOWN1", wh)
    assert p["result"] == "pending" and p["hint"] == {"carrier_name": "SPX Express", "source": "prefix"}
    assert client.post(f"{B}/scan", headers=auth, json={"code": "", "warehouse_id": wh}).status_code == 422
    assert client.post(f"{B}/scan", headers=auth, json={"code": "X" * 3000, "warehouse_id": wh}).status_code == 422


def test_request_id_replays_the_first_answer(client, auth, db_session):
    wh = floor(client, auth)
    new_ship(client, auth, "IDEM0001")
    first = scan(client, auth, "IDEM0001", wh, request_id="req-1")
    second = scan(client, auth, "IDEM0001", wh, request_id="req-1")
    assert first["result"] == second["result"] == "ok" and second["replayed"] is True and first["replayed"] is False
    assert second["log_id"] == first["log_id"] and second["counters"]["mine"]["total"] == 1
    clash = client.post(f"{B}/scan", headers=auth, json={"code": "IDEM0002", "warehouse_id": wh, "request_id": "req-1"})
    assert clash.status_code == 409
    with db_session() as s:
        assert len(s.scalars(select(ScanLog)).all()) == 1


def _parallel(n, call):
    out, errors = [], []

    def go(i):
        try:
            out.append(call(i))
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    return out


def test_concurrent_scans_of_one_parcel_succeed_exactly_once(client, auth):
    wh = floor(client, auth)
    new_ship(client, auth, "RACE0001")
    results = _parallel(4, lambda i: scan(client, auth, "RACE0001", wh, request_id=f"r{i}")["result"])
    assert sorted(results) == ["duplicate", "duplicate", "duplicate", "ok"]


def test_concurrent_retries_of_one_request_write_one_scan(client, auth, db_session):
    wh = floor(client, auth)
    new_ship(client, auth, "RACE0002")
    results = _parallel(4, lambda i: scan(client, auth, "RACE0002", wh, request_id="same"))
    assert {r["result"] for r in results} == {"ok"} and sorted(r["replayed"] for r in results) == [False, True, True, True]
    with db_session() as s:
        assert len(s.scalars(select(ScanLog)).all()) == 1


# ---------------------------------------------------------------- scan first, file later

def test_later_import_matches_pending_scans_with_the_original_time(client, auth, db_session):
    wh = floor(client, auth)
    first = scan(client, auth, "PRE00001", wh, request_id="pre-1")
    second = scan(client, auth, "PRE00001", wh)
    assert first["result"] == second["result"] == "pending"
    data = xlsx([["Mã vận đơn"], ["PRE00001"], ["PRE00002"]])
    pv = upload(client, auth, data, warehouse_id=str(wh)).json()
    assert pv["pending_prescans"] == 1 and client.get(f"{B}/shipments", headers=auth).json()["total"] == 0
    done = upload(client, auth, data, dry_run=False, warehouse_id=str(wh)).json()
    assert (done["created"], done["reconciled_scans"], done["reconciled_duplicates"]) == (2, 1, 1)
    s = find(client, auth, "PRE00001")
    assert s["status"] == "scanned" and s["scanned_at"] == first["at"] and s["shift_name"] and s["scanned_by_name"]
    assert s["handover_id"] is None and s["handed_over_at"] is None             # nothing is handed over automatically
    d = detail(client, auth, s["id"])
    assert [(x["original_result"], x["result"], x["reconciled"]) for x in d["scan_logs"]] == [
        ("pending", "duplicate", True), ("pending", "ok", True)]
    with db_session() as db:
        assert [x.result for x in db.scalars(select(ScanLog).order_by(ScanLog.id))] == ["pending", "pending"]   # originals untouched
        assert len(db.scalars(select(ScanReconciliation)).all()) == 2
    assert client.get(f"{B}/exceptions", headers=auth).json()["total"] == 0
    assert client.get(f"{B}/exceptions", headers=auth, params={"status": "resolved"}).json()["total"] == 2
    replay = scan(client, auth, "PRE00001", wh, request_id="pre-1")
    assert replay["result"] == "ok" and replay["reconciled"] is True and replay["replayed"] is True
    counts = client.get(f"{B}/scan/context", headers=auth).json()["mine"]
    assert (counts["ok"], counts["duplicate"], counts["pending"]) == (1, 1, 0)
    assert find(client, auth, "PRE00002")["status"] == "created"


def test_manual_entry_matches_a_pending_scan_too_and_warehouse_and_carrier_must_agree(client, auth):
    wh = floor(client, auth)
    other = mk_wh(client, auth, "HCM", "Kho HCM")
    spx, ghn = mk_carrier(client, auth), mk_carrier(client, auth, "GHN", "GHN", ())
    scan(client, auth, "MAN00001", wh)
    scan(client, auth, "MAN00002", wh)
    scan(client, auth, "MAN00003", wh, carrier_id=spx)
    assert new_ship(client, auth, "MAN00001")["status"] == "scanned"
    assert new_ship(client, auth, "MAN00002", warehouse_id=other)["status"] == "created"
    assert new_ship(client, auth, "MAN00003", carrier_id=ghn)["status"] == "created"
    assert client.get(f"{B}/exceptions", headers=auth).json()["total"] == 2


# ---------------------------------------------------------------- parcels: holds, edits, lists

def test_hold_and_release_need_a_reason_and_keep_scan_history(client, auth):
    wh = floor(client, auth)
    s = new_ship(client, auth, "ADJ00001")
    assert adjust(client, auth, s, "blocked", "ngắn").status_code == 422
    held = adjust(client, auth, s, "review", "chờ xác nhận địa chỉ")
    assert held.status_code == 200 and held.json()["state"] == "review" and held.json()["hold_reason"] == "chờ xác nhận địa chỉ"
    assert scan(client, auth, "ADJ00001", wh)["result"] == "blocked"
    assert client.get(f"{B}/shipments", headers=auth, params={"status": "exceptions"}).json()["total"] == 1
    free = adjust(client, auth, held.json(), "awaiting_scan").json()
    assert free["state"] == "created" and free["hold"] == ""
    done = scan(client, auth, "ADJ00001", wh)["shipment"]
    assert adjust(client, auth, done, "awaiting_scan").status_code == 409        # a scan cannot be erased
    blocked = adjust(client, auth, done, "blocked").json()
    assert blocked["state"] == "blocked" and blocked["scanned_at"] == done["scanned_at"]
    back = adjust(client, auth, blocked, "scanned").json()
    assert back["state"] == "scanned"
    assert adjust(client, auth, {**back, "version": 1}, "blocked").status_code == 409
    assert adjust(client, auth, new_ship(client, auth, "ADJ00002"), "scanned").status_code == 409


def test_exception_resolution_records_a_reason_and_ships_nothing(client, auth):
    wh = floor(client, auth)
    scan(client, auth, "EXC00001", wh)
    x = client.get(f"{B}/exceptions", headers=auth).json()["items"][0]
    assert client.post(f"{B}/exceptions/{x['id']}/resolve", headers=auth, json={"reason": "ok"}).status_code == 422
    assert client.post(f"{B}/exceptions/{x['id']}/resolve", headers=auth, json={"reason": "đã kiểm tra tem giả"}).status_code == 200
    assert client.post(f"{B}/exceptions/{x['id']}/resolve", headers=auth, json={"reason": "đã kiểm tra tem giả"}).status_code == 409
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0


def test_shipment_create_validation_and_uniqueness(client, auth):
    s = new_ship(client, auth, " vn 0001 ", order_number="DH-9", note=" ghi chú ")
    assert s["tracking_code"] == "VN0001" and s["order_ref"] == "DH-9" == s["order_number"] and s["note"] == "ghi chú"
    assert s["source"] == "manual" and "unmatched" not in s
    assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": "vn0001"}).status_code == 409
    for bad in ("  ", "AB", "MÃ-LẠ-001"):
        assert client.post(f"{B}/shipments", headers=auth, json={"tracking_code": bad}).status_code == 422


def test_shipment_update_cas_and_fields(client, auth):
    cid = mk_carrier(client, auth)
    s = new_ship(client, auth, "EDIT0001")
    u = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": s["version"], "note": "ok", "carrier_id": cid, "order_ref": "99"}).json()
    assert u["note"] == "ok" and u["carrier_name"] == "SPX Express" and u["order_ref"] == "99" and u["version"] == s["version"] + 1
    stale = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": s["version"], "note": "x"})
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["version"] == u["version"]
    r = client.put(f"{B}/shipments/{s['id']}", headers=auth, json={"version": u["version"], "carrier_id": None}).json()
    assert r["carrier_id"] is None and r["carrier_name"] == "" and r["note"] == "ok" and r["order_ref"] == "99"


def test_shipment_cancel_and_delete_rules(client, auth):
    wh = floor(client, auth)
    a = new_ship(client, auth, "DEL00001")
    assert client.delete(f"{B}/shipments/{a['id']}", headers=auth).status_code == 204
    assert client.get(f"{B}/shipments/{a['id']}", headers=auth).status_code == 404
    sc = ship_and_scan(client, auth, "DEL00002", wh)
    assert client.delete(f"{B}/shipments/{sc['id']}", headers=auth).status_code == 409
    c = client.post(f"{B}/shipments/{sc['id']}/cancel", headers=auth, json={"version": sc["version"], "reason": "khách hủy"})
    assert c.status_code == 200 and c.json()["status"] == "cancelled" and "khách hủy" in c.json()["note"]
    assert client.delete(f"{B}/shipments/{sc['id']}", headers=auth).status_code == 409
    assert client.post(f"{B}/shipments/{sc['id']}/cancel", headers=auth, json={"version": c.json()["version"]}).status_code == 409
    assert client.put(f"{B}/shipments/{sc['id']}", headers=auth, json={"version": c.json()["version"], "note": "x"}).status_code == 409
    assert scan(client, auth, "DEL00002", wh)["result"] == "duplicate"        # already left once: still a duplicate


def test_shipment_list_filters(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    new_ship(client, auth, "LIST0001", order_ref="A1", order_channel="tiktok", carrier_id=cid, ship_date=today())
    new_ship(client, auth, "LIST0002", ship_date="2026-01-02")
    ship_and_scan(client, auth, "LIST0003", wh)
    ship_and_scan(client, auth, "SPXLIST4", wh)
    got = client.get(f"{B}/shipments", headers=auth).json()
    assert got["total"] == 4 and got["by_status"] == {"created": 2, "scanned": 2}
    codes = lambda **p: {x["tracking_code"] for x in client.get(f"{B}/shipments", headers=auth, params=p).json()["items"]}  # noqa: E731
    assert codes(status="scanned") == codes(status="waiting") == {"LIST0003", "SPXLIST4"}
    assert codes(status="unscanned") == {"LIST0001", "LIST0002"}
    assert codes(carrier_id=cid) == {"LIST0001", "SPXLIST4"}
    assert codes(channel="tiktok") == codes(q="a1") == {"LIST0001"}
    assert codes(warehouse_id=wh) == {"LIST0003", "SPXLIST4"}
    assert codes(date_basis="due", date_from="2026-01-01", date_to="2026-01-31") == {"LIST0002"}
    p1 = client.get(f"{B}/shipments", headers=auth, params={"limit": 3, "offset": 0}).json()
    p2 = client.get(f"{B}/shipments", headers=auth, params={"limit": 3, "offset": 3}).json()
    assert len(p1["items"]) == 3 and len(p2["items"]) == 1
    assert client.get(f"{B}/shipments", headers=auth, params={"status": "weird"}).status_code == 422
    assert client.get(f"{B}/shipments", headers=auth, params={"date_from": "2026-02-02", "date_to": "2026-01-01"}).status_code == 422


# ---------------------------------------------------------------- quick list import

HEAD = ["Mã vận đơn", "Mã đơn hàng", "Đơn vị vận chuyển", "Ngày"]


def test_import_dry_run_writes_nothing_and_reports_row_errors(client, auth):
    mk_carrier(client, auth)
    data = xlsx([HEAD, ["spx001", 2600000001, "SPX Express", "2026-11-20"], ["", "x", "", ""], ["GHN002", "", "Giao Hàng Nhanh", "20/11/2026"],
                 ["SPX001", "dup", "", ""], ["BAD001", "", "", "not a date"], ["A" * 100, "", "", ""],
                 [8.6e15, "", "", ""]])
    r = upload(client, auth, data)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["dry_run"] is True and j["total_rows"] == 7
    assert (j["created"], j["updated"], j["skipped"], j["error_count"]) == (2, 0, 1, 4)
    assert {e["row"] for e in j["errors"]} == {3, 6, 7, 8}
    assert any("Trùng mã" in p["message"] for p in j["preview"])
    assert "Giao Hàng Nhanh" in j["warnings"][0]
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0


def test_import_commit_creates_updates_and_never_downgrades(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    ship_and_scan(client, auth, "SPX100", wh)
    s2 = new_ship(client, auth, "SPX200")
    s3 = ship_and_scan(client, auth, "SPX300", wh)
    h = client.post(f"{B}/handovers", headers=auth, json={"carrier_id": cid, "shipment_ids": [s3["id"]]}).json()
    assert client.post(f"{B}/handovers/{h['id']}/confirm", headers=auth, json={"version": h["version"]}).status_code == 200
    data = xlsx([HEAD, ["SPX100", "5001", "", "2026-11-01"], ["SPX200", "5002", "SPX Express", ""], ["SPX300", "5003", "", ""],
                 ["SPX400", "5004", "", "2026-11-02"], ["SPX200", "", "", ""]])
    j = upload(client, auth, data, dry_run=False).json()
    assert (j["created"], j["updated"], j["skipped"], j["error_count"]) == (1, 3, 1, 0)
    by = {x["tracking_code"]: x for x in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert by["SPX100"]["status"] == "scanned" and by["SPX100"]["order_ref"] == "5001" and by["SPX100"]["ship_date"] == "2026-11-01"
    assert by["SPX200"]["status"] == "created" and by["SPX200"]["version"] == s2["version"] + 1
    assert by["SPX300"]["status"] == "handed_over" and by["SPX300"]["order_ref"] == "5003"
    assert by["SPX400"]["source"] == "import" and by["SPX400"]["carrier_name"] == "SPX Express"
    j2 = upload(client, auth, data, dry_run=False).json()
    assert j2["created"] == 0 and j2["updated"] == 0 and j2["skipped"] == 5


def test_import_resolves_native_order_numbers_and_skips_cancelled(client, auth):
    cust = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH1", "name": "Shop An"}).json()["id"]
    o = client.post("/api/orders/sales", headers=auth, json={"order_type": "wholesale", "date": "2026-11-20", "partner_id": cust,
                                                              "lines": [{"product_code": "MIU88", "quantity": 2, "unit_price": 100000}]}).json()
    c = new_ship(client, auth, "CANC0001")
    client.post(f"{B}/shipments/{c['id']}/cancel", headers=auth, json={"version": c["version"]})
    j = upload(client, auth, xlsx([HEAD, ["WSALE001", o["number"], "", ""], ["CANC0001", "9", "", ""]]), dry_run=False).json()
    assert j["created"] == 1 and j["skipped"] == 1
    items = {x["tracking_code"]: x for x in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert items["WSALE001"]["order_channel"] == "wholesale" and items["WSALE001"]["order_ref"] == o["id"]
    assert items["CANC0001"]["status"] == "cancelled" and items["CANC0001"]["order_ref"] == ""


def test_import_csv_and_bad_files(client, auth):
    csv = "Mã vận đơn;Mã đơn hàng\nCSV00001;100\nCSV00002;101\n".encode("utf-8-sig")
    assert upload(client, auth, csv, "t.csv", dry_run=False).json()["created"] == 2
    assert upload(client, auth, xlsx([["Cột A", "Cột B"], [1, 2]])).status_code == 422
    assert upload(client, auth, b"not an excel", "bad.xlsx").status_code == 422
    assert upload(client, auth, b"x", "bad.pdf").status_code == 422
    assert upload(client, auth, xlsx([HEAD])).status_code == 422


def test_import_template_endpoint(client, auth):
    t = client.get(f"{B}/import/template", headers=auth).json()
    assert t["headers"] == HEAD and len(t["rows"]) == 2
    assert len(t["full"]["headers"]) == 13 and "warehouse" in t["full"]["required"]


# ---------------------------------------------------------------- full order file

FULL = ["Mã vận đơn", "Mã đơn hàng", "Sàn", "Gian hàng", "Đơn vị vận chuyển", "Ngày cần xuất (YYYY-MM-DD)", "Trạng thái", "SKU",
        "Tên sản phẩm", "Màu", "Size", "Số lượng", "Kho"]


def line(code="862000000001", order="O-1", sku="A-1", qty=1, status="", carrier="J&T", wh="HN", shop="MIU", channel="TikTok",
         due="2026-11-26"):
    return [code, order, channel, shop, carrier, due, status, sku, "Áo thun", "Đen", "M", qty, wh]


def orders(client, h, rows, dry_run=False, mapping=None, head=FULL):
    form = {"dry_run": "true" if dry_run else "false"}
    if mapping:
        form["mapping"] = json.dumps(mapping)
    return client.post(f"{B}/import/orders", headers=h, data=form, files={"file": ("don.xlsx", xlsx([head, *rows]))})


def test_full_order_file_preview_then_commit_with_products(client, auth):
    wh = floor(client, auth)
    jt = mk_carrier(client, auth, "JT", "J&T Express", ())
    rows = [line(), line(sku="A-2", qty=2), line(sku="A-1", qty=3), line("862000000002", "O-2", status="blocked"),
            line("862000000003", "O-3", status="cancelled"), line("862000000004", "O-4", wh="KHO-LA")]
    pv = orders(client, auth, rows, dry_run=True)
    assert pv.status_code == 200, pv.text
    j = pv.json()
    assert (j["orders"], j["parcels"], j["new_parcels"], j["error_count"]) == (3, 3, 3, 1) and "KHO-LA" in j["errors"][0]["message"]
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0
    assert orders(client, auth, rows).status_code == 200
    s = find(client, auth, "862000000001")
    assert s["source"] == "file" and s["carrier_id"] == jt and s["warehouse_id"] == wh and s["ship_date"] == "2026-11-26"
    assert s["order_channel"] == "tiktok" and s["shop"] == "MIU" and s["order_ref"] == "O-1"
    items = detail(client, auth, s["id"])["items"]
    assert {(i["sku"], i["quantity"]) for i in items} == {("A-1", 4), ("A-2", 2)}
    assert find(client, auth, "862000000002")["state"] == "blocked"
    assert find(client, auth, "862000000003")["status"] == "cancelled"
    r = scan(client, auth, "862000000001", wh)
    assert r["result"] == "ok" and len(r["shipment"]["items"]) == 2
    again = orders(client, auth, [line(qty=5)]).json()                       # products are replaced, scan history stays
    assert again["existing_parcels"] == 1
    s2 = find(client, auth, "862000000001")
    assert s2["status"] == "scanned" and s2["scanned_at"] == r["shipment"]["scanned_at"]
    assert [(i["sku"], i["quantity"]) for i in detail(client, auth, s2["id"])["items"]] == [("A-1", 5)]


def test_full_order_file_protects_existing_parcels(client, auth):
    wh = floor(client, auth)
    mk_wh(client, auth, "HCM", "Kho HCM")
    assert orders(client, auth, [line("862000000001", "O-1"), line("862000000002", "O-1")]).json()["parcels"] == 2
    missing = orders(client, auth, [line("862000000001", "O-1")]).json()
    assert missing["orders"] == 0 and "thiếu kiện" in missing["errors"][0]["message"]
    stolen = orders(client, auth, [line("862000000001", "O-9")]).json()
    assert stolen["orders"] == 0 and "đơn khác" in stolen["errors"][0]["message"]
    scan(client, auth, "862000000001", wh)
    for change in ({"carrier": "BEST"}, {"wh": "HCM"}, {"status": "cancelled"}):
        j = orders(client, auth, [line("862000000001", "O-1", **change), line("862000000002", "O-1", **change)]).json()
        assert j["orders"] == 0 and "ngoại lệ" in j["errors"][0]["message"], change
    ok = orders(client, auth, [line("862000000001", "O-1"), line("862000000002", "O-1", status="cancelled")]).json()
    assert ok["orders"] == 1
    assert find(client, auth, "862000000001")["status"] == "scanned" and find(client, auth, "862000000002")["status"] == "cancelled"


def test_full_order_file_matches_pending_scans_mapping_and_templates(client, auth):
    wh = floor(client, auth)
    scan(client, auth, "862000000007", wh)
    head = ["Vận đơn lạ", *FULL[1:]]
    need = orders(client, auth, [line("862000000007")], dry_run=True, head=head).json()
    assert need["missing_columns"] == ["Mã vận đơn"] and need["orders"] == 0 and "Vận đơn lạ" in need["headers"]
    assert orders(client, auth, [line("862000000007")], head=head).status_code == 422          # cannot commit unmapped
    mapping = {"tracking_code": "Vận đơn lạ"}
    pv = orders(client, auth, [line("862000000007")], dry_run=True, mapping=mapping, head=head).json()
    assert pv["orders"] == 1 and pv["pending_prescans"] == 1
    done = orders(client, auth, [line("862000000007")], mapping=mapping, head=head).json()
    assert done["reconciled_scans"] == 1 and find(client, auth, "862000000007")["status"] == "scanned"
    t = client.put(f"{B}/import/templates", headers=auth, json={"name": "Sàn A", "mapping": mapping})
    assert t.status_code == 200
    assert client.get(f"{B}/import/templates", headers=auth).json() == [t.json()]
    assert client.put(f"{B}/import/templates", headers=auth, json={"name": "B", "mapping": {"nope": "x"}}).status_code == 422
    assert orders(client, auth, [line()], head=["a", "b"]).status_code == 422


# ---------------------------------------------------------------- label PDF sources

def pdf_form(wh, **kw):
    return {"warehouse_id": str(wh), "shop": "MIU", "due_date": "2026-11-26", **kw}


def pdf_post(client, h, pages, wh, path="/manifests", name="tem.pdf", data=None, **kw):
    return client.post(f"{B}{path}", headers=h, data=pdf_form(wh, **kw),
                       files={"file": (name, data or fx.make_pdf(pages), "application/pdf")})


PAGES = [fx.label_text("862000000001", "586000000000000001"), fx.continuation_text("586000000000000001"),
         fx.label_text("862000000002", "586000000000000002"), fx.label_text("862000000001", "586000000000000001")]


def test_pdf_source_preview_save_and_report(client, auth):
    wh = floor(client, auth)
    jt = mk_carrier(client, auth, "JT", "J&T Express", ())
    early = scan(client, auth, "862000000002", wh)
    assert early["result"] == "pending"
    data = fx.make_pdf(PAGES)
    pv = pdf_post(client, auth, PAGES, wh, "/manifests/preview", data=data)
    assert pv.status_code == 200, pv.text
    j = pv.json()
    assert (j["page_count"], j["shipments"], j["orders"], j["duplicate_pages"], j["continuation_pages"]) == (4, 2, 2, 1, 1)
    assert j["can_commit"] is True and j["carrier_name"] == "J&T Express" and j["channel"] == "tiktok" and j["pending_prescans"] == 1
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0
    saved = pdf_post(client, auth, PAGES, wh, data=data).json()
    assert (saved["total"], saved["new_shipments"], saved["reconciled_scans"], saved["reused"]) == (2, 2, 1, False)
    s = find(client, auth, "862000000001")
    assert s["source"] == "pdf" and s["carrier_id"] == jt and s["order_ref"] == "586000000000000001" and s["ship_date"] == "2026-11-26"
    assert s["shop"] == "MIU" and s["warehouse_id"] == wh and s["status"] == "created"
    rep = client.get(f"{B}/manifests/{saved['id']}", headers=auth).json()
    t = rep["totals"]
    assert (t["expected"], t["orders"], t["scanned"], t["unscanned"], t["handed"], t["not_handed"]) == (2, 2, 1, 1, 0, 2)
    assert t["scanned_before_import"] == 1 and t["scan_complete"] is False and t["complete"] is False
    assert rep["rows"][0]["pages"] == [1, 2, 4]
    again = pdf_post(client, auth, PAGES, wh, data=data).json()
    assert again["reused"] is True and again["id"] == saved["id"]
    assert pdf_post(client, auth, PAGES, wh, data=data, shop="KHAC").status_code == 409
    assert len(client.get(f"{B}/manifests", headers=auth).json()) == 1
    scan(client, auth, "862000000001", wh)
    t = client.get(f"{B}/manifests/{saved['id']}", headers=auth).json()["totals"]
    assert t["scan_complete"] is True and t["complete"] is False              # scanned everything is not handed over everything
    ids = [find(client, auth, c)["id"] for c in ("862000000001", "862000000002")]
    ho = client.post(f"{B}/handovers", headers=auth, json={"carrier_id": jt, "warehouse_id": wh, "shipment_ids": ids}).json()
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": ho["version"]})
    t = client.get(f"{B}/manifests/{saved['id']}", headers=auth).json()["totals"]
    assert t["handed"] == 2 and t["complete"] is True


def test_pdf_source_refuses_anything_doubtful(client, auth):
    wh = floor(client, auth)
    r = pdf_post(client, auth, PAGES, wh)
    assert r.status_code == 422 and "Master Data" in r.json()["detail"]["message"]
    jt = mk_carrier(client, auth, "JT", "J&T Express", ())
    spx = mk_carrier(client, auth)
    bad = [*PAGES, "unrelated page"]
    pv = pdf_post(client, auth, bad, wh, "/manifests/preview").json()
    assert pv["can_commit"] is False and pv["error_count"] == 1 and pv["errors"][0]["page"] == 5
    assert pdf_post(client, auth, bad, wh).status_code == 422
    assert pdf_post(client, auth, PAGES, wh, carrier_id=spx).status_code == 422
    assert pdf_post(client, auth, PAGES, wh, channel="shopee").status_code == 422
    assert pdf_post(client, auth, PAGES, wh, shop=" ").status_code == 422
    assert pdf_post(client, auth, PAGES, wh, due_date="26/11/2026").status_code == 422
    assert pdf_post(client, auth, PAGES, wh, data=b"not a pdf").status_code == 422
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 0    # never saved partially
    # a parcel that contradicts the label blocks the whole file
    new_ship(client, auth, "862000000002", order_ref="SOMETHING-ELSE")
    pv = pdf_post(client, auth, PAGES, wh, "/manifests/preview", carrier_id=jt).json()
    assert pv["can_commit"] is False and pv["conflicts"][0]["tracking_code"] == "862000000002"
    assert pdf_post(client, auth, PAGES, wh).status_code == 409
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 1


def test_pdf_source_fills_empty_fields_and_can_be_archived_and_restored(client, auth):
    wh = floor(client, auth)
    mk_carrier(client, auth, "JT", "J&T Express", ())
    ship_and_scan(client, auth, "862000000001", wh)
    saved = pdf_post(client, auth, PAGES, wh)
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["new_shipments"] == 1
    s = find(client, auth, "862000000001")
    assert s["status"] == "scanned" and s["carrier_name"] == "J&T Express" and s["order_ref"] == "586000000000000001"
    sid = saved["id"]
    assert client.post(f"{B}/manifests/{sid}/archive", headers=auth, json={"reason": "sai"}).status_code == 422
    assert client.post(f"{B}/manifests/{sid}/archive", headers=auth, json={"reason": "nhập nhầm ngày xuất"}).status_code == 200
    assert client.get(f"{B}/manifests", headers=auth).json() == []
    assert client.get(f"{B}/manifests", headers=auth, params={"archived": True}).json()[0]["archive_reason"] == "nhập nhầm ngày xuất"
    assert pdf_post(client, auth, PAGES, wh).status_code in (409, 422)
    assert client.get(f"{B}/shipments", headers=auth).json()["total"] == 2     # archiving hides the source only
    assert client.post(f"{B}/manifests/{sid}/restore", headers=auth, json={"reason": "khôi phục để đối chiếu"}).status_code == 200
    assert len(client.get(f"{B}/manifests", headers=auth).json()) == 1
    assert client.delete(f"{B}/shipments/{find(client, auth, '862000000002')['id']}", headers=auth).status_code == 409


# ---------------------------------------------------------------- handovers

def open_handover(client, h, cid, **kw):
    r = client.post(f"{B}/handovers", headers=h, json={"carrier_id": cid, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def hscan(client, h, hid, code):
    r = client.post(f"{B}/handovers/{hid}/scan", headers=h, json={"code": code})
    assert r.status_code == 200, r.text
    return r.json()


def confirm(client, h, ho, **kw):
    cur = client.get(f"{B}/handovers/{ho['id']}", headers=h).json()
    return client.post(f"{B}/handovers/{ho['id']}/confirm", headers=h, json={"version": cur["version"], **kw})


def test_handover_without_carrier_count_and_immutable_after_confirm(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    ids = [ship_and_scan(client, auth, c, wh)["id"] for c in ("SPX0001", "SPX0002")]
    ho = open_handover(client, auth, cid, shipment_ids=ids, warehouse_id=wh, note="Chuyến chiều")
    assert ho["expected_count"] == 2 and ho["number"].startswith("BG-") and ho["number"].endswith("-001")
    assert {s["state"] for s in ho["shipments"]} == {"awaiting_handover"}
    c = confirm(client, auth, ho)
    assert c.status_code == 200, c.text
    c = c.json()
    assert c["status"] == "confirmed" and c["carrier_count"] is None and c["discrepancy"] is None
    assert {s["status"] for s in c["shipments"]} == {"handed_over"} and c["confirmed_by_name"] == "Owner"
    assert client.put(f"{B}/handovers/{ho['id']}", headers=auth, json={"version": c["version"], "note": "x"}).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/scan", headers=auth, json={"code": "SPX0001"}).status_code == 409
    assert confirm(client, auth, ho).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": c["version"], "reason": "muốn hủy phiếu này"}).status_code == 409
    ship = detail(client, auth, ids[0])
    assert client.post(f"{B}/shipments/{ids[0]}/cancel", headers=auth, json={"version": ship["version"]}).status_code == 409
    assert adjust(client, auth, ship, "blocked").status_code == 409
    assert scan(client, auth, "SPX0001", wh)["result"] == "duplicate"


def test_handover_carrier_count_is_checked_when_given(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    ho = open_handover(client, auth, cid)
    assert confirm(client, auth, ho).status_code == 422                       # empty sheet
    for c in ("SPX0001", "SPX0002", "SPX0003"):
        ship_and_scan(client, auth, c, wh)
        assert hscan(client, auth, ho["id"], c)["result"] == "ok"
    bad = confirm(client, auth, ho, carrier_count=2)
    assert bad.status_code == 422 and any("ghi chú" in e for e in bad.json()["detail"]["errors"])
    ok = confirm(client, auth, ho, carrier_count=2, note="Thiếu 1 kiện, shipper xác nhận").json()
    assert (ok["expected_count"], ok["carrier_count"], ok["discrepancy"]) == (3, 2, -1)


def test_handover_selection_is_all_or_nothing(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    good = ship_and_scan(client, auth, "SPX0001", wh)["id"]
    waiting = new_ship(client, auth, "SPX0002")["id"]
    r = client.post(f"{B}/handovers", headers=auth, json={"carrier_id": cid, "shipment_ids": [good, waiting]})
    assert r.status_code == 409 and "SPX0002" in r.json()["detail"]["errors"][0]
    assert client.get(f"{B}/handovers", headers=auth).json()["total"] == 0
    assert detail(client, auth, good)["handover_id"] is None


def test_handover_scan_rejections(client, auth):
    cid = mk_carrier(client, auth)
    gid = mk_carrier(client, auth, "GHN", "GHN Express", ("GHN",))
    wh = floor(client, auth)
    ho, other = open_handover(client, auth, cid), open_handover(client, auth, cid)
    new_ship(client, auth, "SPXNEW01")
    ship_and_scan(client, auth, "GHN0077", wh)
    ship_and_scan(client, auth, "SPXOK001", wh)
    held = ship_and_scan(client, auth, "SPXHOLD1", wh)
    adjust(client, auth, held, "review")
    can = ship_and_scan(client, auth, "SPXCAN01", wh)
    client.post(f"{B}/shipments/{can['id']}/cancel", headers=auth, json={"version": can["version"]})
    scan(client, auth, "SPXPEND1", wh)                                        # pending scans are not parcels
    res = {c: hscan(client, auth, ho["id"], c)["result"]
           for c in ("SPXNEW01", "GHN0077", "SPXHOLD1", "SPXCAN01", "SPXPEND1", "SPXOK001")}
    assert res == {"SPXNEW01": "rejected", "GHN0077": "rejected", "SPXHOLD1": "rejected", "SPXCAN01": "rejected",
                   "SPXPEND1": "not_found", "SPXOK001": "ok"}
    assert hscan(client, auth, ho["id"], "SPXOK001")["result"] == "duplicate"
    r = hscan(client, auth, other["id"], "SPXOK001")
    assert r["result"] == "rejected" and ho["number"] in r["message"]
    ship_and_scan(client, auth, "FREE0001", wh)
    assert hscan(client, auth, ho["id"], "FREE0001")["shipment"]["carrier_name"] == "SPX Express"
    assert hscan(client, auth, open_handover(client, auth, gid)["id"], "GHN0077")["result"] == "ok"
    inside = find(client, auth, "SPXOK001")
    assert adjust(client, auth, inside, "blocked").status_code == 409


def test_handover_warehouse_mismatch_rejected(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    other = mk_wh(client, auth, "HCM", "Kho HCM")
    ship_and_scan(client, auth, "SPXW0001", wh)
    ho = open_handover(client, auth, cid, warehouse_id=other)
    r = hscan(client, auth, ho["id"], "SPXW0001")
    assert r["result"] == "rejected" and "kho khác" in r["message"]


def test_handover_remove_and_cancel_release_parcels(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    ids = [ship_and_scan(client, auth, c, wh)["id"] for c in ("SPX0001", "SPX0002")]
    ho = open_handover(client, auth, cid, shipment_ids=ids)
    r = client.delete(f"{B}/handovers/{ho['id']}/shipments/{ids[0]}", headers=auth)
    assert r.status_code == 200 and r.json()["expected_count"] == 1
    assert client.delete(f"{B}/handovers/{ho['id']}/shipments/{ids[0]}", headers=auth).status_code == 404
    cur = r.json()
    assert client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": ho["version"], "reason": "nhầm hãng vận chuyển"}).status_code == 409
    assert client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": cur["version"]}).status_code == 422
    c = client.post(f"{B}/handovers/{ho['id']}/cancel", headers=auth, json={"version": cur["version"], "reason": "nhầm hãng vận chuyển"})
    assert c.status_code == 200 and c.json()["cancel_reason"] == "nhầm hãng vận chuyển" and len(c.json()["shipments"]) == 2
    ships = client.get(f"{B}/shipments", headers=auth, params={"status": "scanned"}).json()
    assert ships["total"] == 2 and all(s["handover_id"] is None for s in ships["items"])
    ho2 = open_handover(client, auth, cid)
    assert hscan(client, auth, ho2["id"], "SPX0002")["result"] == "ok" and ho2["number"].endswith("-002")


def test_confirm_with_stale_version_conflicts_when_someone_adds_parcels(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    ho = open_handover(client, auth, cid)
    for c in ("SPX0001", "SPX0002"):
        ship_and_scan(client, auth, c, wh)
    v1 = hscan(client, auth, ho["id"], "SPX0001")["handover"]["version"]
    hscan(client, auth, ho["id"], "SPX0002")
    r = client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v1})
    assert r.status_code == 409 and r.json()["detail"]["current"]["expected_count"] == 2


def test_handover_validation_and_listing(client, auth):
    cid = mk_carrier(client, auth)
    assert client.post(f"{B}/handovers", headers=auth, json={}).status_code == 422
    assert client.post(f"{B}/handovers", headers=auth, json={"carrier_name": "Shipper tự do"}).status_code == 201
    assert client.post(f"{B}/handovers", headers=auth, json={"carrier_id": str(uuid.UUID(int=0))}).status_code == 422
    o = open_handover(client, auth, cid)
    assert client.get(f"{B}/handovers", headers=auth).json()["total"] == 2
    assert client.get(f"{B}/handovers", headers=auth, params={"carrier_id": cid}).json()["total"] == 1
    ok = client.put(f"{B}/handovers/{o['id']}", headers=auth, json={"version": o["version"], "note": "ghi chú mới"})
    assert ok.status_code == 200 and ok.json()["note"] == "ghi chú mới"
    assert client.put(f"{B}/handovers/{o['id']}", headers=auth, json={"version": o["version"], "note": "stale"}).status_code == 409


# ---------------------------------------------------------------- staff, shifts, schedule

def test_staff_crud_rules(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    s = client.post(f"{B}/staff", headers=auth, json={"code": "nv01", "name": " An ", "phone": "0909"})
    assert s.status_code == 201 and s.json()["code"] == "NV01" and s.json()["name"] == "An"
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "Dup"}).status_code == 409
    assert client.post(f"{B}/staff", headers=auth, json={"code": "bad code", "name": "x"}).status_code == 422
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV02", "name": "B", "user_id": str(uuid.UUID(int=0))}).status_code == 422
    link = client.post(f"{B}/staff", headers=auth, json={"code": "NV03", "name": "C", "user_id": me["id"]})
    assert link.status_code == 201 and link.json()["user_email"] == "owner@example.com"
    assert client.post(f"{B}/staff", headers=auth, json={"code": "NV04", "name": "D", "user_id": me["id"]}).status_code == 409
    j = s.json()
    up = client.put(f"{B}/staff/{j['id']}", headers=auth, json={"code": "NV01", "name": "An B", "status": "inactive", "version": j["version"]})
    assert up.status_code == 200 and up.json()["status"] == "inactive" and up.json()["version"] == j["version"] + 1
    assert client.put(f"{B}/staff/{j['id']}", headers=auth, json={"code": "NV01", "name": "x", "version": j["version"]}).status_code == 409
    assert client.delete(f"{B}/staff/{j['id']}", headers=auth).status_code == 204
    assert client.get(f"{B}/members", headers=auth).status_code == 200


def test_shift_rules(client, auth):
    r = client.post(f"{B}/shifts", headers=auth, json={"name": "Ca đêm", "start_time": "22:00", "end_time": "06:00"})
    assert r.status_code == 201 and r.json()["overnight"] is True
    assert client.post(f"{B}/shifts", headers=auth, json={"name": "Ca đêm", "start_time": "01:00", "end_time": "02:00"}).status_code == 409
    for start, end in (("08:00", "08:00"), ("25:99", "08:00"), ("abc", "08:00")):
        assert client.post(f"{B}/shifts", headers=auth, json={"name": start, "start_time": start, "end_time": end}).status_code == 422
    j = r.json()
    up = client.put(f"{B}/shifts/{j['id']}", headers=auth, json={"name": "Ca đêm 2", "start_time": "21:00", "end_time": "05:00", "version": j["version"]})
    assert up.status_code == 200 and up.json()["start_time"] == "21:00"
    assert client.put(f"{B}/shifts/{j['id']}", headers=auth, json={"name": "x", "start_time": "21:00", "end_time": "05:00", "version": j["version"]}).status_code == 409


def test_schedule_assign_unassign_and_delete_guards(client, auth):
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "An"}).json()
    sh = client.post(f"{B}/shifts", headers=auth, json={"name": "Sáng", "start_time": "07:00", "end_time": "15:00"}).json()
    body = {"date": "2026-11-23", "staff_id": st["id"], "shift_id": sh["id"]}
    a = client.post(f"{B}/schedule", headers=auth, json=body)
    assert a.status_code == 201 and a.json()["staff_name"] == "An" and a.json()["shift_name"] == "Sáng"
    assert client.post(f"{B}/schedule", headers=auth, json=body).status_code == 409
    got = client.get(f"{B}/schedule", headers=auth, params={"date_from": "2026-11-23", "date_to": "2026-11-29"}).json()
    assert len(got) == 1 and got[0]["id"] == a.json()["id"]
    assert client.get(f"{B}/schedule", headers=auth, params={"date_from": "2026-11-23", "date_to": "2027-11-29"}).status_code == 422
    assert client.delete(f"{B}/staff/{st['id']}", headers=auth).status_code == 409
    assert client.delete(f"{B}/shifts/{sh['id']}", headers=auth).status_code == 409
    assert client.delete(f"{B}/schedule/{a.json()['id']}", headers=auth).status_code == 204
    assert client.delete(f"{B}/schedule/{a.json()['id']}", headers=auth).status_code == 404
    assert client.delete(f"{B}/shifts/{sh['id']}", headers=auth).status_code == 204
    client.put(f"{B}/staff/{st['id']}", headers=auth, json={"code": "NV01", "name": "An", "status": "inactive", "version": st["version"]})
    sh2 = client.post(f"{B}/shifts", headers=auth, json={"name": "Chiều", "start_time": "15:00", "end_time": "23:00"}).json()
    assert client.post(f"{B}/schedule", headers=auth, json={"date": "2026-11-23", "staff_id": st["id"], "shift_id": sh2["id"]}).status_code == 409


def test_staff_with_scan_history_cannot_be_deleted(client, auth):
    me = client.get("/api/auth/me", headers=auth).json()
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV01", "name": "An", "user_id": me["id"]}).json()
    wh = floor(client, auth)
    scan(client, auth, "HIST0001", wh)
    assert client.delete(f"{B}/staff/{st['id']}", headers=auth).status_code == 409


# ---------------------------------------------------------------- carriers, tasks

def test_carrier_prefixes_are_hints_used_by_manual_entry(client, auth):
    cid = client.post("/api/master/partners", headers=auth, json={"type": "carrier", "code": "VTX", "name": "Hãng nội bộ"}).json()["id"]
    assert new_ship(client, auth, "ZX000001")["carrier_id"] is None
    r = client.put(f"{B}/carriers/{cid}/prefixes", headers=auth, json={"tracking_prefixes": ["zx", " ZX ", "Z9"]})
    assert r.status_code == 200 and r.json()["tracking_prefixes"] == ["ZX", "Z9"]
    assert new_ship(client, auth, "ZX000002")["carrier_id"] == cid
    assert [c["code"] for c in client.get(f"{B}/carriers", headers=auth).json()] == ["VTX"]
    assert client.put(f"{B}/carriers/{cid}/prefixes", headers=auth, json={"tracking_prefixes": ["X" * 30]}).status_code == 422
    other = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH", "name": "x"}).json()["id"]
    assert client.put(f"{B}/carriers/{other}/prefixes", headers=auth, json={"tracking_prefixes": ["A"]}).status_code == 422


def test_cancel_stale_imports_covers_every_file_source(client, auth):
    wh = floor(client, auth)
    upload(client, auth, xlsx([HEAD, ["OLD00001", "", "", "2026-01-01"], ["NEW00001", "", "", ""], ["SCN00001", "", "", "2026-01-01"]]), dry_run=False)
    orders(client, auth, [line("862000000009", "O-OLD", due="2026-01-02")])
    scan(client, auth, "SCN00001", wh)
    new_ship(client, auth, "MAN00001", ship_date="2026-01-01")
    url = f"{B}/tasks/cancel-stale-imports"
    pv = client.post(url, headers=auth, json={"days": 30}).json()
    assert pv["count"] == 2 and {s["tracking_code"] for s in pv["sample"]} == {"OLD00001", "862000000009"}
    assert client.post(url, headers=auth, json={"days": 30, "dry_run": False}).status_code == 422
    assert client.post(url, headers=auth, json={"days": 30, "dry_run": False, "expected_count": 5}).status_code == 409
    assert client.post(url, headers=auth, json={"days": 30, "dry_run": False, "expected_count": 2}).json()["cancelled"] == 2
    st = {s["tracking_code"]: s["status"] for s in client.get(f"{B}/shipments", headers=auth).json()["items"]}
    assert st == {"OLD00001": "cancelled", "862000000009": "cancelled", "NEW00001": "created", "SCN00001": "scanned", "MAN00001": "created"}
    assert client.post(url, headers=auth, json={"days": 0}).status_code == 422


# ---------------------------------------------------------------- permissions & tenant isolation

OFFICE_GETS = ("/shipments", "/handovers", "/staff", "/shifts", "/manifests", "/exceptions", "/scans", "/import/templates",
               "/import/template", "/schedule?date_from=2026-11-01&date_to=2026-11-30", "/stats?date_from=2026-11-01&date_to=2026-11-30",
               "/reconcile?date_from=2026-11-01&date_to=2026-11-30", "/dashboard?date_from=2026-11-01&date_to=2026-11-30")
FLOOR_GETS = ("/warehouses", "/carriers", "/scan/context", "/scan/recent")


def test_role_matrix(client, auth, make_user):
    kho = make_user("kho@example.com", "warehouse")
    acct = make_user("acc@example.com", "accountant")
    mgr = make_user("mgr@example.com", "manager")
    viewer = make_user("view@example.com", "viewer")
    for path in OFFICE_GETS:
        assert client.get(f"{B}{path}", headers=mgr).status_code == 200, path
        assert client.get(f"{B}{path}", headers=acct).status_code == 200, path
        assert client.get(f"{B}{path}", headers=kho).status_code == 403, path
        assert client.get(f"{B}{path}", headers=viewer).status_code == 403, path
    for path in FLOOR_GETS:
        for who in (kho, acct, mgr):
            assert client.get(f"{B}{path}", headers=who).status_code == 200, path
        assert client.get(f"{B}{path}", headers=viewer).status_code == 403, path
    manage_posts = [("/shipments", {"tracking_code": "ROLE0001"}), ("/handovers", {"carrier_name": "X"}),
                    ("/staff", {"code": "A1", "name": "A"}), ("/shifts", {"name": "A", "start_time": "01:00", "end_time": "02:00"}),
                    ("/tasks/cancel-stale-imports", {"days": 5})]
    for path, body in manage_posts:
        for who in (kho, acct, viewer):
            assert client.post(f"{B}{path}", headers=who, json=body).status_code == 403, path
        assert client.post(f"{B}{path}", headers=mgr, json=body).status_code in (200, 201), path
    for who in (kho, acct, viewer):
        assert upload(client, who, xlsx([HEAD, ["ROLE0002", "", "", ""]])).status_code == 403
        assert orders(client, who, [line()]).status_code == 403
        assert pdf_post(client, who, PAGES, 1).status_code == 403
    assert client.post(f"{B}/scan", headers=acct, json={"code": "ROLE0003", "warehouse_id": 1}).status_code == 403
    assert client.post(f"{B}/scan", headers=viewer, json={"code": "ROLE0003", "warehouse_id": 1}).status_code == 403
    assert client.get(f"{B}/shipments").status_code == 401


def test_warehouse_account_only_sees_its_own_recent_scans(client, auth, make_user):
    wh = floor(client, auth)
    kho = make_user("kho@example.com", "warehouse")
    scan(client, auth, "MINE0001", wh)
    assert client.get(f"{B}/scan/recent", headers=kho).json() == []
    assert len(client.get(f"{B}/scan/recent", headers=auth).json()) == 1


def test_tenant_isolation(client, auth):
    cid = mk_carrier(client, auth)
    jt = mk_carrier(client, auth, "JT", "J&T Express", ())
    wh = floor(client, auth)
    mine = ship_and_scan(client, auth, "SPXSHARED1", wh)
    scan(client, auth, "LATER0001", wh, request_id="shared-req")
    ho = open_handover(client, auth, cid)
    st = client.get(f"{B}/staff", headers=auth).json()[0]
    source = pdf_post(client, auth, PAGES, wh, carrier_id=jt).json()
    h2 = rival(client)
    assert client.get(f"{B}/shipments", headers={**h2, "X-Workspace-Id": auth["X-Workspace-Id"]}).status_code == 403
    assert client.get(f"{B}/shipments/{mine['id']}", headers=h2).status_code == 404
    assert client.put(f"{B}/shipments/{mine['id']}", headers=h2, json={"version": 1, "note": "hack"}).status_code == 404
    assert adjust(client, h2, mine, "blocked").status_code == 404
    assert client.post(f"{B}/shipments/{mine['id']}/cancel", headers=h2, json={"version": mine["version"]}).status_code == 404
    assert client.delete(f"{B}/shipments/{mine['id']}", headers=h2).status_code == 404
    assert client.get(f"{B}/handovers/{ho['id']}", headers=h2).status_code == 404
    assert client.post(f"{B}/handovers/{ho['id']}/scan", headers=h2, json={"code": "SPXSHARED1"}).status_code == 404
    assert client.get(f"{B}/manifests/{source['id']}", headers=h2).status_code == 404
    assert client.post(f"{B}/manifests/{source['id']}/archive", headers=h2, json={"reason": "phá dữ liệu người khác"}).status_code == 404
    assert client.put(f"{B}/staff/{st['id']}", headers=h2, json={"code": "NV01", "name": "x", "version": 1}).status_code == 404
    assert client.post(f"{B}/shifts/start-self", headers=h2, json={"warehouse_id": wh}).status_code == 404
    assert client.post(f"{B}/handovers", headers=h2, json={"carrier_id": cid}).status_code == 422
    assert client.put(f"{B}/carriers/{cid}/prefixes", headers=h2, json={"tracking_prefixes": ["A"]}).status_code == 422
    assert client.get(f"{B}/shipments", headers=h2).json()["total"] == 0 and client.get(f"{B}/staff", headers=h2).json() == []
    assert client.get(f"{B}/scan/recent", headers=h2).json() == [] and client.get(f"{B}/manifests", headers=h2).json() == []
    # the same code and request id are independent in each workspace; another workspace's file never matches my pending scans
    wh2 = floor(client, h2, "R1", "Kho đối thủ")
    assert scan(client, h2, "SPXSHARED1", wh2, request_id="shared-req")["result"] == "pending"
    new_ship(client, h2, "LATER0001")
    assert client.get(f"{B}/shipments", headers=auth, params={"q": "LATER0001"}).json()["total"] == 0
    assert client.get(f"{B}/exceptions", headers=auth).json()["total"] == 1
    assert scan(client, auth, "SPXSHARED1", wh)["result"] == "duplicate"
