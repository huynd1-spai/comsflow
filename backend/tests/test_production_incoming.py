"""Incoming goods (FIFO allocation, unmatched ledger, JSON slips), reports, photos and BI numbers. Synthetic data only."""
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.engines import production_incoming as rules
from app.engines import production_reports as reports
from app.engines.production import vn_today
from app.models_inventory import StockMovement
from app.models_production import JsonSource, Receipt, UnmatchedReceipt
from app.services import kpi_registry
from tests.prd_helpers import into_production

P = "/api/production"
PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-slip-photo"
PNG2 = b"\x89PNG\r\n\x1a\n" + b"another-photo"


def ok(r, status=200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json() if r.content else None


# ---------------------------------------------------------------- allocation rules

def order(oid, time, items, supplier="A", status="Đang sản xuất", **over):
    return {"id": oid, "code": oid, "supplier": supplier, "time": time, "created_at": time, "status": status, "cancelled": False,
            "deleted": False, "version": 1, "items": items, **over}


def item(iid, qty, received=0, size="M", color="Ghi tây (Phối nâu)", vid=1, sku="MIU37"):
    return {"id": iid, "variant_id": vid, "sku": sku, "color": color, "size": size, "qty": qty, "received": received}


def cell(rid, qty, mode="auto", size="M", color="Ghi tây (Phối nâu)", vid=1, **over):
    return {"id": rid, "sku": "MIU37", "color": color, "size": size, "qty": qty, "variant_id": vid, "order_id": None, "mode": mode,
            "excess_order_id": None, **over}


def plan(rows, orders, **form):
    return rules.allocate({"rows": rows, **form}, orders)


def spread(p):
    return [(a["order_id"], a["qty"]) for a in p["allocations"]]


OLD_NEW = [order("NEW", "2026-10-24", [item(2, 200)]), order("OLD", "2026-10-23", [item(1, 150)])]


def test_fifo_by_order_date_fills_the_oldest_first():
    p = plan([cell("r1", 300)], OLD_NEW)
    assert spread(p) == [("OLD", 150), ("NEW", 150)] and p["remaining"] == 0
    assert p["balances"][0]["pending_before"] == 350 and p["balances"][0]["pending_after"] == 50


def test_only_the_outstanding_part_is_allocated_and_bags_share_one_counter():
    orders = [order("OLD", "1", [item(1, 150, received=100)]), order("NEW", "2", [item(2, 200)])]
    p = plan([cell("bag1", 40), cell("bag2", 40)], orders)
    assert spread(p) == [("OLD", 40), ("OLD", 10), ("NEW", 30)]


def test_manual_rows_reserve_capacity_before_automatic_rows():
    p = plan([cell("auto", 200), cell("manual", 100, mode="manual", order_id="OLD")], OLD_NEW)
    assert spread(p) == [("OLD", 100), ("OLD", 50), ("NEW", 150)]


def test_no_cross_colour_or_size_matching_and_unknown_goods_are_kept():
    p = plan([cell("r", 5, color="Đen", vid=None), cell("s", 6, size="L", vid=None)], OLD_NEW)
    assert p["allocations"] == [] and p["remaining"] == 11 and all(u["can_record_unmatched"] for u in p["unallocated"])


def test_surplus_goes_only_to_an_order_the_person_picked():
    p = plan([cell("r", 400)], OLD_NEW)
    assert p["allocated"] == 350 and p["remaining"] == 50 and "vượt tổng còn thiếu" in p["unallocated"][0]["reason"]
    p = plan([cell("r", 400, excess_order_id="NEW")], OLD_NEW)
    assert p["remaining"] == 0 and p["excess"] == 50


def test_deleted_cancelled_excluded_drafts_and_paused_need_a_toggle():
    orders = [order("D", "1", [item(1, 10)], deleted=True), order("C", "2", [item(2, 10)], cancelled=True),
              order("N", "3", [item(3, 10)], status="Nháp"), order("T", "4", [item(4, 10)], status="Tạm dừng")]
    assert plan([cell("r", 15)], orders)["allocated"] == 0
    assert spread(plan([cell("r", 15)], orders, include_drafts=True)) == [("N", 10)]
    assert spread(plan([cell("r", 15)], orders, include_drafts=True, include_paused=True)) == [("N", 10), ("T", 5)]


def test_several_workshops_block_automatic_allocation_until_one_is_chosen():
    orders = [order("A1", "1", [item(1, 10)], supplier="A"), order("B1", "2", [item(2, 10)], supplier="B")]
    p = plan([cell("r", 5)], orders)
    assert p["allocated"] == 0 and p["unallocated"][0]["can_record_unmatched"] is False
    assert spread(plan([cell("r", 5)], orders, supplier="B")) == [("B1", 5)]
    wrong = plan([cell("m", 5, mode="manual", order_id="A1")], orders, supplier="B")
    assert wrong["allocated"] == 0 and wrong["unallocated"][0]["can_record_unmatched"] is False


def test_blank_quantities_and_duplicate_rows_are_rejected():
    for rows in ([cell("r", None)], [cell("r", 1), cell("r", 1)], [cell("r", 0)]):
        with pytest.raises(rules.IncomingError):
            plan(rows, OLD_NEW)


def test_colour_suggestion_never_guesses_across_codes():
    variants = [{"sku": "MIU15", "color": c} for c in ("Đen", "Xám tiêu đậm", "Màu xám nhạt")]
    assert rules.match_color("MIU15", "den", variants, []) == ("Đen", "Khớp danh mục")
    assert rules.match_color("MIU15", "xám tiêu", variants, [])[0] == "Xám tiêu đậm"
    assert rules.match_color("MIU15", "xám", variants, [])[0] == ""  # two candidates
    assert rules.match_color("MIU15", "chưa rõ", variants, [])[0] == ""
    assert rules.match_color("MIU99", "den", variants, [])[0] == ""
    alias = [{"sku": "MIU15", "raw_color": "xam dam", "color": "Xám tiêu đậm"}]
    assert rules.match_color("MIU15", "Xám đậm", variants, alias) == ("Xám tiêu đậm", "Quy ước đã lưu")


def slip(**over):
    base = {"schema": "comsflow.production.import.v1", "import_mode": "WAREHOUSE_RECEIPT",
            "document": {"document_id": "Synthetic-001", "document_type": "WAREHOUSE_RECEIPT", "receipt_date": vn_today().isoformat(),
                         "supplier": "Xưởng thử", "checker": "Người kiểm"},
            "items": [{"sku": "miu37", "color": "Đen", "size": "M", "quantity": 12, "source_row": 1, "bag_no": "1"},
                      {"sku": "MIU37", "color": "Đen", "size": "M", "quantity": 3, "source_row": 1, "bag_no": "1"},
                      {"sku": "MIU37", "color": "Đen", "size": "L", "quantity": 0, "source_row": 1, "bag_no": "1"},
                      {"sku": "LA01", "color": "Be", "size": "S", "quantity": 4, "source_row": 2, "needs_review": True}], "notes": []}
    return {**base, **over}


def test_json_slip_is_strict():
    parsed = rules.parse_receipt_json("```json\n" + json.dumps(slip()) + "\n```")
    assert parsed["total"] == 19 and parsed["ignored_zero"] == 1 and parsed["lines"][0]["quantities"]["M"] == 15
    bad_item = {"sku": "A", "color": "B", "size": "XXL", "quantity": 1, "source_row": 3}
    for broken in (slip(import_mode="PRODUCTION_ORDER"), slip(extra=1), slip(items=[bad_item]), slip(items=[{**bad_item, "size": "M", "quantity": "1"}]),
                   slip(items=[{**bad_item, "size": "M", "quantity": 0}])):
        with pytest.raises(rules.IncomingError):
            rules.parse_receipt_json(json.dumps(broken))
    with pytest.raises(rules.IncomingError):
        rules.parse_receipt_json("{not json")
    assert rules.document_key(" ｓynthetic-001 ") == "SYNTHETIC-001"


# ---------------------------------------------------------------- reports (pure)

def rorder(oid, items, **over):
    return {"id": oid, "code": oid, "supplier": "A", "date": "2026-10-01", "delivery": None, "status": "Đang sản xuất",
            "cancelled": False, "deleted": False, "items": items, **over}


def rline(sku, qty, received=0, size="S", color="Đen"):
    return {"sku": sku, "color": color, "size": size, "qty": qty, "received": received}


def test_share_in_order_keeps_the_whole_order_as_denominator():
    orders = [rorder("O1", [rline("A", 100), rline("B", 300)], delivery="2026-10-05")]
    full = reports.production_report(orders, {}, "2026-10-06")
    assert [(p["sku"], p["share"], p["sources"][0]["share_in_order"]) for p in full["products"]] == [("B", 75, 75), ("A", 25, 25)]
    only = reports.production_report(orders, {"sku": "A"}, "2026-10-06")["products"][0]
    assert (only["share"], only["sources"][0]["share_in_order"], only["overdue_orders"]) == (100, 25, 1)


def test_pending_matrix_sums_orders_and_excludes_drafts():
    orders = [rorder("O1", [rline("MIU66", 100, 30), rline("MIU66", 80, 20, "M"), rline("MIU66", 50, 10, "L")]),
              rorder("O2", [rline("MIU66", 20, 5)]), rorder("O3", [rline("MIU66", 999)], status="Nháp"),
              rorder("O4", [rline("MIU66", 999)], deleted=True)]
    res = reports.pending_production(orders, {"query": "miu66 den"}, "2026-10-06")
    row = res["rows"][0]
    assert row["quantities"] == {"S": 85, "M": 60, "L": 40, "XL": 0} and row["pending"] == 185 and len(row["sources"]) == 2
    assert reports.pending_production(orders, {"include_drafts": True}, "2026-10-06")["total"] == 1184
    many = [rorder("M", [rline(f"C{i:02d}", i) for i in range(1, 12)])]
    slices = reports.pending_production(many, {}, "2026-10-06")["slices"]
    assert len(slices) == 9 and slices[-1]["other"] and sum(s["pending"] for s in slices) == 66


# ---------------------------------------------------------------- API

@pytest.fixture()
def shop(client, auth):
    ok(client.post(f"{P}/catalogue", headers=auth,
                   json={"mode": "new", "product_code": "MIU37", "colors": ["Ghi tây (Phối nâu)", "Đen (phối hồng)"], "sizes": ["M", "L"]}), 201)
    skus = {(v["color"], v["size"]): v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}
    sku = skus[("Ghi tây (Phối nâu)", "M")]

    def make(qty, when, supplier="Xưởng A", variant=None):
        draft_order = ok(client.post(f"{P}/orders", headers=auth, json={
            "supplier": supplier, "requested_by": "Lan", "status": "Nháp", "ordered_at": f"{when}T08:00:00+07:00",
            "lines": [{"variant_id": (variant or sku)["id"], "qty": qty}]}), 201)
        return into_production(client, auth, draft_order)

    def row(qty, **over):
        return {"id": uuid.uuid4().hex, "sku": "MIU37", "color": sku["color"], "size": "M", "qty": qty, "bag": "1",
                "variant_id": sku["id"], "order_id": None, "remember": False, "mode": "auto", "excess_order_id": None, **over}

    def form(rows, **over):
        return {"date": vn_today().isoformat(), "note": "", "supplier": "", "include_drafts": False, "include_paused": False,
                "rows": rows, **over}

    def draft(headers=auth, files=None):
        return ok(client.post(f"{P}/incoming", headers=headers, files=files), 201)

    def allocate(d, f, headers=auth, status=200):
        return ok(client.post(f"{P}/incoming/{d['id']}/allocate", headers=headers, json={"version": d["version"], "form": f}), status)

    def confirm(d, f, pl=None, headers=auth, status=200, **over):
        body = {"version": d["version"], "form": f, "checked": True, "orders": pl["orders"] if pl else [],
                **({"preview_id": pl["id"]} if pl else {}), **over}
        return ok(client.post(f"{P}/incoming/{d['id']}/confirm", headers=headers, json=body), status)

    get = lambda oid: ok(client.get(f"{P}/orders/{oid}", headers=auth))  # noqa: E731
    return type("Shop", (), {"sku": sku, "skus": skus, "make": staticmethod(make), "row": staticmethod(row), "form": staticmethod(form),
                             "draft": staticmethod(draft), "allocate": staticmethod(allocate), "confirm": staticmethod(confirm),
                             "get": staticmethod(get)})


def test_confirm_books_one_receipt_per_order_atomically_and_replays(client, auth, make_user, shop, db_session):
    keeper = make_user("w@x.vn", "warehouse")
    old, new = shop.make(150, "2026-10-23"), shop.make(200, "2026-10-24")
    d = shop.draft(keeper)
    f = shop.form([shop.row(300)])
    shop.confirm(d, f, headers=keeper, status=409)  # automatic rows cannot be booked without a server preview
    pl = shop.allocate(d, f, headers=keeper)
    assert [(a["code"], a["qty"]) for a in pl["allocations"]] == [(old["code"], 150), (new["code"], 150)]
    assert shop.get(old["id"])["totals"]["received"] == 0  # a preview books nothing
    result = shop.confirm(d, f, pl, headers=keeper)
    assert (result["matched_received"], result["unmatched_received"], len(result["receipts"])) == (300, 0, 2)
    assert shop.confirm(d, f, pl, headers=keeper) == result
    shop.confirm(d, shop.form([shop.row(1)]), pl, headers=keeper, status=409)
    assert shop.get(old["id"])["totals"]["received"] == 150 and shop.get(new["id"])["totals"]["pending"] == 50
    assert shop.get(new["id"])["receipts"][0]["draft_id"] == d["id"]
    with db_session() as s:
        assert len(s.scalars(select(Receipt)).all()) == 2 and s.scalars(select(StockMovement)).all() == []


def test_stale_preview_new_order_and_expiry_write_nothing(client, auth, shop, db_session):
    old = shop.make(150, "2026-10-23")
    d, f = shop.draft(), shop.form([shop.row(100)])
    pl = shop.allocate(d, f)
    ok(client.post(f"{P}/orders/{old['id']}/receipts", headers={**auth, "Idempotency-Key": "direct-receipt-1"},
                   json={"version": old["version"], "date": vn_today().isoformat(), "lines": [{"line_id": old["lines"][0]["id"], "qty": 100}]}), 201)
    shop.confirm(d, f, pl, status=409)
    pl = shop.allocate(d, f, status=200)
    shop.make(10, "2026-10-20")  # a new matching order appears after the preview
    shop.confirm(d, f, pl, status=409, accept_unmatched=True)
    pl = shop.allocate(d, f)
    with db_session() as s:
        s.execute(text("UPDATE prd_previews SET created_at = now() - interval '16 minutes' WHERE kind = 'incoming-allocation'"))
        s.commit()
    shop.confirm(d, f, pl, status=409)
    with db_session() as s:
        assert len(s.scalars(select(Receipt)).all()) == 1
    shop.allocate(d, shop.form([shop.row(1)]), status=200)
    shop.confirm(d, f, pl, status=409)  # the preview is tied to the exact table content


def test_unmatched_goods_need_consent_and_a_workshop_and_stay_separate(client, auth, shop, db_session):
    o = shop.make(150, "2026-10-23")
    d = shop.draft()
    f = shop.form([shop.row(204), shop.row(7, color="Màu lô cũ", variant_id=None, size="XL", mode="unmatched")])
    pl = shop.allocate(d, f)
    assert (pl["allocated"], pl["remaining"]) == (150, 61)
    shop.confirm(d, f, pl, status=409)
    shop.confirm(d, f, pl, accept_unmatched=True, status=422)  # workshop name required
    f = {**f, "supplier": "Xưởng A"}
    pl = shop.allocate(d, f)
    result = shop.confirm(d, f, pl, accept_unmatched=True)
    assert (result["received"], result["matched_received"], result["unmatched_received"]) == (211, 150, 61)
    assert shop.get(o["id"])["totals"]["received"] == 150
    assert not [v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"] if v["color"] == "Màu lô cũ"]  # no fake SKU
    with db_session() as s:
        assert len(s.scalars(select(UnmatchedReceipt)).all()) == 2
    for statement in ("DELETE FROM prd_unmatched_receipts", "UPDATE prd_unmatched_receipts SET qty = 1"):
        with db_session() as s, pytest.raises(DBAPIError):
            s.execute(text(statement))
    rep = ok(client.get(f"{P}/incoming-report", headers=auth))
    assert (rep["totals"]["received"], rep["totals"]["matched"], rep["totals"]["unmatched"], rep["totals"]["pending"]) == (211, 150, 61, 0)
    assert ok(client.get(f"{P}/incoming-report", headers=auth, params={"classification": "unmatched"}))["totals"]["received"] == 61
    csv = client.get(f"{P}/export/receiving", headers=auth).text
    assert "Chưa đối chiếu lệnh" in csv and "Màu lô cũ" in csv


def test_pure_unmatched_slip_and_void_removes_a_receipt_from_the_report(client, auth, shop):
    d = shop.draft()
    f = shop.form([shop.row(9, mode="unmatched")], supplier="Xưởng cũ chưa có trong danh sách")
    assert shop.confirm(d, f, shop.allocate(d, f), accept_unmatched=True)["received"] == 9
    o = shop.make(10, "2026-10-01")
    d2, f2 = shop.draft(), shop.form([shop.row(4, mode="manual", order_id=o["id"])])
    res = shop.confirm(d2, f2, orders=[{"id": o["id"], "version": o["version"]}])  # a fully manual slip needs no preview
    assert ok(client.get(f"{P}/incoming-report", headers=auth))["totals"]["received"] == 13
    rid = res["receipts"][0]["receipt_id"]
    ok(client.post(f"{P}/receipts/{rid}/void", headers=auth, json={"reason": "đếm nhầm"}))
    assert ok(client.get(f"{P}/incoming-report", headers=auth))["totals"]["received"] == 9


def test_remembered_colour_is_never_silently_replaced(client, auth, shop):
    a = shop.make(50, "2026-10-01")
    b = shop.make(50, "2026-10-02", variant=shop.skus[("Đen (phối hồng)", "M")])
    d = shop.draft()
    f = shop.form([shop.row(1, mode="manual", order_id=a["id"], color="ghi", remember=True)])
    shop.confirm(d, f, orders=[{"id": a["id"], "version": a["version"]}])
    assert ok(client.get(f"{P}/color-aliases", headers=auth)) == [{"sku": "MIU37", "raw_color": "ghi", "color": "Ghi tây (Phối nâu)"}]
    d = shop.draft()
    f = shop.form([shop.row(1, mode="manual", order_id=b["id"], color="ghi", remember=True,
                            variant_id=shop.skus[("Đen (phối hồng)", "M")]["id"])])
    shop.confirm(d, f, orders=[{"id": b["id"], "version": b["version"]}], status=409)
    assert shop.get(b["id"])["totals"]["received"] == 0  # the whole slip rolled back


def test_slip_access_photos_and_duplicate_photo_block(client, auth, make_user, shop, db_session):
    keeper, other = make_user("w1@x.vn", "warehouse"), make_user("w2@x.vn", "warehouse")
    manager, accountant = make_user("m@x.vn", "manager"), make_user("a@x.vn", "accountant")
    ok(client.post(f"{P}/incoming", headers=accountant), 403)
    ok(client.post(f"{P}/incoming", headers=keeper, files=[("images", ("a.svg", b"<svg/>", "image/svg+xml"))]), 422)
    d = shop.draft(keeper, files=[("images", ("phieu.png", PNG, "image/png"))])
    assert len(d["images"]) == 1
    ok(client.get(f"{P}/incoming/{d['id']}", headers=other), 404)
    ok(client.get(f"{P}/incoming/{d['id']}", headers=manager), 404)
    ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))
    image_url = f"{P}/images/{d['images'][0]['id']}/data"
    ok(client.get(image_url, headers=accountant), 404)  # a draft slip is private
    assert client.get(image_url, headers=keeper).content == PNG
    f = shop.form([shop.row(5, mode="unmatched")], supplier="Xưởng A")
    shop.confirm(d, f, shop.allocate(d, f, headers=keeper), headers=keeper, accept_unmatched=True)
    assert client.get(image_url, headers=accountant).content == PNG
    ok(client.post(f"{P}/incoming", headers=other, files=[("images", ("copy.png", PNG, "image/png"))]), 409)
    meta = {"kind": "draft", "target_id": d["id"], "inspection_date": "2026-10-20", "category": "Phiếu giao hàng", "note": "bao 1"}
    ok(client.post(f"{P}/images", headers=other, data=meta, files=[("images", ("b.png", PNG2, "image/png"))]), 403)
    assert ok(client.post(f"{P}/images", headers=keeper, data=meta, files=[("images", ("b.png", PNG2, "image/png"))]), 201)["added"] == 1
    assert ok(client.post(f"{P}/images", headers=keeper, data=meta, files=[("images", ("b.png", PNG2, "image/png"))]), 201)["added"] == 0
    arch = ok(client.get(f"{P}/images", headers=accountant, params={"q": "miu37"}))
    assert arch["total"] == 2 and arch["slips"] == 1
    added = next(x for x in arch["images"] if x["name"] == "b.png")
    assert (added["inspection_date"], added["category"], added["version"]) == ("2026-10-20", "Phiếu giao hàng", 1)
    url = f"{P}/images/{added['id']}"
    change = {"version": 1, "inspection_date": "2026-10-21", "category": "Khác", "note": ""}
    assert ok(client.put(url, headers=keeper, json=change))["version"] == 2
    ok(client.put(url, headers=keeper, json=change), 409)
    with db_session() as s, pytest.raises(DBAPIError):
        s.execute(text("DELETE FROM prd_images"))


