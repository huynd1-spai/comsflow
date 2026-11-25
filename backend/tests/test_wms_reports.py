"""WMS dispatch reconcile, statistics and KPI provider with hand-computed numbers."""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import update

from app.models import FactRow
from app.models_wms import Shipment
from app.services import kpi_registry, wms_kpis
from tests.test_wms import B, backdate, hscan, mk_carrier, mk_wh, new_ship, open_handover, scan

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
    new_ship(client, auth, "PENDING1", order_ref="TT1")
    scan(client, auth, "WSHIP1", order_ref=w_shipped["number"].lower())                        # case-insensitive link by order number
    scan(client, auth, "TTSHIP2", order_ref="TT2")
    scan(client, auth, "SPXTRACK1")                                                            # no order link at all
    scan(client, auth, "LOOSE1")                                                               # no link, unknown tracking -> unmatched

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
    assert [x["tracking_code"] for x in r["unmatched_shipments"]] == ["LOOSE1"]
    assert s["unmatched_scans"] == 1 and s["unmatched_rate"] == 0.25


def test_reconcile_channel_filter_and_other_workspace_is_ignored(client, auth, db_session):
    o = sales_order(client, auth, d(1))
    tiktok(db_session, auth, "TTX", d(1))
    assert rec(client, auth)["summary"]["orders_expected"] == 2
    only = rec(client, auth, channels="wholesale")
    assert only["summary"]["orders_expected"] == 1 and only["unshipped_orders"][0]["number"] == o["number"]
    r2 = client.post("/api/auth/register", json={"email": "rival@example.com", "password": "another-pass-1"}).json()
    h2 = {"Authorization": f"Bearer {r2['token']}", "X-Workspace-Id": r2["me"]["workspaces"][0]["id"]}
    scan(client, h2, "RIVAL1", order_ref=o["number"])                                          # same order number in another workspace
    assert rec(client, auth)["summary"]["orders_shipped"] == 0
    assert client.get(f"{B}/reconcile", headers=h2, params=RANGE).json()["summary"]["scanned_in_period"] == 1


