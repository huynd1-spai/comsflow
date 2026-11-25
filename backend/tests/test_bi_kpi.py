"""BI dashboard, role filtering, finance/orders provider, KPI targets + scorecards, provider failure isolation."""
from datetime import timedelta

import pytest

from tests.test_api import MIU25, MIU68
from tests.test_bi_support import (D_FROM, D_TO, MONTH, TODAY, accountant, alert, kpi, manager, other_ws, reg, rng, viewer,  # noqa: F401
                                   _reset_api_state)


def dash(client, headers, **kw):
    return client.get("/api/bi/dashboard", params={**rng(), **kw}, headers=headers)


# ------------------------------------------------------------------ access

def test_bi_access_matrix(client, auth, reg, accountant, manager, viewer):
    reg.add("fake", kpis=[kpi("a", 1)])
    assert client.get("/api/bi/dashboard", params=rng()).status_code == 401
    assert dash(client, viewer).status_code == 403
    assert dash(client, accountant).status_code == 200 and dash(client, manager).status_code == 200 and dash(client, auth).status_code == 200
    body = {"department": "Kinh doanh", "kpi_key": "a", "month": MONTH, "target": 10}
    assert client.post("/api/bi/kpi/targets", json=body, headers=accountant).status_code == 403
    assert client.post("/api/bi/kpi/targets", json=body, headers=manager).status_code == 403
    assert client.post("/api/bi/kpi/targets", json=body, headers=auth).status_code == 201
    assert client.get("/api/bi/kpi/targets", params={"month": MONTH}, headers=accountant).status_code == 200      # reading is allowed
    assert client.post("/api/bi/alerts/rules", json={"name": "x", "kpi_key": "a", "warn_threshold": 1}, headers=manager).status_code == 403
    assert client.put("/api/bi/kpi/settings", json={"green_min": 90, "amber_min": 70, "cap": 110}, headers=accountant).status_code == 403
    assert dash(client, auth, date_from="2026-12-05", date_to="2026-12-01").status_code == 422


# ------------------------------------------------------------------ dashboard

def test_dashboard_groups_departments_trends_and_module_coverage(client, auth, reg):
    reg.add("wms", kpis=[kpi("late", 12, label="Đơn trễ", department="Kho vận", good="down", prev=8, module="wms"),
                         kpi("scanned", 100, label="Đã quét", department="Kho vận", prev=100.2, module="wms")])
    reg.add("marketing", kpis=[kpi("roas", 3.5, label="ROAS", department="Marketing", unit="count", prev=3.0, module="marketing")],
            alerts=[alert("budget", "Vượt ngân sách", "danger", module="marketing")])
    reg.add("returns", kpis=[], alerts=[])                                   # answers, but has nothing to say yet
    reg.order.append("production")                                           # registered but the provider file does not exist yet
    d = dash(client, auth).json()
    assert [x["department"] for x in d["departments"]] == ["Marketing", "Kho vận"]       # fixed department order
    wms = next(x for x in d["departments"] if x["department"] == "Kho vận")["kpis"]
    late = next(k for k in wms if k["key"] == "late")
    assert (late["trend"], late["tone"], late["delta_abs"]) == ("up", "bad", 4)                # more late orders: red although it went "up"
    assert next(k for k in wms if k["key"] == "scanned")["trend"] == "flat"
    roas = d["departments"][0]["kpis"][0]
    assert (roas["trend"], roas["tone"]) == ("up", "good") and roas["delta_pct"] == pytest.approx(16.6667, rel=1e-3)
    status = {m["module"]: m["status"] for m in d["modules"]}
    assert status == {"wms": "ok", "marketing": "ok", "returns": "ok", "production": "missing"}
    assert d["alerts"]["total"] == 1 and d["alerts"]["danger"] == 1 and d["alerts"]["top"][0]["code"] == "budget"
    assert d["previous"]["to"] == (TODAY - timedelta(days=10)).isoformat()