def test_json_slip_creates_a_reviewed_draft_once(client, auth, make_user, shop, db_session):
    keeper, manager_view = make_user("w@x.vn", "warehouse"), make_user("a@x.vn", "accountant")
    ok(client.post(f"{P}/incoming-json/preview", headers=manager_view, json={"text": json.dumps(slip())}), 403)
    document = slip(items=[
        {"sku": "MIU37", "color": "Ghi tây (Phối nâu)", "size": "M", "quantity": 12, "source_row": 1, "bag_no": "7"},
        {"sku": "LA01", "color": "Be", "size": "S", "quantity": 4, "source_row": 2, "needs_review": True}])
    pv = ok(client.post(f"{P}/incoming-json/preview", headers=keeper, json={"text": json.dumps(document)}))
    first, second = pv["lines"]
    assert first["match_source"] == "Khớp danh mục" and not second["known_sku"]
    mappings = [{"key": first["key"], "sku": "MIU37", "color": first["suggested_color"], "keep_unmatched": False, "reviewed": False},
                {"key": second["key"], "sku": "LA01", "color": "Be", "keep_unmatched": True, "reviewed": False}]
    body = {"date": vn_today().isoformat(), "supplier": "Xưởng A", "note": "", "metadata_reviewed": True, "mappings": mappings}
    url = f"{P}/incoming-json/{pv['id']}/create"
    ok(client.post(url, headers=keeper, json=body), 422)  # the flagged line is not reviewed
    ok(client.post(url, headers=keeper, json={**body, "metadata_reviewed": False}), 422)
    ok(client.post(url, headers=keeper, json={**body, "mappings": mappings[:1]}), 422)
    mappings[1]["reviewed"] = True
    created = ok(client.post(url, headers=keeper, json=body), 201)
    assert ok(client.post(url, headers=keeper, json=body), 201)["id"] == created["id"]
    d = ok(client.get(f"{P}/incoming/{created['id']}", headers=keeper))
    assert d["state"] == "draft" and len(d["form"]["rows"]) == 8 and sum(r["qty"] for r in d["form"]["rows"]) == 16
    assert {r["mode"] for r in d["form"]["rows"]} == {"auto", "unmatched"} and d["json_source"]["original_total"] == 16
    assert ok(client.get(f"{P}/incoming-json/{created['id']}/source", headers=keeper))["document"]["document_id"] == "Synthetic-001"
    assert ok(client.get(f"{P}/orders", headers=auth)) == []  # nothing ordered or received yet
    again = ok(client.post(f"{P}/incoming-json/preview", headers=auth,
                           json={"text": json.dumps({**document, "document": {**document["document"], "document_id": " synthetic-001 "}})}))
    ok(client.post(f"{P}/incoming-json/{again['id']}/create", headers=auth, json=body), 409)  # same document id for anyone
    with db_session() as s:
        assert len(s.scalars(select(JsonSource)).all()) == 1
    # the draft then goes through the ordinary allocation and confirmation
    shop.make(10, "2026-10-01")
    form = {**d["form"]}
    pl = shop.allocate(d, form, headers=keeper)
    assert (pl["allocated"], pl["remaining"]) == (10, 6)
    assert shop.confirm(d, form, pl, headers=keeper, accept_unmatched=True)["received"] == 16


