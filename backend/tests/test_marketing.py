"""Marketing / KOC module API tests (real PostgreSQL): workflows, state machines, role matrix, tenant isolation and money formulas."""
from datetime import date, timedelta

import pytest

from tests.test_api import xlsx

M = "/api/marketing"
TODAY = date.today()


# ------------------------------------------------------------------ helpers
def mk_partner(client, h, code, typ="koc", name=None, **kw):
    r = client.post("/api/master/partners", headers=h, json={"type": typ, "code": code, "name": name or f"{typ} {code}", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mk_campaign(client, h, code="C1", budget=10_000_000, activate=True, start="2026-11-01", end="2026-11-30", **kw):
    r = client.post(f"{M}/campaigns", headers=h, json={"code": code, "name": f"Chiến dịch {code}", "start_date": start, "end_date": end, "budget": budget, **kw})
    assert r.status_code == 201, r.text
    c = r.json()
    if activate:
        r = client.post(f"{M}/campaigns/{c['id']}/status", headers=h, json={"status": "active", "version": c["version"]})
        assert r.status_code == 200, r.text
        c = r.json()
    return c


def mk_booking(client, h, camp, koc, fee=1_000_000, pct=10, videos=1, lives=0, due="2026-12-31", confirm=True, **kw):
    r = client.post(f"{M}/bookings", headers=h, json={"campaign_id": camp["id"], "koc_partner_id": koc, "fixed_fee": fee, "commission_percent": pct,
                                                       "deliverables": {"videos": videos, "lives": lives, "followups": 0}, "booked_at": "2026-11-01",
                                                       "due_date": due, **kw})
    assert r.status_code == 201, r.text
    b = r.json()
    if confirm:
        b = status(client, h, "bookings", b, "confirmed")
    return b


def status(client, h, what, obj, to, code=200, **extra):
    r = client.post(f"{M}/{what}/{obj['id']}/status", headers=h, json={"status": to, "version": obj["version"], **extra})
    assert r.status_code == code, r.text
    return r.json()


def mk_content(client, h, booking, typ="video", ext=None, st="posted", views=1000, gmv=0, orders=0, likes=0, comments=0, shares=0, day="2026-11-05"):
    r = client.post(f"{M}/content", headers=h, json={"booking_id": booking["id"], "type": typ, "external_id": ext, "post_date": day, "views": views, "gmv": gmv,
                                                     "orders": orders, "likes": likes, "comments": comments, "shares": shares, "status": st})
    assert r.status_code == 201, r.text
    return r.json()


def verify(client, h, c):
    r = client.post(f"{M}/content/{c['id']}/status", headers=h, json={"status": "verified", "version": c["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def pay(client, h, booking, amount, kind="fee", paid=None, due=None, code=201):
    body = {"booking_id": booking["id"], "amount": amount, "kind": kind, "due_date": due}
    if paid:
        body["paid_date"] = paid
    r = client.post(f"{M}/payments", headers=h, json=body)
    assert r.status_code == code, r.text
    return r.json()


def booking_now(client, h, bid):
    return client.get(f"{M}/bookings/{bid}", headers=h).json()["booking"]


def setup(client, auth, fee=1_000_000, pct=10, **kw):
    koc = mk_partner(client, auth, "K1", name="Linh Beauty")
    camp = mk_campaign(client, auth)
    b = mk_booking(client, auth, camp, koc, fee=fee, pct=pct, **kw)
    return koc, camp, b


def other_tenant(client):
    r = client.post("/api/auth/register", json={"email": "other@example.com", "password": "correct-horse-1", "full_name": "Other"})
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}


# ------------------------------------------------------------------ roles & tenants
def test_role_matrix(client, auth, make_user):
    viewer, wh = make_user("v@example.com", "viewer"), make_user("w@example.com", "warehouse")
    acct, mgr = make_user("a@example.com", "accountant"), make_user("m@example.com", "manager")
    body = {"code": "R1", "name": "R", "start_date": "2026-11-01", "end_date": "2026-11-30", "budget": 0}
    for h in (viewer, wh):
        assert client.get(f"{M}/campaigns", headers=h).status_code == 403
        assert client.get(f"{M}/reports/overview", headers=h, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).status_code == 403
    assert client.get(f"{M}/campaigns", headers=acct).status_code == 200
    assert client.get(f"{M}/payments", headers=acct).status_code == 200
    assert client.post(f"{M}/campaigns", headers=acct, json=body).status_code == 403
    assert client.post(f"{M}/payments", headers=acct, json={"booking_id": "00000000-0000-0000-0000-000000000000", "amount": 1, "kind": "fee"}).status_code == 403
    assert client.post(f"{M}/import/preview", headers=acct, files={"file": ("a.csv", b"x")}).status_code == 403
    assert client.post(f"{M}/campaigns", headers=mgr, json=body).status_code == 201
    me = next(w for w in client.get("/api/auth/me", headers=acct).json()["workspaces"] if w["id"] == auth["X-Workspace-Id"])
    assert me["can"]["modules"]["marketing"] == {"read": True, "write": False}
    assert client.get(f"{M}/campaigns").status_code == 401


def test_tenant_isolation(client, auth):
    koc, camp, b = setup(client, auth)
    c = mk_content(client, auth, b, ext="111")
    p = pay(client, auth, b, 500_000)
    acc = client.post(f"{M}/kocs/{koc}/accounts", headers=auth, json={"handle": "linh"}).json()
    o = other_tenant(client)
    assert client.get(f"{M}/campaigns", headers=o).json() == []
    assert client.get(f"{M}/kocs", headers=o).json()["items"] == []
    for url in (f"/campaigns/{camp['id']}", f"/bookings/{b['id']}"):
        assert client.get(M + url, headers=o).status_code == 404
    assert client.post(f"{M}/bookings/{b['id']}/status", headers=o, json={"status": "cancelled", "version": 2}).status_code == 404
    assert client.post(f"{M}/content/{c['id']}/status", headers=o, json={"status": "verified", "version": 1}).status_code == 404
    assert client.post(f"{M}/payments/{p['id']}/pay", headers=o, json={"paid_date": "2026-11-02", "version": 1}).status_code == 404
    assert client.put(f"{M}/accounts/{acc['id']}", headers=o, json={"handle": "x", "version": 1}).status_code == 404
    assert client.delete(f"{M}/campaigns/{camp['id']}", headers=o).status_code == 404
    # referencing foreign ids in a write is rejected
    ocamp, okoc = mk_campaign(client, o, "OC"), mk_partner(client, o, "OK")
    assert client.post(f"{M}/bookings", headers=auth, json={"campaign_id": ocamp["id"], "koc_partner_id": koc}).status_code == 422
    assert client.post(f"{M}/bookings", headers=auth, json={"campaign_id": camp["id"], "koc_partner_id": okoc}).status_code == 422
    assert client.post(f"{M}/content", headers=o, json={"booking_id": b["id"], "type": "video"}).status_code == 404
    assert client.post(f"{M}/kocs/{koc}/accounts", headers=o, json={"handle": "zzz"}).status_code == 422
    assert client.get(f"{M}/reconcile", headers=o).json()["items"] == []


def test_period_validation(client, auth):
    r = client.get(f"{M}/reports/overview", headers=auth, params={"date_from": "2025-01-01", "date_to": "2026-11-30"})
    assert r.status_code == 422
    assert client.get(f"{M}/budget", headers=auth, params={"date_from": "2026-12-01", "date_to": "2026-11-01"}).status_code == 422
    assert client.get(f"{M}/reports/overview", headers=auth, params={"date_from": "nope", "date_to": "2026-11-01"}).status_code == 422


# ------------------------------------------------------------------ KOC accounts
def test_accounts_crud_handle_unique_and_version(client, auth):
    k1, k2 = mk_partner(client, auth, "K1", name="Linh"), mk_partner(client, auth, "K2", name="Mai")
    r = client.post(f"{M}/kocs/{k1}/accounts", headers=auth, json={"handle": "@Linh.Beauty", "followers": 120000, "category": "Làm đẹp"})
    assert r.status_code == 201 and r.json()["handle"] == "linh.beauty" and r.json()["platform"] == "tiktok"
    assert client.post(f"{M}/kocs/{k2}/accounts", headers=auth, json={"handle": "LINH.beauty"}).status_code == 409       # unique per workspace
    assert client.post(f"{M}/kocs/{k1}/accounts", headers=auth, json={"handle": "bad handle!"}).status_code == 422
    assert client.post(f"{M}/kocs/{k1}/accounts", headers=auth, json={"handle": "x", "followers": -5}).status_code == 422
    sup = mk_partner(client, auth, "S1", typ="supplier")
    assert client.post(f"{M}/kocs/{sup}/accounts", headers=auth, json={"handle": "sup"}).status_code == 422             # not a KOC
    acc = r.json()
    ok = client.put(f"{M}/accounts/{acc['id']}", headers=auth, json={"handle": "linh.beauty", "followers": 150000, "version": 1})
    assert ok.status_code == 200 and ok.json()["followers"] == 150000 and ok.json()["version"] == 2
    stale = client.put(f"{M}/accounts/{acc['id']}", headers=auth, json={"handle": "linh.beauty", "version": 1})
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["version"] == 2
    assert client.delete(f"{M}/accounts/{acc['id']}", headers=auth).status_code == 204


def test_account_in_use_cannot_be_deleted_or_renamed(client, auth):
    koc = mk_partner(client, auth, "K1")
    acc = client.post(f"{M}/kocs/{koc}/accounts", headers=auth, json={"handle": "linh"}).json()
    camp = mk_campaign(client, auth)
    mk_booking(client, auth, camp, koc, account_id=acc["id"])
    assert client.delete(f"{M}/accounts/{acc['id']}", headers=auth).status_code == 409
    assert client.put(f"{M}/accounts/{acc['id']}", headers=auth, json={"handle": "other", "version": 1}).status_code == 409
    assert client.put(f"{M}/accounts/{acc['id']}", headers=auth, json={"handle": "linh", "status": "inactive", "version": 1}).status_code == 200


def test_koc_list_reuses_partners_and_searches_handles(client, auth):
    k1 = mk_partner(client, auth, "K1", name="Linh", extra={"commission_percent": 12})
    mk_partner(client, auth, "K2", name="Mai")
    mk_partner(client, auth, "A1", typ="agency", name="Agency X")
    client.post(f"{M}/kocs/{k1}/accounts", headers=auth, json={"handle": "linh.main", "followers": 1000})
    client.post(f"{M}/kocs/{k1}/accounts", headers=auth, json={"handle": "linh.second", "followers": 500})
    items = client.get(f"{M}/kocs", headers=auth).json()["items"]
    assert [i["code"] for i in items] == ["K1", "K2"]                       # agency is not listed; KOC without accounts is
    assert items[0]["followers"] == 1500 and len(items[0]["accounts"]) == 2 and items[0]["default_commission_percent"] == 12
    assert [i["code"] for i in client.get(f"{M}/kocs", headers=auth, params={"q": "second"}).json()["items"]] == ["K1"]
    assert [i["code"] for i in client.get(f"{M}/kocs", headers=auth, params={"q": "k2"}).json()["items"]] == ["K2"]


def test_partner_used_by_marketing_cannot_be_deleted_from_master(client, auth):
    koc, camp, b = setup(client, auth)
    r = client.delete(f"/api/master/partners/{koc}", headers=auth)
    assert r.status_code == 409 and "Marketing" in r.json()["detail"]
    free = mk_partner(client, auth, "K9")
    assert client.delete(f"/api/master/partners/{free}", headers=auth).status_code == 204


# ------------------------------------------------------------------ campaigns
def test_campaign_crud_validation_and_delete_rules(client, auth):
    bad = {"code": "C1", "name": "x", "start_date": "2026-11-10", "end_date": "2026-11-01", "budget": 0}
    r = client.post(f"{M}/campaigns", headers=auth, json=bad)
    assert r.status_code == 422 and r.json()["detail"]["errors"]
    assert client.post(f"{M}/campaigns", headers=auth, json={**bad, "end_date": "2026-11-30", "budget": -5}).status_code == 422
    c = mk_campaign(client, auth, "c-1", activate=False, product_codes=["miu25", "MIU25", " miu68 "], goal="Ra mắt")
    assert c["code"] == "C-1" and c["product_codes"] == ["MIU25", "MIU68"] and c["status"] == "draft"
    assert client.post(f"{M}/campaigns", headers=auth, json={**bad, "code": "c-1", "end_date": "2026-11-30"}).status_code == 409
    upd = {"code": "C-2", "name": "Mới", "start_date": "2026-11-01", "end_date": "2026-12-15", "budget": 5_000_000, "version": c["version"]}
    r = client.put(f"{M}/campaigns/{c['id']}", headers=auth, json=upd)
    assert r.status_code == 200 and r.json()["code"] == "C-2" and r.json()["version"] == 2
    assert client.put(f"{M}/campaigns/{c['id']}", headers=auth, json=upd).status_code == 409          # stale version
    assert client.delete(f"{M}/campaigns/{c['id']}", headers=auth).status_code == 204
    c2 = mk_campaign(client, auth, "C3")                                                              # active: cannot delete
    assert client.delete(f"{M}/campaigns/{c2['id']}", headers=auth).status_code == 409


def test_campaign_status_machine_and_close_guard(client, auth):
    koc = mk_partner(client, auth, "K1")
    c = mk_campaign(client, auth, activate=False)
    c = status(client, auth, "campaigns", c, "active")
    assert status(client, auth, "campaigns", c, "draft", code=409) is not None                         # no way back to draft
    b = mk_booking(client, auth, c, koc)
    r = client.post(f"{M}/campaigns/{c['id']}/status", headers=auth, json={"status": "closed", "version": c["version"]})
    assert r.status_code == 422 and "booking" in r.json()["detail"]["errors"][0]                       # open booking blocks closing
    status(client, auth, "bookings", b, "cancelled")
    c = client.get(f"{M}/campaigns/{c['id']}", headers=auth).json()
    closed = status(client, auth, "campaigns", c, "closed")
    status(client, auth, "campaigns", closed, "active", code=409)
    assert client.put(f"{M}/campaigns/{c['id']}", headers=auth, json={"code": c["code"], "name": "x", "start_date": "2026-11-01", "end_date": "2026-11-30",
                                                                       "version": closed["version"]}).status_code == 409
    r = client.post(f"{M}/bookings", headers=auth, json={"campaign_id": c["id"], "koc_partner_id": koc})
    assert r.status_code == 422                                                                        # no new bookings in a closed campaign


# ------------------------------------------------------------------ bookings
def test_booking_reference_validation(client, auth):
    koc, camp = mk_partner(client, auth, "K1"), mk_campaign(client, auth)
    other_koc, ag = mk_partner(client, auth, "K2"), mk_partner(client, auth, "A1", typ="agency")
    acc = client.post(f"{M}/kocs/{other_koc}/accounts", headers=auth, json={"handle": "mai"}).json()
    base = {"campaign_id": camp["id"], "koc_partner_id": koc}
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "account_id": acc["id"]}).status_code == 422   # account of another KOC
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "agency_partner_id": koc}).status_code == 422  # a KOC is not an agency
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "koc_partner_id": ag}).status_code == 422
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "commission_percent": 150}).status_code == 422
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "fixed_fee": -1}).status_code == 422
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "booked_at": "2026-11-10", "due_date": "2026-11-01"}).status_code == 422
    inactive = mk_partner(client, auth, "K3", status="inactive")
    assert client.post(f"{M}/bookings", headers=auth, json={**base, "koc_partner_id": inactive}).status_code == 422
    ok = client.post(f"{M}/bookings", headers=auth, json={**base, "agency_partner_id": ag, "fixed_fee": 2_000_000})
    assert ok.status_code == 201 and ok.json()["agency_name"] == "agency A1" and ok.json()["fee_committed"] == 2_000_000 and ok.json()["status"] == "draft"


