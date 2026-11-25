"""Anomaly rules, alert acknowledgements / snooze / history."""
from datetime import timedelta

from sqlalchemy import select, update

from app.models_bi import AlertAck
from tests.test_bi_support import MONTH, TODAY, accountant, alert, kpi, manager, other_ws, reg, rng, viewer, _reset_api_state  # noqa: F401


def alerts(client, headers, **kw):
    return client.get("/api/bi/alerts", params={**rng(), **kw}, headers=headers).json()


def rule(**kw):
    return {"name": "Doanh thu giảm", "kpi_key": "rev", "mode": "change_pct", "operator": "lt", "warn_threshold": -10, "danger_threshold": -30, **kw}


# ------------------------------------------------------------------ rules

def test_rule_crud_validation_and_version(client, auth, reg):
    r = client.post("/api/bi/alerts/rules", json=rule(), headers=auth)
    assert r.status_code == 201 and r.json()["enabled"] is True and r.json()["version"] == 1
    rid = r.json()["id"]
    assert client.post("/api/bi/alerts/rules", json=rule(warn_threshold=-30, danger_threshold=-10), headers=auth).status_code == 422
    assert client.post("/api/bi/alerts/rules", json=rule(warn_threshold=None, danger_threshold=None), headers=auth).status_code == 422
    assert client.post("/api/bi/alerts/rules", json=rule(mode="weird"), headers=auth).status_code == 422
    assert client.post("/api/bi/alerts/rules", json=rule(name=""), headers=auth).status_code == 422
    ok = client.put(f"/api/bi/alerts/rules/{rid}", json=rule(name="Mới", version=1), headers=auth)
    assert ok.status_code == 200 and ok.json()["name"] == "Mới" and ok.json()["version"] == 2
    assert client.put(f"/api/bi/alerts/rules/{rid}", json=rule(version=1), headers=auth).status_code == 409
    assert [x["name"] for x in client.get("/api/bi/alerts/rules", headers=auth).json()] == ["Mới"]
    assert client.delete(f"/api/bi/alerts/rules/{rid}", headers=auth).status_code == 204
    assert client.delete(f"/api/bi/alerts/rules/{rid}", headers=auth).status_code == 404


def test_rule_change_pct_uses_provider_prev_and_raises_alert(client, auth, reg):
    reg.add("fake", kpis=[kpi("rev", 65, label="Doanh thu", unit="vnd", prev=100), kpi("ok", 100, prev=100)])
    client.post("/api/bi/alerts/rules", json=rule(), headers=auth)
    client.post("/api/bi/alerts/rules", json=rule(name="Ổn định", kpi_key="ok"), headers=auth)
    res = alerts(client, auth)
    assert [a["code"] for a in res["alerts"]] == ["rule-rev"]
    a = res["alerts"][0]
    assert a["source"] == "rule" and a["severity"] == "danger" and "-35,0%" in a["message"] and "Doanh thu giảm" in a["message"]
    states = {r["name"]: r["state"] for r in res["rules"]}
    assert states == {"Doanh thu giảm": "danger", "Ổn định": "ok"}
    assert res["counts"] == {"info": 0, "warning": 0, "danger": 1}


def test_rule_falls_back_to_previous_period_kpis_when_provider_gives_no_prev(client, auth, reg):
    calls = []

    def kp(a, b):
        calls.append((a, b))
        return [kpi("rev", 60 if len(calls) == 1 else 100, label="DT")]
    reg.add("fake", kpis=kp)
    client.post("/api/bi/alerts/rules", json=rule(), headers=auth)
    res = alerts(client, auth)
    assert res["alerts"][0]["severity"] == "danger"                          # 60 vs 100 -> -40 %
    assert calls[1][1] == (TODAY - timedelta(days=10)).isoformat()           # the previous window of equal length was queried