def test_provider_failure_is_isolated_and_reported(client, auth, reg):
    reg.add("good", kpis=[kpi("a", 5)], alerts=[alert("x", "hello")])
    reg.add("bad_kpis", kpis_error=RuntimeError("bảng bị khóa"), alerts=[alert("y", "vẫn còn cảnh báo")])
    reg.add("bad_all", kpis_error=ValueError("boom"), alerts_error=KeyError("k"))
    d = dash(client, auth)
    assert d.status_code == 200
    d = d.json()
    mods = {m["module"]: m for m in d["modules"]}
    assert mods["good"]["status"] == "ok" and mods["good"]["kpis"] == 1
    assert mods["bad_kpis"]["status"] == "failed" and "bảng bị khóa" in mods["bad_kpis"]["error"]
    assert mods["bad_all"]["status"] == "failed" and "boom" in mods["bad_all"]["error"]
    assert d["kpi_count"] == 1
    assert {a["code"] for a in client.get("/api/bi/alerts", params=rng(), headers=auth).json()["alerts"]} == {"x", "y"}
    assert client.get("/api/bi/kpi", params={"month": MONTH}, headers=auth).status_code == 200


def test_malformed_provider_rows_are_counted_not_fatal(client, auth, reg):
    reg.add("sloppy", kpis=[kpi("ok", 1), {"key": "no-label", "value": 1}, {"key": "k", "label": "L", "value": "abc"}, "garbage", kpi("nan", None)],
            alerts=[alert("fine", "m"), {"severity": "danger"}])
    d = dash(client, auth).json()
    m = d["modules"][0]
    assert m["status"] == "ok" and m["kpis"] == 2 and m["invalid"] == 4 and m["alerts"] == 1
    assert {k["key"] for dep in d["departments"] for k in dep["kpis"]} == {"ok", "nan"}


def test_finance_kpis_and_alerts_are_filtered_by_role(client, auth, reg, accountant, manager):
    reg.add("fin", kpis=[kpi("gmv", 5_000_000, department="Tài chính", unit="vnd", requires="finance"), kpi("orders", 40)],
            alerts=[alert("neg", "Kênh lỗ", "danger", requires="finance"), alert("late", "Trễ", "warning")])
    reg.add("fake", kpis=[kpi("margin", 20, label="Biên", unit="pct")])
    owner = dash(client, auth).json()
    assert {k["key"] for d in owner["departments"] for k in d["kpis"]} == {"gmv", "orders", "margin"}
    assert owner["alerts"]["total"] == 2
    for h in (accountant, manager):
        d = dash(client, h).json()
        assert {k["key"] for dep in d["departments"] for k in dep["kpis"]} == {"orders", "margin"}
        assert "Tài chính" not in [dep["department"] for dep in d["departments"]]
        assert [a["code"] for a in d["alerts"]["top"]] == ["late"]
        assert [a["code"] for a in client.get("/api/bi/alerts", params=rng(), headers=h).json()["alerts"]] == ["late"]
        assert "gmv" not in [k["key"] for k in client.get("/api/bi/kpi/catalog", headers=h).json()["kpis"]]
    assert "gmv" in [k["key"] for k in client.get("/api/bi/kpi/catalog", headers=auth).json()["kpis"]]


# ------------------------------------------------------------------ finance + orders provider (real data)

def _costs(client, auth):
    for code, st in (("MIU25", MIU25), ("MIU68", MIU68)):
        assert client.put("/api/costs/structures", headers=auth, json={"parent_code": code, "structure": st}).status_code == 200


def _retail(client, auth, day, price=200000, status="completed", code="MIU25", variation="Set bộ", qty=1):
    r = client.post("/api/retail/orders", headers=auth, json={"date": day.isoformat(), "status": status, "customer_name": "Khách", "lines": [
        {"product_code": code, "variation": variation, "quantity": qty, "unit_price": price}]})
    assert r.status_code == 201, r.text
    return r.json()