def test_booking_full_lifecycle_and_forbidden_transitions(client, auth):
    koc, camp, b = setup(client, auth, fee=1_000_000, pct=0, videos=1)
    assert b["status"] == "confirmed"
    status(client, auth, "bookings", b, "settled", code=409)                       # confirmed -> settled is not allowed
    status(client, auth, "bookings", b, "delivered", code=409)
    b = status(client, auth, "bookings", b, "in_progress")
    # delivery needs the committed content
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "delivered", "version": b["version"]})
    assert r.status_code == 422 and "0/1" in r.json()["detail"]["errors"][0]
    mk_content(client, auth, b, ext="1", views=500)
    b = status(client, auth, "bookings", booking_now(client, auth, b["id"]), "delivered")
    assert b["delivered_at"] == TODAY.isoformat()
    # cannot settle while 1.000.000 is still owed
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "settled", "version": b["version"]})
    assert r.status_code == 422 and any("1.000.000" in e for e in r.json()["detail"]["errors"])
    pay(client, auth, b, 1_000_000, paid="2026-11-10")
    b = status(client, auth, "bookings", booking_now(client, auth, b["id"]), "settled")
    assert b["settled_at"] and b["money"]["outstanding"] == 0
    for to in ("in_progress", "cancelled", "confirmed", "draft"):
        status(client, auth, "bookings", b, to, code=409)                          # settled is terminal
    assert client.delete(f"{M}/bookings/{b['id']}", headers=auth).status_code == 409