def test_product_profiles_photos_and_goods_type_do_not_rewrite_orders(client, auth, make_user, shop):
    o = shop.make(5, "2026-10-01")
    keeper = make_user("w@x.vn", "warehouse")
    post = lambda headers=auth, status=200, files=None, **data: ok(client.post(f"{P}/profiles", headers=headers, files=files,  # noqa: E731
                                                                               data={"product_code": "MIU37", "version": 0, **data}), status)
    post(keeper, 403)
    post(files={"image": ("x.gif", b"GIF89a", "image/gif")}, status=422)
    assert post(goods_type="Trơn", set_goods_type="true", files={"image": ("chung.png", PNG, "image/png")})["version"] == 1
    post(status=409)
    post(color="Đen (phối hồng)", files={"image": ("den.png", PNG2, "image/png")})
    post(color="Tím", status=422)
    table = {(v["color"], v["size"]): v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}
    assert table[("Đen (phối hồng)", "M")]["photo_source"] == "color" and table[("Ghi tây (Phối nâu)", "M")]["photo_source"] == "common"
    assert table[("Đen (phối hồng)", "M")]["goods_type"] == "Trơn"
    assert shop.get(o["id"])["lines"][0]["goods_type"] is None  # the saved order is unchanged
    url = "/api" + table[("Đen (phối hồng)", "M")]["photo_url"]
    assert client.get(url, headers=auth).content == PNG2 and client.get(url).status_code == 401
    prof = ok(client.get(f"{P}/profiles", headers=auth))[0]
    assert prof["goods_type"] == "Trơn" and len(prof["colors"]) == 2


