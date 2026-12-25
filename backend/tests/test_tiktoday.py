"""TikToday client: paging, errors, and orders turned into export-style rows without buyer data. Nothing leaves the
machine: every request goes to a stand-in transport."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.engines import production_sales as sales
from app.models_production import SalesImport, SalesLine, Variant
from app.models_tiktok import TikTokShop
from app.services import tiktoday

WHEN = int(datetime(2026, 12, 23, 23, 30, tzinfo=tiktoday.VN_TZ).timestamp())


def item(sku: str, **over) -> dict:
    return {"id": f"L{sku}", "sku_id": sku, "seller_sku": "MIU88", "product_name": "Áo thun MIU88", "sku_name": "Đen, M", **over}


def order(oid: str, items: list, status: str = "COMPLETED") -> dict:
    return {"id": oid, "status": status, "create_time": WHEN, "line_items": items,
            "recipient_address": {"name": "Người mua", "phone_number": "0900000000"}, "buyer_message": "gọi trước", "user_id": "u1"}


def client(handler) -> tiktoday.Client:
    return tiktoday.Client("test-key", "https://api.test", httpx.Client(transport=httpx.MockTransport(handler)))


def ok(data) -> httpx.Response:
    return httpx.Response(200, json={"code": "OK", "data": data}, headers={"X-Quota-Remaining": "9"})


def test_orders_are_read_page_by_page():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((dict(request.url.params), json.loads(request.content), request.headers["authorization"]))
        return ok({"orders": [order(str(len(seen)), [])], "next_page_token": "t2" if len(seen) == 1 else ""})
    c = client(handler)
    orders, complete = c.orders("s1", datetime(2026, 12, 23, tzinfo=tiktoday.VN_TZ), datetime(2026, 12, 24, tzinfo=tiktoday.VN_TZ))
    assert [o["id"] for o in orders] == ["1", "2"] and complete and c.quota_left == "9"
    assert seen[0][0] == {"page_size": "100"} and seen[1][0]["page_token"] == "t2" and seen[0][2] == "Bearer test-key"
    assert seen[0][1]["create_time_lt"] - seen[0][1]["create_time_ge"] == 86400
    seen.clear()
    assert client(handler).orders("s1", datetime.now(tiktoday.VN_TZ), datetime.now(tiktoday.VN_TZ), max_pages=1)[1] is False


@pytest.mark.parametrize("response, words", [
    (httpx.Response(403, text="<html>blocked</html>"), "403"),
    (httpx.Response(409, json={"code": "FAILED_PRECONDITION", "data": {"reason": "reauthorization_required"}}), "reauthorization_required"),
])
def test_errors_say_what_happened(response, words):
    with pytest.raises(tiktoday.TikTodayError, match=words):
        client(lambda request: response).shops()


def test_no_key_no_request():
    with pytest.raises(tiktoday.TikTodayError, match="TIKTODAY_API_KEY"):
        tiktoday.Client("", "https://api.test")


def test_units_are_counted_and_buyer_data_is_dropped():
    records = tiktoday.sales_records([
        order("A", [item("1"), item("1"), item("1", display_status="CANCELLED"), item("2", sku_name="Trắng, L")]),
        order("B", [item("1")], status="CANCELLED"),
    ])
    text = json.dumps(records, ensure_ascii=False)
    assert "Người mua" not in text and "0900000000" not in text and "gọi trước" not in text
    rows = [sales.parse_sales_row(r, str(n)) for n, r in enumerate(records)]
    assert [(r["date"], r["sku"], r["color"], r["size"], r["qty"], r["kind"]) for r in rows] == [
        ("2026-12-23", "MIU88", "Đen", "M", 2, "single"),  # 3 units, 1 cancelled
        ("2026-12-23", "MIU88", "Trắng", "L", 1, "single"),
        ("2026-12-23", "MIU88", "Đen", "M", 1, "excluded"),
    ]


def test_preview_rows_say_what_is_missing():
    rows = tiktoday.preview_rows(
        [order("A", [item("1"), item("2", seller_sku="", product_name="Áo thun CleanFit", sku_name="Đen, XL (Cho Nam)")])],
        sales.DEFAULT_COLOR_MAPS, {("MIU88", "den", "M")})
    by_name = {r["product_name"]: r for r in rows}
    good, bare = by_name["Áo thun MIU88"], by_name["Áo thun CleanFit"]
    assert (good["code"], good["kind"], good["in_catalogue"]) == ("MIU88", "single", True)
    assert (bare["color"], bare["size"], bare["kind"], bare["in_catalogue"]) == ("Đen", "XL", "unknown", False)
    assert bare["reason"] == "Thiếu mã, màu hoặc size"


def own_shop(db_session, auth, shop_id: str, **over) -> None:
    with db_session() as db:
        db.add(TikTokShop(shop_id=shop_id, workspace_id=uuid.UUID(auth["X-Workspace-Id"]), name="Shop thử", region="VN", **over))
        db.commit()


def test_orders_endpoint_reads_and_writes_nothing(client, auth, db_session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "tiktoday_api_key", "")
    assert client.get("/api/production/sales/report", headers=auth).json()["tiktok_ready"] is False
    refused = client.get("/api/production/sales/tiktok", headers=auth)
    assert refused.status_code == 422 and "TIKTODAY_API_KEY" in refused.json()["detail"]["message"]

    monkeypatch.setattr(settings, "tiktoday_api_key", "test-key")
    own_shop(db_session, auth, "1")
    monkeypatch.setattr(tiktoday.Client, "orders", lambda self, *a, **kw: ([order("A", [item("1")])], True))
    body = client.get("/api/production/sales/tiktok?days=7", headers=auth).json()
    assert [(s["name"], s["orders"], s["rows"][0]["code"], s["rows"][0]["qty"]) for s in body["shops"]] == [("Shop thử", 1, "MIU88", 1)]
    assert "Người mua" not in json.dumps(body, ensure_ascii=False)
    with db_session() as db:
        assert db.scalar(select(func.count()).select_from(SalesLine)) == 0
        assert db.scalar(select(func.count()).select_from(SalesImport)) == 0
    assert client.get("/api/production/sales/tiktok?days=90", headers=auth).status_code == 422


PRODUCT = {"id": "11", "title": "Áo thun MIU88", "status": "ACTIVATE", "skus": [
    {"id": "1", "seller_sku": "", "price": {"tax_exclusive_price": "199000"}, "inventory": [{"quantity": 3}, {"quantity": 2}],
     "sales_attributes": [{"name": "Màu sắc", "value_name": "Đen"}, {"name": "Kích cỡ", "value_name": "XXL"}]},
    {"id": "2", "seller_sku": "", "price": {"sale_price": "209000"}, "inventory": [],
     "sales_attributes": [{"name": "Màu sắc", "value_name": "Trắng"}, {"name": "Kích cỡ", "value_name": "M"}]}]}


def test_products_show_code_stock_and_variants():
    [row] = tiktoday.product_rows([PRODUCT], {"MIU88"})
    assert (row["code"], row["in_catalogue"], row["skus"], row["stock"], row["price_min"], row["price_max"]) == ("MIU88", True, 2, 5, 199000, 209000)
    variants = tiktoday.variant_rows(PRODUCT, sales.DEFAULT_COLOR_MAPS, {("MIU88", "den", "2XL")})
    assert [(v["color"], v["size"], v["stock"], v["in_catalogue"]) for v in variants] == [("Đen", "2XL", 5, True), ("Trắng", "M", 0, False)]
    [bare] = tiktoday.product_rows([{"id": "12", "title": "Áo CleanFit NAM88", "skus": [{}]}], {"MIU88"})
    assert (bare["code"], bare["in_catalogue"], bare["stock"]) == ("", False, None)


def test_settlement_endpoints_are_for_finance_only(client, auth, make_user, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    money = {"revenue_amount": "110000", "settlement_amount": "87815", "adjustment_amount": "0", "shipping_cost_amount": "0"}
    own_shop(db_session, auth, "7")
    monkeypatch.setattr(tiktoday.Client, "statements", lambda self, shop: {"statements": [
        {"id": "31", "statement_time": WHEN, "fee_amount": "-22185", "payment_status": "SETTLED", **money}]})
    monkeypatch.setattr(tiktoday.Client, "unsettled", lambda self, shop: {"total_count": 0})
    monkeypatch.setattr(tiktoday.Client, "statement_transactions", lambda self, shop, sid: {"transactions": [
        {"type": "ORDER", "order_id": "55", "order_create_time": WHEN, "fee_tax_amount": "-22185", "buyer_name": "Người mua",
         "fee_tax_breakdown": {"fee": {"platform_commission_amount": "-14025", "brand_campaign_fee": "0"}}, **money}]})
    [shop] = client.get("/api/tiktok-shop/statements", headers=auth).json()["shops"]
    assert (shop["statements"][0]["settlement"], shop["statements"][0]["fee"], shop["unsettled"]["count"]) == (87815, -22185, 0)
    detail = client.get("/api/tiktok-shop/statements/31?shop_id=7", headers=auth)
    assert detail.json()["transactions"][0]["fees"] == [{"name": "Hoa hồng sàn", "amount": -14025}]
    assert "Người mua" not in detail.text
    staff = make_user("kho@example.com", "warehouse")
    for path in ("/api/tiktok-shop/status", "/api/tiktok-shop/statements", "/api/tiktok-shop/statements/31?shop_id=7"):
        assert client.get(path, headers=staff).status_code == 403
    assert client.get("/api/tiktok-shop/statements/31?shop_id=7%2F..", headers=auth).status_code == 422


def linked(shop_id: str, at: datetime, name: str) -> dict:
    return {"shop_id": shop_id, "shop_name": name, "region": "VN", "connected_at": at.strftime("%Y-%m-%dT%H:%M:%SZ")}


def test_a_workspace_only_gets_the_shops_authorised_on_its_own_link(client, auth, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    now = datetime.now(timezone.utc)
    on_account = [linked("1", now - timedelta(days=3), "Shop có từ trước")]
    monkeypatch.setattr(tiktoday.Client, "shops", lambda self: list(on_account))
    monkeypatch.setattr(tiktoday.Client, "link", lambda self: {"authorize_url": "https://auth.test/x", "expires_at": ""})
    other = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1"}).json()
    theirs = {"Authorization": f"Bearer {other['token']}", "X-Workspace-Id": other["me"]["workspaces"][0]["id"]}

    assert client.post("/api/tiktok-shop/shops/refresh", headers=auth).json()["added"] == []  # no link asked yet
    assert client.post("/api/tiktok-shop/shops/link", headers=auth).json()["url"] == "https://auth.test/x"
    on_account.append(linked("2", now + timedelta(minutes=1), "Shop mới"))
    assert client.post("/api/tiktok-shop/shops/refresh", headers=theirs).json()["added"] == []
    assert client.post("/api/tiktok-shop/shops/refresh", headers=auth).json()["added"] == ["Shop mới"]
    assert [s["name"] for s in client.get("/api/tiktok-shop/shops", headers=auth).json()["shops"]] == ["Shop mới"]
    assert client.get("/api/tiktok-shop/shops", headers=theirs).json()["shops"] == []
    assert client.patch("/api/tiktok-shop/shops/2", headers=theirs, json={"enabled": False}).status_code == 404

    on_account.pop()  # the owner unlinked it
    client.post("/api/tiktok-shop/shops/refresh", headers=auth)
    assert client.get("/api/tiktok-shop/shops", headers=auth).json()["shops"][0]["linked"] is False


def test_switched_off_and_removed_shops_are_not_read(client, auth, make_user, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    own_shop(db_session, auth, "1")
    own_shop(db_session, auth, "2")
    asked = []

    def statements(self, shop):
        asked.append(shop)
        if shop == "2":
            raise tiktoday.TikTodayError("409 · reauthorization_required")
        return {"statements": []}
    monkeypatch.setattr(tiktoday.Client, "statements", statements)
    monkeypatch.setattr(tiktoday.Client, "unsettled", lambda self, shop: {})
    shops = client.get("/api/tiktok-shop/statements", headers=auth).json()["shops"]
    assert [(s["id"], bool(s["error"])) for s in shops] == [("1", False), ("2", True)]  # one broken shop keeps the other

    assert client.patch("/api/tiktok-shop/shops/2", headers=auth, json={"enabled": False}).json()["enabled"] is False
    asked.clear()
    client.get("/api/tiktok-shop/statements", headers=auth)
    assert asked == ["1"]
    for path in ("/api/tiktok-shop/statements/31?shop_id=2", "/api/production/sales/tiktok/products/11?shop_id=2"):
        assert client.get(path, headers=auth).status_code == 404

    client.patch("/api/tiktok-shop/shops/1", headers=auth, json={"removed": True})
    body = client.get("/api/tiktok-shop/shops", headers=auth).json()
    assert [s["shop_id"] for s in body["shops"]] == ["2"] and [s["shop_id"] for s in body["removed"]] == ["1"]
    asked.clear()
    assert client.get("/api/tiktok-shop/statements", headers=auth).json()["shops"] == [] and asked == []
    assert client.patch("/api/tiktok-shop/shops/1", headers=auth, json={"removed": False}).status_code == 200

    staff = make_user("kho@example.com", "warehouse")
    for method, path in (("get", "/shops"), ("post", "/shops/link"), ("post", "/shops/refresh"), ("patch", "/shops/1")):
        assert client.request(method, f"/api/tiktok-shop{path}", headers=staff, json={}).status_code == 403


def test_a_tiktok_product_is_tied_to_an_internal_code_once(client, auth, make_user, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    own_shop(db_session, auth, "1")
    with db_session() as db:
        db.add(Variant(workspace_id=uuid.UUID(auth["X-Workspace-Id"]), product_code="CF01", name="Áo CleanFit", color="Đen", color_key="den", size="M"))
        db.commit()
    bare = item("1", seller_sku="", product_name="Áo thun CleanFit", product_id="77")
    monkeypatch.setattr(tiktoday.Client, "orders", lambda self, *a, **kw: ([order("A", [bare])], True))
    monkeypatch.setattr(tiktoday.Client, "products", lambda self, shop: {"products": [{"id": "77", "title": "Áo thun CleanFit", "skus": []}]})
    path = "/api/production/sales/tiktok/products/77/code"
    row = lambda: client.get("/api/production/sales/tiktok", headers=auth).json()["shops"][0]["rows"][0]  # noqa: E731
    assert (row()["kind"], row()["in_catalogue"]) == ("unknown", False)

    assert client.put(path, headers=auth, json={"code": "KHONG-CO"}).status_code == 422
    assert client.put(path, headers=make_user("kho@example.com", "warehouse"), json={"code": "CF01"}).status_code == 403
    assert client.put(path, headers=auth, json={"code": "CF01"}).status_code == 200
    assert (row()["code"], row()["kind"], row()["in_catalogue"]) == ("CF01", "single", True)
    listed = client.get("/api/production/sales/tiktok/products", headers=auth).json()
    product = listed["shops"][0]["products"][0]
    assert (product["chosen"], product["code"], product["in_catalogue"], listed["codes"]) == ("CF01", "CF01", True, [{"code": "CF01", "name": "Áo CleanFit"}])

    assert client.put(path, headers=auth, json={"code": ""}).status_code == 200  # back to reading the title
    assert row()["kind"] == "unknown"


SYNC = "/api/production/sales/tiktok/sync"


def sync(client, auth, days: int = 7) -> dict:
    seen = client.post(f"{SYNC}/preview", headers=auth, json={"days": days})
    assert seen.status_code == 200, seen.text
    done = client.post(f"{SYNC}/{seen.json()['id']}/confirm", headers=auth, json={})
    assert done.status_code == 200, done.text
    return {**seen.json(), "done": done.json()}


def active_lines(db_session) -> list[tuple]:
    with db_session() as db:
        found = db.scalars(select(SalesLine).where(SalesLine.active.is_(True)).order_by(SalesLine.product_code, SalesLine.size))
        return [(x.product_code, x.size, x.qty, x.kind) for x in found]


def csv_upload(client, auth, rows: list[str], mode: str) -> dict:
    today = datetime.now(tiktoday.VN_TZ).date().isoformat()
    head = "Order ID,SKU ID,Order Status,Created Time,Seller SKU,Product Name,Variation,Quantity"
    data = "\n".join([head, *[r.replace("DAY", "2026-12-23") for r in rows]]).encode()
    seen = client.post("/api/production/sales/preview", headers=auth, files={"file": ("don.csv", data, "text/csv")},
                       data={"period_start": "2026-12-23", "period_end": "2026-12-23", "exported_at": f"{today}T23:59:00+07:00", "mode": mode})
    assert seen.status_code == 200, seen.text
    done = client.post(f"/api/production/sales/{seen.json()['id']}/confirm", headers=auth)
    assert done.status_code == 200, done.text
    return seen.json()


def test_synced_orders_count_once_and_follow_cancellations(client, auth, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    own_shop(db_session, auth, "1")
    orders = [order("A", [item("10")]), order("B", [item("10"), item("10")])]
    monkeypatch.setattr(tiktoday.Client, "orders", lambda self, *a, **kw: (list(orders), True))
    refused = client.post(f"{SYNC}/preview", headers=auth, json={"days": 7})  # a shop counts only once chosen
    assert refused.status_code == 422 and "Tính số bán" in refused.text
    client.patch("/api/tiktok-shop/shops/1", headers=auth, json={"counts_sales": True})

    first = sync(client, auth)
    assert (first["new"], first["changed"], first["summary"]["single"]) == (2, 0, 3)
    again = sync(client, auth)
    assert (again["new"], again["changed"], again["same"]) == (0, 0, 2)
    orders[1] = order("B", [item("10"), item("10")], status="CANCELLED")
    assert sync(client, auth)["changed"] == 1
    assert sorted(active_lines(db_session)) == [("MIU88", "M", 1, "single"), ("MIU88", "M", 2, "excluded")]
    report = client.get("/api/production/sales/report", headers=auth).json()
    assert [(v["sku"], v["qty"]) for v in report["variants"]] == [("MIU88", 1)]
    state = client.get(SYNC, headers=auth).json()
    assert state["days"] == 3 and state["shops"][0]["synced_at"]

    client.patch("/api/tiktok-shop/shops/1", headers=auth, json={"counts_sales": False})  # still removable once switched off
    assert client.get(SYNC, headers=auth).json()["written"] == [{"shop_id": "1", "name": "Shop thử", "lines": 2}]
    assert client.post(f"{SYNC}/undo", headers=auth, json={"shop_id": "1"}).json() == {"removed": 2}
    assert active_lines(db_session) == []


def test_a_file_and_a_sync_never_count_the_same_order_twice(client, auth, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "tiktoday_api_key", "test-key")
    own_shop(db_session, auth, "1")
    client.patch("/api/tiktok-shop/shops/1", headers=auth, json={"counts_sales": True})
    orders = [order("A", [item("10")]), order("B", [item("10")])]
    monkeypatch.setattr(tiktoday.Client, "orders", lambda self, *a, **kw: (list(orders), True))

    csv_upload(client, auth, ["A,10,COMPLETED,DAY,MIU88,Áo thun MIU88,\"Đen, M\",1"], "replace")
    merged = sync(client, auth, 31)
    assert (merged["new"], merged["same"], merged["warnings"]) == (1, 1, [])
    assert sum(qty for _, _, qty, _ in active_lines(db_session)) == 2

    # the same period uploaded again: the synced order of another file stays, the one in the file is not doubled
    csv_upload(client, auth, ["B,10,COMPLETED,DAY,MIU88,Áo thun MIU88,\"Đen, M\",1"], "replace")
    assert sum(qty for _, _, qty, _ in active_lines(db_session)) == 1  # A came from the earlier file and is replaced
    orders[1] = order("B", [item("10")], status="CANCELLED")  # cancelled after the file was made
    assert sync(client, auth, 31)["changed"] == 1
    assert sorted(active_lines(db_session)) == [("MIU88", "M", 1, "excluded"), ("MIU88", "M", 1, "single")]