def test_confirm_requires_active_campaign_deliverables_and_due_date(client, auth):
    koc = mk_partner(client, auth, "K1")
    draft_camp = mk_campaign(client, auth, "C0", activate=False)
    b = mk_booking(client, auth, draft_camp, koc, confirm=False)
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "confirmed", "version": b["version"]})
    assert r.status_code == 422 and "đang chạy" in r.json()["detail"]["errors"][0]
    camp = mk_campaign(client, auth, "C1")
    nodue = mk_booking(client, auth, camp, koc, due=None, confirm=False)
    r = client.post(f"{M}/bookings/{nodue['id']}/status", headers=auth, json={"status": "confirmed", "version": nodue["version"]})
    assert r.status_code == 422 and any("hạn giao" in e for e in r.json()["detail"]["errors"])
    empty = mk_booking(client, auth, camp, koc, videos=0, confirm=False)
    r = client.post(f"{M}/bookings/{empty['id']}/status", headers=auth, json={"status": "confirmed", "version": empty["version"]})
    assert r.status_code == 422


def test_booking_edit_rules_and_version(client, auth):
    koc, camp, b = setup(client, auth)
    body = {"campaign_id": camp["id"], "koc_partner_id": koc, "fixed_fee": 1_500_000, "commission_percent": 10, "deliverables": {"videos": 2},
            "booked_at": "2026-11-01", "due_date": "2026-12-31", "note": "đổi", "version": b["version"]}
    r = client.put(f"{M}/bookings/{b['id']}", headers=auth, json=body)                    # confirmed: full edit
    assert r.status_code == 200 and r.json()["fixed_fee"] == 1_500_000 and r.json()["version"] == b["version"] + 1
    stale = client.put(f"{M}/bookings/{b['id']}", headers=auth, json=body)
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["version"] == b["version"] + 1
    b = status(client, auth, "bookings", r.json(), "in_progress")
    r = client.put(f"{M}/bookings/{b['id']}", headers=auth, json={**body, "fixed_fee": 2_000_000, "version": b["version"]})   # fee locked
    assert r.status_code == 409
    ok = client.put(f"{M}/bookings/{b['id']}", headers=auth, json={**body, "fixed_fee": 1_500_000, "note": "gia hạn", "due_date": "2027-01-15", "version": b["version"]})
    assert ok.status_code == 200 and ok.json()["due_date"] == "2027-01-15" and ok.json()["note"] == "gia hạn"