def test_dashboard_reports_and_bi_numbers(client, auth, shop, db_session):
    ws = uuid.UUID(auth["X-Workspace-Id"])
    today = vn_today()
    with db_session() as s:  # empty data never breaks the provider
        rows, errors = kpi_registry.collect_kpis(s, ws, today.isoformat(), today.isoformat())
        assert not [e for e in errors if e["module"] == "production"]
    ok(client.put(f"{P}/variants/{shop.sku['id']}", headers=auth,
                  json={"version": 1, "health": "Tăng trưởng", "day1": 10, "day2": 10, "stock": 5}))
    o = into_production(client, auth, ok(client.post(f"{P}/orders", headers=auth, json={
        "supplier": "Xưởng A", "requested_by": "Lan", "status": "Nháp", "delivery": (today - timedelta(days=9)).isoformat(),
        "lines": [{"variant_id": shop.sku["id"], "qty": 100}]}), 201))
    ok(client.post(f"{P}/orders/{o['id']}/receipts", headers={**auth, "Idempotency-Key": "receipt-bi-0001"},
                   json={"version": o["version"], "date": today.isoformat(), "lines": [{"line_id": o["lines"][0]["id"], "qty": 30}]}), 201)
    dash = {x["key"]: x for x in ok(client.get(f"{P}/dashboard", headers=auth))["metrics"]}
    assert [dash[k]["value"] for k in ("ordered", "received_new", "pending_delivery", "pending_qc", "quality_short")] == [100, 30, 70, 30, 100]
    assert dash["accepted"]["value"] is None and dash["otd_qty"]["value"] is None  # not inspected, no delivery batches: no made-up zero
    items = ok(client.get(f"{P}/forecast", headers=auth))["items"]
    assert sum(x["forecast"]["need"] for x in items) == 45
    empty = ok(client.get(f"{P}/dashboard", headers=auth, params={"supplier": "Không có"}))
    assert next(x for x in empty["metrics"] if x["key"] == "ordered")["value"] == 0
    assert ok(client.get(f"{P}/reports/share", headers=auth))["totals"]["pending"] == 70
    assert ok(client.get(f"{P}/reports/pending", headers=auth, params={"query": "ghi tay"}))["total"] == 70
    ok(client.get(f"{P}/reports/pending", headers=auth, params={"date_from": "2026-12-02", "date_to": "2026-12-01"}), 422)
    assert len(ok(client.get(f"{P}/receipts", headers=auth))) == 1
    assert ok(client.get(f"{P}/activity", headers=auth))[0]["action"] == "receipt"
    with db_session() as s:
        kpis, errors = kpi_registry.collect_kpis(s, ws, today.isoformat(), today.isoformat())
        alerts, alert_errors = kpi_registry.collect_alerts(s, ws, today.isoformat(), today.isoformat())
    assert not [e for e in errors + alert_errors if e["module"] == "production"]
    values = {k["key"]: k["value"] for k in kpis if k["module"] == "production"}
    assert values == {"production.quality_short_units": 100, "production.pending_qc_units": 30, "production.open_defect_units": 0,
                      "production.critical_skus": 1, "production.suggested_units": 45, "production.pending_units": 70,
                      "production.overdue_orders": 1, "production.units_received": 30, "production.unmatched_units": 0}
    codes = {a["code"]: a["severity"] for a in alerts if a["module"] == "production"}
    assert codes == {"production.critical_skus": "danger", "production.overdue_orders": "danger"}


def test_optional_prices_stay_out_of_finance(client, auth, shop, db_session):
    o = ok(client.post(f"{P}/orders", headers=auth, json={"supplier": "Xưởng A", "requested_by": "Lan",
                                                          "lines": [{"variant_id": shop.sku["id"], "qty": 10, "unit_cost": 30000}]}), 201)
    ok(client.post(f"{P}/orders/{o['id']}/receipts", headers={**auth, "Idempotency-Key": "receipt-cost-01"},
                   json={"version": 1, "date": vn_today().isoformat(), "lines": [{"line_id": o["lines"][0]["id"], "qty": 10}]}), 201)
    res = ok(client.get(f"{P}/cost-suggestions", headers=auth))
    assert res["items"][0]["avg_cost"] == 30000
    with db_session() as s:
        assert s.execute(text("SELECT count(*) FROM unit_costs")).scalar() == 0
