"""Marketing / KOC: payments, reconciliation, sample orders, TikTok file import, performance / budget reports and the KPI provider."""
import uuid
from datetime import date

from sqlalchemy import update

from app import models_marketing as mk
from app.services import kpi_registry, marketing_kpis
from tests.test_api import xlsx
from tests.test_marketing import (M, mk_booking, mk_campaign, mk_content, mk_partner, other_tenant, pay, setup, status, verify, booking_now)

HEAD = ["Tài khoản", "ID video", "Ngày đăng", "Lượt xem", "Thích", "Bình luận", "Chia sẻ", "Đơn hàng", "GMV"]


# ------------------------------------------------------------------ payments
def test_payment_lifecycle_and_immutability(client, auth):
    koc, camp, b = setup(client, auth, fee=1_000_000, pct=0)
    p = pay(client, auth, b, 400_000, due="2026-12-01")
    assert p["status"] == "pending" and p["paid_date"] is None
    for bad in ({"amount": 0}, {"amount": -5}, {"kind": "tip"}):
        body = {"booking_id": b["id"], "amount": 100, "kind": "fee", **bad}
        assert client.post(f"{M}/payments", headers=auth, json=body).status_code == 422
    # edit while pending
    r = client.put(f"{M}/payments/{p['id']}", headers=auth, json={"booking_id": b["id"], "amount": 450_000, "kind": "fee", "due_date": "2026-12-05", "version": p["version"]})
    assert r.status_code == 200 and r.json()["amount"] == 450_000
    p2 = r.json()
    # marking paid requires a paid_date that is not in the future, and a fresh version
    assert client.post(f"{M}/payments/{p2['id']}/pay", headers=auth, json={"version": p2["version"]}).status_code == 422
    assert client.post(f"{M}/payments/{p2['id']}/pay", headers=auth, json={"paid_date": "2999-01-01", "version": p2["version"]}).status_code == 422
    assert client.post(f"{M}/payments/{p2['id']}/pay", headers=auth, json={"paid_date": "2026-11-03", "version": 1}).status_code == 409
    ok = client.post(f"{M}/payments/{p2['id']}/pay", headers=auth, json={"paid_date": "2026-11-03", "method": "Chuyển khoản", "reference": "FT123", "version": p2["version"]})
    assert ok.status_code == 200 and ok.json()["status"] == "paid" and ok.json()["paid_date"] == "2026-11-03" and ok.json()["warnings"] == []
    paid = ok.json()
    # a paid payment is immutable
    assert client.put(f"{M}/payments/{paid['id']}", headers=auth, json={"booking_id": b["id"], "amount": 1, "kind": "fee", "version": paid["version"]}).status_code == 409
    assert client.post(f"{M}/payments/{paid['id']}/cancel", headers=auth, json={"version": paid["version"]}).status_code == 409
    assert client.post(f"{M}/payments/{paid['id']}/pay", headers=auth, json={"paid_date": "2026-11-04", "version": paid["version"]}).status_code == 409
    # pending can be cancelled
    q = pay(client, auth, b, 100_000)
    c = client.post(f"{M}/payments/{q['id']}/cancel", headers=auth, json={"version": q["version"]})
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    assert client.post(f"{M}/payments/{q['id']}/pay", headers=auth, json={"paid_date": "2026-11-04", "version": c.json()["version"]}).status_code == 409


def test_reverse_paid_payment_with_refund_record(client, auth):
    koc, camp, b = setup(client, auth, fee=1_000_000, pct=0)
    p = pay(client, auth, b, 1_000_000, paid="2026-11-02")
    assert booking_now(client, auth, b["id"])["money"]["outstanding"] == 0
    r = client.post(f"{M}/payments/{p['id']}/reverse", headers=auth, json={"paid_date": "2026-11-06", "reference": "Nhập nhầm"})
    assert r.status_code == 201 and r.json()["kind"] == "refund" and r.json()["status"] == "paid" and r.json()["reverses_id"] == p["id"] and r.json()["amount"] == 1_000_000
    assert booking_now(client, auth, b["id"])["money"] == {**booking_now(client, auth, b["id"])["money"], "paid": 0, "outstanding": 1_000_000}
    assert client.post(f"{M}/payments/{p['id']}/reverse", headers=auth, json={}).status_code == 409           # only once
    assert client.post(f"{M}/payments/{r.json()['id']}/reverse", headers=auth, json={}).status_code == 409    # a refund cannot be reversed
    pend = pay(client, auth, b, 10_000)
    assert client.post(f"{M}/payments/{pend['id']}/reverse", headers=auth, json={}).status_code == 409        # pending: cancel instead
    items = client.get(f"{M}/payments", headers=auth, params={"booking_id": b["id"]}).json()["items"]
    assert [i["status"] for i in items if i["id"] == p["id"]] == ["paid"]                                      # original untouched