def test_booking_delete_only_clean_drafts(client, auth):
    koc, camp, confirmed = setup(client, auth)
    d = mk_booking(client, auth, camp, koc, confirm=False)
    assert client.delete(f"{M}/bookings/{confirmed['id']}", headers=auth).status_code == 409
    assert client.delete(f"{M}/bookings/{d['id']}", headers=auth).status_code == 204
    assert client.get(f"{M}/bookings/{d['id']}", headers=auth).status_code == 404
    assert client.delete(f"{M}/campaigns/{camp['id']}", headers=auth).status_code == 409


def test_cancel_keeps_history_and_needs_zero_net_paid(client, auth):
    koc, camp, b = setup(client, auth)
    pending = pay(client, auth, b, 300_000, due="2026-12-01")
    paid = pay(client, auth, b, 400_000, paid="2026-11-02")
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "cancelled", "version": b["version"]})
    assert r.status_code == 422 and "400.000" in r.json()["detail"]["errors"][0]
    rev = client.post(f"{M}/payments/{paid['id']}/reverse", headers=auth, json={})
    assert rev.status_code == 201
    b = booking_now(client, auth, b["id"])
    done = status(client, auth, "bookings", b, "cancelled", reason="KOC hủy lịch")
    assert done["status"] == "cancelled" and done["cancel_reason"] == "KOC hủy lịch"
    assert done["money"]["total_due"] == 0 and done["fixed_fee"] == 1_000_000          # nothing is owed on a cancelled booking
    pays = {p["id"]: p for p in client.get(f"{M}/payments", headers=auth).json()["items"]}
    assert len(pays) == 3 and pays[pending["id"]]["status"] == "cancelled" and pays[paid["id"]]["status"] == "paid"     # history is kept
    assert client.get(f"{M}/bookings/{b['id']}", headers=auth).status_code == 200
    status(client, auth, "bookings", done, "confirmed", code=409)
    pay(client, auth, done, 1000, code=409)