def _wholesale(client, auth, day, qty, price, to_status="confirmed"):
    body = {"order_type": "wholesale", "date": day.isoformat(), "customer_name": "Đại lý", "lines": [
        {"product_code": "MIU25", "variation": "Set bộ", "quantity": qty, "unit_price": price}]}
    o = client.post("/api/orders/sales", headers=auth, json=body).json()
    if to_status != "draft":
        o = client.post(f"/api/orders/sales/{o['id']}/status", headers=auth, json={"status": to_status, "version": o["version"]}).json()
    return o


def _kpis(d):
    return {k["key"]: k for dep in d["departments"] for k in dep["kpis"]}


def test_finance_orders_provider_kpis_with_previous_period(client, auth, reg, accountant):
    reg.real_finance()
    _costs(client, auth)
    _retail(client, auth, TODAY - timedelta(days=2), price=200000)                 # current window revenue 200.000
    _retail(client, auth, TODAY - timedelta(days=1), price=300000)                 # + 300.000
    _retail(client, auth, TODAY - timedelta(days=3), price=100000, status="draft")  # draft: not counted
    _wholesale(client, auth, TODAY - timedelta(days=4), 5, 100000)                 # + 500.000
    _retail(client, auth, TODAY - timedelta(days=14), price=250000)                # previous window: 250.000
    owner = _kpis(dash(client, auth).json())
    assert owner["orders_count"]["value"] == 3 and owner["orders_count"]["prev"] == 1
    assert owner["net_revenue"]["value"] == 1_000_000 and owner["net_revenue"]["prev"] == 250_000
    assert owner["revenue_retail"]["value"] == 500_000 and owner["revenue_wholesale"]["value"] == 500_000 and owner["revenue_tiktok"]["value"] == 0
    assert owner["draft_orders"]["value"] == 1 and owner["draft_orders"]["good_direction"] == "down"
    assert owner["net_revenue"]["tone"] == "good" and owner["net_revenue"]["trend"] == "up"
    # finance KPIs: retail revenue 500.000 is the only finance GMV; profit is tạm tính
    assert owner["gmv"]["value"] == 500_000 and owner["gmv"]["prev"] == 250_000 and owner["gmv"]["requires"] == "finance"
    assert owner["profit"]["department"] == "Tài chính"
    assert owner["cost_ratio"]["value"] == pytest.approx((500_000 - owner["profit"]["value"]) / 500_000 * 100, abs=0.01)
    assert owner["ads_ratio"]["value"] == 0 and owner["ads_ratio"]["unit"] == "pct"
    acct = _kpis(dash(client, accountant).json())
    assert {"gmv", "profit", "ads_ratio", "cost_ratio"}.isdisjoint(acct) and acct["net_revenue"]["value"] == 1_000_000
    assert acct["orders_count"]["department"] == "Kinh doanh" and acct["unmapped_codes"]["department"] == "Vận hành chung"


def test_finance_orders_provider_has_no_fake_zero_without_data(client, auth, reg):
    reg.real_finance()
    k = _kpis(dash(client, auth).json())
    assert k["orders_count"]["value"] == 0 and k["net_revenue"]["value"] == 0           # orders: a real zero
    assert k["gmv"]["value"] is None and k["profit"]["value"] is None and k["ads_ratio"]["value"] is None   # finance: "chưa có dữ liệu"
    assert client.get("/api/bi/alerts", params=rng(), headers=auth).json()["alerts"] == []        # empty workspace is not "incomplete"