def test_overpayment_warning_and_reconcile_numbers(client, auth):
    koc, camp, b = setup(client, auth, fee=1_000_000, pct=0)
    r = pay(client, auth, b, 1_500_000, paid="2026-11-02")
    r2 = client.get(f"{M}/payments", headers=auth).json()
    assert r["status"] == "paid" and r["warnings"] and "trả thừa" in r["warnings"][0] and r2["totals"]["paid"] == 1_500_000
    rec = client.get(f"{M}/reconcile", headers=auth).json()
    it = rec["items"][0]
    assert it["total_due"] == 1_000_000 and it["paid"] == 1_500_000 and it["outstanding"] == -500_000 and it["overpaid"] == 500_000 and "Trả thừa" in it["issues"]
    assert rec["totals"]["overpaid"] == 500_000 and rec["kocs"][0]["koc_name"] == "Linh Beauty"


def test_overdue_payments_and_reconcile_with_commission(client, auth):
    koc, camp, b = setup(client, auth, fee=2_000_000, pct=10, videos=1)
    verify(client, auth, mk_content(client, auth, b, ext="1", gmv=3_000_000, orders=5, views=5000))
    pay(client, auth, b, 1_000_000, paid="2026-11-02")
    overdue = pay(client, auth, b, 500_000, due="2026-11-02")
    future = pay(client, auth, b, 300_000, due="2999-01-01")
    items = {i["id"]: i for i in client.get(f"{M}/payments", headers=auth).json()["items"]}
    assert items[overdue["id"]]["overdue"] is True and items[future["id"]]["overdue"] is False
    od = client.get(f"{M}/payments", headers=auth, params={"overdue": "true"}).json()
    assert [i["id"] for i in od["items"]] == [overdue["id"]] and od["totals"]["overdue"] == 500_000 and od["totals"]["overdue_count"] == 1
    # due 2.000.000 + 10% x 3.000.000 = 2.300.000; paid 1.000.000; pending 800.000; unscheduled 500.000
    it = client.get(f"{M}/reconcile", headers=auth).json()["items"][0]
    assert (it["total_due"], it["paid"], it["pending"], it["outstanding"], it["unscheduled"]) == (2_300_000, 1_000_000, 800_000, 1_300_000, 500_000)
    assert it["overdue_count"] == 1 and it["overdue_amount"] == 500_000 and "Có khoản quá hạn" in it["issues"]
    assert len(client.get(f"{M}/reconcile", headers=auth, params={"only_issues": "true"}).json()["items"]) == 1
    assert client.get(f"{M}/reconcile", headers=auth, params={"koc_id": str(uuid.uuid4())}).json()["items"] == []