def test_back_to_draft_blocked_by_history(client, auth):
    koc, camp, b = setup(client, auth)
    mk_content(client, auth, b, ext="9")
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "draft", "version": b["version"]})
    assert r.status_code == 422
    koc2, camp2, b2 = None, camp, mk_booking(client, auth, camp, koc)
    assert status(client, auth, "bookings", b2, "draft")["status"] == "draft"


# ------------------------------------------------------------------ money rules
def test_commission_due_only_from_verified_content(client, auth):
    koc, camp, b = setup(client, auth, fee=2_000_000, pct=10, videos=2)
    posted = mk_content(client, auth, b, ext="1", gmv=3_000_000, orders=10)
    assert booking_now(client, auth, b["id"])["money"]["commission_due"] == 0                  # posted content does not earn commission
    v = verify(client, auth, posted)
    mk_content(client, auth, b, ext="2", gmv=2_000_000, orders=5)                              # still only posted
    m = booking_now(client, auth, b["id"])["money"]
    assert m["verified_gmv"] == 3_000_000 and m["commission_due"] == 300_000 and m["total_due"] == 2_300_000 and m["outstanding"] == 2_300_000
    pay(client, auth, b, 2_000_000, kind="fee", paid="2026-11-03")
    pay(client, auth, b, 100_000, kind="commission", paid="2026-11-04")
    pay(client, auth, b, 150_000, kind="commission")                                           # pending: not paid yet
    row = booking_now(client, auth, b["id"])
    assert row["money"]["paid"] == 2_100_000 and row["money"]["outstanding"] == 200_000 and row["pending_amount"] == 150_000
    # unverifying removes the commission again (never negative, never stale)
    client.post(f"{M}/content/{v['id']}/status", headers=auth, json={"status": "posted", "version": v["version"]})
    m = booking_now(client, auth, b["id"])["money"]
    assert m["commission_due"] == 0 and m["total_due"] == 2_000_000 and m["outstanding"] == -100_000 and m["overpaid"] == 100_000


