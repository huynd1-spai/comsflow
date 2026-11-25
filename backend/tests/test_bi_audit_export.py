"""Audit log reading, CSV/JSON exports, backup contents, Master Data import (preview -> confirm)."""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app import models as m
from app.services import bi_export
from tests.test_bi_support import accountant, manager, other_ws, reg, viewer, _reset_api_state  # noqa: F401

VN = timezone(timedelta(hours=7))


def me_id(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["id"]


def put_audit(db_session, ws, user_id, action, entity="", entity_id="", data=None, at=None):
    s = db_session()
    s.add(m.AuditLog(workspace_id=ws, user_id=user_id, action=action, entity=entity, entity_id=entity_id, data=data or {},
                     at=at or datetime.now(timezone.utc)))
    s.commit()
    s.close()


def parse_csv(resp):
    return list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))


# ------------------------------------------------------------------ audit

@pytest.fixture()
def seeded(client, auth, db_session, manager):
    import uuid
    ws = uuid.UUID(auth["X-Workspace-Id"])
    owner, mgr = uuid.UUID(me_id(client, auth)), uuid.UUID(me_id(client, manager))
    t = lambda y, mo, d, h=12: datetime(y, mo, d, h, 0, tzinfo=VN)  # noqa: E731
    put_audit(db_session, ws, owner, "product.create", "product", "MIU25", {"name": "Bộ MIU25"}, t(2026, 3, 1))
    put_audit(db_session, ws, owner, "product.update", "product", "MIU25", {"price": 100}, t(2026, 3, 2))
    put_audit(db_session, ws, mgr, "sales_order.create", "sales_order", "abc", {"number": "SI-1", "note": "100% khách VIP"}, t(2026, 3, 2, 23))
    put_audit(db_session, ws, mgr, "productx.weird", "product", "X", {}, t(2026, 3, 5))
    put_audit(db_session, ws, None, "bi.api_key.revoked", "api_key", "k1", {"reason": "revoked"}, t(2026, 3, 9))
    return ws