def test_rule_skipped_reasons_and_disabled_rules(client, auth, reg):
    from tests.test_bi_support import D_TO
    rows = [kpi("zero", 5, prev=0), kpi("noprev", 5), kpi("empty", None, prev=5)]
    reg.add("fake", kpis=lambda a, b: rows if b == D_TO else [])          # nothing for the previous window either
    for key in ("zero", "noprev", "empty", "missing"):
        client.post("/api/bi/alerts/rules", json=rule(name=key, kpi_key=key), headers=auth)
    client.post("/api/bi/alerts/rules", json=rule(name="off", kpi_key="zero", enabled=False), headers=auth)
    res = alerts(client, auth)
    by = {r["name"]: r for r in res["rules"]}
    assert res["alerts"] == []
    assert {k: v["state"] for k, v in by.items()} == {"zero": "skipped", "noprev": "skipped", "empty": "skipped", "missing": "skipped", "off": "disabled"}
    assert "bằng 0" in by["zero"]["reason"] and "kỳ trước" in by["noprev"]["reason"] and "dữ liệu" in by["empty"]["reason"]


def test_absolute_rule_and_finance_rule_visibility(client, auth, reg, accountant):
    reg.add("fake", kpis=[kpi("ads_ratio", 45, label="ADS/GMV", unit="pct", department="Tài chính", requires="finance"),
                          kpi("late", 12, label="Đơn trễ")])
    client.post("/api/bi/alerts/rules", json=rule(name="ADS cao", kpi_key="ads_ratio", mode="absolute", operator="gt", warn_threshold=30, danger_threshold=40), headers=auth)
    client.post("/api/bi/alerts/rules", json=rule(name="Trễ", kpi_key="late", mode="absolute", operator="gt", warn_threshold=10, danger_threshold=None), headers=auth)
    owner = alerts(client, auth)
    assert {a["code"]: a["severity"] for a in owner["alerts"]} == {"rule-ads_ratio": "danger", "rule-late": "warning"}
    assert "45,0%" in next(a for a in owner["alerts"] if a["code"] == "rule-ads_ratio")["message"]
    other = alerts(client, accountant)
    assert [a["code"] for a in other["alerts"]] == ["rule-late"]
    leaked = next(r for r in other["rules"] if r["name"] == "ADS cao")
    assert leaked["state"] == "skipped" and leaked["value"] is None                      # no finance number through rule results


# ------------------------------------------------------------------ acknowledgement

def _ack(client, headers, a, **kw):
    return client.post("/api/bi/alerts/ack", json={"module": a["module"], "code": a["code"], "fingerprint": a["fingerprint"], **rng(), **kw}, headers=headers)


def test_ack_hides_alert_until_the_condition_changes(client, auth, reg):
    state = {"n": 3}
    reg.add("fake", alerts=lambda a, b: [alert("late", f"{state['n']} đơn trễ"), alert("other", "khác", "info")])
    a = next(x for x in alerts(client, auth)["alerts"] if x["code"] == "late")
    r = _ack(client, auth, a, note="Đã báo kho")
    assert r.status_code == 201 and r.json()["active"] is True and r.json()["note"] == "Đã báo kho" and r.json()["acknowledged_by_name"] == "Owner"
    after = alerts(client, auth)
    assert [x["code"] for x in after["alerts"]] == ["other"] and after["hidden_count"] == 1
    allv = alerts(client, auth, show="all")
    late = next(x for x in allv["alerts"] if x["code"] == "late")
    assert late["status"] == "acknowledged" and late["ack"]["note"] == "Đã báo kho"
    state["n"] = 5                                                      # condition changed (message carries the numbers)
    again = alerts(client, auth)
    assert {x["code"] for x in again["alerts"]} == {"late", "other"} and again["hidden_count"] == 0
    assert next(x for x in again["alerts"] if x["code"] == "late")["status"] == "active"


def test_snooze_expires_by_date(client, auth, reg, db_session):
    reg.add("fake", alerts=[alert("late", "3 đơn trễ")])
    a = alerts(client, auth)["alerts"][0]
    r = _ack(client, auth, a, snooze_days=3)
    assert r.status_code == 201 and r.json()["snooze_until"] == (TODAY + timedelta(days=3)).isoformat()
    assert alerts(client, auth)["alerts"] == []
    assert alerts(client, auth, show="all")["alerts"][0]["status"] == "snoozed"
    s = db_session()
    s.execute(update(AlertAck).values(snooze_until=TODAY - timedelta(days=1)))              # time passes
    s.commit()
    back = alerts(client, auth)["alerts"]
    assert len(back) == 1 and back[0]["status"] == "active" and back[0]["ack"]["expired"] is True


