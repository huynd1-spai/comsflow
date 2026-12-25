"""WMS dashboard, dispatch reconcile, statistics and KPI provider with hand-computed numbers."""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import update

from app.models import FactRow
from app.models_wms import ScanLog, Shipment
from app.services import kpi_registry, wms_kpis
from tests.test_wms import (B, adjust, backdate, find, floor, hscan, mk_carrier, mk_wh, new_ship, open_handover, scan, ship_and_scan)

VN = timezone(timedelta(hours=7))
TODAY = datetime.now(VN).date()


def d(offset: int) -> str:
    return (TODAY - timedelta(days=offset)).isoformat()


RANGE = {"date_from": d(10), "date_to": d(0)}


def add_fact(db_session, auth, kind, key, day, payload):
    with db_session() as s:
        s.add(FactRow(workspace_id=uuid.UUID(auth["X-Workspace-Id"]), channel=kind[:6], kind=kind, key=key, row_date=date.fromisoformat(day), payload=payload))
        s.commit()


def tiktok(db_session, auth, oid, day, gmv=100000):
    add_fact(db_session, auth, "tiktokRows", f"{oid}|1", day, {"ID đơn hàng/điều chỉnh": oid, "Tổng doanh thu": gmv, "Số lượng": 1, "Tên sản phẩm": "Áo MIU88"})


def shopee(db_session, auth, oid, day, tracking=None):
    p = {"Mã đơn hàng": oid, "Trạng Thái Đơn Hàng": "Hoàn thành", "Tên sản phẩm": "Áo MIU88", "Số lượng": 1}
    if tracking:
        p["Mã vận đơn"] = tracking
    add_fact(db_session, auth, "shopeeRows", f"{oid}|1", day, p)


def sales_order(client, auth, day, status="confirmed", typ="wholesale"):
    cust = client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": f"KH{uuid.uuid4().hex[:6]}", "name": "Shop"}).json()["id"]
    body = {"order_type": typ, "date": day, "lines": [{"product_code": "MIU88", "quantity": 1, "unit_price": 100000}]}
    body.update({"partner_id": cust} if typ == "wholesale" else {"purpose": "mẫu"})
    o = client.post("/api/orders/sales", headers=auth, json=body)
    assert o.status_code == 201, o.text
    o = o.json()
    if status != "draft":
        o = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": status, "version": o["version"]}).json()
    return o