def test_finance_orders_provider_alerts(client, auth, reg, accountant):
    reg.real_finance()
    _costs(client, auth)
    _retail(client, auth, TODAY - timedelta(days=2), price=10000, code="MIU68", variation="Cộc tay 2 Áo")     # sold below cost -> loss
    _wholesale(client, auth, TODAY - timedelta(days=9), 1, 100000, to_status="draft")                          # old draft
    _wholesale(client, auth, TODAY - timedelta(days=15), 10, 100000)                                           # big revenue in the previous window
    res = client.get("/api/bi/alerts", params=rng(), headers=auth).json()
    by = {a["code"]: a for a in res["alerts"]}
    assert by["negative-profit-retail"]["severity"] == "danger" and by["negative-profit-retail"]["requires"] == "finance"
    assert by["stale-drafts"]["severity"] == "info" and "1 đơn Nháp" in by["stale-drafts"]["message"]
    assert by["revenue-drop"]["severity"] == "danger" and "so với kỳ trước" in by["revenue-drop"]["message"]
    codes_acct = {a["code"] for a in client.get("/api/bi/alerts", params=rng(), headers=accountant).json()["alerts"]}
    assert "negative-profit-retail" not in codes_acct and {"stale-drafts", "revenue-drop"} <= codes_acct
    assert [a["code"] for a in res["alerts"]][0].startswith("negative-profit") or res["alerts"][0]["severity"] == "danger"      # most severe first


def test_unmapped_codes_alert_and_kpi(client, auth, reg):
    from tests.test_api import do_import, tiktok_file
    reg.real_finance()
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    assert do_import(client, auth, tiktok_file())[1]().status_code == 200
    oct_ = {"date_from": "2026-10-01", "date_to": "2026-10-31"}
    k = _kpis(client.get("/api/bi/dashboard", params=oct_, headers=auth).json())
    assert k["unmapped_codes"]["value"] == 1 and k["unmapped_codes"]["module"] == "master"
    assert k["orders_count"]["value"] == 2 and k["revenue_tiktok"]["value"] == 150000
    a = {x["code"]: x for x in client.get("/api/bi/alerts", params=oct_, headers=auth).json()["alerts"]}
    assert a["unmapped-codes"]["severity"] == "warning" and "MIU88" in a["unmapped-codes"]["message"] and "requires" not in a["unmapped-codes"]
    client.post("/api/master/products/from-codes", headers=auth, json={"codes": ["MIU88"]})
    assert _kpis(client.get("/api/bi/dashboard", params=oct_, headers=auth).json())["unmapped_codes"]["value"] == 0


# ------------------------------------------------------------------ targets CRUD

def _target(**kw):
    return {"department": "Kinh doanh", "kpi_key": "orders", "month": MONTH, "target": 100, "direction": "up", "weight": 1, **kw}


def test_target_crud_version_conflict_and_validation(client, auth, reg):
    r = client.post("/api/bi/kpi/targets", json=_target(department="kinh doanh"), headers=auth)
    assert r.status_code == 201 and r.json()["department"] == "Kinh doanh" and r.json()["version"] == 1
    t = r.json()
    assert client.post("/api/bi/kpi/targets", json=_target(), headers=auth).status_code == 409                   # one target per dept+kpi+month
    upd = client.put(f"/api/bi/kpi/targets/{t['id']}", json=_target(target=150, version=1), headers=auth)
    assert upd.status_code == 200 and upd.json()["target"] == 150 and upd.json()["version"] == 2
    stale = client.put(f"/api/bi/kpi/targets/{t['id']}", json=_target(target=160, version=1), headers=auth)
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["target"] == 150
    assert client.put(f"/api/bi/kpi/targets/{t['id']}", json=_target(target=160), headers=auth).status_code == 409   # version is mandatory
    for bad in (_target(target=0), _target(direction="down", target=-1), _target(direction="range", target=10), _target(direction="range", target=10, target_max=5),
                _target(target_max=5), _target(month="2026-13"), _target(weight=0), _target(direction="sideways")):
        assert client.post("/api/bi/kpi/targets", json={**bad, "kpi_key": "other"}, headers=auth).status_code == 422, bad
    assert client.post("/api/bi/kpi/targets", json=_target(kpi_key="z", owner_user_id="00000000-0000-0000-0000-000000000001"), headers=auth).status_code == 422
    listed = client.get("/api/bi/kpi/targets", params={"month": MONTH}, headers=auth).json()
    assert [x["kpi_key"] for x in listed] == ["orders"]
    assert client.delete(f"/api/bi/kpi/targets/{t['id']}", headers=auth).status_code == 204
    assert client.delete(f"/api/bi/kpi/targets/{t['id']}", headers=auth).status_code == 404
    assert client.get("/api/bi/kpi/targets", params={"month": "bad"}, headers=auth).status_code == 422