def test_reconcile_csv_export_is_formula_safe(client, auth):
    koc = mk_partner(client, auth, "K1", name="=HYPERLINK(\"http://x\")")
    camp = mk_campaign(client, auth)
    b = mk_booking(client, auth, camp, koc, fee=1_000_000, pct=0)
    pay(client, auth, b, 250_000, paid="2026-11-02")
    r = client.get(f"{M}/reconcile/export", headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿KOC,") and "'=HYPERLINK" in text and "\n=HYPERLINK" not in text
    assert "C1,,Đã chốt,2026-12-31,1000000,0,0,1000000,250000,0,750000,0,0,0," in text and "TỔNG" in text
    assert client.get(f"{M}/reconcile/export", headers=other_tenant(client)).content.decode("utf-8").count("\n") <= 3


# ------------------------------------------------------------------ samples
def test_sample_order_created_from_booking_with_cost(client, auth):
    client.put("/api/costs/unit", headers=auth, json={"key": "MIU88", "cost": 32400})
    koc, camp, b = setup(client, auth)
    draft = mk_booking(client, auth, camp, koc, confirm=False)
    body = {"date": "2026-11-03", "lines": [{"product_code": "miu88", "quantity": 2}, {"product_code": "NOCOST1", "quantity": 1}], "note": "Giao hỏa tốc"}
    assert client.post(f"{M}/bookings/{draft['id']}/samples/order", headers=auth, json=body).status_code == 409        # not confirmed yet
    assert client.post(f"{M}/bookings/{b['id']}/samples/order", headers=auth, json={"date": "2026-11-03", "lines": []}).status_code == 422
    r = client.post(f"{M}/bookings/{b['id']}/samples/order", headers=auth, json=body)
    assert r.status_code == 201, r.text
    link = r.json()
    o = link["order"]
    assert o["number"].startswith("NB-20261103-") and "KOC" in o["purpose"] and o["status"] == "draft" and o["qty"] == 3 and o["missing_cost"] is True
    assert o["cogs"] == 2 * 32400                                                         # the second line has no cost yet
    # it is a real internal order of the Orders module, linked to the KOC partner
    full = client.get("/api/orders/sales", headers=auth, params={"order_type": "internal"}).json()
    assert len(full) == 1 and full[0]["partner_id"] == koc and full[0]["lines"][0]["unit_cost"] == 32400 and full[0]["lines"][0]["unit_price"] == 0
    s = client.get(f"{M}/samples", headers=auth).json()
    assert s["totals"] == {"links": 1, "qty": 3, "cogs": 64_800, "missing_cost": 1} and s["items"][0]["koc_name"] == "Linh Beauty"
    assert client.get(f"{M}/samples", headers=auth, params={"campaign_id": camp["id"]}).json()["totals"]["links"] == 1
    assert client.get(f"{M}/samples", headers=auth, params={"booking_id": draft["id"]}).json()["totals"]["links"] == 0
    detail = client.get(f"{M}/bookings/{b['id']}", headers=auth).json()
    assert len(detail["samples"]) == 1 and booking_now(client, auth, b["id"])["samples"] == 1
    # cost of samples is informational: not part of cash spend
    bud = client.get(f"{M}/budget", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    assert bud["campaigns"][0]["sample_cost"] == 64_800 and bud["marketing_cost"]["total"] == 0


def test_link_existing_internal_order_rules(client, auth):
    koc, camp, b = setup(client, auth)
    line = {"product_code": "MIU88", "quantity": 1, "unit_price": 0}
    koc_order = client.post("/api/orders/sales", headers=auth, json={"order_type": "internal", "date": "2026-11-03", "purpose": "Quà tặng KOC Mai", "lines": [line]}).json()
    gift = client.post("/api/orders/sales", headers=auth, json={"order_type": "internal", "date": "2026-11-03", "purpose": "Dùng nội bộ", "lines": [line]}).json()
    whole = client.post("/api/orders/sales", headers=auth, json={"order_type": "wholesale", "date": "2026-11-03", "customer_name": "Cửa hàng KOC", "purpose": "KOC",
                                                                  "lines": [{"product_code": "MIU88", "quantity": 1, "unit_price": 100000}]}).json()
    avail = client.get(f"{M}/samples/available-orders", headers=auth).json()
    assert [a["id"] for a in avail] == [koc_order["id"]]
    link = lambda oid, bid=b["id"], h=auth: client.post(f"{M}/bookings/{bid}/samples/link", headers=h, json={"order_id": oid})  # noqa: E731
    assert link(gift["id"]).status_code == 422 and link(whole["id"]).status_code == 422                # not a KOC internal order
    assert link(str(uuid.uuid4())).status_code == 404
    assert link(koc_order["id"], h=other_tenant(client)).status_code == 404
    ok = link(koc_order["id"])
    assert ok.status_code == 201 and ok.json()["order"]["number"] == koc_order["number"]
    b2 = mk_booking(client, auth, camp, koc)
    assert link(koc_order["id"], b2["id"]).status_code == 409                                         # one order, one booking
    assert client.get(f"{M}/samples/available-orders", headers=auth).json() == []
    # unlink removes only the link; the order stays
    assert client.delete(f"{M}/samples/{ok.json()['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/orders/sales/{koc_order['id']}", headers=auth).status_code == 200
    again = link(koc_order["id"]).json()
    # deleting the draft order in Orders removes the link, never the booking
    assert client.delete(f"/api/orders/sales/{koc_order['id']}", headers=auth).status_code == 204
    assert client.get(f"{M}/samples", headers=auth).json()["items"] == [] and again and booking_now(client, auth, b["id"])["status"] == "confirmed"


# ------------------------------------------------------------------ TikTok data center
def _import_setup(client, auth):
    koc = mk_partner(client, auth, "K1", name="Linh")
    acc = client.post(f"{M}/kocs/{koc}/accounts", headers=auth, json={"handle": "linh.beauty"}).json()
    camp = mk_campaign(client, auth)
    b = mk_booking(client, auth, camp, koc, account_id=acc["id"], videos=2)
    return koc, acc, camp, b


def _upload(client, auth, rows, name="export.xlsx", path="preview", **form):
    return client.post(f"{M}/import/{path}", headers=auth, data=form, files={"file": (name, xlsx(rows))})


def test_import_preview_has_no_side_effects_and_reports_everything(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    rows = [HEAD, ["@linh.beauty", "7300000000000000001", "2026-11-05", 1000, 50, 5, 2, 3, 450000],
            ["linh.beauty", "7300000000000000002", "2026-11-06", "2.500", 10, 0, 0, 1, "120.000"],
            ["ghost.user", "7300000000000000003", "2026-11-06", 10, 0, 0, 0, 0, 0],
            ["linh.beauty", "", "2026-11-06", 1, 0, 0, 0, 0, 0]]
    r = _upload(client, auth, rows)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["summary"]["create"] == 2 and p["summary"]["unknown_handle"] == 1 and p["summary"]["error"] == 1
    assert p["unknown_handles"] == [{"handle": "ghost.user", "rows": 1}] and p["errors"][0]["row"] == 5
    assert p["columns"]["gmv"] == "GMV" and "chưa có kết nối API" in p["note"]
    assert not any(k.startswith("_") for k in p)
    assert [x["action"] for x in p["rows"]] == ["create", "create", "unknown_handle"] and p["rows"][0]["campaign_code"] == "C1"
    assert client.get(f"{M}/content", headers=auth).json()["items"] == []                       # nothing written by a preview
    assert client.get(f"{M}/import/history", headers=auth).json() == []


def test_import_commit_upserts_by_external_id_and_never_creates_bookings(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    rows = [HEAD, ["linh.beauty", "7300000000000000001", "2026-11-05", 1000, 50, 5, 2, 3, 450_000],
            ["linh.beauty", "7300000000000000002", "2026-11-06", 2500, 10, 0, 0, 1, 120_000],
            ["nobody", "7300000000000000009", "2026-11-06", 10, 0, 0, 0, 0, 0]]
    c = _upload(client, auth, rows, path="commit")
    assert c.status_code == 200, c.text
    assert c.json()["created"] == 2 and c.json()["updated"] == 0 and c.json()["unknown_handles"] == [{"handle": "nobody", "rows": 1}]
    items = client.get(f"{M}/content", headers=auth).json()
    assert len(items["items"]) == 2 and all(i["status"] == "posted" and i["source"] == "import" and i["booking_id"] == b["id"] for i in items["items"])
    assert items["totals"]["views"] == 3500 and items["totals"]["gmv"] == 570_000
    assert len(client.get(f"{M}/bookings", headers=auth).json()) == 1                           # no booking created for the unknown handle
    assert client.get(f"{M}/kocs", headers=auth).json()["items"][0]["accounts"][0]["last_synced_at"]
    # same file again: idempotent
    again = _upload(client, auth, rows, path="commit").json()
    assert again["created"] == 0 and again["updated"] == 0 and again["summary"]["unchanged"] == 2
    # changed numbers update in place (same ids, no duplicates)
    rows[1][3] = 2000
    upd = _upload(client, auth, rows, path="commit").json()
    assert upd["updated"] == 1 and upd["created"] == 0
    assert len(client.get(f"{M}/content", headers=auth).json()["items"]) == 2
    hist = client.get(f"{M}/import/history", headers=auth).json()
    assert len(hist) == 3 and hist[0]["updated"] == 1


def test_import_never_overwrites_verified_content(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    rows = [HEAD, ["linh.beauty", "77", "2026-11-05", 1000, 0, 0, 0, 3, 450_000]]
    _upload(client, auth, rows, path="commit")
    item = client.get(f"{M}/content", headers=auth).json()["items"][0]
    verify(client, auth, item)
    rows[1][8] = 999_999
    p = _upload(client, auth, rows).json()
    assert p["summary"]["locked"] == 1 and p["rows"][0]["action"] == "locked"
    _upload(client, auth, rows, path="commit")
    assert client.get(f"{M}/content", headers=auth).json()["items"][0]["gmv"] == 450_000


def test_import_unknown_handle_account_created_only_when_confirmed(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    rows = [HEAD, ["ghost.user", "88", "2026-11-05", 10, 0, 0, 0, 0, 0]]
    assert client.get(f"{M}/accounts", headers=auth).json().__len__() == 1
    _upload(client, auth, rows, path="commit")
    assert len(client.get(f"{M}/accounts", headers=auth).json()) == 1                           # not created without confirmation
    bad = _upload(client, auth, rows, path="commit", create_accounts="someone.else")
    assert bad.status_code == 422                                                               # can only confirm handles that the file reports
    ok = _upload(client, auth, rows, path="commit", create_accounts="ghost.user")
    assert ok.status_code == 200 and ok.json()["accounts_created"] == ["ghost.user"]
    accounts = client.get(f"{M}/accounts", headers=auth).json()
    assert {a["handle"] for a in accounts} == {"linh.beauty", "ghost.user"}
    koc2 = next(a for a in accounts if a["handle"] == "ghost.user")
    p = next(p for p in client.get("/api/master/partners", headers=auth, params={"type": "koc"}).json() if p["id"] == koc2["partner_id"])
    assert p["type"] == "koc" and p["code"].startswith("KOC-GHOST")
    assert ok.json()["created"] == 0 and ok.json()["summary"]["no_booking"] == 1                # still no booking: nothing imported silently
    assert client.get(f"{M}/content", headers=auth).json()["items"] == []


def test_import_booking_matching_and_ambiguity(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    camp2 = mk_campaign(client, auth, "C2", start="2026-12-01", end="2026-12-31")
    b2 = mk_booking(client, auth, camp2, koc, account_id=acc["id"])
    rows = [HEAD, ["linh.beauty", "1", "2026-12-05", 10, 0, 0, 0, 0, 0], ["linh.beauty", "2", "2026-11-05", 10, 0, 0, 0, 0, 0],
            ["linh.beauty", "3", "2027-02-01", 10, 0, 0, 0, 0, 0]]
    p = _upload(client, auth, rows).json()
    by = {r["external_id"]: r for r in p["rows"]}
    assert by["1"]["booking_id"] == b2["id"] and by["2"]["booking_id"] == b["id"]                # campaign window decides
    assert by["3"]["action"] == "ambiguous"
    p2 = _upload(client, auth, rows, campaign_id=camp["id"]).json()                              # restricting the campaign resolves it
    assert {r["external_id"]: r["action"] for r in p2["rows"]} == {"1": "create", "2": "create", "3": "create"} and all(r["booking_id"] == b["id"] for r in p2["rows"])
    # a KOC with no live booking is reported, not imported
    k2 = mk_partner(client, auth, "K2")
    client.post(f"{M}/kocs/{k2}/accounts", headers=auth, json={"handle": "mai"})
    p3 = _upload(client, auth, [HEAD, ["mai", "5", "2026-11-05", 1, 0, 0, 0, 0, 0]]).json()
    assert p3["summary"]["no_booking"] == 1


def test_import_csv_aliases_and_bad_files(client, auth):
    koc, acc, camp, b = _import_setup(client, auth)
    csv_text = "handle;url;post date;views;likes;comments;shares;orders;gmv\nlinh.beauty;https://www.tiktok.com/@linh.beauty/video/7311111111111111111;2026-11-07;100;5;1;0;1;99000\n"
    r = client.post(f"{M}/import/commit", headers=auth, files={"file": ("tt.csv", csv_text.encode())})
    assert r.status_code == 200 and r.json()["created"] == 1
    assert client.get(f"{M}/content", headers=auth).json()["items"][0]["external_id"] == "7311111111111111111"
    assert client.post(f"{M}/import/preview", headers=auth, files={"file": ("x.pdf", b"%PDF-1.4")}).status_code == 422
    assert client.post(f"{M}/import/preview", headers=auth, files={"file": ("x.xlsx", b"not a zip")}).status_code == 422
    no_head = _upload(client, auth, [["a", "b"], [1, 2]]).json()
    assert no_head["summary"]["create"] == 0 and "dòng tiêu đề" in no_head["errors"][0]["message"]
    no_id = _upload(client, auth, [["handle", "views"], ["a", 1]]).json()
    assert "ID video" in no_id["errors"][0]["message"]
    assert _upload(client, auth, [HEAD], campaign_id=str(uuid.uuid4())).status_code == 404


# ------------------------------------------------------------------ reports
def _report_data(client, auth):
    a1 = mk_partner(client, auth, "AG1", typ="agency", name="Agency Một")
    k1, k2, k3 = (mk_partner(client, auth, f"K{i}", name=f"KOC {i}") for i in (1, 2, 3))
    camp = mk_campaign(client, auth, "C1", budget=10_000_000)
    b1 = mk_booking(client, auth, camp, k1, fee=2_000_000, pct=10, videos=1, agency_partner_id=a1)
    b2 = mk_booking(client, auth, camp, k2, fee=1_000_000, pct=0, videos=1)
    b3 = mk_booking(client, auth, camp, k3, fee=500_000, pct=0, videos=1)
    verify(client, auth, mk_content(client, auth, b1, ext="a", gmv=6_000_000, orders=20, views=100_000, likes=3000, comments=500, shares=500, day="2026-11-05"))
    mk_content(client, auth, b2, ext="b", gmv=1_000_000, orders=4, views=10_000, likes=100, day="2026-11-08")
    pay(client, auth, b1, 2_000_000, paid="2026-11-10")
    pay(client, auth, b1, 600_000, kind="commission", paid="2026-11-20")
    pay(client, auth, b2, 1_000_000, paid="2026-11-12")
    return dict(a1=a1, k1=k1, k2=k2, k3=k3, camp=camp, b1=b1, b2=b2, b3=b3)


def test_performance_roi_cpo_engagement_hand_computed(client, auth):
    d = _report_data(client, auth)
    perf = client.get(f"{M}/reports/performance", headers=auth, params={"group": "koc"}).json()
    by = {i["name"]: i for i in perf["items"]}
    k1, k2, k3 = by["KOC 1"], by["KOC 2"], by["KOC 3"]
    assert (k1["spend"], k1["gmv"], k1["orders"]) == (2_600_000, 6_000_000, 20)
    assert k1["roi"] == 2.3077 and k1["cpo"] == 130_000 and k1["engagement"] == 0.04                # 6M/2.6M ; 2.6M/20 ; 4000/100000
    assert k2["roi"] == 1.0 and k2["cpo"] == 250_000 and k2["engagement"] == 0.01
    assert k3["spend"] == 0 and k3["roi"] is None and k3["cpo"] is None and k3["engagement"] is None   # no spend / no views: guarded
    assert k1["committed"] == 2_000_000 and k1["total_due"] == 2_600_000 and k1["outstanding"] == 0 and "dữ liệu nhập" in perf["note"]
    ag = {i["name"]: i for i in client.get(f"{M}/reports/performance", headers=auth, params={"group": "agency"}).json()["items"]}
    assert ag["Agency Một"]["roi"] == 2.3077 and ag["Không qua agency"]["spend"] == 1_000_000 and ag["Không qua agency"]["gmv"] == 1_000_000
    cp = client.get(f"{M}/reports/performance", headers=auth, params={"group": "campaign"}).json()["items"][0]
    assert cp["spend"] == 3_600_000 and cp["gmv"] == 7_000_000 and cp["roi"] == 1.9444 and cp["bookings"] == 3
    # the period applies to payments (paid date) and content (post date)
    late = client.get(f"{M}/reports/performance", headers=auth, params={"group": "koc", "date_from": "2026-11-15", "date_to": "2026-11-30"}).json()
    k1l = next(i for i in late["items"] if i["name"] == "KOC 1")
    assert k1l["spend"] == 600_000 and k1l["gmv"] == 0 and k1l["roi"] == 0.0
    assert client.get(f"{M}/reports/performance", headers=auth, params={"group": "oops"}).status_code == 422


def test_overview_kpis_rankings_trend(client, auth):
    _report_data(client, auth)
    o = client.get(f"{M}/reports/overview", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    k = o["kpis"]
    assert (k["active_campaigns"], k["spend"], k["gmv"], k["orders"]) == (1, 3_600_000, 7_000_000, 24)
    assert k["roi"] == 1.9444 and k["cpo"] == 150_000 and k["outstanding_payables"] == 500_000 and k["overdue_payments"] == 0
    assert o["top_koc_roi"][0]["name"] == "KOC 1" and o["worst_koc"][0]["name"] == "KOC 2" and o["top_koc_gmv"][0]["name"] == "KOC 1"
    assert o["campaigns"][0]["name"].startswith("C1")
    assert o["trend"]["granularity"] == "day" and sum(p["gmv"] for p in o["trend"]["points"]) == 7_000_000 and sum(p["spend"] for p in o["trend"]["points"]) == 3_600_000
    assert o["data_basis"]["content_counted"] == 2 and o["data_basis"]["manual"] == 2 and "chưa có kết nối API" in o["data_basis"]["note"]
    empty = client.get(f"{M}/reports/overview", headers=other_tenant(client), params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    assert empty["kpis"]["roi"] is None and empty["kpis"]["spend"] == 0 and empty["top_koc_roi"] == [] and empty["trend"]["points"] == []


def test_budget_report_committed_spent_and_warnings(client, auth, db_session):
    d = _report_data(client, auth)
    small = mk_campaign(client, auth, "C2", budget=1_000_000)
    mk_booking(client, auth, small, d["k3"], fee=1_500_000, pct=0)
    r = client.get(f"{M}/budget", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}).json()
    c1 = next(c for c in r["campaigns"] if c["code"] == "C1")
    c2 = next(c for c in r["campaigns"] if c["code"] == "C2")
    assert (c1["budget"], c1["committed"], c1["spent"], c1["remaining"]) == (10_000_000, 3_500_000, 3_600_000, 6_500_000) and not c1["over_budget"]
    assert c2["committed"] == 1_500_000 and c2["over_committed"] and c2["over_budget"] and c2["remaining"] == -500_000
    assert len(r["warnings"]) == 1 and "C2" in r["warnings"][0]
    nov = r["months"][0]
    assert nov["month"] == "2026-11" and nov["budget"] == 11_000_000 and nov["committed"] == 5_000_000 and nov["spent"] == 3_600_000
    assert r["marketing_cost"]["total"] == 3_600_000 and r["marketing_cost"]["by_kind"]["fee"] == 3_000_000 and r["marketing_cost"]["by_kind"]["commission"] == 600_000
    assert "Tài chính > Chi phí" in r["marketing_cost"]["hint"]
    assert next(a for a in r["by_agency"] if a["name"] == "Agency Một")["spent"] == 2_600_000
    assert next(a for a in r["by_koc"] if a["name"] == "KOC 1")["committed"] == 2_000_000
    spent = client.get(f"{M}/budget", headers=auth, params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert spent["marketing_cost"]["total"] == 0 and spent["months"][0]["spent"] == 0
    with db_session() as db:                                                                     # Marketing never writes into the Finance tables
        from app import models as core
        assert db.query(core.Expense).count() == 0 and db.query(core.CashEntry).count() == 0


def test_agencies_list(client, auth):
    d = _report_data(client, auth)
    ag = client.get(f"{M}/agencies", headers=auth).json()["items"]
    assert len(ag) == 1 and ag[0]["name"] == "Agency Một"
    assert (ag[0]["bookings"], ag[0]["kocs"], ag[0]["committed"], ag[0]["total_due"], ag[0]["paid"], ag[0]["outstanding"], ag[0]["gmv"]) == (1, 1, 2_000_000, 2_600_000, 2_600_000, 0, 6_000_000)
    assert client.get(f"{M}/bookings", headers=auth, params={"agency_id": d["a1"]}).json()[0]["koc_name"] == "KOC 1"
    assert client.get(f"{M}/agencies", headers=other_tenant(client)).json()["items"] == []


# ------------------------------------------------------------------ KPI provider (BI)
def test_kpi_provider_values_and_empty_workspace(client, auth, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    with db_session() as db:
        empty = marketing_kpis.kpis(db, ws, "2026-11-01", "2026-11-30")
        assert {k["key"] for k in empty} >= {"marketing.spend", "marketing.koc_gmv", "marketing.roi", "marketing.outstanding", "marketing.overdue_payments"}
        assert marketing_kpis.alerts(db, ws, "2026-11-01", "2026-11-30") == []
    d = _report_data(client, auth)
    with db_session() as db:
        kp = {k["key"]: k for k in marketing_kpis.kpis(db, ws, "2026-11-01", "2026-11-30")}
        assert kp["marketing.spend"]["value"] == 3_600_000 and kp["marketing.koc_gmv"]["value"] == 7_000_000 and kp["marketing.roi"]["value"] == 1.94
        assert kp["marketing.outstanding"]["value"] == 500_000 and kp["marketing.active_campaigns"]["value"] == 1 and kp["marketing.spend"]["unit"] == "vnd"
        assert all({"key", "label", "value", "unit", "department", "module", "good_direction"} <= set(k) for k in kp.values())
        rows, errors = kpi_registry.collect_kpis(db, ws, "2026-11-01", "2026-11-30")
        assert not [e for e in errors if e["module"] == "marketing"] and any(r["module"] == "marketing" for r in rows)
    # on-time delivery: due dates inside the period; one booking delivered on the due date, the other a day late
    for b in (d["b1"], d["b2"]):
        cur = booking_now(client, auth, b["id"])
        client.put(f"{M}/bookings/{b['id']}", headers=auth, json={"campaign_id": cur["campaign_id"], "koc_partner_id": cur["koc_partner_id"], "fixed_fee": cur["fixed_fee"],
                                                                  "commission_percent": cur["commission_percent"], "deliverables": cur["deliverables"],
                                                                  "booked_at": cur["booked_at"], "due_date": "2026-11-20", "version": cur["version"]})
        cur = booking_now(client, auth, b["id"])
        cur = status(client, auth, "bookings", cur, "in_progress")
        status(client, auth, "bookings", cur, "delivered")
    with db_session() as db:
        db.execute(update(mk.Booking).where(mk.Booking.id == uuid.UUID(d["b1"]["id"])).values(delivered_at=date(2026, 11, 20)))
        db.execute(update(mk.Booking).where(mk.Booking.id == uuid.UUID(d["b2"]["id"])).values(delivered_at=date(2026, 11, 21)))
        db.commit()
        kp = {k["key"]: k for k in marketing_kpis.kpis(db, ws, "2026-11-01", "2026-11-30")}
        assert kp["marketing.on_time_rate"]["value"] == 50.0


def test_alerts_overdue_over_budget_late_and_spend_without_content(client, auth, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    koc, camp, b = setup(client, auth, fee=2_000_000, pct=0, due="2026-11-02")                  # due long ago, never delivered
    small = mk_campaign(client, auth, "C9", budget=100_000)
    mk_booking(client, auth, small, mk_partner(client, auth, "K9"), fee=500_000)
    pay(client, auth, b, 500_000, paid="2026-11-02")                                             # spend, but no content posted
    pay(client, auth, b, 700_000, due="2026-11-03")                                              # overdue
    pay(client, auth, b, 3_000_000, paid="2026-11-04")                                           # over-payment
    with db_session() as db:
        codes = {a["code"]: a for a in marketing_kpis.alerts(db, ws, "2026-11-01", "2026-11-30")}
    assert {"marketing.over_budget", "marketing.overdue_payments", "marketing.booking_late", "marketing.spend_without_content", "marketing.overpaid"} <= set(codes)
    assert codes["marketing.overdue_payments"]["severity"] == "danger" and "C9" in codes["marketing.over_budget"]["message"]
    assert all({"severity", "module", "code", "message"} <= set(a) and a["module"] == "marketing" for a in codes.values())
