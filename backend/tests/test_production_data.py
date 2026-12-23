"""Data imports of the production module (synthetic data only): TikTok order export, stock-count sheet, planner file."""
import csv
import io
import zipfile
from datetime import date, datetime, timedelta

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app.engines import production_sales as sales
from app.engines.production import VN_TZ, vn_today
from app.models_production import SalesLine

P = "/api/production"
HEAD = ["Order ID", "Order Status", "Cancelation/Return Type", "SKU ID", "Seller SKU", "Product Name", "Variation", "Quantity",
        "Sku Quantity of return", "Created Time"]


def ok(r, status=200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json() if r.content else None


def xlsx(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def csv_bytes(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def order_line(oid, day: date, variation="Đen, M", qty=1, name="Áo MIU66", status="Đã hoàn tất", sku_id=None, ret=0, kind="", seller=""):
    return [oid, status, kind, sku_id or f"SKU-{variation}", seller, name, variation, str(qty), str(ret), day.strftime("%d/%m/%Y 10:00:00")]


# ---------------------------------------------------------------- pure rules

@pytest.mark.parametrize("name,seller,code", [
    ("Áo MIU66 form rộng", "", "MIU66"), ("Áo miu 1 mới", "", "MIU01"), ("Áo thun", "MIU-099", "MIU99"),
    ("Set MAN 12 mùa hè", "", "MAN12"), ("Áo thun nam", "MAN8688", "MAN8688"), ("Áo MAN8688 cao cấp", "", "MAN8688"),
    ("Áo trơn", "ABC", "CHƯA RÕ MÃ")])
def test_product_code_from_title_or_seller_sku(name, seller, code):
    assert sales.order_code(name, seller) == code


@pytest.mark.parametrize("code,variation,expected", [
    ("MIU88", "Đen, M (<50kg)", ("Đen", "M")), ("MIU88", "Trắng phối đen, XL", ("Trắng phối đen", "XL")),
    ("MIU88", "Đen M", ("Đen", "M")), ("MIU88", "Xám Tiêu - XL (60-70kg)", ("Xám Tiêu", "XL")),
    ("MIU88", "Nâu scl, XXL", ("Nâu scl", "2XL")), ("MIU88", "Màu hồng", ("Màu hồng", "CHƯA RÕ SIZE")),
    ("MIU66", "Trắng phối đen, S", ("Trắng (phối tay đen)", "S")), ("MIU37", "Đen, L", ("Đen (phối hồng)", "L")),
    ("MIU01", "Nâu sô cô la, M", ("Nâu scl", "M"))])
def test_variation_split_into_colour_and_size(code, variation, expected):
    assert sales.classify_variation(code, variation) == expected


def parse(**patch):
    base = dict(zip(HEAD, order_line("X", date(2026, 10, 14), "Trắng phối đen, M (<50kg)", 5, ret=1)))
    return sales.parse_sales_row({**base, **patch}, "k")


def test_sales_row_kinds_and_quantities():
    r = parse()
    assert (r["qty"], r["sku"], r["color"], r["size"], r["date"], r["kind"]) == (4, "MIU66", "Trắng (phối tay đen)", "M", "2026-10-14", "single")
    for status in ("Đã hủy", "Unpaid", "Returned", "Chưa thanh toán", "Trả hàng/Hoàn tiền"):
        assert parse(**{"Order Status": status})["kind"] == "excluded"
    assert parse(**{"Cancelation/Return Type": "Return/Refund"})["qty"] == 5  # excluded rows keep the raw quantity
    combo = parse(**{"Variation": "2 ÁO (Trắng + Đen), M", "Quantity": "10", "Sku Quantity of return": "0"})
    assert (combo["kind"], combo["qty"]) == ("combo", 10)
    assert parse(**{"Product Name": "không mã"})["kind"] == "unknown"
    assert parse(**{"Variation": "Đen, XS"})["kind"] == "excluded"
    for bad in ({"Quantity": "1.5"}, {"Quantity": "-1"}, {"Sku Quantity of return": "x"}):
        with pytest.raises(ValueError):
            parse(**bad)


def test_speed_windows_signal_and_incomplete_export_day():
    r = sales.rates({"2026-10-13": 10, "2026-10-14": 30, "2026-10-15": 5000}, "2026-10-14")
    assert (r["day1"], r["day2"], r["r2"], r["r7"]) == (10, 30, 20, 40 / 7)
    assert r["signal"] == "Tăng trưởng" and r["viral"]
    assert sales.trend_signal(0, 0) == "Chưa rõ" and sales.trend_signal(1, 2) == "Giảm sút" and sales.trend_signal(10, 10) == "Duy trì"
    at = lambda s: datetime.fromisoformat(s).replace(tzinfo=VN_TZ)  # noqa: E731
    assert sales.last_full_day("2026-10-15", [at("2026-10-15T23:54:00")]) == "2026-10-14"
    assert sales.last_full_day("2026-10-15", [at("2026-10-15T23:55:00")]) == "2026-10-15"
    assert sales.last_full_day("2026-10-15", [at("2026-10-16T08:00:00")]) == "2026-10-15"
    assert sales.exported_at_from_name("OrderSKUList-2026-10-15-09_30.xlsx") == "2026-10-15T09:30:00+07:00"


def test_stock_sheet_takes_the_newest_count_per_code_and_colour():
    mapping, errors = sales.map_stock_columns(["Mã SP", "Màu", "Ngày kiểm", "S", "M", "L", "XL", "XXL", "Tổng"])
    assert not errors and "XXL" not in mapping.values()
    rec = lambda day, s, m="", color="Đen": {"Mã SP": "miu66", "Màu": color, "Ngày kiểm": day, "S": s, "M": m, "L": "", "XL": "", "XXL": "9"}  # noqa: E731
    today = date(2026, 11, 26)
    res = sales.normalize_inventory([rec("20/11/2026", "5"), rec("25/11/2026", "7"), rec("01/11/2026", "1", color="Đỏ")], mapping, True, today)
    got = {(r["color"], r["size"]): r["stock"] for r in res["rows"]}
    assert not res["errors"] and got[("Đen", "S")] == 7 and got[("Đen", "M")] == 0 and got[("Đỏ", "S")] == 1
    assert any("ngày kiểm cũ" in w for w in res["warnings"]) and any("7 ngày" in w for w in res["warnings"])
    assert len(sales.normalize_inventory([rec("25/11/2026", "7")], mapping, False, today)["rows"]) == 1  # blank cells skipped
    assert "trùng 2 dòng" in sales.normalize_inventory([rec("25/11/2026", "7"), rec("25/11/2026", "8")], mapping, True, today)["errors"][0]
    assert "tương lai" in sales.normalize_inventory([rec("27/11/2026", "7")], mapping, True, today)["errors"][0]
    assert "số nguyên" in sales.normalize_inventory([rec("25/11/2026", "-3")], mapping, True, today)["errors"][0]
    assert sales.map_stock_columns(["Mã SP", "Màu", "S"])[1]
    assert sales.map_stock_columns(["Mã SP", "Màu", "Ngày kiểm", "XXL"], {"XL": "XXL"})[1]


def test_planner_row_requires_a_size_instead_of_defaulting_to_s():
    base = {"ma_sp": "miu70", "mau": "Đen", "size": "m", "ton_hien_tai": "", "ban_ngay_1": "2", "trang_thai_san_pham": ""}
    r = sales.parse_planner_row(base)
    assert (r["product_code"], r["size"], r["stock"], r["health"]) == ("MIU70", "M", None, "Mở bán")
    for patch in ({"size": ""}, {"size": "XXL"}, {"mau": ""}, {"trang_thai_san_pham": "Hot"}, {"hang_dang_ve": "1.5"}):
        with pytest.raises(ValueError):
            sales.parse_planner_row({**base, **patch})


# ---------------------------------------------------------------- sales import API

def preview(client, auth, rows, start, end, mode="replace", exported=None, status=200, name="orders.xlsx", data=None):
    form = {"period_start": start.isoformat(), "period_end": end.isoformat(), "mode": mode,
            "exported_at": exported or f"{(end + timedelta(days=1)).isoformat()}T08:00:00+07:00"}
    return ok(client.post(f"{P}/sales/preview", headers=auth, data=form,
                          files={"file": (name, data if data is not None else xlsx([HEAD, *rows]))}), status)


def confirm(client, auth, res, status=200):
    return ok(client.post(f"{P}/sales/{res['id']}/confirm", headers=auth), status)


def report(client, auth, **q):
    return ok(client.get(f"{P}/sales/report", headers=auth, params=q))


def test_sales_preview_confirm_report_replace_and_append(client, auth, make_user, db_session):
    d = date(2026, 10, 15)
    rows = [["Platform unique order identifier.", "", "", "", "", "", "", "", "", ""],
            order_line("O1", d, "Đen, M", 3), order_line("O2", d - timedelta(days=1), "Đen, M", 5),
            order_line("O3", d - timedelta(days=3), "Trắng phối đen, L", 7), order_line("O4", d, "Combo 3 áo, M", 2),
            order_line("O5", d, "Đen, S", 4, status="Đã hủy"), order_line("O6", d - timedelta(days=40), "Đen, M", 9)]
    res = preview(client, auth, rows, d - timedelta(days=6), d)
    assert res["errors"] == [] and res["count"] == 5 and res["out_of_period"] == 1
    assert res["summary"] == {"single": 15, "combo": 2, "unknown": 0, "excluded": 4}
    assert report(client, auth)["variants"] == []  # a preview changes nothing
    assert confirm(client, auth, res)["added"] == 5
    assert confirm(client, auth, res)["replayed"] is True
    rep = report(client, auth)
    assert rep["last_full_day"] == "2026-10-15"
    black = next(v for v in rep["variants"] if v["color"] == "Đen" and v["size"] == "M")
    assert (black["day1"], black["day2"], black["r2"], black["qty"]) == (5, 3, 4, 8)
    assert rep["issue_totals"] == {"combo": 2, "unknown": 0, "excluded": 4}
    # the viewed period changes the quantity, never the 2/7-day speed
    viewed = next(v for v in report(client, auth, date_from="2026-10-15", date_to="2026-10-15")["variants"] if v["color"] == "Đen")
    assert (viewed["qty"], viewed["r2"]) == (3, 4)
    # append: identical lines are skipped, a changed line is refused
    again = preview(client, auth, [order_line("O1", d, "Đen, M", 3), order_line("O9", d, "Đen, M", 1)], d, d, mode="append")
    appended = confirm(client, auth, again)
    assert (appended["added"], appended["skipped"], appended["replayed"]) == (1, 1, False)
    assert next(v for v in report(client, auth)["variants"] if v["color"] == "Đen" and v["size"] == "M")["day2"] == 4
    changed = preview(client, auth, [order_line("O1", d, "Đen, M", 8)], d, d, mode="append")
    confirm(client, auth, changed, 409)
    # replace deactivates the period only and keeps the earlier source rows
    replaced = preview(client, auth, [order_line("O1", d, "Đen, M", 10)], d, d)
    assert confirm(client, auth, replaced)["added"] == 1
    rep = report(client, auth)
    black = next(v for v in rep["variants"] if v["color"] == "Đen" and v["size"] == "M")
    assert (black["day1"], black["day2"]) == (5, 10)
    with db_session() as s:
        stored = s.scalars(select(SalesLine)).all()
        assert sum(1 for x in stored if not x.active) == 4 and "Buyer" not in str(stored[0].__dict__)
    ok(client.post(f"{P}/sales/sync", headers=make_user("w@x.vn", "warehouse"), json={"mode": "2"}), 403)


def test_sales_file_errors_block_the_import(client, auth):
    d = date(2026, 10, 15)
    no_key = [r[:3] + [""] + r[4:] for r in [order_line("O1", d)]]
    res = preview(client, auth, no_key, d, d, mode="append")
    assert any("Order Line ID" in e for e in res["errors"])
    confirm(client, auth, res, 422)
    dup = preview(client, auth, [order_line("O1", d), order_line("O1", d)], d, d)
    assert dup["duplicates"] == 1 and dup["errors"]
    r = client.post(f"{P}/sales/inspect", headers=auth, files={"file": ("x.xlsx", xlsx([["a", "b"], [1, 2]]))})
    assert r.status_code == 422 and "Order ID" in r.json()["detail"]["message"]
    preview(client, auth, [order_line("O1", d)], d, d - timedelta(days=1), status=422)


def test_export_with_rows_split_into_fragments_keeps_every_column(client, auth):
    """TikTok writes one logical row as several <row r="N"> elements."""
    values = [HEAD, order_line("F1", date(2026, 10, 15), "Đen, M", 6)]
    cells = lambda i, j, v: f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{v}</t></is></c>'  # noqa: E731
    xml = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dimension ref="A1"/><sheetData>'
           + "".join(f'<row r="{i}">{cells(i, j, v)}</row>' for i, r in enumerate(values, 1) for j, v in enumerate(r))
           + "</sheetData></worksheet>")
    base, out = io.BytesIO(xlsx([["x"]])), io.BytesIO()
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(out, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, xml if n == "xl/worksheets/sheet1.xml" else zin.read(n))
    name = "OrderSKUList-2026-10-16-08_00.xlsx"
    info = ok(client.post(f"{P}/sales/inspect", headers=auth, files={"file": (name, out.getvalue())}))
    assert (info["data_rows"], info["period_end"], info["exported_at"], info["stable_keys"]) == (1, "2026-10-15", "2026-10-16T08:00:00+07:00", True)
    res = preview(client, auth, [], date(2026, 10, 15), date(2026, 10, 15), data=out.getvalue(), name=name)
    assert res["summary"]["single"] == 6


def test_sync_keeps_stock_lifecycle_and_a_manually_set_abnormal_day(client, auth):
    d = date(2026, 10, 15)
    confirm(client, auth, preview(client, auth, [order_line("O1", d, "Đen, M", 14), order_line("O2", d - timedelta(days=5), "Đen, M", 14),
                                                 order_line("O3", d, "Đỏ, S", 2)], d - timedelta(days=6), d,
                                  exported="2026-10-15T09:00:00+07:00"))
    assert report(client, auth)["last_full_day"] == "2026-10-14"  # exported during the last day: that day is dropped
    confirm(client, auth, preview(client, auth, [order_line("O1", d, "Đen, M", 14), order_line("O3", d, "Đỏ, S", 2)], d, d))
    assert report(client, auth)["last_full_day"] == "2026-10-15"
    sync = lambda mode, **kw: client.post(f"{P}/sales/sync", headers=auth, json={"mode": mode, **kw})  # noqa: E731
    ok(sync("2", keys=[]), 422)
    ok(sync("2", keys=[{"sku": "MIU66", "color": "Tím", "size": "M"}]), 422)
    assert ok(sync("2"))["created"] == 2
    table = lambda: {(v["color"], v["size"]): v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}  # noqa: E731
    black = table()[("Đen", "M")]
    assert (black["day1"], black["day2"], black["stock"], black["health"], black["abnormal"]) == (0, 14, None, "Mở bán", False)
    ok(client.put(f"{P}/variants/{black['id']}", headers=auth,
                  json={"version": black["version"], "stock": 3, "health": "Tăng trưởng", "pilot_qty": 8}))
    one = [{"sku": "miu66", "color": "đen", "size": "M"}]
    ok(sync("7", keys=one))
    black = table()[("Đen", "M")]
    assert (black["abnormal"], black["manual_rate"], black["stock"], black["health"], black["pilot_qty"]) == (True, 4, 3, "Tăng trưởng", 8)
    ok(sync("2", keys=one))
    assert table()[("Đen", "M")]["abnormal"] is False  # the flag set by the 7-day transfer is undone
    black = table()[("Đen", "M")]
    ok(client.put(f"{P}/variants/{black['id']}", headers=auth, json={"version": black["version"], "abnormal": True, "manual_rate": 9}))
    assert ok(sync("2", keys=one))["kept_manual"] == 1
    black = table()[("Đen", "M")]
    assert (black["abnormal"], black["manual_rate"]) == (True, 9)  # a person's own flag survives


def test_colour_maps_are_editable_data(client, auth):
    maps = ok(client.get(f"{P}/color-maps", headers=auth))["maps"]
    assert "MIU66" in maps
    ok(client.put(f"{P}/color-maps", headers=auth, json={"maps": {"miu88": [["Đen tuyền", "Đen"]]}}))
    d = date(2026, 10, 15)
    res = preview(client, auth, [order_line("C1", d, "Đen tuyền, M", 1, name="Áo MIU88")], d, d)
    assert res["variants"][0]["color"] == "Đen"
    ok(client.put(f"{P}/color-maps", headers=auth, json={"maps": {"MIU88": [["", "Đen"]]}}), 422)


# ---------------------------------------------------------------- stock sheet & planner file

def add_skus(client, auth):
    ok(client.post(f"{P}/catalogue", headers=auth, json={"mode": "new", "product_code": "MIU66", "colors": ["Đen"], "sizes": ["S", "M"]}), 201)
    return {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}


def stock_file(*rows):
    return {"file": ("ton.xlsx", xlsx([["Mã sản phẩm", "Màu", "Ngày kiểm", "S", "M", "L", "XL"], *rows]))}


def test_stock_import_replaces_by_count_date_and_scopes_non_admins(client, auth, make_user):
    skus = add_skus(client, auth)
    today = vn_today()
    manager, keeper = make_user("m@x.vn", "manager"), make_user("w@x.vn", "warehouse")
    run = lambda who, rows, status=200, **form: ok(client.post(f"{P}/stock/preview", headers=who, data=form,  # noqa: E731
                                                               files=stock_file(*rows)), status)
    row = ["MIU66", "đen", today.strftime("%d/%m/%Y"), 11, 0, 4, ""]
    run(keeper, [row], 403)
    run(manager, [row], 403)  # a planner must name the SKUs
    run(manager, [row], 403, ids=f"[{skus['S']['id']}]", create_missing="true")
    scoped = run(manager, [row], ids=f"[{skus['S']['id']}]")
    assert [(r["size"], r["action"]) for r in scoped["rows"]] == [("S", "update")]
    full = run(auth, [row])
    assert {r["size"]: r["action"] for r in full["rows"]} == {"S": "update", "M": "update", "L": "unknown", "XL": "unknown"}
    assert ok(client.post(f"{P}/stock/{full['id']}/confirm", headers=auth))["count"] == 2
    ok(client.post(f"{P}/stock/{full['id']}/confirm", headers=auth))
    after = {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}
    assert (after["S"]["stock"], after["M"]["stock"], after["S"]["inventory_date"]) == (11, 0, today.isoformat())
    assert after["S"]["inbound"] == 0
    older = ["MIU66", "Đen", (today - timedelta(days=2)).strftime("%d/%m/%Y"), 99, 99, "", ""]
    res = run(auth, [older])
    # S and M are older than the stored count; the blank L / XL cells read as 0 but have no SKU: nothing is eligible
    assert {r["size"]: r["action"] for r in res["rows"]} == {"S": "older", "M": "older", "L": "unknown", "XL": "unknown"}
    assert res["count"] == 0 and res["errors"]
    ok(client.post(f"{P}/stock/{res['id']}/confirm", headers=auth), 422)
    create = run(auth, [row], create_missing="true")
    assert ok(client.post(f"{P}/stock/{create['id']}/confirm", headers=auth))["count"] == 4
    stale = run(auth, [["MIU66", "Đen", today.strftime("%d/%m/%Y"), 1, 1, 1, 1]])
    s = {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}["S"]
    ok(client.put(f"{P}/variants/{s['id']}", headers=auth, json={"version": s["version"], "stock": 5}))
    ok(client.post(f"{P}/stock/{stale['id']}/confirm", headers=auth), 409)
    bad = run(auth, [row, row])
    assert bad["errors"]
    ok(client.post(f"{P}/stock/{bad['id']}/confirm", headers=auth), 422)


def test_planner_file_adds_new_skus_only(client, auth):
    add_skus(client, auth)
    head = sales.PLANNER_COLUMNS
    new = ["MIU70", "Đỏ", "L", "2", "4", "", "6", "Tăng trưởng", "0", "0", "0"]
    exists = ["MIU66", "đen", "S", "1", "1", "5", "0", "Mở bán", "0", "0", "0"]
    send = lambda rows: ok(client.post(f"{P}/planner/preview", headers=auth, files={"file": ("kh.csv", csv_bytes([head, *rows]))}))  # noqa: E731
    bad = send([new, exists, ["MIU71", "Đỏ", "", "", "", "", "", "", "", "", ""]])
    assert len(bad["errors"]) == 2
    ok(client.post(f"{P}/planner/{bad['id']}/confirm", headers=auth), 422)
    good = send([new])
    assert ok(client.post(f"{P}/planner/{good['id']}/confirm", headers=auth))["count"] == 1
    v = next(v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"] if v["product_code"] == "MIU70")
    assert (v["stock"], v["inbound"], v["forecast"]["basis"]) == (None, 6, "CHƯA NHẬP TỒN")
    out = client.get(f"{P}/export/skus", headers=auth)
    assert out.text.lstrip("﻿").splitlines()[0] == ",".join(head)


def test_exports_neutralise_formulas_and_build_real_xlsx(client, auth):
    add_skus(client, auth)
    sku = ok(client.get(f"{P}/forecast", headers=auth))["items"][0]
    o = ok(client.post(f"{P}/orders", headers=auth, json={"supplier": "=cmd()", "requested_by": "Lan",
                                                          "lines": [{"variant_id": sku["id"], "qty": 3}]}), 201)
    flat = client.get(f"{P}/export/orders", headers=auth).text
    assert "'=cmd()" in flat and "SL đặt" in flat
    book = load_workbook(io.BytesIO(client.get(f"{P}/export/orders", headers=auth, params={"format": "xlsx", "order_id": o["id"]}).content))
    head, first = [list(r) for r in book.active.iter_rows(values_only=True)][:2]
    assert head[6:11] == ["S", "M", "L", "XL", "Tổng"] and first[2] == "'=cmd()" and first[10] == 3
    # the order list's supplier and status filters narrow the file the same way
    for params, rows in (({"supplier": "=cmd()"}, True), ({"supplier": "khác"}, False), ({"status": "Nháp"}, True), ({"status": "Tạm dừng"}, False)):
        assert (o["code"] in client.get(f"{P}/export/orders", headers=auth, params=params).text) is rows, params
    for kind in ("archived", "sales", "reconciliation", "production-report", "pending-production", "receiving"):
        ok_response = client.get(f"{P}/export/{kind}", headers=auth)
        assert ok_response.status_code == 200, kind
    assert client.get(f"{P}/export/nope", headers=auth).status_code == 404
    assert client.get(f"{P}/export/orders", headers=auth, params={"format": "pdf"}).status_code == 422


def test_order_export_over_10_mb_is_read_and_the_planner_box_points_to_the_right_page(client, auth):
    head = "Order ID,Order Status,Created Time,Quantity,Variation,Product Name,Ghi chu\n"
    row = '{n},Đã hoàn tất,01/12/2026 10:00:00,1,"Đen, M",Áo MIU01,' + "x" * 3000 + "\n"
    data = (head + "".join(row.format(n=n) for n in range(4000))).encode("utf-8-sig")
    assert len(data) > 10_000_000
    files = {"file": ("don.csv", data, "text/csv")}
    r = client.post("/api/production/sales/inspect", headers=auth, files=files)
    assert r.status_code == 200 and r.json()["data_rows"] == 4000, r.text[:300]
    r = client.post("/api/production/planner/preview", headers=auth, files=files)
    assert r.status_code == 422 and "Dữ liệu bán hàng" in r.text, r.text[:300]