def test_reconcile_stale_backlog_threshold(client, auth, db_session):
    scan(client, auth, "OLD1")
    scan(client, auth, "OLD2")
    scan(client, auth, "FRESH")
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
    for c in ("SPX1", "SPX2", "SPX3"):
        scan(client, auth, c)
    scan(client, auth, "SPX1")
    scan(client, auth, "SPX1")
    scan(client, auth, "SPX2")
    scan(client, auth, "MISSING", create_if_missing=False)
    ho = open_handover(client, auth, cid)
    for c in ("SPX1", "SPX2", "SPX3"):
        v = hscan(client, auth, ho["id"], c)["handover"]["version"]
    client.post(f"{B}/handovers/{ho['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 2, "note": "thiếu 1"})
    ok = open_handover(client, auth, cid)
    scan(client, auth, "SPX4")
    v = hscan(client, auth, ok["id"], "SPX4")["handover"]["version"]
    client.post(f"{B}/handovers/{ok['id']}/confirm", headers=auth, json={"version": v, "carrier_count": 1})
    r = rec(client, auth)
    s = r["summary"]
    assert [h["number"] for h in r["discrepancy_handovers"]] == [ho["number"]] and r["discrepancy_handovers"][0]["discrepancy"] == -1
    assert s["handovers_with_discrepancy"] == 1 and s["discrepancy_parcels"] == 1 and s["discrepancy_net"] == -1
    assert [(x["code"], x["count"]) for x in r["duplicate_scans"]] == [("SPX1", 2), ("SPX2", 1)]
    # attempts: 3 ok_new + 3 duplicates + 1 not_found + 1 ok_new (SPX4) = 8; duplicates 3
    assert s["scan_attempts"] == 8 and s["duplicate_scans"] == 3 and s["duplicate_rate"] == 0.375
    assert s["scanned_in_period"] == 4 and s["handed_over_in_period"] == 4 and s["handover_rate"] == 1.0


def test_stats_aggregations(client, auth, make_user, db_session):
    me = client.get("/api/auth/me", headers=auth).json()
    wh1, wh2 = mk_wh(client, auth), mk_wh(client, auth, "HCM", "Kho HCM")
    cid = mk_carrier(client, auth)
    st = client.post(f"{B}/staff", headers=auth, json={"code": "NV1", "name": "An", "user_id": me["id"]}).json()
    sh = client.post(f"{B}/shifts", headers=auth, json={"name": "Cả ngày", "start_time": "00:00", "end_time": "23:59"}).json()
    client.post(f"{B}/schedule", headers=auth, json={"date": TODAY.isoformat(), "staff_id": st["id"], "shift_id": sh["id"]})
    kho = make_user("kho@example.com", "warehouse")                                              # no staff record -> falls back to the account
    for c in ("SPX1", "SPX2", "SPX3"):
        scan(client, auth, c, warehouse_id=wh1)
    scan(client, auth, "SPX1", warehouse_id=wh1)                                                   # duplicate by An
    scan(client, kho, "GHN1", warehouse_id=wh2, order_ref="900")                                   # linked, no carrier prefix
    scan(client, kho, "NEWX", create_if_missing=False)                                             # not_found -> counts as rejected bucket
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
    assert (t["accepted"], t["duplicate"], t["rejected"], t["total"]) == (4, 1, 1, 6) and t["duplicate_rate"] == 0.1667
    day = {x["date"]: x for x in j["per_day"]}
    assert len(j["per_day"]) == 11 and day[TODAY.isoformat()]["accepted"] == 4 and day[d(1)]["total"] == 0        # zero-filled series
    staff = {x["name"]: x for x in j["per_staff"]}
    assert staff["An"]["accepted"] == 3 and staff["An"]["duplicate"] == 1 and staff["kho@example.com"]["accepted"] == 1 and staff["kho@example.com"]["rejected"] == 1
    assert [(x["name"], x["accepted"]) for x in j["per_shift"] if x["name"] == "Cả ngày"] == [("Cả ngày", 3)]
    assert {x["name"]: x["accepted"] for x in j["per_warehouse"]} == {"Kho Hà Nội": 3, "Kho HCM": 1, "Chưa chọn kho": 0}
    carriers = {x["name"]: x for x in j["per_carrier"]}
    assert carriers["SPX Express"] == {"name": "SPX Express", "scanned": 3, "handed_over": 2, "backlog": 1}
    assert carriers["Chưa rõ"]["scanned"] == 1
    assert j["handovers"] == {"count": 1, "expected": 2, "carrier_count": 3, "discrepancy_net": 1, "discrepancy_abs": 1, "with_discrepancy": 1}
    assert j["avg_hours_scan_to_handover"] == 5.0
    assert j["totals"]["scanned_parcels"] == 4 and j["totals"]["unlinked_parcels"] == 3 and j["totals"]["unmatched_rate"] == 0.75


def test_stats_slowest_carrier_backlog(client, auth, db_session):
    mk_carrier(client, auth)
    mk_carrier(client, auth, "GHN", "GHN Express", ("GHN",))
    scan(client, auth, "SPX1")
    scan(client, auth, "SPX2")
    scan(client, auth, "GHN1")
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
    for c in ("SPX1", "SPX2", "SPX3", "SPX4"):
        scan(client, auth, c)
    scan(client, auth, "SPX1")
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


def test_bi_registry_collects_wms_provider_without_errors(client, auth, db_session):
    scan(client, auth, "SPX1")
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as s:
        rows, errors = kpi_registry.collect_kpis(s, ws, RANGE["date_from"], RANGE["date_to"])
        _, aerrors = kpi_registry.collect_alerts(s, ws, RANGE["date_from"], RANGE["date_to"])
    assert not [e for e in errors + aerrors if e["module"] == "wms"]
    assert any(r["key"] == "wms.scanned" and r["value"] == 1 for r in rows)