def rec(client, auth, **kw):
    r = client.get(f"{B}/reconcile", headers=auth, params={**RANGE, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_reconcile_empty_workspace_never_fails(client, auth):
    r = rec(client, auth)
    s = r["summary"]
    assert s["orders_expected"] == 0 and s["ship_rate"] == 0.0 and s["duplicate_rate"] == 0.0 and s["unmatched_rate"] == 0.0
    assert r["unshipped_orders"] == r["unmatched_shipments"] == r["stale_shipments"] == r["discrepancy_handovers"] == r["duplicate_scans"] == []


def test_reconcile_validates_period(client, auth):
    assert client.get(f"{B}/reconcile", headers=auth, params={"date_from": "2026-11-30", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{B}/reconcile", headers=auth, params={"date_from": "2025-01-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{B}/reconcile", headers=auth, params={**RANGE, "stale_hours": 0}).status_code == 422
    assert client.get(f"{B}/stats", headers=auth, params={"date_from": "x", "date_to": "y"}).status_code == 422


def test_reconcile_orders_vs_shipments(client, auth, db_session):
    w_shipped = sales_order(client, auth, d(3))
    w_missing = sales_order(client, auth, d(3))
    internal_draft = sales_order(client, auth, d(1), status="draft", typ="internal")          # drafts never need shipping
    w_cancelled = sales_order(client, auth, d(2), status="cancelled")
    tiktok(db_session, auth, "TT1", d(1))                                                      # only a never-scanned shipment exists
    tiktok(db_session, auth, "TT2", d(0))                                                      # scanned via order_ref
    tiktok(db_session, auth, "TT3", d(0), gmv=0)                                               # no revenue -> cancelled in the unified view
    shopee(db_session, auth, "SP1", d(2), tracking="SPXTRACK1")                                # matched through the Shopee tracking column
    shopee(db_session, auth, "SP2", d(2), tracking="SPXTRACK2")                                # tracking known, parcel never scanned
    wh = floor(client, auth)
    new_ship(client, auth, "PENDING1", order_ref="TT1")
    ship_and_scan(client, auth, "WSHIP001", wh, order_ref=w_shipped["number"].lower())         # case-insensitive link by order number
    ship_and_scan(client, auth, "TTSHIP02", wh, order_ref="TT2")
    ship_and_scan(client, auth, "SPXTRACK1", wh)                                               # no order link at all
    ship_and_scan(client, auth, "LOOSE001", wh)                                                # no link, unknown tracking -> unmatched
    assert scan(client, auth, "SPXTRACK2", wh)["result"] == "pending"                          # a pending scan ships nothing

    r = rec(client, auth)
    s = r["summary"]
    assert (s["orders_expected"], s["orders_shipped"], s["orders_unshipped"]) == (6, 3, 3)    # W1 W2 TT1 TT2 SP1 SP2 | shipped W1 TT2 SP1
    assert s["ship_rate"] == 0.5
    un = {o["number"]: o for o in r["unshipped_orders"]}
    assert set(un) == {w_missing["number"], "TT1", "SP2"}
    assert internal_draft["number"] not in un and w_cancelled["number"] not in un and "TT3" not in un
    assert un["TT1"]["has_pending_shipment"] is True and un[w_missing["number"]]["has_pending_shipment"] is False
    assert [o["number"] for o in r["unshipped_orders"]][0] == w_missing["number"]              # oldest first
    assert un[w_missing["number"]]["age_hours"] > 72 and un["SP2"]["age_hours"] > 48
    assert s["orders_unshipped_over_48h"] == 2
    assert s["scanned_in_period"] == 4 and s["handed_over_in_period"] == 0 and s["handover_rate"] == 0.0
    assert [x["tracking_code"] for x in r["unmatched_shipments"]] == ["LOOSE001"]
    assert (s["pending_scans"], s["pending_codes"], s["pending_stale_codes"]) == (1, 1, 0)
    assert s["unmatched_scans"] == 1 and s["unmatched_rate"] == 0.25


def test_reconcile_channel_filter_and_other_workspace_is_ignored(client, auth, db_session):
    o = sales_order(client, auth, d(1))
    tiktok(db_session, auth, "TTX", d(1))
    assert rec(client, auth)["summary"]["orders_expected"] == 2
    only = rec(client, auth, channels="wholesale")
    assert only["summary"]["orders_expected"] == 1 and only["unshipped_orders"][0]["number"] == o["number"]
    r2 = client.post("/api/auth/register", json={"email": "rival@example.com", "password": "another-pass-1"}).json()
    h2 = {"Authorization": f"Bearer {r2['token']}", "X-Workspace-Id": r2["me"]["workspaces"][0]["id"]}
    ship_and_scan(client, h2, "RIVAL001", floor(client, h2), order_ref=o["number"])            # same order number in another workspace
    assert rec(client, auth)["summary"]["orders_shipped"] == 0
    assert client.get(f"{B}/reconcile", headers=h2, params=RANGE).json()["summary"]["scanned_in_period"] == 1


def test_reconcile_stale_backlog_threshold(client, auth, db_session):
    wh = floor(client, auth)
    for c in ("OLD1", "OLD2", "FRESH"):
        ship_and_scan(client, auth, c, wh)
    backdate(db_session, "OLD1", 50)
    backdate(db_session, "OLD2", 30)
    r = rec(client, auth)
    assert r["summary"]["stale_count"] == 2
    assert [x["tracking_code"] for x in r["stale_shipments"]] == ["OLD1", "OLD2"]                  # oldest first
    assert 49.9 < r["stale_shipments"][0]["age_hours"] < 50.2
    assert rec(client, auth, stale_hours=40)["summary"]["stale_count"] == 1
    assert rec(client, auth, stale_hours=72)["summary"]["stale_count"] == 0
    # once handed over it is no longer backlog
    cid = mk_carrier(client, auth)
    ho = open_handover(client, auth, cid)
    v = hscan(client, auth, ho["id"], "OLD1")["handover"]["version"]
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 1})
    assert rec(client, auth)["summary"]["stale_count"] == 1


def test_reconcile_handover_discrepancy_and_duplicates(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    for c in ("SPX1", "SPX2", "SPX3"):
        ship_and_scan(client, auth, c, wh)
    scan(client, auth, "SPX1", wh)
    scan(client, auth, "SPX1", wh)
    scan(client, auth, "SPX2", wh)
    scan(client, auth, "MISSING1", wh)
    ho = open_handover(client, auth, cid)
    for c in ("SPX1", "SPX2", "SPX3"):
        v = hscan(client, auth, ho["id"], c)["handover"]["version"]
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 2, "note": "thiếu 1"})
    ok = open_handover(client, auth, cid)
    ship_and_scan(client, auth, "SPX4", wh)
    v = hscan(client, auth, ok["id"], "SPX4")["handover"]["version"]
    client.post(f"{B}/handovers/{ok['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 1})
    r = rec(client, auth)
    s = r["summary"]
    assert [h["number"] for h in r["discrepancy_handovers"]] == [ho["number"]] and r["discrepancy_handovers"][0]["discrepancy"] == -1
    assert s["handovers_with_discrepancy"] == 1 and s["discrepancy_parcels"] == 1 and s["discrepancy_net"] == -1
    assert [(x["code"], x["count"]) for x in r["duplicate_scans"]] == [("SPX1", 2), ("SPX2", 1)]
    # attempts: 3 ok + 3 duplicates + 1 pending + 1 ok (SPX4) = 8; duplicates 3
    assert s["scan_attempts"] == 8 and s["duplicate_scans"] == 3 and s["duplicate_rate"] == 0.375
    assert s["scanned_in_period"] == 4 and s["handed_over_in_period"] == 4 and s["handover_rate"] == 1.0


def test_stats_aggregations(client, auth, make_user, db_session):
    me = client.get("/api/auth/me", headers=auth).json()
    wh1, wh2 = mk_wh(client, auth), mk_wh(client, auth, "HCM", "Kho HCM")
    cid = mk_carrier(client, auth)
    sh = client.post(f"{B}/shifts", headers=auth, json={"name": "Cả ngày", "start_time": "00:00", "end_time": "23:59"}).json()

    def assign(user_id, code, name, wid):
        st = client.post(f"{B}/staff", headers=auth, json={"code": code, "name": name, "user_id": user_id}).json()
        assert client.post(f"{B}/schedule", headers=auth, json={"date": TODAY.isoformat(), "staff_id": st["id"], "shift_id": sh["id"],
                                                                "warehouse_id": wid}).status_code == 201

    kho = make_user("kho@example.com", "warehouse")
    assign(me["id"], "NV1", "An", wh1)
    assign(client.get("/api/auth/me", headers=kho).json()["id"], "NV2", "Bình", wh2)
    for c in ("SPX1", "SPX2", "SPX3"):
        ship_and_scan(client, auth, c, wh1)
    scan(client, auth, "SPX1", wh1)                                                                # duplicate by An
    new_ship(client, auth, "GHN00001", order_ref="900")                                            # linked, no carrier known
    assert scan(client, kho, "GHN00001", wh2)["result"] == "ok"
    assert scan(client, kho, "NEWX0001", wh2)["result"] == "pending"
    assert scan(client, kho, "SAI MÃ", wh2)["result"] == "invalid"
    ho = open_handover(client, auth, cid)
    for c in ("SPX1", "SPX2"):
        v = hscan(client, auth, ho["id"], c)["handover"]["version"]
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 3, "note": "dư 1"})
    with db_session() as s:                                                                       # parcels were scanned 5h before handover
        now = datetime.now(timezone.utc)
        s.execute(update(Shipment).where(Shipment.status == "handed_over").values(scanned_at=now - timedelta(hours=5), handed_over_at=now))
        s.commit()
    j = client.get(f"{B}/stats", headers=auth, params=RANGE).json()
    t = j["totals"]
    assert (t["accepted"], t["duplicate"], t["pending"], t["rejected"], t["total"]) == (4, 1, 1, 1, 7) and t["duplicate_rate"] == 0.1429
    day = {x["date"]: x for x in j["per_day"]}
    assert len(j["per_day"]) == 11 and day[TODAY.isoformat()]["accepted"] == 4 and day[d(1)]["total"] == 0        # zero-filled series
    staff = {x["name"]: x for x in j["per_staff"]}
    assert staff["An"]["accepted"] == 3 and staff["An"]["duplicate"] == 1
    assert (staff["Bình"]["accepted"], staff["Bình"]["pending"], staff["Bình"]["rejected"]) == (1, 1, 1)
    assert [(x["name"], x["accepted"]) for x in j["per_shift"]] == [("Cả ngày", 4)]
    assert {x["name"]: x["accepted"] for x in j["per_warehouse"]} == {"Kho Hà Nội": 3, "Kho HCM": 1}
    carriers = {x["name"]: x for x in j["per_carrier"]}
    assert carriers["SPX Express"] == {"name": "SPX Express", "scanned": 3, "handed_over": 2, "backlog": 1}
    assert carriers["Chưa rõ"]["scanned"] == 1
    assert j["handovers"] == {"count": 1, "expected": 2, "carrier_count": 3, "discrepancy_net": 1, "discrepancy_abs": 1, "with_discrepancy": 1}
    assert j["avg_hours_scan_to_handover"] == 5.0
    assert j["totals"]["scanned_parcels"] == 4 and j["totals"]["unlinked_parcels"] == 3 and j["totals"]["unmatched_rate"] == 0.75