def test_target_owner_must_be_workspace_member_and_is_named(client, auth, manager):
    me = client.get("/api/auth/me", headers=manager).json()
    r = client.post("/api/bi/kpi/targets", json=_target(owner_user_id=me["id"]), headers=auth)
    assert r.status_code == 201 and r.json()["owner_user_id"] == me["id"]
    got = client.get("/api/bi/kpi/targets", params={"month": MONTH}, headers=auth).json()[0]
    assert got["owner_name"] == me["email"]


def test_copy_targets_skips_existing(client, auth):
    client.post("/api/bi/kpi/targets", json=_target(month="2026-01"), headers=auth)
    client.post("/api/bi/kpi/targets", json=_target(month="2026-01", kpi_key="rev", target=5), headers=auth)
    client.post("/api/bi/kpi/targets", json=_target(month="2026-02"), headers=auth)
    r = client.post("/api/bi/kpi/targets/copy", json={"from_month": "2026-01", "to_month": "2026-02"}, headers=auth).json()
    assert r == {"created": 1, "skipped_existing": 1}
    assert len(client.get("/api/bi/kpi/targets", params={"month": "2026-02"}, headers=auth).json()) == 2
    assert client.post("/api/bi/kpi/targets/copy", json={"from_month": "2026-01", "to_month": "2026-01"}, headers=auth).status_code == 422


def test_targets_are_tenant_isolated(client, auth, other_ws, reg):
    t = client.post("/api/bi/kpi/targets", json=_target(), headers=auth).json()
    assert client.get("/api/bi/kpi/targets", params={"month": MONTH}, headers=other_ws).json() == []
    assert client.put(f"/api/bi/kpi/targets/{t['id']}", json=_target(version=1), headers=other_ws).status_code == 404
    assert client.delete(f"/api/bi/kpi/targets/{t['id']}", headers=other_ws).status_code == 404
    assert client.get("/api/bi/kpi", params={"month": MONTH}, headers=other_ws).json()["departments"] == []


# ------------------------------------------------------------------ scorecards