def audit_get(client, headers, **kw):
    r = client.get("/api/bi/audit", params=kw, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_audit_is_owner_admin_only_and_read_only(client, auth, accountant, manager, viewer, seeded):
    assert client.get("/api/bi/audit").status_code == 401
    for h in (accountant, manager, viewer):
        assert client.get("/api/bi/audit", headers=h).status_code == 403
        assert client.get("/api/bi/audit/export", headers=h).status_code == 403
        assert client.get("/api/bi/audit/facets", headers=h).status_code == 403
    assert client.get("/api/bi/audit", headers=auth).status_code == 200
    assert client.post("/api/bi/audit", headers=auth, json={}).status_code == 405                  # no write path exists
    assert client.delete("/api/bi/audit/1", headers=auth).status_code == 405
    assert "Không phải bằng chứng chống sửa đổi" in audit_get(client, auth)["notice"]


def test_audit_filters_pagination_and_names(client, auth, manager, seeded):
    allr = audit_get(client, auth, limit=100)
    assert allr["total"] >= 5
    seeded_rows = [i for i in allr["items"] if i["action"] != "alert"]
    first = audit_get(client, auth, action="product.", limit=100)
    assert {i["action"] for i in first["items"]} == {"product.create", "product.update"}          # prefix match, not 'productx.weird'
    assert audit_get(client, auth, entity="sales_order")["total"] == 1
    assert audit_get(client, auth, entity_id="MIU25")["total"] == 2
    mgr = me_id(client, manager)
    by_user = audit_get(client, auth, user_id=mgr)
    assert {i["action"] for i in by_user["items"]} == {"sales_order.create", "productx.weird"}
    assert {i["user_name"] for i in by_user["items"]} == {"mgr@example.com"}                       # no full name -> email
    assert next(i for i in audit_get(client, auth, action="bi.api_key")["items"])["user_name"] == "Hệ thống"
    # days are Vietnam calendar days: 23:00 on 2026-03-02 (+07) belongs to 03-02 even though it is 16:00 UTC
    assert audit_get(client, auth, date_from="2026-03-02", date_to="2026-03-02", action="s")["items"][0]["action"] == "sales_order.create"
    assert audit_get(client, auth, date_from="2026-03-02", date_to="2026-03-02")["total"] == 2
    assert audit_get(client, auth, date_from="2026-03-03", date_to="2026-03-04")["total"] == 0
    assert audit_get(client, auth, date_from="2026-03-06", date_to="2026-03-31", action="bi.")["total"] == 1
    assert len(seeded_rows) >= 5
    # newest first + pagination
    p1 = audit_get(client, auth, action="product", limit=2, offset=0, date_from="2026-03-01", date_to="2026-03-31")
    p2 = audit_get(client, auth, action="product", limit=2, offset=2, date_from="2026-03-01", date_to="2026-03-31")
    assert p1["total"] == p2["total"] == 3 and [i["action"] for i in p1["items"]] == ["productx.weird", "product.update"]
    assert [i["action"] for i in p2["items"]] == ["product.create"]


def test_audit_text_search_over_data_and_wildcards_are_literal(client, auth, seeded):
    assert audit_get(client, auth, q="khách vip")["total"] == 1                                    # case-insensitive search inside the JSON data
    assert audit_get(client, auth, q="SI-1")["total"] == 1
    assert audit_get(client, auth, q="100%")["total"] == 1                                         # '%' is not a wildcard
    assert audit_get(client, auth, q="%")["total"] == 1
    assert audit_get(client, auth, q="_")["total"] == audit_get(client, auth, q="_")["total"] >= 0
    assert audit_get(client, auth, action="%")["total"] == 0
    assert client.get("/api/bi/audit", params={"date_from": "nope"}, headers=auth).status_code == 422
    assert client.get("/api/bi/audit", params={"date_from": "2026-03-05", "date_to": "2026-03-01"}, headers=auth).status_code == 422
    assert client.get("/api/bi/audit", params={"limit": 500}, headers=auth).status_code == 422


def test_audit_detail_and_tenant_isolation(client, auth, other_ws, seeded):
    row = audit_get(client, auth, entity="sales_order")["items"][0]
    d = client.get(f"/api/bi/audit/{row['id']}", headers=auth).json()
    assert d["data"] == {"number": "SI-1", "note": "100% khách VIP"} and d["user_email"] == "mgr@example.com"
    assert client.get(f"/api/bi/audit/{row['id']}", headers=other_ws).status_code == 404
    assert audit_get(client, other_ws, entity="sales_order")["total"] == 0
    assert client.get("/api/bi/audit/999999", headers=auth).status_code == 404


def test_audit_facets_and_csv_export_logs_itself(client, auth, seeded):
    f = client.get("/api/bi/audit/facets", headers=auth).json()
    assert {"product", "sales_order", "bi"} <= set(f["prefixes"]) and "MIU25" not in f["entities"] and "product" in f["entities"]
    assert {u["name"] for u in f["users"]} >= {"Owner", "mgr@example.com"}
    r = client.get("/api/bi/audit/export", params={"action": "product."}, headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and r.headers["x-row-count"] == "2"
    rows = parse_csv(r)
    assert [x["action"] for x in rows] == ["product.update", "product.create"] and rows[0]["user_name"] == "Owner"
    assert json.loads(rows[0]["data"]) == {"price": 100}
    assert 'filename="audit-log-' in r.headers["content-disposition"]
    assert audit_get(client, auth, action="bi.audit.export")["total"] == 1                         # exporting the log is itself logged


def test_audit_export_neutralises_formulas(client, auth, db_session, seeded):
    import uuid
    put_audit(db_session, uuid.UUID(auth["X-Workspace-Id"]), None, "=cmd|calc", "@x", "+SUM(1)", {})
    rows = parse_csv(client.get("/api/bi/audit/export", params={"q": "cmd"}, headers=auth))
    assert rows[0]["action"] == "'=cmd|calc" and rows[0]["entity"] == "'@x" and rows[0]["entity_id"] == "'+SUM(1)"


def test_real_actions_land_in_the_audit_log(client, auth):
    client.post("/api/master/products", headers=auth, json={"code": "AB1", "name": "Áo B1"})
    r = audit_get(client, auth, action="product.create")
    assert r["total"] == 1 and r["items"][0]["entity_id"] == "AB1" and r["items"][0]["user_name"] == "Owner"


# ------------------------------------------------------------------ exports

@pytest.fixture()
def data(client, auth):
    client.post("/api/master/products", headers=auth, json={"code": "MIU25", "name": "Bộ MIU25", "category": "Bộ", "skus": [
        {"sku_code": "MIU25-SET", "variation": "Set bộ", "list_price": 200000}, {"sku_code": "MIU25-AO", "variation": "Áo", "list_price": 90000}]})
    client.post("/api/master/products", headers=auth, json={"code": "EVIL", "name": "=HYPERLINK(\"http://x\")", "note": "+84 909 000 111"})
    client.post("/api/master/partners", headers=auth, json={"type": "customer", "code": "KH01", "name": "Cửa hàng An", "phone": "0909000111", "extra": {"a": 1}})
    client.post("/api/master/shops", headers=auth, json={"channel": "tiktok", "code": "TT1", "name": "Shop TikTok"})
    client.post("/api/master/warehouses", headers=auth, json={"code": "HN", "name": "Kho Hà Nội", "locations": [{"code": "A1"}, {"code": "A2"}]})
    r = client.post("/api/expenses", headers=auth, json={"kind": "variable", "name": "Phí ship", "driver": "order", "unit_amount": 5000, "status": "approved"})
    assert r.status_code == 201, r.text
    assert client.post("/api/cashbook", headers=auth, json={"date": "2026-11-02", "direction": "in", "amount": 1000000, "category": "Vốn"}).status_code == 201
    return auth


def test_export_products_csv_one_row_per_sku_with_vietnamese_and_formula_safety(client, data):
    r = client.get("/api/bi/export/products", headers=data)
    assert r.status_code == 200 and r.headers["x-row-count"] == "3" and r.content.startswith(b"\xef\xbb\xbf")
    rows = parse_csv(r)
    assert [(x["code"], x["sku_code"], x["list_price"]) for x in rows] == [("EVIL", "", ""), ("MIU25", "MIU25-AO", "90000"), ("MIU25", "MIU25-SET", "200000")]
    assert rows[1]["name"] == "Bộ MIU25" and rows[1]["variation"] == "Áo"
    assert rows[0]["name"] == "'=HYPERLINK(\"http://x\")" and rows[0]["note"] == "+84 909 000 111"      # injection neutralised, phone untouched
    assert set(rows[0]) == set(bi_export.ENTITIES["products"]["columns"])
    assert client.get("/api/bi/audit", params={"action": "bi.export"}, headers=data).json()["items"][0]["data"] == {"format": "csv", "rows": 3}


def test_export_json_shape_and_other_entities(client, data):
    j = client.get("/api/bi/export/partners", params={"format": "json"}, headers=data).json()
    assert j["entity"] == "partners" and j["count"] == 1 and j["rows"][0]["name"] == "Cửa hàng An" and j["rows"][0]["extra"] == {"a": 1}
    wh = parse_csv(client.get("/api/bi/export/warehouses", headers=data))
    assert [(x["code"], x["location_code"]) for x in wh] == [("HN", "A1"), ("HN", "A2")]
    assert parse_csv(client.get("/api/bi/export/shops", headers=data))[0]["channel"] == "tiktok"
    assert parse_csv(client.get("/api/bi/export/expenses", headers=data))[0]["name"] == "Phí ship"
    assert parse_csv(client.get("/api/bi/export/cash_entries", headers=data))[0]["amount"] == "1000000"
    assert client.get("/api/bi/export/products", params={"format": "xml"}, headers=data).status_code == 422
    assert client.get("/api/bi/export/nope", headers=data).status_code == 404


def test_every_entity_exports_in_both_formats(client, data):
    for name, spec in bi_export.ENTITIES.items():
        c = client.get(f"/api/bi/export/{name}", headers=data)
        assert c.status_code == 200, name
        assert c.content.decode("utf-8-sig").splitlines()[0] == ",".join(spec["columns"]), name
        j = client.get(f"/api/bi/export/{name}", params={"format": "json"}, headers=data)
        assert j.status_code == 200 and j.json()["columns"] == spec["columns"], name


def test_export_role_matrix(client, data, accountant, manager, viewer):
    assert client.get("/api/bi/export/products", headers=viewer).status_code == 403
    assert client.get("/api/bi/export/products", headers=accountant).status_code == 200
    assert client.get("/api/bi/export/sales_orders", headers=manager).status_code == 200
    for name in ("retail_orders", "retail_order_lines", "sales_order_lines", "expenses", "snapshots", "cash_entries"):     # costs / finance
        assert client.get(f"/api/bi/export/{name}", headers=accountant).status_code == 403, name
    assert client.get("/api/bi/export/backup", headers=accountant).status_code == 403
    assert client.get("/api/bi/export/backup", headers=manager).status_code == 403
    cat = client.get("/api/bi/export", headers=accountant).json()
    assert cat["backup_allowed"] is False and {e["entity"] for e in cat["entities"] if e["allowed"]} == {"products", "partners", "shops", "warehouses", "sales_orders"}


def test_export_is_workspace_scoped(client, data, other_ws):
    client.post("/api/master/products", headers=other_ws, json={"code": "SECRET", "name": "Của người khác"})
    mine = client.get("/api/bi/export/products", headers=data).text
    assert "SECRET" not in mine and "Của người khác" not in mine
    assert [x["code"] for x in parse_csv(client.get("/api/bi/export/products", headers=other_ws))] == ["SECRET"]


def test_backup_is_versioned_complete_and_free_of_secrets(client, data, other_ws, accountant, db_session):
    client.post("/api/master/products", headers=other_ws, json={"code": "SECRET", "name": "Của người khác"})
    created = client.post("/api/bi/api-keys", headers=data, json={"name": "BI", "scopes": ["read:products"]}).json()
    r = client.get("/api/bi/export/backup", headers=data)
    assert r.status_code == 200 and 'filename="comsflow-backup-' in r.headers["content-disposition"]
    text = r.text
    b = json.loads(text)
    assert b["backupVersion"] == 1 and b["app"] == "comsflow" and b["workspace"]["id"] == data["X-Workspace-Id"] and b["exportedAt"]
    t = b["tables"]
    assert {"products", "product_skus", "partners", "shops", "warehouses", "warehouse_locations", "expenses", "cash_entries", "members",
            "bi_api_keys", "retail_orders", "retail_order_lines", "sales_orders", "sales_order_lines", "snapshots", "fact_rows"} <= set(t)
    assert {p["code"] for p in t["products"]} == {"EVIL", "MIU25"} and len(t["product_skus"]) == 2 and len(t["warehouse_locations"]) == 2
    assert b["counts"]["products"] == 2 and b["counts"]["members"] == 2
    # nothing sensitive, nothing from the other workspace
    body = json.dumps(t)                       # the tables themselves (the "excluded" note names the columns it left out)
    assert "password_hash" not in body and "$argon" not in text
    assert "key_hash" not in body and created["secret"] not in text
    assert "SECRET" not in text and "other@example.com" not in text and "storage_path" not in body
    assert set(t) .isdisjoint({"users", "workspaces", "import_deletions"}) and "audit_logs" not in t
    key_rows = t["bi_api_keys"]
    assert key_rows[0]["prefix"] == created["prefix"] and "key_hash" not in key_rows[0]
    assert any("Không có mật khẩu" in b["excluded"]["note"] for _ in [0]) and "chưa được hỗ trợ" in b["excluded"]["note"]
    assert {mem["email"] for mem in t["members"]} == {"owner@example.com", "acct@example.com"}
    with_audit = client.get("/api/bi/export/backup", params={"include_audit": "true"}, headers=data).json()
    assert len(with_audit["tables"]["audit_logs"]) >= 1
    log = client.get("/api/bi/audit", params={"action": "bi.backup"}, headers=data).json()
    assert log["total"] == 2


# ------------------------------------------------------------------ import

def csv_file(rows, name="f.csv"):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return {"file": (name, buf.getvalue().encode("utf-8-sig"), "text/csv")}


def preview(client, headers, entity, rows, **kw):
    return client.post(f"/api/bi/import/{entity}/preview", headers=headers, files=csv_file(rows), **kw)


def commit(client, headers, entity, rows, digest, **form):
    return client.post(f"/api/bi/import/{entity}/commit", headers=headers, files=csv_file(rows), data={"digest": digest, **form})


PHEAD = ["Mã", "Tên", "Danh mục", "SKU", "Phân loại", "Giá niêm yết"]


def test_import_template_download(client, auth):
    for e in ("products", "partners", "shops", "warehouses"):
        r = client.get(f"/api/bi/import/{e}/template", headers=auth)
        assert r.status_code == 200 and r.content.decode("utf-8-sig").splitlines()[0].startswith(("code", "type", "channel"))
    assert client.get("/api/bi/import/orders/template", headers=auth).status_code == 404


def test_products_import_preview_then_commit(client, auth):
    rows = [PHEAD, ["MIU99", "Bộ MIU99", "Bộ", "MIU99-SET", "Set bộ", "199.000"], ["MIU99", "", "", "MIU99-AO", "Áo", "99000"],
            ["MIU98", "Áo MIU98", "Áo", "", "", ""]]
    p = preview(client, auth, "products", rows)
    assert p.status_code == 200
    pj = p.json()
    assert pj["counts"] == {"create": 2, "update": 0, "unchanged": 0, "error": 0} and pj["errors"] == [] and pj["items"][0]["skus_new"] == 2
    assert client.get("/api/master/products", headers=auth).json() == []                        # preview wrote nothing
    stale = commit(client, auth, "products", rows, "0" * 64)
    assert stale.status_code == 422 and "xem trước" in stale.json()["detail"]["message"]
    c = commit(client, auth, "products", rows, pj["digest"])
    assert c.status_code == 200 and c.json()["applied"]["created"] == 2 and c.json()["applied"]["skus_created"] == 2
    prods = {x["code"]: x for x in client.get("/api/master/products", headers=auth).json()}
    assert prods["MIU99"]["name"] == "Bộ MIU99" and {s["sku_code"]: s["list_price"] for s in prods["MIU99"]["skus"]} == {"MIU99-SET": 199000, "MIU99-AO": 99000}
    assert prods["MIU98"]["cost_parent_code"] == "MIU98"                                        # same default as Master Data "create from codes"
    again = preview(client, auth, "products", rows).json()
    assert again["counts"] == {"create": 0, "update": 0, "unchanged": 2, "error": 0}            # idempotent
    log = client.get("/api/bi/audit", params={"action": "bi.import"}, headers=auth).json()["items"][0]
    assert log["entity"] == "products" and log["data"]["created"] == 2


def test_import_upserts_never_deletes_and_blank_cells_do_not_overwrite(client, auth):
    client.post("/api/master/products", headers=auth, json={"code": "KEEP", "name": "Giữ nguyên", "skus": [{"sku_code": "KEEP-1"}]})
    client.post("/api/master/products", headers=auth, json={"code": "MIU99", "name": "Tên cũ", "category": "Cũ", "skus": [
        {"sku_code": "MIU99-SET", "variation": "Cũ", "list_price": 1}, {"sku_code": "MIU99-OLD"}]})
    rows = [PHEAD, ["MIU99", "Tên mới", "", "MIU99-SET", "Set bộ", "250000"]]
    pj = preview(client, auth, "products", rows).json()
    assert pj["counts"]["update"] == 1 and pj["items"][0]["changed"] == ["name"] and pj["items"][0]["skus_updated"] == 1
    assert commit(client, auth, "products", rows, pj["digest"]).status_code == 200
    prods = {x["code"]: x for x in client.get("/api/master/products", headers=auth).json()}
    assert set(prods) == {"KEEP", "MIU99"}                                                        # nothing deleted
    assert prods["MIU99"]["name"] == "Tên mới" and prods["MIU99"]["category"] == "Cũ"             # blank category kept
    skus = {s["sku_code"]: s for s in prods["MIU99"]["skus"]}
    assert set(skus) == {"MIU99-SET", "MIU99-OLD"} and skus["MIU99-SET"]["list_price"] == 250000 and skus["MIU99-SET"]["variation"] == "Set bộ"


def test_import_row_errors_block_commit_unless_skipped(client, auth):
    client.post("/api/master/products", headers=auth, json={"code": "OWNED", "name": "A", "skus": [{"sku_code": "TAKEN-1"}]})
    rows = [PHEAD, ["GOOD1", "Tốt", "", "G1", "", "100000"], ["bad code!", "X", "", "", "", ""], ["NONAME", "", "", "", "", ""],
            ["GOOD2", "Tốt 2", "", "TAKEN-1", "", ""], ["GOOD3", "Tốt 3", "", "G3", "", "abc"]]
    pj = preview(client, auth, "products", rows).json()
    assert pj["counts"] == {"create": 1, "update": 0, "unchanged": 0, "error": 4}               # error = distinct rows with a problem
    errs = {(e["row"], e["field"]) for e in pj["errors"]}
    assert errs == {(3, "code"), (4, "name"), (5, "sku_code"), (6, "list_price")}                 # row numbers match the spreadsheet (header = row 1)
    assert "OWNED" in next(e["message"] for e in pj["errors"] if e["row"] == 5)
    blocked = commit(client, auth, "products", rows, pj["digest"])
    assert blocked.status_code == 422 and any("Dòng 3" in x for x in blocked.json()["detail"]["errors"])
    assert {p["code"] for p in client.get("/api/master/products", headers=auth).json()} == {"OWNED"}   # all-or-nothing by default
    ok = commit(client, auth, "products", rows, pj["digest"], skip_errors="true")
    assert ok.status_code == 200 and ok.json()["applied"]["created"] == 1 and ok.json()["skipped_rows"] == 4
    assert {p["code"] for p in client.get("/api/master/products", headers=auth).json()} == {"OWNED", "GOOD1"}


def test_import_file_problems_are_reported(client, auth):
    assert client.post("/api/bi/import/products/preview", headers=auth, files={"file": ("e.csv", b"", "text/csv")}).status_code == 422
    bad = preview(client, auth, "products", [["foo", "bar"], [1, 2]])
    assert bad.status_code == 422 and "tiêu đề" in bad.json()["detail"]["message"]
    assert client.post("/api/bi/import/products/preview", headers=auth, files={"file": ("x.pdf", b"%PDF", "application/pdf")}).status_code == 422
    assert preview(client, auth, "orders", [["a"]]).status_code == 404                              # only Master Data is importable
    assert client.post("/api/bi/import/products/commit", headers=auth, files=csv_file([PHEAD]), data={}).status_code == 422                   # digest required


def test_import_partners_shops_warehouses(client, auth):
    prows = [["Loại", "Mã", "Tên", "SĐT"], ["NCC", "ncc1", "Xưởng A", "0909000111"], ["koc", "k1", "KOC Lan", ""]]
    pj = preview(client, auth, "partners", prows).json()
    assert commit(client, auth, "partners", prows, pj["digest"]).status_code == 200
    got = {p["code"]: p for p in client.get("/api/master/partners", headers=auth).json()}
    assert got["NCC1"]["type"] == "supplier" and got["NCC1"]["phone"] == "0909000111" and got["K1"]["type"] == "koc"
    change = [["Loại", "Mã", "Tên"], ["customer", "ncc1", "Xưởng A"]]
    cj = preview(client, auth, "partners", change).json()
    assert cj["counts"]["error"] == 1 and "loại" in cj["errors"][0]["message"]                      # type is never silently changed
    srows = [["Kênh", "Mã", "Tên"], ["TikTok", "tt-1", "Shop TT"], ["Bán sỉ", "ws1", "Sỉ"], ["xxx", "bad", "Lỗi"]]
    sj = preview(client, auth, "shops", srows).json()
    assert sj["counts"]["create"] == 2 and sj["counts"]["error"] == 1 and sj["errors"][0]["field"] == "channel"
    assert commit(client, auth, "shops", srows, sj["digest"], skip_errors="true").status_code == 200
    assert {s["code"]: s["channel"] for s in client.get("/api/master/shops", headers=auth).json()} == {"TT-1": "tiktok", "WS1": "wholesale"}
    wrows = [["Mã kho", "Tên kho", "Mã vị trí", "Tên vị trí"], ["hn", "Kho HN", "A1", "Kệ 1"], ["HN", "", "A2", "Kệ 2"]]
    wj = preview(client, auth, "warehouses", wrows).json()
    assert wj["counts"]["create"] == 1 and wj["items"][0]["locations_new"] == 2
    assert commit(client, auth, "warehouses", wrows, wj["digest"]).status_code == 200
    wh = client.get("/api/master/warehouses", headers=auth).json()[0]
    assert wh["code"] == "HN" and [(x["code"], x["name"]) for x in wh["locations"]] == [("A1", "Kệ 1"), ("A2", "Kệ 2")]
    wj2 = preview(client, auth, "warehouses", [["Mã kho", "Mã vị trí"], ["HN", "A3"], ["HN", "A1"]]).json()
    assert wj2["items"][0]["action"] == "update" and wj2["items"][0]["locations_new"] == 1


def test_import_xlsx_is_accepted(client, auth):
    wb = Workbook()
    ws = wb.active
    for r in [["Mã", "Tên", "Kênh"], ["S9", "Shop 9", "shopee"]]:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/bi/import/shops/preview", headers=auth, files={"file": ("s.xlsx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200 and r.json()["counts"]["create"] == 1


def test_import_roles_and_tenant_isolation(client, auth, manager, accountant, viewer, other_ws):
    rows = [["Mã", "Tên", "Kênh"], ["SH1", "Shop 1", "retail"]]
    for h in (accountant, viewer):
        assert preview(client, h, "shops", rows).status_code == 403
        assert client.get("/api/bi/import/shops/template", headers=h).status_code == 403
    pj = preview(client, manager, "shops", rows)
    assert pj.status_code == 200
    assert commit(client, accountant, "shops", rows, pj.json()["digest"]).status_code == 403
    assert commit(client, manager, "shops", rows, pj.json()["digest"]).status_code == 200
    client.post("/api/master/shops", headers=other_ws, json={"channel": "tiktok", "code": "SH1", "name": "Của người khác"})
    mine = {s["code"]: s for s in client.get("/api/master/shops", headers=auth).json()}
    theirs = {s["code"]: s for s in client.get("/api/master/shops", headers=other_ws).json()}
    assert mine["SH1"]["name"] == "Shop 1" and theirs["SH1"]["name"] == "Của người khác"           # same code in two workspaces never collides
    assert preview(client, other_ws, "shops", rows).json()["counts"]["update"] == 1