def test_stats_slowest_carrier_backlog(client, auth, db_session):
    mk_carrier(client, auth)
    mk_carrier(client, auth, "GHN", "GHN Express", ("GHN",))
    wh = floor(client, auth)
    for c in ("SPX1", "SPX2", "GHN1"):
        ship_and_scan(client, auth, c, wh)
    backdate(db_session, "SPX1", 50)
    backdate(db_session, "SPX2", 10)
    backdate(db_session, "GHN1", 20)
    slow = client.get(f"{B}/stats", headers=auth, params=RANGE).json()["slow_carriers"]
    assert [x["name"] for x in slow] == ["SPX Express", "GHN Express"]
    assert slow[0]["backlog"] == 2 and 49.9 < slow[0]["oldest_hours"] < 50.2 and 29.9 < slow[0]["avg_hours"] < 30.2
    assert slow[1]["backlog"] == 1


def test_stats_empty(client, auth):
    j = client.get(f"{B}/stats", headers=auth, params=RANGE).json()
    assert j["totals"]["total"] == 0 and j["avg_hours_scan_to_handover"] is None and j["per_staff"] == [] and j["slow_carriers"] == []


def test_kpis_and_alerts_provider(client, auth, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        empty = wms_kpis.kpis(s, ws, RANGE["date_from"], RANGE["date_to"])
        assert {k["key"] for k in empty} == {"wms.scanned", "wms.handover_rate", "wms.backlog", "wms.duplicate_rate", "wms.unshipped_orders", "wms.discrepancy_parcels"}
        assert all(k["value"] == 0 for k in empty) and wms_kpis.alerts(s, ws, RANGE["date_from"], RANGE["date_to"]) == []
    sales_order(client, auth, d(4))                                                               # unshipped > 48h
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    for c in ("SPX1", "SPX2", "SPX3", "SPX4"):
        ship_and_scan(client, auth, c, wh)
    scan(client, auth, "SPX1", wh)
    backdate(db_session, "SPX4", 80)
    ho = open_handover(client, auth, cid)
    for c in ("SPX1", "SPX2"):
        v = hscan(client, auth, ho["id"], c)["handover"]["version"]
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 1, "note": "lệch"})
    with db_session() as s:
        k = {x["key"]: x for x in wms_kpis.kpis(s, ws, RANGE["date_from"], RANGE["date_to"])}
        a = {x["code"]: x for x in wms_kpis.alerts(s, ws, RANGE["date_from"], RANGE["date_to"])}
    assert k["wms.scanned"]["value"] == 4 and k["wms.scanned"]["unit"] == "count"
    assert k["wms.handover_rate"]["value"] == 50.0 and k["wms.handover_rate"]["unit"] == "pct"                # 2 of 4
    assert k["wms.duplicate_rate"]["value"] == 20.0 and k["wms.duplicate_rate"]["good_direction"] == "down"   # 1 duplicate in 5 scan attempts
    assert k["wms.unshipped_orders"]["value"] == 1 and k["wms.discrepancy_parcels"]["value"] == 1
    assert k["wms.backlog"]["value"] == 1                                                                     # only SPX4 is older than 24h and not handed over
    assert set(a) == {"wms.backlog", "wms.discrepancy", "wms.unshipped"}
    assert a["wms.backlog"]["severity"] == "danger" and a["wms.discrepancy"]["severity"] == "warning" and a["wms.unshipped"]["severity"] == "warning"
    assert all(x["module"] == "wms" for x in k.values())