def test_undo_ack_keeps_history(client, auth, reg):
    reg.add("fake", alerts=[alert("late", "3 đơn trễ")])
    a = alerts(client, auth)["alerts"][0]
    ack_id = _ack(client, auth, a).json()["id"]
    assert client.delete(f"/api/bi/alerts/ack/{ack_id}", headers=auth).json()["revoked_at"]
    assert len(alerts(client, auth)["alerts"]) == 1                                           # visible again
    _ack(client, auth, a, snooze_days=7)
    hist = client.get("/api/bi/alerts/acks", headers=auth).json()
    assert hist["total"] == 2 and [h["active"] for h in hist["items"]] == [True, False]       # newest first, the revoked row is kept
    assert hist["items"][1]["revoked_at"] is not None
    assert client.get("/api/bi/alerts/acks", params={"limit": 1, "offset": 1}, headers=auth).json()["items"][0]["id"] == ack_id


def test_ack_rules_roles_and_validation(client, auth, reg, accountant, manager, other_ws):
    reg.add("fake", alerts=[alert("late", "3 đơn trễ"), alert("neg", "lỗ", "danger", requires="finance")])
    a = next(x for x in alerts(client, auth)["alerts"] if x["code"] == "late")
    assert _ack(client, accountant, a).status_code == 403                                       # read-only role
    assert _ack(client, manager, a).status_code == 201                                          # manager may acknowledge
    secret = next(x for x in alerts(client, auth, show="all")["alerts"] if x["code"] == "neg")
    assert _ack(client, manager, secret).status_code == 404                                     # cannot even reference a finance alert
    assert _ack(client, auth, {**a, "fingerprint": "deadbeef"}).status_code == 404
    assert _ack(client, auth, a, snooze_days=0).status_code == 422
    assert _ack(client, auth, a, snooze_days=91).status_code == 422
    assert client.delete("/api/bi/alerts/ack/999999", headers=auth).status_code == 404
    # tenant isolation: another workspace sees neither the ack nor can revoke it
    ack_id = client.get("/api/bi/alerts/acks", headers=auth).json()["items"][0]["id"]
    assert client.delete(f"/api/bi/alerts/ack/{ack_id}", headers=other_ws).status_code == 404
    assert client.get("/api/bi/alerts/acks", headers=other_ws).json()["total"] == 0


def test_ack_history_hides_finance_alerts_from_other_roles(client, auth, reg, accountant):
    reg.add("fake", alerts=[alert("neg", "lỗ", "danger", requires="finance")])
    a = alerts(client, auth)["alerts"][0]
    assert _ack(client, auth, a).status_code == 201
    assert client.get("/api/bi/alerts/acks", headers=auth).json()["total"] == 1
    assert client.get("/api/bi/alerts/acks", headers=accountant).json()["items"] == []


def test_rule_alert_ack_survives_value_changes_but_not_escalation(client, auth, reg):
    state = {"v": 85}
    reg.add("fake", kpis=lambda a, b: [kpi("rev", state["v"], label="DT", prev=100)])
    client.post("/api/bi/alerts/rules", json=rule(warn_threshold=-10, danger_threshold=-30), headers=auth)
    a = alerts(client, auth)["alerts"][0]
    assert a["severity"] == "warning"
    _ack(client, auth, a)
    state["v"] = 82                                                   # still a warning, number moved: stays acknowledged
    assert alerts(client, auth)["alerts"] == []
    state["v"] = 60                                                   # escalated to danger: shows again
    now = alerts(client, auth)["alerts"]
    assert len(now) == 1 and now[0]["severity"] == "danger"
    stored = client.get("/api/bi/audit", params={"action": "bi.alert"}, headers=auth).json()
    assert stored["total"] == 1 and stored["items"][0]["action"] == "bi.alert.ack"


def test_rules_are_tenant_isolated(client, auth, other_ws, reg):
    rid = client.post("/api/bi/alerts/rules", json=rule(), headers=auth).json()["id"]
    assert client.get("/api/bi/alerts/rules", headers=other_ws).json() == []
    assert client.put(f"/api/bi/alerts/rules/{rid}", json=rule(version=1), headers=other_ws).status_code == 404
    assert client.delete(f"/api/bi/alerts/rules/{rid}", headers=other_ws).status_code == 404
