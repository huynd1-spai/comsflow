"""API tests (real PostgreSQL) of the reference flow: KOC profiles and de-duplication, KOC Excel import, bulk edit, affiliate
Creator List batches, matching and groups, booking fields, history, cost reports, XLSX exports, tasks, roles and tenants.
All files are synthetic."""
import io
import uuid
from datetime import date

from openpyxl import Workbook, load_workbook

from app.engines import marketing_affiliate as aff
from app.engines import marketing_koc as koc_eng
from app.services import marketing_kpis
from tests.test_marketing import M, mk_partner, other_tenant

SHOP = "Shop Kiểm Thử"


# ------------------------------------------------------------------ helpers
def mk_koc(client, h, username="koc.one", name=None, code=201, **kw):
    r = client.post(f"{M}/koc-profiles", headers=h, json={"name": name or f"KOC {username}", "username": username, **kw})
    assert r.status_code == code, r.text
    return r.json()


def put_koc(client, h, k, code=200, **changes):
    keys = ("name", "username", "source_type", "agency_partner_id", "owner_name", "crm_status", "followers", "phone", "email", "city",
            "contact_name", "tiktok_url", "notes", *koc_eng.CHANNEL_NUMBERS, "channel_metrics_as_of", "channel_metrics_source_url", "version")
    body = {**{x: k[x] for x in keys if x in k}, "crm_status": k["crm_status"] or "Mới", **changes}
    r = client.put(f"{M}/koc-profiles/{k['id']}", headers=h, json=body)
    assert r.status_code == code, r.text
    return r.json()


def mk_agency(client, h, code="AG1", name="Agency Một"):
    return mk_partner(client, h, code, "agency", name=name)