def test_pending_scans_older_than_a_day_raise_an_alert(client, auth, db_session):
    wh = floor(client, auth)
    scan(client, auth, "WAIT0001", wh)
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        assert wms_kpis.alerts(s, ws, RANGE["date_from"], RANGE["date_to"]) == []
        s.execute(update(ScanLog).values(at=datetime.now(timezone.utc) - timedelta(hours=30)))
        s.commit()
    with db_session() as s:
        a = wms_kpis.alerts(s, ws, RANGE["date_from"], RANGE["date_to"])
    assert [x["code"] for x in a] == ["wms.pending_scans"] and "chờ file đối soát" in a[0]["message"]


# ---------------------------------------------------------------- outbound dashboard (by the date parcels must ship)

def test_dashboard_by_due_date(client, auth):
    cid = mk_carrier(client, auth)
    wh = floor(client, auth)
    due = {"ship_date": TODAY.isoformat()}
    tt = {**due, "order_channel": "tiktok", "carrier_id": cid}
    sp = {**due, "order_channel": "shopee"}
    new_ship(client, auth, "DASH0001", order_ref="1", **tt)
    new_ship(client, auth, "DASH0002", order_ref="2", **tt)
    new_ship(client, auth, "DASH0003", order_ref="3", **sp)
    four = new_ship(client, auth, "DASH0004", order_ref="4", **sp)
    five = new_ship(client, auth, "DASH0005", order_ref="5", **due, order_channel="tiktok")
    new_ship(client, auth, "DASH0006", order_ref="6", ship_date=d(1))                          # another day
    client.post(f"{B}/shipments/{four['id']}/cancel", headers=auth, json={"version": four["version"]})
    adjust(client, auth, five, "blocked")
    for code in ("DASH0001", "DASH0001", "DASH0002", "DASH0004", "NOPE0001"):
        scan(client, auth, code, wh)
    ho = open_handover(client, auth, cid, shipment_ids=[find(client, auth, "DASH0001")["id"]])
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": ho["version"]})

    def board(**kw):
        r = client.get(f"{B}/dashboard", headers=auth, params={"date_from": d(0), "date_to": d(0), **kw})
        assert r.status_code == 200, r.text
        return r.json()

    j = board()
    assert j["totals"] == {"total": 5, "eligible": 3, "scanned": 2, "unscanned": 1, "waiting": 1, "handed": 1, "exceptions": 2,
                           "scan_rate": 0.6667, "handover_rate": 0.3333}
    assert j["attempts"] == {"success": 2, "duplicate": 1, "pending": 1, "error": 1}
    channels = {x["name"]: x for x in j["channels"]}
    assert (channels["tiktok"]["total"], channels["tiktok"]["eligible"], channels["tiktok"]["scan_rate"]) == (3, 2, 1.0)
    assert (channels["shopee"]["total"], channels["shopee"]["eligible"], channels["shopee"]["scan_rate"]) == (2, 1, 0.0)
    assert {x["name"]: x["total"] for x in j["carriers"]} == {"": 3, "SPX Express": 2}
    me = j["staff"][0]
    assert len(j["staff"]) == 1 and (me["success"], me["duplicate"], me["pending"], me["error"]) == (2, 1, 1, 1) and me["first"] <= me["last"]
    assert len(j["hours"]) == 24 and sum(h["scanned"] for h in j["hours"]) == 2
    assert j["days"] == [{"date": d(0), "expected": 3, "scanned": 2}]
    only = board(channel="shopee")
    assert only["totals"]["total"] == 2 and only["attempts"] == {"success": 0, "duplicate": 0, "pending": 0, "error": 1}
    assert board(carrier_id=cid)["totals"]["total"] == 2 and board(warehouse_id=wh)["totals"]["total"] == 2
    empty = client.get(f"{B}/dashboard", headers=auth, params={"date_from": d(30), "date_to": d(29)}).json()
    assert empty["totals"]["total"] == 0 and empty["totals"]["scan_rate"] is None and len(empty["days"]) == 2
    h2 = client.post("/api/auth/register", json={"email": "rival@example.com", "password": "another-pass-1"}).json()
    other = client.get(f"{B}/dashboard", headers={"Authorization": f"Bearer {h2['token']}",
                                                  "X-Workspace-Id": h2["me"]["workspaces"][0]["id"]},
                       params={"date_from": d(0), "date_to": d(0)}).json()
    assert other["totals"]["total"] == 0 and other["staff"] == []


def test_bi_registry_collects_wms_provider_without_errors(client, auth, db_session):
    ship_and_scan(client, auth, "SPX1", floor(client, auth))
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        rows, errors = kpi_registry.collect_kpis(s, ws, RANGE["date_from"], RANGE["date_to"])
        _, aerrors = kpi_registry.collect_alerts(s, ws, RANGE["date_from"], RANGE["date_to"])
    assert not [e for e in errors + aerrors if e["module"] == "wms"]
    assert any(r["key"] == "wms.scanned" and r["value"] == 1 for r in rows)
