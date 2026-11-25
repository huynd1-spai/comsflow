"""API keys: lifecycle, secret shown once / hash stored, scopes, revoked / expired, rate limit, workspace isolation, public endpoints."""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models_bi import ApiKey
from app.services import bi_apikeys
from tests.test_bi_support import D_FROM, D_TO, accountant, kpi, manager, other_ws, reg, rng, viewer, _reset_api_state  # noqa: F401

PUB = "/api/bi/public/v1"
ALL = ["read:orders", "read:products", "read:stock", "read:kpis"]


def mk(client, headers, scopes=None, name="Looker", **kw):
    r = client.post("/api/bi/api-keys", headers=headers, json={"name": name, "scopes": scopes or ALL, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def key_h(secret):
    return {"X-API-Key": secret}


def audit_actions(client, auth, prefix="bi.api_key"):
    return [i["action"] for i in client.get("/api/bi/audit", params={"action": prefix, "limit": 100}, headers=auth).json()["items"]]


# ------------------------------------------------------------------ lifecycle

def test_secret_is_shown_once_and_only_the_hash_is_stored(client, auth, db_session):
    k = mk(client, auth, ["read:orders", "read:products"], expires_in_days=30)
    secret = k["secret"]
    assert secret.startswith(f"cfk_{k['prefix']}_") and len(k["prefix"]) == 8 and "Đây là lần duy nhất" in k["notice"]
    assert k["status"] == "active" and k["scopes"] == ["read:orders", "read:products"] and k["expires_at"] and k["last_used_at"] is None
    listed = client.get("/api/bi/api-keys", headers=auth).json()
    assert secret not in str(listed) and "secret" not in listed["keys"][0] and "key_hash" not in listed["keys"][0]
    assert listed["keys"][0]["display"] == f"cfk_{k['prefix']}_…" and listed["keys"][0]["created_by_name"] == "Owner"
    assert listed["rate_limit"] == {"requests": 60, "per_seconds": 60}
    row = db_session().scalar(select(ApiKey))
    assert row.key_hash == hashlib.sha256(secret.encode()).hexdigest() and secret not in (row.key_hash, row.prefix, row.name)
    assert str(row.workspace_id) == auth["X-Workspace-Id"]
    log = client.get("/api/bi/audit", params={"action": "bi.api_key.create"}, headers=auth).json()["items"][0]
    assert secret not in str(log["data"]) and log["data"]["prefix"] == k["prefix"]
    assert len({mk(client, auth, name=f"k{i}")["secret"] for i in range(3)}) == 3


def test_key_creation_validation_and_roles(client, auth, accountant, manager, viewer):
    assert client.post("/api/bi/api-keys", headers=auth, json={"name": "x", "scopes": ["write:everything"]}).status_code == 422
    assert client.post("/api/bi/api-keys", headers=auth, json={"name": "x", "scopes": []}).status_code == 422
    assert client.post("/api/bi/api-keys", headers=auth, json={"name": "  ", "scopes": ["read:orders"]}).status_code == 422
    assert client.post("/api/bi/api-keys", headers=auth, json={"name": "x", "scopes": ["read:orders"], "expires_in_days": 0}).status_code == 422
    for h in (accountant, manager, viewer):
        assert client.post("/api/bi/api-keys", headers=h, json={"name": "x", "scopes": ["read:orders"]}).status_code == 403
        assert client.get("/api/bi/api-keys", headers=h).status_code == 403
    assert client.post("/api/bi/api-keys", json={"name": "x", "scopes": ["read:orders"]}).status_code == 401


def test_revoke_is_idempotent_audited_and_tenant_isolated(client, auth, other_ws, manager):
    k = mk(client, auth)
    assert client.delete(f"/api/bi/api-keys/{k['id']}", headers=other_ws).status_code == 404
    assert client.delete(f"/api/bi/api-keys/{k['id']}", headers=manager).status_code == 403
    r = client.delete(f"/api/bi/api-keys/{k['id']}", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "revoked" and r.json()["revoked_at"]
    assert client.delete(f"/api/bi/api-keys/{k['id']}", headers=auth).json()["revoked_at"] == r.json()["revoked_at"]
    assert audit_actions(client, auth, "bi.api_key.revoke") == ["bi.api_key.revoke"]
    assert client.get("/api/bi/api-keys", headers=other_ws).json()["keys"] == []
    assert client.delete(f"/api/bi/api-keys/{uuid.uuid4()}", headers=auth).status_code == 404


# ------------------------------------------------------------------ authentication

def test_missing_malformed_unknown_and_wrong_secret_are_401(client, auth):
    k = mk(client, auth)
    assert client.get(f"{PUB}/me").status_code == 401
    assert client.get(f"{PUB}/me", headers=key_h("garbage")).status_code == 401
    assert client.get(f"{PUB}/me", headers=key_h("cfk_00000000_" + "x" * 40)).status_code == 401
    tampered = k["secret"][:-3] + ("aaa" if not k["secret"].endswith("aaa") else "bbb")
    r = client.get(f"{PUB}/me", headers=key_h(tampered))
    assert r.status_code == 401 and r.json()["detail"] == "API key không hợp lệ."
    assert client.get(f"{PUB}/me", headers=key_h(k["secret"])).status_code == 200
    assert client.get(f"{PUB}/me", headers=auth).status_code == 401                          # the JWT is not an API credential
    assert client.get(f"{PUB}/me", headers={"Authorization": f"Bearer {k['secret']}"}).status_code == 401
    assert audit_actions(client, auth) == ["bi.api_key.create"]                              # unknown / guessed keys never reach the tenant's log


def test_scopes_are_enforced_and_denials_audited(client, auth, db_session):
    k = mk(client, auth, ["read:products"])
    h = key_h(k["secret"])
    assert client.get(f"{PUB}/products", headers=h).status_code == 200
    for path in ("/orders/summary", "/orders", "/stock", "/kpis"):
        r = client.get(PUB + path, params=rng(), headers=h)
        assert r.status_code == 403 and "read:" in r.json()["detail"], path
    log = client.get("/api/bi/audit", params={"action": "bi.api_key.scope_denied"}, headers=auth).json()
    assert log["total"] == 1 and log["items"][0]["data"]["key_name"] == "Looker" and log["items"][0]["entity_id"] == k["id"]   # throttled: one row, not four
    assert client.get(f"{PUB}/me", headers=h).json()["scopes"] == ["read:products"]


def test_revoked_key_is_rejected_immediately(client, auth):
    k = mk(client, auth)
    assert client.get(f"{PUB}/products", headers=key_h(k["secret"])).status_code == 200
    client.delete(f"/api/bi/api-keys/{k['id']}", headers=auth)
    r = client.get(f"{PUB}/products", headers=key_h(k["secret"]))
    assert r.status_code == 401 and "thu hồi" in r.json()["detail"]
    assert "bi.api_key.revoked" in audit_actions(client, auth)
    assert client.get("/api/bi/api-keys", headers=auth).json()["keys"][0]["status"] == "revoked"


def test_expired_key_is_rejected(client, auth, db_session):
    k = mk(client, auth, expires_in_days=1)
    assert client.get(f"{PUB}/products", headers=key_h(k["secret"])).status_code == 200
    s = db_session()
    row = s.scalar(select(ApiKey))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    s.commit()
    r = client.get(f"{PUB}/products", headers=key_h(k["secret"]))
    assert r.status_code == 401 and "hết hạn" in r.json()["detail"]
    assert client.get("/api/bi/api-keys", headers=auth).json()["keys"][0]["status"] == "expired"
    assert "bi.api_key.expired" in audit_actions(client, auth)


def test_key_stops_working_when_its_creator_loses_admin_rights(client, auth, make_user):
    admin2 = make_user("admin2@example.com", "admin")
    k = mk(client, admin2, name="by admin2")
    assert client.get(f"{PUB}/products", headers=key_h(k["secret"])).status_code == 200
    ws = auth["X-Workspace-Id"]
    assert client.post(f"/api/auth/workspaces/{ws}/members", headers=auth, json={"email": "admin2@example.com", "role": "viewer"}).status_code == 201
    r = client.get(f"{PUB}/products", headers=key_h(k["secret"]))
    assert r.status_code == 401 and "Owner/Admin" in r.json()["detail"]


def test_last_used_is_recorded(client, auth):
    k = mk(client, auth)
    client.get(f"{PUB}/me", headers=key_h(k["secret"]))
    assert client.get("/api/bi/api-keys", headers=auth).json()["keys"][0]["last_used_at"]


# ------------------------------------------------------------------ rate limit

def test_rate_limit_per_key_with_retry_after(client, auth, monkeypatch):
    monkeypatch.setattr(bi_apikeys, "RATE_LIMIT", 3)
    a, b = mk(client, auth, name="a"), mk(client, auth, name="b")
    ok = [client.get(f"{PUB}/me", headers=key_h(a["secret"])) for _ in range(3)]
    assert [r.status_code for r in ok] == [200, 200, 200] and [r.headers["x-ratelimit-remaining"] for r in ok] == ["2", "1", "0"]
    over = client.get(f"{PUB}/me", headers=key_h(a["secret"]))
    assert over.status_code == 429 and int(over.headers["retry-after"]) >= 1 and over.headers["x-ratelimit-limit"] == "3"
    assert client.get(f"{PUB}/me", headers=key_h(a["secret"])).status_code == 429
    assert client.get(f"{PUB}/me", headers=key_h(b["secret"])).status_code == 200                # another key has its own budget
    assert audit_actions(client, auth, "bi.api_key.rate_limited") == ["bi.api_key.rate_limited"]  # logged once, not once per rejected call


def test_repeated_bad_keys_from_one_client_are_throttled(client, auth, monkeypatch):
    monkeypatch.setattr(bi_apikeys, "FAIL_LIMIT", 3)
    codes = [client.get(f"{PUB}/me", headers=key_h("cfk_deadbeef_" + "z" * 30)).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    good = mk(client, auth)
    assert client.get(f"{PUB}/me", headers=key_h(good["secret"])).status_code == 429          # same client address is still cooling down


# ------------------------------------------------------------------ public data + workspace isolation

def test_public_endpoints_return_only_the_keys_workspace(client, auth, other_ws):
    for h, code in ((auth, "MINE"), (other_ws, "THEIRS")):
        client.post("/api/master/products", headers=h, json={"code": code, "name": f"Sản phẩm {code}", "skus": [{"sku_code": f"{code}-1", "list_price": 1000}]})
        client.post("/api/inventory/adjust", headers=h, json={"product_code": code, "qty": 7, "reason": "receipt", "note": "nhập đầu kỳ"})
    mine, theirs = mk(client, auth), mk(client, other_ws, name="other")
    p = client.get(f"{PUB}/products", headers=key_h(mine["secret"])).json()
    assert p["total"] == 1 and p["items"][0]["code"] == "MINE" and p["items"][0]["skus"][0]["sku_code"] == "MINE-1"
    assert [i["code"] for i in client.get(f"{PUB}/products", headers=key_h(theirs["secret"])).json()["items"]] == ["THEIRS"]
    st = client.get(f"{PUB}/stock", headers=key_h(mine["secret"])).json()
    assert st["items"] == [{"product_code": "MINE", "name": "Sản phẩm MINE", "on_hand": 7}]
    wh = client.post("/api/master/warehouses", headers=other_ws, json={"code": "W", "name": "Kho người khác"}).json()
    assert client.get(f"{PUB}/stock", params={"warehouse_id": wh["id"]}, headers=key_h(mine["secret"])).status_code == 404    # cannot probe foreign ids
    assert client.get(f"{PUB}/me", headers=key_h(mine["secret"])).json()["workspace_id"] == auth["X-Workspace-Id"]
    assert client.get(f"{PUB}/products", params={"status": "inactive"}, headers=key_h(mine["secret"])).json()["total"] == 0
    assert client.get(f"{PUB}/products", params={"limit": 5000}, headers=key_h(mine["secret"])).status_code == 422


def test_public_orders_hide_customer_data_and_summarise(client, auth):
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    from tests.test_api import do_import, tiktok_file
    assert do_import(client, auth, tiktok_file())[1]().status_code == 200
    client.post("/api/retail/orders", headers=auth, json={"date": "2026-10-05", "status": "draft", "customer_name": "Bí Mật", "phone": "0900000000",
                                                           "lines": [{"product_code": "MIU88", "quantity": 1, "unit_price": 50000}]})
    h = key_h(mk(client, auth, ["read:orders"])["secret"])
    q = {"date_from": "2026-10-01", "date_to": "2026-10-31"}
    s = client.get(f"{PUB}/orders/summary", params=q, headers=h).json()
    assert s["total_orders"] == 3 and s["total_revenue"] == 150000 and {c["channel"] for c in s["channels"]} >= {"tiktok", "retail"}
    lst = client.get(f"{PUB}/orders", params={**q, "channel": "tiktok"}, headers=h)
    items = lst.json()["items"]
    assert lst.json()["total"] == 2 and {i["number"] for i in items} == {"9001", "9002"} and items[0]["revenue"] in (50000, 100000)
    full = client.get(f"{PUB}/orders", params=q, headers=h).text
    assert "Bí Mật" not in full and "0900000000" not in full and "customer" not in full
    assert client.get(f"{PUB}/orders", params={**q, "limit": 1, "offset": 1}, headers=h).json()["items"].__len__() == 1
    assert client.get(f"{PUB}/orders", params={"date_from": "2026-10-31", "date_to": "2026-10-01"}, headers=h).status_code == 422


def test_public_kpis_never_expose_finance_numbers(client, auth, reg):
    reg.add("fake", kpis=[kpi("gmv", 9_000_000, department="Tài chính", unit="vnd", requires="finance"), kpi("late", 3, label="Đơn trễ", department="Kho vận")])
    reg.add("broken", kpis_error=RuntimeError("secret internal stack"))
    h = key_h(mk(client, auth, ["read:kpis"])["secret"])
    r = client.get(f"{PUB}/kpis", params=rng(), headers=h)
    assert r.status_code == 200
    body = r.json()
    assert [k["key"] for k in body["kpis"]] == ["late"] and "requires" not in body["kpis"][0]
    assert "9000000" not in r.text and "secret internal stack" not in r.text                    # failures are reported as status only
    assert {m["module"]: m["status"] for m in body["modules"]} == {"fake": "ok", "broken": "failed"}
    assert client.get(f"{PUB}/kpis", params={"date_from": "bad", "date_to": D_TO}, headers=h).status_code == 422


def test_no_cors_or_jwt_needed_but_internal_routes_still_require_jwt(client, auth):
    k = mk(client, auth)
    assert client.get("/api/bi/dashboard", params=rng(), headers=key_h(k["secret"])).status_code == 401      # API key is not accepted by internal routes
    assert client.get("/api/orders/summary", params=rng(), headers=key_h(k["secret"])).status_code == 401