def mk_book(client, h, k, fee=1_000_000, **kw):
    r = client.post(f"{M}/bookings", headers=h, json={"koc_partner_id": k["id"], "fixed_fee": fee, "status": "confirmed",
                                                       "booked_at": "2026-11-01", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def mk_sample(client, h, k, code=201, **kw):
    body = {"koc_partner_id": k["id"], "created_date": "2026-11-05", "items": [{"product_code": "MIU88", "qty": 2, "unit_cost": 40_000}], **kw}
    r = client.post(f"{M}/samples", headers=h, json=body)
    assert r.status_code == code, r.text
    return r.json()


def workbook_bytes(rows, title="Sheet 1"):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def creator_file(creators):
    """[(username, gmv, orders)] -> Creator List XLSX with the 22 headers and the description row; LIVE = 60%, video = the rest."""
    headers = [label for _, label, _ in aff.COLUMNS]
    rows = [headers, ["Chú thích"] + ["Mô tả chỉ số từ nền tảng"] * 21]
    for username, gmv, orders in creators:
        values = {"username": username, "gmv": f"{gmv:,}₫".replace(",", "."), "orders": orders, "live_gmv": gmv * 6 // 10,
                  "video_gmv": gmv - gmv * 6 // 10, "units": orders, "commission": gmv // 10, "ctr": "2.5%"}
        rows.append([values.get(k, 0) for k in aff.KEYS])
    return workbook_bytes(rows)


def affiliate(client, h, data, action="commit", start="2026-11-01", end="2026-11-30", shop=SHOP, name="Creator_List.xlsx", code=200, **form):
    r = client.post(f"{M}/affiliate/{action}", headers=h, data={"shop_name": shop, "start_date": start, "end_date": end, **form},
                    files={"file": (name, data)})
    assert r.status_code == code, r.text
    return r.json()


def overview(client, h, **params):
    r = client.get(f"{M}/affiliate/overview", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def groups_of(data):
    return {g["group"]: g for g in data["groups"]}


# ------------------------------------------------------------------ KOC profile
def test_profile_create_update_channel_metrics_and_version(client, auth):
    k = mk_koc(client, auth, "@Linh.Test", name="Linh", followers=12000, city="Hà Nội", owner_name="An", phone="0900000000")
    assert k["username"] == "linh.test" and k["crm_status"] == "Mới" and k["source_type"] == "ORGANIC" and k["version"] == 1
    assert all(k[x] is None for x in koc_eng.CHANNEL_NUMBERS) and k["channel_period"] is None          # not entered is not zero
    partner = client.get("/api/master/partners", headers=auth, params={"type": "koc"}).json()[0]
    assert partner["name"] == "Linh" and partner["extra"]["tiktok_handle"] == "linh.test" and partner["phone"] == "0900000000"
    put_koc(client, auth, k, code=422, channel_gmv_30d=5_000_000)                                      # needs the as-of date
    k2 = put_koc(client, auth, k, channel_gmv_30d=200_000_000, channel_orders_30d=0, channel_metrics_as_of="2026-11-30",
                 channel_metrics_source_url="https://example.com/proof", crm_status="Đang hợp tác")
    assert k2["channel_gmv_30d"] == 200_000_000 and k2["channel_orders_30d"] == 0 and k2["channel_live_gmv_30d"] is None
    assert k2["channel_period"] == {"from": "2026-11-01", "to": "2026-11-30"} and k2["version"] == 2
    stale = put_koc(client, auth, k, code=409, city="Huế")
    assert stale["detail"]["current"]["version"] == 2
    put_koc(client, auth, k2, code=422, channel_metrics_source_url="http://example.com/proof")
    put_koc(client, auth, k2, code=422, email="sai-email")
    put_koc(client, auth, k2, code=422, tiktok_url="https://www.tiktok.com/@nguoi.khac")


def test_agency_consistency_on_single_writes(client, auth):
    ag = mk_agency(client, auth)
    mk_koc(client, auth, "a.one", source_type="AGENCY", code=422)                          # the reference forgot this on single edits
    mk_koc(client, auth, "a.one", source_type="SHOP", agency_partner_id=ag, code=422)
    k = mk_koc(client, auth, "a.one", source_type="AGENCY", agency_partner_id=ag)
    assert k["agency_name"] == "Agency Một"
    put_koc(client, auth, k, code=422, source_type="SHOP")
    assert put_koc(client, auth, k, source_type="SHOP", agency_partner_id=None)["agency_partner_id"] is None
    mk_koc(client, auth, "a.two", source_type="AGENCY", agency_partner_id=str(uuid.uuid4()), code=422)


def test_username_is_unique_across_profiles_aliases_and_master_data(client, auth):
    k1 = mk_koc(client, auth, "first.account")
    k2 = mk_koc(client, auth, "second.account")
    mk_koc(client, auth, "https://tiktok.com/@FIRST.account", code=409)
    assert client.post(f"{M}/kocs/{k1['id']}/accounts", headers=auth, json={"handle": "alias.one"}).status_code == 201
    assert client.post(f"{M}/kocs/{k2['id']}/accounts", headers=auth, json={"handle": "alias.one"}).status_code == 409
    assert client.post(f"{M}/kocs/{k2['id']}/accounts", headers=auth, json={"handle": "first.account"}).status_code == 409
    mk_koc(client, auth, "alias.one", code=409)
    put_koc(client, auth, k2, code=409, username="alias.one")
    # a handle that only exists in Master Data also blocks a duplicate
    mk_partner(client, auth, "M1", extra={"tiktok_handle": "@From.Master"})
    mk_koc(client, auth, "from.master", code=409)
    mk_koc(client, auth, "has space", code=422)


def test_changing_the_main_username_keeps_history_as_alias(client, auth):
    k = mk_koc(client, auth, "old.name")
    renamed = put_koc(client, auth, k, username="new.name")                                # nothing refers to it: renamed in place
    assert [a["handle"] for a in renamed["accounts"]] == ["new.name"]
    affiliate(client, auth, creator_file([("new.name", 1000, 1)]))
    again = put_koc(client, auth, renamed, username="newest.name")                          # an affiliate row refers to it: keep as alias
    assert again["username"] == "newest.name" and sorted(a["handle"] for a in again["accounts"]) == ["new.name", "newest.name"]
    primary = next(a for a in again["accounts"] if a["handle"] == "newest.name")
    assert client.delete(f"{M}/accounts/{primary['id']}", headers=auth).status_code == 409


# ------------------------------------------------------------------ list, bulk edit, history
def test_hub_list_filters_search_and_paging(client, auth):
    ag = mk_agency(client, auth)
    mk_koc(client, auth, "an.shop", name="Ánh Dương", source_type="SHOP", owner_name="Lan")
    mk_koc(client, auth, "binh.ag", name="Bình Minh", source_type="AGENCY", agency_partner_id=ag, crm_status="Tạm dừng")
    mk_koc(client, auth, "chi.org", name="Chi")
    get = lambda **p: client.get(f"{M}/koc-hub", headers=auth, params={"sort": "name", **p}).json()  # noqa: E731
    all_ = get()
    assert all_["counts"] == {"ALL": 3, "SHOP": 1, "AGENCY": 1, "ORGANIC": 1} and [i["name"] for i in all_["items"]] == ["Ánh Dương", "Bình Minh", "Chi"]
    assert [i["username"] for i in get(q="anh duong")["items"]] == ["an.shop"]                 # accent-less
    assert [i["username"] for i in get(q="@binh")["items"]] == ["binh.ag"] and get(q="agency mot")["matching"] == 1
    assert get(source="AGENCY")["matching"] == 1 and get(agency="__none__")["matching"] == 2 and get(owner="__none__")["matching"] == 2
    assert get(crm_status="Tạm dừng")["items"][0]["username"] == "binh.ag" and get(gmv="positive")["matching"] == 0
    page = get(page=2, page_size=2)
    assert page["pages"] == 2 and len(page["items"]) == 1 and len(page["selection"]) == 3
    assert client.get(f"{M}/koc-hub", headers=auth, params={"sort": "x"}).status_code == 422
    r = client.get(f"{M}/koc-hub/export", headers=auth, params={"source": "SHOP"})
    sheet = load_workbook(io.BytesIO(r.content))["KOC"]
    assert sheet.max_row == 2 and sheet["C2"].value == "an.shop" and sheet["L2"].value in (None, "")


def test_bulk_edit_is_all_or_nothing_and_audited(client, auth):
    ag = mk_agency(client, auth)
    a, b = mk_koc(client, auth, "bulk.a", source_type="AGENCY", agency_partner_id=ag, city="Huế"), mk_koc(client, auth, "bulk.b")
    legacy = mk_partner(client, auth, "OLD1", name="Chưa có hồ sơ")                          # Master Data KOC without profile: version 0
    targets = [{"id": a["id"], "version": 1}, {"id": b["id"], "version": 1}, {"id": legacy, "version": 0}]
    bulk = lambda t, patch, h=auth: client.post(f"{M}/koc-hub/bulk", headers=h, json={"targets": t, "patch": patch})  # noqa: E731
    r = bulk(targets, {"source_type": "AGENCY"})
    assert r.status_code == 422 and len(r.json()["detail"]["errors"]) == 2                     # b and legacy have no agency
    assert client.get(f"{M}/koc-profiles/{b['id']}", headers=auth).json()["version"] == 1       # nothing changed
    assert bulk(targets, {"channel_gmv_30d": 1}).status_code == 422 and bulk(targets, {}).status_code == 422
    assert bulk([targets[0], targets[0]], {"owner_name": "X"}).status_code == 422
    assert bulk([{"id": a["id"], "version": 9}], {"owner_name": "X"}).status_code == 409
    assert bulk(targets, {"agency_partner_id": str(uuid.uuid4())}).status_code == 422
    ok = bulk(targets, {"source_type": "SHOP", "owner_name": "  Hiếu ", "crm_status": "Đang liên hệ"})
    assert ok.status_code == 200 and ok.json()["updated"] == 3
    after = client.get(f"{M}/koc-profiles/{a['id']}", headers=auth).json()
    assert (after["source_type"], after["agency_partner_id"], after["owner_name"], after["city"]) == ("SHOP", None, "Hiếu", "Huế")
    log = client.get(f"{M}/koc-profiles/{a['id']}/360", headers=auth).json()["history"]
    assert log[0]["action"] == "marketing.koc.bulk_update" and log[0]["data"]["changes"]["source_type"] == ["AGENCY", "SHOP"] and log[0]["actor"] == "Owner"
    assert log[-1]["action"] == "marketing.koc.create"


# ------------------------------------------------------------------ Excel import
def import_rows(*rows):
    headers = [label for _, label in koc_eng.IMPORT_COLUMNS]
    out = [headers]
    for r in rows:
        out.append([r.get(key, "") for key, _ in koc_eng.IMPORT_COLUMNS])
    return workbook_bytes(out, title=koc_eng.IMPORT_SHEET)


def koc_upload(client, h, data, action, name="koc.xlsx"):
    return client.post(f"{M}/koc-hub/import/{action}", headers=h, files={"file": (name, data)})


def test_template_has_the_20_headers(client, auth):
    r = client.get(f"{M}/koc-hub/template", headers=auth)
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["NHAP_KOC", "HUONG_DAN", "VI_DU"]
    assert [c.value for c in wb["NHAP_KOC"][1]] == [label for _, label in koc_eng.IMPORT_COLUMNS]
    assert wb["VI_DU"]["B2"].value == "@vidu.koc" and wb["NHAP_KOC"]["H2"].number_format == "@"
    # the downloaded empty template is readable and reports that it has no rows
    assert koc_upload(client, auth, r.content, "preview").status_code == 422


def test_koc_import_preview_commit_skip_and_errors(client, auth):
    mk_agency(client, auth)
    mk_koc(client, auth, "da.co")
    good = {"name": "Mới Một", "username": "@Moi.Mot", "source_type": "shop booking", "followers": "12.000", "phone": "0900000001"}
    agency = {"name": "Mới Hai", "username": "moi.hai", "source_type": "AGENCY", "agency": "agency mot", "channel_gmv_30d": 150_000_000,
              "channel_metrics_as_of": "05/11/2026", "channel_metrics_source_url": "https://example.com/p"}
    bad = import_rows(good, agency, {"name": "Lỗi", "username": "loi.koc", "channel_gmv_30d": "100"},
                      {"name": "Lỗi hai", "username": "loi.hai", "source_type": "AGENCY", "agency": "Không có"},
                      {"name": "", "username": "co space"}, {"name": "Lỗi link", "username": "loi.link", "channel_metrics_source_url": "http://x.vn"})
    r = koc_upload(client, auth, bad, "preview")
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["total"], p["ready"], p["error"], p["can_commit"]) == (6, 2, 4, False)
    assert "ngày chốt" in p["items"][2]["reason"] and "Không tìm thấy Agency" in p["items"][3]["reason"] and "https://" in p["items"][5]["reason"]
    assert koc_upload(client, auth, bad, "commit").status_code == 422
    assert client.get(f"{M}/koc-hub", headers=auth).json()["total"] == 1                     # one error blocks everything
    data = import_rows(good, agency, {"name": "Trùng trong file", "username": "moi.mot"}, {"name": "Đã có", "username": "DA.CO"})
    p = koc_upload(client, auth, data, "preview").json()
    assert (p["ready"], p["skip"], p["error"], p["can_commit"]) == (2, 2, 0, True)
    assert client.get(f"{M}/koc-hub", headers=auth).json()["total"] == 1                     # preview writes nothing
    done = koc_upload(client, auth, data, "commit").json()
    assert done["created"] == 2 and done["skipped"] == 2
    items = {i["username"]: i for i in client.get(f"{M}/koc-hub", headers=auth).json()["items"]}
    assert items["moi.mot"]["source_type"] == "SHOP" and items["moi.mot"]["followers"] == 12000 and items["moi.mot"]["phone"] == "0900000001"
    two = items["moi.hai"]
    assert (two["source_type"], two["agency_name"], two["channel_gmv_30d"], two["channel_metrics_as_of"]) == ("AGENCY", "Agency Một", 150_000_000, "2026-11-05")
    again = koc_upload(client, auth, data, "commit").json()
    assert again["created"] == 0 and again["skipped"] == 4                                    # re-sending never overwrites


def test_koc_import_limits_and_bad_files(client, auth):
    too_many = import_rows(*[{"name": f"K{i}", "username": f"k.{i:04d}"} for i in range(501)])
    assert koc_upload(client, auth, too_many, "preview").status_code == 422
    assert koc_upload(client, auth, b"x", "preview", "a.pdf").status_code == 422
    assert koc_upload(client, auth, workbook_bytes([["Tên", "User"], ["a", "b"]]), "preview").status_code == 422
    csv = ",".join(f'"{label}"' for _, label in koc_eng.IMPORT_COLUMNS[:2]) + "\nCSV KOC,csv.koc\n"
    assert koc_upload(client, auth, csv.encode("utf-8-sig"), "commit", "a.csv").json()["created"] == 1


# ------------------------------------------------------------------ affiliate batches
def test_affiliate_preview_commit_duplicate_supersede_overlap_rollback(client, auth):
    data = creator_file([("creator.a", 200_000, 2), ("creator.b", 100_000, 1)])
    pre = affiliate(client, auth, data, "preview", name="Creator_20261101-20261130.xlsx")
    assert pre["totals"]["gmv"] == 300_000 and pre["totals"]["orders"] == 3 and pre["description_rows"] == 1 and pre["can_commit"]
    assert pre["suggested_period"] == {"start": "2026-11-01", "end": "2026-11-30"} and pre["unmatched"] == 2
    assert client.get(f"{M}/affiliate/batches", headers=auth).json() == []                    # preview writes nothing
    first = affiliate(client, auth, data)["batch"]
    assert first["status"] == "active" and first["gmv"] == 300_000 and first["row_count"] == 2
    dup = affiliate(client, auth, data)
    assert dup["duplicate"] and dup["batch"]["id"] == first["id"]
    assert overview(client, auth)["affiliate"]["gmv"] == 300_000
    newer = affiliate(client, auth, creator_file([("creator.a", 300_000, 3), ("creator.b", 100_000, 1)]))
    assert newer["superseded"] == first["id"] and overview(client, auth)["affiliate"]["gmv"] == 400_000     # replaced, never added
    other = affiliate(client, auth, creator_file([("creator.a", 50_000, 1)]), start="2026-11-15", end="2026-12-15")
    assert [o["id"] for o in other["overlaps"]] == [newer["batch"]["id"]] and other["superseded"] is None
    o = overview(client, auth)
    assert o["batch"]["id"] == other["batch"]["id"] and o["affiliate"]["gmv"] == 50_000 and len(o["quality"]["overlaps"]) == 1
    # loading an OLDER period later does not become the default report
    old = affiliate(client, auth, creator_file([("creator.a", 999_000, 1)]), start="2026-09-01", end="2026-09-30")
    assert overview(client, auth)["batch"]["id"] == other["batch"]["id"]
    assert overview(client, auth, batch_id=old["batch"]["id"])["affiliate"]["gmv"] == 999_000
    back = client.post(f"{M}/affiliate/batches/{newer['batch']['id']}/rollback", headers=auth)
    assert back.status_code == 200 and back.json()["restored"] == first["id"]
    assert overview(client, auth, batch_id=first["id"])["affiliate"]["gmv"] == 300_000
    assert client.post(f"{M}/affiliate/batches/{newer['batch']['id']}/rollback", headers=auth).status_code == 409
    assert client.get(f"{M}/affiliate/overview", headers=auth, params={"batch_id": newer["batch"]["id"]}).status_code == 409
    assert len(client.get(f"{M}/affiliate/batches", headers=auth).json()) == 4                  # history is kept
    export = load_workbook(io.BytesIO(client.get(f"{M}/affiliate/batches/{first['id']}/export", headers=auth).content))["GMV Affiliate"]
    assert export.max_row == 3 and export["A2"].value == "creator.a" and export["B2"].value == 200_000


def test_rolling_back_a_middle_version_keeps_the_restore_chain(client, auth):
    ids = [affiliate(client, auth, creator_file([("x.y", n, 1)]))["batch"]["id"] for n in (1000, 2000, 3000)]
    assert client.post(f"{M}/affiliate/batches/{ids[1]}/rollback", headers=auth).json()["restored"] is None
    assert client.post(f"{M}/affiliate/batches/{ids[2]}/rollback", headers=auth).json()["restored"] == ids[0]


def test_affiliate_validation_and_no_koc_is_created(client, auth):
    good = creator_file([("nobody.here", 5000, 1)])
    for kw in ({"shop": ""}, {"start": ""}, {"start": "2026-12-01", "end": "2026-11-01"}):
        affiliate(client, auth, good, code=422, **kw)
    err = affiliate(client, auth, creator_file([("a.a", 1, 1), ("a.a", 2, 1)]), code=422)
    assert "nhiều lần" in err["detail"]["errors"][0]
    affiliate(client, auth, workbook_bytes([["Cột lạ"], ["x"]]), code=422)
    affiliate(client, auth, good, mapping="not json", code=422)
    affiliate(client, auth, good)
    assert client.get(f"{M}/koc-hub", headers=auth).json()["total"] == 0                        # a report never creates a KOC


def test_matching_groups_three_modes_and_manual_decisions(client, auth):
    ag = mk_agency(client, auth)
    shop = mk_koc(client, auth, "shop.main", source_type="SHOP")
    assert client.post(f"{M}/kocs/{shop['id']}/accounts", headers=auth, json={"handle": "shop.second"}).status_code == 201
    agent = mk_koc(client, auth, "ag.koc", source_type="AGENCY", agency_partner_id=ag)
    both = mk_koc(client, auth, "both.koc", source_type="SHOP")
    mk_book(client, auth, shop, fee=1_000_000, start_date="2026-11-01", end_date="2026-11-30", attribution_approved=True)
    mk_book(client, auth, agent, fee=2_000_000, agency_partner_id=ag, booking_type="AGENCY", agency_fee=500_000, start_date="2026-11-10", end_date="2026-11-20")
    mk_book(client, auth, both, fee=100_000)
    cancelled = mk_book(client, auth, shop, fee=7_000_000, agency_partner_id=ag, booking_type="AGENCY")
    client.post(f"{M}/bookings/{cancelled['id']}/status", headers=auth, json={"status": "cancelled", "version": cancelled["version"]})
    mk_book(client, auth, both, fee=200_000, agency_partner_id=ag, booking_type="AGENCY")
    affiliate(client, auth, creator_file([("shop.main", 12_000_000, 10), ("shop.second", 3_000_000, 2), ("ag.koc", 5_000_000, 5),
                                          ("both.koc", 1_000_000, 1), ("stranger", 4_000_000, 4), ("other.guy", 500_000, 1)]))
    o = overview(client, auth)
    g = groups_of(o)
    assert (g["SHOP"]["gmv"], g["AGENCY"]["gmv"], g["UNALLOCATED"]["gmv"], g["ORGANIC"]["gmv"]) == (15_000_000, 5_000_000, 1_000_000, 4_500_000)
    assert sum(x["gmv"] for x in g.values()) == o["batch"]["gmv"] == 25_500_000 and sum(x["orders"] for x in g.values()) == 23
    assert o["affiliate"]["matched_kocs"] == 3 and o["quality"]["unmatched"] == 2
    top = o["top"][0]
    assert top["name"] == "KOC shop.main" and top["gmv"] == 15_000_000 and sorted(top["usernames"]) == ["shop.main", "shop.second"]
    current = groups_of(overview(client, auth, mode="current"))
    assert current["SHOP"]["gmv"] == 16_000_000 and current["UNALLOCATED"]["gmv"] == 0
    attributed = groups_of(overview(client, auth, mode="attribution"))
    assert attributed["SHOP"]["gmv"] == 15_000_000 and attributed["AGENCY"]["gmv"] == 0 and attributed["UNALLOCATED"]["gmv"] == 6_000_000
    # manual matching
    todo = client.get(f"{M}/affiliate/unmatched", headers=auth).json()
    assert [i["username_norm"] for i in todo["items"]] == ["stranger", "other.guy"] and todo["total"] == 2
    assert client.get(f"{M}/affiliate/unmatched", headers=auth, params={"q": "other"}).json()["total"] == 1
    decide = lambda **b: client.post(f"{M}/affiliate/decisions", headers=auth, json=b)  # noqa: E731
    d1 = decide(username="@Stranger", koc_id=shop["id"], note="đã xác minh")
    assert d1.status_code == 200 and decide(username="other.guy", koc_id=None).status_code == 200      # explicitly not ours
    assert decide(username="x", koc_id=ag).status_code == 422
    assert client.get(f"{M}/affiliate/unmatched", headers=auth).json()["total"] == 0
    assert groups_of(overview(client, auth))["SHOP"]["gmv"] == 19_000_000
    # "not our KOC" also overrides an automatic match
    assert decide(username="ag.koc", koc_id=None).status_code == 200
    assert groups_of(overview(client, auth))["AGENCY"]["gmv"] == 0
    rows = {d["username"]: d for d in client.get(f"{M}/affiliate/decisions", headers=auth).json()}
    assert client.delete(f"{M}/affiliate/decisions/{rows['ag.koc']['id']}", headers=auth).status_code == 204
    assert groups_of(overview(client, auth))["AGENCY"]["gmv"] == 5_000_000
    # the KOC 360 shows the affiliate figure and keeps it apart from the manual channel figure
    p = client.get(f"{M}/koc-profiles/{shop['id']}/360", headers=auth).json()
    assert p["cards"]["affiliate_gmv"] == 19_000_000 and p["cards"]["channel_gmv_30d"] is None
    assert p["affiliate"]["metric"]["group"] == "SHOP" and any(h["action"] == "marketing.match.decide" for h in p["history"])
    hub = client.get(f"{M}/koc-hub", headers=auth).json()
    assert hub["items"][0]["username"] == "shop.main" and hub["items"][0]["affiliate_gmv"] == 19_000_000
    assert client.get(f"{M}/koc-hub", headers=auth, params={"gmv": "positive"}).json()["matching"] == 3


# ------------------------------------------------------------------ recorded cost, comparison, reports
def cost_setup(client, auth):
    ag = mk_agency(client, auth)
    s = mk_koc(client, auth, "cost.shop", source_type="SHOP", city="Hà Nội", owner_name="Lan")
    a = mk_koc(client, auth, "cost.agency", source_type="AGENCY", agency_partner_id=ag)
    b1 = mk_book(client, auth, s, fee=1_000_000, owner_name="Lan", start_date="2026-11-01", end_date="2026-11-30")
    b2 = mk_book(client, auth, a, fee=2_000_000, agency_partner_id=ag, agency_fee=300_000, start_date="2026-11-01", end_date="2026-11-30")
    mk_sample(client, auth, s, booking_id=b1["id"], ship_cost=25_000, packing_cost=3_000, other_cost=2_000)          # 80.000 + 30.000
    mk_sample(client, auth, a, booking_id=b2["id"], created_date="2026-11-07", items=[{"product_code": "MIU1", "qty": 1, "unit_cost": 100_000}],
              ship_cost=20_000)                                                                                      # 120.000
    gone = mk_sample(client, auth, s, ship_cost=999_000)
    client.post(f"{M}/samples/{gone['id']}/status", headers=auth, json={"status": "Đã hủy", "version": gone["version"]})
    return ag, s, a, b1, b2


def test_recorded_cost_is_headline_and_paid_is_shown_beside(client, auth, db_session):
    ag, s, a, b1, b2 = cost_setup(client, auth)
    client.post(f"{M}/payments", headers=auth, json={"booking_id": b1["id"], "amount": 400_000, "kind": "fee", "paid_date": "2026-11-10"})
    rep = client.get(f"{M}/sample-report", headers=auth).json()
    k = rep["kpis"]
    assert k["total"] == 80_000 + 30_000 + 100_000 + 20_000 + 3_000_000 + 300_000 == 3_530_000 and k["paid"] == 400_000
    assert (k["orders"], k["units"], rep["excluded_cancelled"], rep["fee_mode"]) == (2, 3, 1, "all-bookings")
    assert rep["cities"][0] == {"name": "Chưa có tỉnh/thành", "count": 1} or rep["cities"][0]["name"] == "Hà Nội"
    only_shop = client.get(f"{M}/sample-report", headers=auth, params={"source": "SHOP"}).json()
    assert only_shop["kpis"]["total"] == 1_110_000 and only_shop["unlinked_fee"] == 2_300_000
    assert client.get(f"{M}/sample-report", headers=auth, params={"preset": "CUSTOM", "date_from": "2026-11-07", "date_to": "2026-11-07"}).json()["kpis"]["total"] == 2_420_000
    assert client.get(f"{M}/sample-report", headers=auth, params={"preset": "NOPE"}).status_code == 422
    assert client.get(f"{M}/sample-report", headers=auth, params={"date_field": "x"}).status_code == 422
    for kind, sheets in (("budget", ["Tổng hợp", "Theo KOC", "Theo SKU", "Chi tiết đơn"]), ("samples", ["Tổng hợp KOC", "Chi tiết đơn mẫu", "Tỷ trọng SKU"])):
        r = client.get(f"{M}/sample-report/export", headers=auth, params={"kind": kind})
        assert load_workbook(io.BytesIO(r.content)).sheetnames == sheets
    affiliate(client, auth, creator_file([("cost.shop", 11_100_000, 5), ("cost.agency", 4_840_000, 3), ("outsider", 60_000, 1)]))
    cmp_ = client.get(f"{M}/affiliate/comparison", headers=auth).json()
    g = groups_of(cmp_)
    assert (g["SHOP"]["cost"], g["SHOP"]["gmv"], g["SHOP"]["gmv_per_cost"], g["SHOP"]["cost_per_1000_gmv"], g["SHOP"]["paid"]) == (1_110_000, 11_100_000, 10.0, 100, 400_000)
    assert (g["AGENCY"]["cost"], g["AGENCY"]["booking_fees"], g["AGENCY"]["agency_fees"], g["AGENCY"]["sample_cost"], g["AGENCY"]["gmv_per_cost"]) == (2_420_000, 2_000_000, 300_000, 100_000, 2.0)
    assert g["ORGANIC"]["cost"] == 0 and g["ORGANIC"]["gmv"] == 60_000 and g["ORGANIC"]["gmv_per_cost"] is None
    assert load_workbook(io.BytesIO(client.get(f"{M}/affiliate/comparison/export", headers=auth).content)).sheetnames == ["Shop vs Agency", "Thông tin"]
    cards = client.get(f"{M}/koc-profiles/{s['id']}/360", headers=auth).json()["cards"]
    assert (cards["sample_orders"], cards["units"], cards["coop_cost"], cards["paid"]) == (1, 2, 1_110_000, 400_000)   # cancelled excluded
    staff = {o["owner"]: o for o in client.get(f"{M}/staff", headers=auth).json()["items"]}
    assert staff["Lan"]["cost"] == 1_000_000 and staff["Chưa phân công"]["agency"] == 1 and staff["Chưa phân công"]["cost"] == 2_300_000
    agencies = client.get(f"{M}/agencies", headers=auth).json()["items"][0]
    assert (agencies["booking_fee"], agencies["agency_fee"], agencies["sample_cost"], agencies["recorded_cost"], agencies["member_kocs"]) == (2_000_000, 300_000, 120_000, 2_420_000, 1)
    booking = client.get(f"{M}/bookings/{b2['id']}", headers=auth).json()["booking"]
    assert booking["recorded_cost"] == 2_420_000 and booking["money"]["total_due"] == 2_000_000     # agency fee is not owed to the KOC
    with db_session() as db:
        kp = {x["key"]: x for x in marketing_kpis.kpis(db, uuid.UUID(auth["X-Workspace-Id"]), "2026-11-01", "2026-11-30")}
    assert kp["marketing.coop_cost"]["value"] == 3_530_000 and kp["marketing.spend"]["value"] == 400_000
    assert kp["marketing.affiliate_gmv"]["value"] == 16_000_000 and len(kp) == 8


def test_agency_profile_fields(client, auth):
    ag = mk_agency(client, auth)
    body = {"contact_name": "Chị Mai", "owner_name": "Lan", "coop_status": "Đàm phán", "reference_fee": 2_500_000, "contract": "HĐ 12", "version": 0}
    assert client.put(f"{M}/agencies/{ag}/profile", headers=auth, json=body).json()["profile_version"] == 1
    assert client.put(f"{M}/agencies/{ag}/profile", headers=auth, json=body).status_code == 409
    assert client.put(f"{M}/agencies/{ag}/profile", headers=auth, json={**body, "coop_status": "x", "version": 1}).status_code == 422
    row = client.get(f"{M}/agencies", headers=auth).json()["items"][0]
    assert row["coop_status"] == "Đàm phán" and row["reference_fee"] == 2_500_000 and row["recorded_cost"] == 0


def test_bookings_without_campaign_never_expose_the_placeholder(client, auth):
    k = mk_koc(client, auth, "nocamp.koc")
    b = mk_book(client, auth, k, fee=500_000)
    client.post(f"{M}/payments", headers=auth, json={"booking_id": b["id"], "amount": 500_000, "kind": "fee", "paid_date": "2026-11-02"})
    client.post(f"{M}/content", headers=auth, json={"booking_id": b["id"], "type": "video", "external_id": "1", "post_date": "2026-11-03", "views": 5, "status": "posted"})
    mk_sample(client, auth, k, booking_id=b["id"])
    window = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
    seen = [client.get(M + url, headers=auth, params=p).text for url, p in (
        ("/bookings", {}), (f"/bookings/{b['id']}", {}), ("/payments", {}), ("/content", {}), ("/samples", {}), ("/reconcile", {}),
        ("/reconcile/export", {}), ("/campaigns", {}), ("/budget", window), ("/reports/overview", window),
        ("/reports/performance", {"group": "campaign"}), (f"/koc-profiles/{k['id']}/360", {}))]
    assert not any("~NONE" in text for text in seen)
    assert client.get(f"{M}/reports/overview", headers=auth, params=window).json()["campaigns"][0]["name"] == "Không thuộc chiến dịch"
    assert client.get(f"{M}/reports/overview", headers=auth, params=window).json()["kpis"]["active_campaigns"] == 0
    hidden = client.get(f"{M}/budget", headers=auth, params=window).json()
    assert hidden["campaigns"] == [] and hidden["warnings"] == []


# ------------------------------------------------------------------ content tasks
def test_tasks_need_no_booking_and_compute_overdue(client, auth):
    k, other = mk_koc(client, auth, "task.koc"), mk_koc(client, auth, "task.other")
    post = lambda **b: client.post(f"{M}/tasks", headers=auth, json=b)  # noqa: E731
    assert post(type="followup").status_code == 422                                              # neither title nor KOC
    assert post(type="x", title="a").status_code == 422 and post(title="a", status="Xong").status_code == 422
    assert post(title="a", url="javascript:alert(1)").status_code == 422
    t = post(type="followup", koc_partner_id=k["id"], title="Hỏi lịch quay", deadline="2020-01-01", owner_name="Lan")
    assert t.status_code == 201 and t.json()["overdue"] is True and t.json()["booking_id"] is None
    b = mk_book(client, auth, other)
    assert post(title="sai", koc_partner_id=k["id"], booking_id=b["id"]).status_code == 422
    assert post(title="theo booking", booking_id=b["id"]).json()["koc_partner_id"] == other["id"]
    task = t.json()
    done = client.put(f"{M}/tasks/{task['id']}", headers=auth, json={**task, "status": "Hoàn thành", "version": task["version"]})
    assert done.status_code == 200 and done.json()["overdue"] is False
    assert client.put(f"{M}/tasks/{task['id']}", headers=auth, json={**task, "version": 1}).status_code == 409
    listed = client.get(f"{M}/tasks", headers=auth, params={"koc_id": k["id"]}).json()
    assert listed["total"] == 1 and listed["owners"] == ["Lan"]
    assert client.delete(f"{M}/tasks/{task['id']}", headers=auth).status_code == 204
    assert client.get(f"{M}/tasks", headers=auth, params={"koc_id": k["id"]}).json()["total"] == 0
    assert any(h["action"] == "marketing.task.archive" for h in client.get(f"{M}/koc-profiles/{k['id']}/360", headers=auth).json()["history"])


# ------------------------------------------------------------------ roles & tenants
def test_reference_endpoints_role_matrix(client, auth, make_user):
    acct, wh = make_user("a2@example.com", "accountant"), make_user("w2@example.com", "warehouse")
    k = mk_koc(client, auth, "role.koc")
    reads = ("/koc-hub", "/koc-hub/export", "/koc-hub/template", f"/koc-profiles/{k['id']}/360", "/affiliate/overview", "/affiliate/comparison",
             "/affiliate/batches", "/affiliate/unmatched", "/affiliate/decisions", "/samples", "/sample-report", "/staff", "/tasks", "/products")
    for url in reads:
        assert client.get(M + url, headers=acct).status_code == 200, url
        assert client.get(M + url, headers=wh).status_code == 403, url
    zero = str(uuid.uuid4())
    writes = [("post", "/koc-profiles", {"name": "a", "username": "ab"}), ("put", f"/koc-profiles/{k['id']}", {"name": "a", "username": "ab"}),
              ("post", "/koc-hub/bulk", {"targets": [], "patch": {}}), ("post", "/affiliate/decisions", {"username": "ab"}),
              ("post", f"/affiliate/batches/{zero}/rollback", None), ("delete", f"/affiliate/decisions/{zero}", None),
              ("post", "/samples", {"koc_partner_id": k["id"]}), ("post", "/samples/adopt-legacy", None), ("delete", f"/samples/{zero}", None),
              ("post", "/tasks", {"title": "a"}), ("delete", f"/tasks/{zero}", None),
              ("post", "/products/bulk-upsert", {"product_code": "AB", "name": "ab", "variants": []}),
              ("put", f"/agencies/{zero}/profile", {})]
    for method, url, body in writes:
        r = client.request(method.upper(), M + url, headers=acct, json=body)
        assert r.status_code == 403, (url, r.text)
    for url in ("/koc-hub/import/preview", "/koc-hub/import/commit", "/affiliate/preview", "/affiliate/commit"):
        assert client.post(M + url, headers=acct, files={"file": ("a.xlsx", b"x")}).status_code == 403, url


def test_reference_data_is_tenant_isolated(client, auth):
    k = mk_koc(client, auth, "tenant.koc")
    s = mk_sample(client, auth, k)
    batch = affiliate(client, auth, creator_file([("tenant.koc", 1000, 1)]))["batch"]
    task = client.post(f"{M}/tasks", headers=auth, json={"title": "bí mật", "koc_partner_id": k["id"]}).json()
    decision = client.post(f"{M}/affiliate/decisions", headers=auth, json={"username": "abc", "koc_id": k["id"]}).json()
    o = other_tenant(client)
    assert client.get(f"{M}/koc-hub", headers=o).json()["total"] == 0 and client.get(f"{M}/samples", headers=o).json()["items"] == []
    assert client.get(f"{M}/affiliate/batches", headers=o).json() == [] and client.get(f"{M}/affiliate/decisions", headers=o).json() == []
    assert client.get(f"{M}/tasks", headers=o).json()["items"] == [] and client.get(f"{M}/staff", headers=o).json()["items"] == []
    for url in (f"/koc-profiles/{k['id']}", f"/koc-profiles/{k['id']}/360", f"/samples/{s['id']}", f"/affiliate/batches/{batch['id']}/export"):
        assert client.get(M + url, headers=o).status_code == 404, url
    assert client.get(f"{M}/affiliate/overview", headers=o, params={"batch_id": batch["id"]}).status_code == 404
    assert client.post(f"{M}/affiliate/batches/{batch['id']}/rollback", headers=o).status_code == 404
    assert client.delete(f"{M}/affiliate/decisions/{decision['id']}", headers=o).status_code == 404
    assert client.delete(f"{M}/samples/{s['id']}", headers=o).status_code == 404 and client.delete(f"{M}/tasks/{task['id']}", headers=o).status_code == 404
    assert client.post(f"{M}/samples", headers=o, json={"koc_partner_id": k["id"], "items": [{"product_code": "A", "qty": 1}]}).status_code == 422
    assert client.post(f"{M}/affiliate/decisions", headers=o, json={"username": "abc", "koc_id": k["id"]}).status_code == 422
    assert client.post(f"{M}/koc-hub/bulk", headers=o, json={"targets": [{"id": k["id"], "version": 1}], "patch": {"owner_name": "x"}}).status_code == 409
    assert client.post(f"{M}/tasks", headers=o, json={"title": "x", "koc_partner_id": k["id"]}).status_code == 422
    # the same username is free in another workspace
    mk_koc(client, o, "tenant.koc")


def test_partner_used_by_reference_records_cannot_be_deleted(client, auth):
    ag = mk_agency(client, auth)
    mk_koc(client, auth, "member.koc", source_type="AGENCY", agency_partner_id=ag)
    r = client.delete(f"/api/master/partners/{ag}", headers=auth)
    assert r.status_code == 409 and "hồ sơ KOC thuộc agency" in r.json()["detail"]