def test_scorecard_math_weights_missing_and_explanations(client, auth, reg):
    reg.add("fake", kpis=[kpi("orders", 150, label="Số đơn"), kpi("late", 20, label="Đơn trễ", department="Kho vận", unit="pct", good="down"),
                          kpi("fill", 95, label="Tỷ lệ lấp đầy", department="Kho vận", unit="pct"), kpi("cpa", 60, label="CPA", department="Marketing"),
                          kpi("nodata", None, label="Chưa có", department="Marketing")])
    for body in (_target(target=100, weight=2),                                              # 150% -> capped 120
                 _target(kpi_key="orders", department="Marketing", target=300, weight=1),   # 50%
                 _target(department="Kho vận", kpi_key="late", direction="down", target=25, weight=1),   # 25/20=125% -> 120
                 _target(department="Kho vận", kpi_key="fill", direction="range", target=80, target_max=90, weight=1),   # 95 above band: 90/95
                 _target(department="Marketing", kpi_key="nodata", target=10, weight=5),
                 _target(department="Marketing", kpi_key="ghost", target=10, weight=3)):
        assert client.post("/api/bi/kpi/targets", json=body, headers=auth).status_code == 201, body
    sc = client.get("/api/bi/kpi", params={"month": MONTH}, headers=auth).json()
    dep = {d["department"]: d for d in sc["departments"]}
    kd = {i["kpi_key"]: i for i in dep["Kinh doanh"]["items"]}
    assert kd["orders"]["attainment"] == pytest.approx(150) and kd["orders"]["attainment_capped"] == 120 and kd["orders"]["status"] == "green"
    assert dep["Kinh doanh"]["score"] == pytest.approx(120) and "150" in kd["orders"]["explain"] and "tối đa 120%" in kd["orders"]["explain"]
    kho = {i["kpi_key"]: i for i in dep["Kho vận"]["items"]}
    assert kho["late"]["attainment"] == pytest.approx(125) and kho["fill"]["attainment"] == pytest.approx(90 / 95 * 100) and kho["fill"]["status"] == "amber"
    assert dep["Kho vận"]["score"] == pytest.approx((120 + 90 / 95 * 100) / 2)
    mk = {i["kpi_key"]: i for i in dep["Marketing"]["items"]}
    assert mk["orders"]["attainment"] == pytest.approx(50) and mk["orders"]["status"] == "red"       # same key resolved even from another department
    assert mk["nodata"]["actual"] is None and mk["nodata"]["status"] == "none" and mk["nodata"]["attainment"] is None
    assert mk["ghost"]["kpi_found"] is False and "không phải 0" in mk["ghost"]["explain"]
    assert dep["Marketing"]["score"] == pytest.approx(50) and dep["Marketing"]["missing"] == 2 and dep["Marketing"]["scored"] == 1
    assert "2 chỉ số chưa có dữ liệu" in dep["Marketing"]["explain"]
    assert sc["overall"]["scored"] == 4 and sc["thresholds"] == {"green_min": 100.0, "amber_min": 80.0, "cap": 120.0}


def test_scorecard_thresholds_are_configurable(client, auth, reg):
    reg.add("fake", kpis=[kpi("orders", 85)])
    client.post("/api/bi/kpi/targets", json=_target(target=100), headers=auth)
    sc = lambda: client.get("/api/bi/kpi", params={"month": MONTH}, headers=auth).json()["departments"][0]  # noqa: E731
    assert sc()["items"][0]["status"] == "amber"
    assert client.put("/api/bi/kpi/settings", json={"green_min": 80, "amber_min": 60, "cap": 100}, headers=auth).status_code == 200
    assert sc()["items"][0]["status"] == "green"
    assert client.put("/api/bi/kpi/settings", json={"green_min": 60, "amber_min": 80, "cap": 100}, headers=auth).status_code == 422
    assert client.get("/api/bi/kpi/settings", headers=auth).json()["green_min"] == 80


def test_scorecard_hides_finance_targets_from_other_roles(client, auth, reg, accountant):
    reg.add("fake", kpis=[kpi("gmv", 90, department="Tài chính", requires="finance"), kpi("orders", 100)])
    client.post("/api/bi/kpi/targets", json=_target(department="Tài chính", kpi_key="gmv", target=100), headers=auth)
    client.post("/api/bi/kpi/targets", json=_target(target=100), headers=auth)
    owner = client.get("/api/bi/kpi", params={"month": MONTH}, headers=auth).json()
    assert {d["department"] for d in owner["departments"]} == {"Tài chính", "Kinh doanh"} and owner["hidden_targets"] == 0
    other = client.get("/api/bi/kpi", params={"month": MONTH}, headers=accountant).json()
    assert [d["department"] for d in other["departments"]] == ["Kinh doanh"] and other["hidden_targets"] == 1
    assert [t["department"] for t in client.get("/api/bi/kpi/targets", params={"month": MONTH}, headers=accountant).json()] == ["Kinh doanh"]


def test_scorecard_marks_partial_month(client, auth, reg):
    reg.add("fake", kpis=[])
    future = (TODAY.replace(day=1) + timedelta(days=62)).strftime("%Y-%m")
    assert client.get("/api/bi/kpi", params={"month": future}, headers=auth).json()["partial"] is True
    assert client.get("/api/bi/kpi", params={"month": "2020-01"}, headers=auth).json()["partial"] is False