def test_bonus_and_refund_in_money(client, auth):
    koc, camp, b = setup(client, auth, fee=1_000_000, pct=0)
    pay(client, auth, b, 1_000_000, paid="2026-11-02")
    bonus = pay(client, auth, b, 200_000, kind="bonus")                                        # agreed bonus raises what is due
    m = booking_now(client, auth, b["id"])["money"]
    assert m["bonus"] == 200_000 and m["total_due"] == 1_200_000 and m["outstanding"] == 200_000
    r = client.post(f"{M}/payments/{bonus['id']}/pay", headers=auth, json={"paid_date": "2026-11-05", "method": "Chuyển khoản", "version": bonus["version"]})
    assert r.status_code == 200 and r.json()["warnings"] == []
    pay(client, auth, b, 100_000, kind="refund", paid="2026-11-06")
    m = booking_now(client, auth, b["id"])["money"]
    assert m["paid"] == 1_100_000 and m["outstanding"] == 100_000


def test_settle_blocked_by_planned_content_and_pending_payments(client, auth):
    koc, camp, b = setup(client, auth, fee=500_000, pct=0, videos=1)
    b = status(client, auth, "bookings", b, "in_progress")
    c = mk_content(client, auth, b, ext="1")
    r = client.post(f"{M}/content", headers=auth, json={"booking_id": b["id"], "type": "followup", "status": "planned"})
    assert r.status_code == 201
    status(client, auth, "bookings", booking_now(client, auth, b["id"]), "delivered")
    pay(client, auth, b, 500_000, paid="2026-11-02")
    pend = pay(client, auth, b, 10_000, due="2026-12-01")
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "settled", "version": booking_now(client, auth, b["id"])["version"]})
    errs = r.json()["detail"]["errors"]
    assert r.status_code == 422 and any("chưa trả" in e for e in errs) and any("chưa đăng" in e for e in errs)
    assert c["status"] == "posted"


def test_deliver_requires_committed_content(client, auth):
    koc, camp, b = setup(client, auth, videos=2, lives=1)
    b = status(client, auth, "bookings", b, "in_progress")
    mk_content(client, auth, b, ext="1")
    mk_content(client, auth, b, typ="live", ext="L1")
    r = client.post(f"{M}/bookings/{b['id']}/status", headers=auth, json={"status": "delivered", "version": b["version"]})
    assert r.status_code == 422 and r.json()["detail"]["errors"] == ["Mới có 1/2 Video đã đăng."]
    mk_content(client, auth, b, ext="2")
    assert status(client, auth, "bookings", booking_now(client, auth, b["id"]), "delivered")["delivered"] == {"videos": 2, "lives": 1, "followups": 0}


# ------------------------------------------------------------------ content
def test_content_rules(client, auth):
    koc, camp, b = setup(client, auth)
    draft = mk_booking(client, auth, camp, koc, confirm=False)
    r = client.post(f"{M}/content", headers=auth, json={"booking_id": draft["id"], "type": "video"})
    assert r.status_code == 409                                                                  # booking not live yet
    base = {"booking_id": b["id"], "type": "video"}
    assert client.post(f"{M}/content", headers=auth, json={**base, "status": "posted"}).status_code == 422            # posted needs a date
    assert client.post(f"{M}/content", headers=auth, json={**base, "views": -1}).status_code == 422
    assert client.post(f"{M}/content", headers=auth, json={**base, "type": "reel"}).status_code == 422
    c = mk_content(client, auth, b, ext="V1", views=800, gmv=0)
    assert client.post(f"{M}/content", headers=auth, json={**base, "external_id": "V1", "status": "posted", "post_date": "2026-11-05"}).status_code == 409
    assert mk_content(client, auth, b, typ="live", ext="V1")["type"] == "live"                  # same id, other type: allowed
    # status machine
    r = client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "planned", "version": c["version"]})
    assert r.status_code == 200                                                                  # posted -> planned (undo)
    c = r.json()
    assert client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "verified", "version": c["version"]}).status_code == 409
    c = client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "posted", "version": c["version"]}).json()
    c = verify(client, auth, c)
    assert c["status"] == "verified" and c["verified_at"]
    upd = {"booking_id": b["id"], "type": "video", "external_id": "V1", "post_date": "2026-11-05", "views": 999, "status": "posted", "version": c["version"]}
    assert client.put(f"{M}/content/{c['id']}", headers=auth, json=upd).status_code == 409    # verified numbers are frozen
    assert client.delete(f"{M}/content/{c['id']}", headers=auth).status_code == 409
    back = client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "posted", "version": c["version"]}).json()
    ok = client.put(f"{M}/content/{c['id']}", headers=auth, json={**upd, "version": back["version"]})
    assert ok.status_code == 200 and ok.json()["views"] == 999
    assert client.put(f"{M}/content/{c['id']}", headers=auth, json={**upd, "version": back["version"]}).status_code == 409   # stale
    assert client.delete(f"{M}/content/{c['id']}", headers=auth).status_code == 204


def test_verify_requires_numbers_and_content_frozen_after_settlement(client, auth):
    koc, camp, b = setup(client, auth, pct=0)
    c = mk_content(client, auth, b, ext="Z", views=0, gmv=0, orders=0, likes=0)
    r = client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "verified", "version": c["version"]})
    assert r.status_code == 422 and "số liệu" in r.json()["detail"]["errors"][0]
    pay(client, auth, b, 1_000_000, paid="2026-11-02")
    b = status(client, auth, "bookings", booking_now(client, auth, b["id"]), "in_progress")
    b = status(client, auth, "bookings", b, "delivered")
    b = status(client, auth, "bookings", b, "settled")                       # posted content is enough to settle
    r = client.post(f"{M}/content/{c['id']}/status", headers=auth, json={"status": "planned", "version": c["version"]})
    assert r.status_code == 409                                              # nothing changes after settlement
    assert client.post(f"{M}/content", headers=auth, json={"booking_id": b["id"], "type": "video"}).status_code == 409
    assert client.delete(f"{M}/content/{c['id']}", headers=auth).status_code == 409
