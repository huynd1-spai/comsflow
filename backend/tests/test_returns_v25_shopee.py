"""V25-style source files: Shopee exports (Vietnamese headers), the cancelled-order filter of TikTok failed-delivery files and the
"Vấn đề gửi hàng và kho vận" source. Synthetic files only; no real shop, buyer or order."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.engines import returns_intake as intake
from app.models_returns import ReturnCase
from app.models_returns_v25 import ReturnCaseExtras
from app.services.sheets import SheetError, read_workbook

from .test_returns import B, book, cases, mk_wh, ok, scan
from .test_returns_v25_ops import hub

VN = timezone(timedelta(hours=7))
RET_COLS = ["Mã số khiếu nại", "Mã đơn hàng", "Ngày đặt hàng", "Người Mua", "Tên sản phẩm", "SKU sản phẩm", "Phân loại hàng", "SKU phân loại", "Đơn Giá",
            "Thời gian khiếu nại", "Trạng thái Trả hàng/Hoàn tiền", "Số lượng Hoàn", "Phương án", "Lí do Trả hàng/Hoàn tiền", "Tổng số tiền Hoàn trả",
            "Trạng thái trả hàng", "Trạng thái trả hàng", "Thời gian hoàn trả hàng thành công", "Đơn vị vận chuyển trả hàng", "Mã vận đơn trả hàng",
            "Đơn vị vận chuyển giao hàng", "Mã vận đơn giao hàng", "Tổng Giá Trị"]
FAIL_COLS = ["Mã đơn hàng", "Mã Kiện Hàng", "Ngày đặt hàng", "Trạng Thái Đơn Hàng", "Mã vận đơn", "Đơn Vị Vận Chuyển", "Thời gian giao hàng",
             "Ngày hủy thành công", "SKU sản phẩm", "Tên sản phẩm", "SKU phân loại hàng", "Tên phân loại hàng", "Số lượng",
             "Số lượng sản phẩm được hoàn trả", "Tổng giá trị đơn hàng (VND)", "Người Mua", "Tên Người nhận"]


def returned(**kw):
    base = {"Mã số khiếu nại": "REQ-ONE", "Mã đơn hàng": "SHOPEE-ONE", "Ngày đặt hàng": "2026-11-08 10:58", "Người Mua": "buyer.fixture",
            "Tên sản phẩm": "Áo COMSFLOW MIU15", "SKU sản phẩm": "", "Phân loại hàng": "Đen, M", "SKU phân loại": "HH0284MIU15-008", "Đơn Giá": "100000.00",
            "Thời gian khiếu nại": "2026-11-19 00:00", "Trạng thái Trả hàng/Hoàn tiền": "Chờ bạn xác nhận hàng trả về", "Số lượng Hoàn": 1,
            "Phương án": "Trả hàng & Hoàn tiền", "Lí do Trả hàng/Hoàn tiền": "Size không vừa", "Tổng số tiền Hoàn trả": "300000.00",
            "Trạng thái trả hàng": "Không", "Thời gian hoàn trả hàng thành công": "2026-11-19 10:30", "Đơn vị vận chuyển trả hàng": "SPX",
            "Mã vận đơn trả hàng": "BACK-ONE", "Đơn vị vận chuyển giao hàng": "SPX", "Mã vận đơn giao hàng": "OUT-ONE", "Tổng Giá Trị": "300000.00"}
    base.update(kw)
    return base


def cancelled(**kw):
    base = {"Mã đơn hàng": "SHOPEE-FAIL", "Mã Kiện Hàng": "PKG-ONE", "Ngày đặt hàng": "2026-11-11 10:49", "Trạng Thái Đơn Hàng": "Đã hủy",
            "Mã vận đơn": "TRACK-ONE", "Đơn Vị Vận Chuyển": "SPX", "Thời gian giao hàng": "2026-11-11 17:22", "Ngày hủy thành công": "2026-11-19",
            "SKU sản phẩm": "", "Tên sản phẩm": "Áo COMSFLOW MIU07", "SKU phân loại hàng": "HH0284MIU07-003", "Tên phân loại hàng": "Đen, M",
            "Số lượng": "1", "Số lượng sản phẩm được hoàn trả": "0", "Tổng giá trị đơn hàng (VND)": "300000.00", "Người Mua": "buyer.fixture",
            "Tên Người nhận": "Người Nhận Giả"}
    base.update(kw)
    return base


def sheet(cols, *rows):
    out = [list(cols)]
    for r in rows:
        values, used = [], {}
        for c in cols:  # a repeated header takes the next value of the row ("Trạng thái trả hàng" twice)
            used[c] = used.get(c, 0) + 1
            values.append(r.get(c) if used[c] == 1 else r.get(f"{c}__{used[c]}"))
        out.append(values)
    return out


def shopee_returns(*rows):
    return sheet(RET_COLS, *rows)


def shopee_failed(*rows):
    return sheet(FAIL_COLS, *rows)


def up(client, h, wh, rows, kind, *, channel="shopee", shop="ShopeeShop", step="commit", mapping="", fingerprint="", name="nguon.xlsx", **options):
    """Preview / commit with the V25 import options (source_mode, logistics_group, logistics_confirmed, include_excluded) as form fields."""
    data = rows if isinstance(rows, bytes) else book(rows)
    form = {"kind": kind, "channel": channel, "shop": shop, "warehouse_id": str(wh), "mapping": mapping, "fingerprint": fingerprint,
            **{k: str(v) for k, v in options.items()}}
    return client.post(f"{B}/import/{step}", headers=h, files={"file": (name, data)}, data=form)


# ---------------------------------------------------------------- detection and the parser

def test_detection_is_by_headers_and_repeated_shopee_headers_are_kept():
    r = intake.analyze(shopee_returns(returned(**{"Trạng thái trả hàng__2": "Giao hàng hoàn trả thành công"})), "customer_return")
    assert r["shopee"] == "returns" and not r["fatal"] and not r["errors"] and r["headers"].count("Trạng thái trả hàng__2") == 1
    assert intake.analyze(shopee_failed(cancelled()), "delivery_failed")["shopee"] == "failed"
    assert intake.detect_shopee(["Order ID", "Quantity"]) == "" and intake.detect_shopee(["Mã đơn hàng", "Trạng thái đơn hàng", "Mã vận đơn", "Số lượng"]) == ""
    # a Shopee layout in the wrong source kind is refused with a message that says what to choose
    assert "Trả hàng/Hoàn tiền" in intake.analyze(shopee_returns(returned()), "delivery_failed")["fatal"]
    assert "đơn hủy" in intake.analyze(shopee_failed(cancelled()), "customer_return")["fatal"]
    # other files still need unique headers
    dup = [["Order ID", "Order ID", "Quantity", "Order Status"], ["A", "B", 1, "x"]]
    assert "duy nhất" in intake.analyze(dup, "delivery_failed")["fatal"]


def test_a_return_row_becomes_the_v25_line():
    r = intake.analyze(shopee_returns(returned(**{"Trạng thái trả hàng__2": "Giao hàng hoàn trả thành công"})), "customer_return")
    row = r["rows"][0]
    assert (row["request"], row["order"], row["seller_sku"], row["sku"], row["variant"], row["quantity"]) == ("REQ-ONE", "SHOPEE-ONE", "MIU15", "HH0284MIU15-008", "Đen, M", 1)
    assert row["tracking"] == "BACK-ONE" and row["meta"]["original_tracking"] == "OUT-ONE"           # the return code wins, the outbound one is kept
    assert (row["status"], row["type"], row["order_amount"], row["unit_amount"]) == ("Chờ bạn xác nhận hàng trả về", "Return and refund", 300000, 100000)
    assert row["requested"] == "2026-11-19T00:00:00+07:00" and row["source_carrier"] == "SPX"
    x = row["v25"]
    assert x["platform_return_reported"] is True and x["delivery_status"] == "Sàn báo đã trả nhưng ĐVVC chưa trả"
    assert x["buyer_username"] == "buyer.fixture" and x["reporting_date_source"] == "Time Requested" and x["product_code_source"] == "SKU phân loại"


def test_refund_only_and_rejected_requests_are_inferred_from_the_text():
    only = intake.analyze(shopee_returns(returned(**{"Phương án": "Hoàn tiền ngay", "Trạng thái Trả hàng/Hoàn tiền": "Đã hoàn tiền cho Người mua",
                                                     "Mã vận đơn trả hàng": ""})), "customer_return")["rows"][0]
    assert only["type"] == "Refund only" and only["status"] == "Completed" and only["substatus"] == "Đã hoàn tiền cho Người mua"
    assert only["v25"]["delivery_status"] == "" and only["v25"]["platform_return_reported"] is None
    both = intake.analyze(shopee_returns(returned(**{"Phương án": "Hoàn tiền ngay & trả hàng"})), "customer_return")["rows"][0]
    assert both["type"] == "Refund only"                                                                  # V25: no "trả hàng &" before the word
    mixed = intake.analyze(shopee_returns(returned(**{"Phương án": "Trả hàng và hoàn tiền"})), "customer_return")["rows"][0]
    assert mixed["type"] == "Return and refund"
    rejected = intake.analyze(shopee_returns(returned(**{"Trạng thái Trả hàng/Hoàn tiền": "Yêu cầu đã hủy"})), "customer_return")["rows"][0]
    assert rejected["status"] == "Refund rejected" and rejected["v25"]["delivery_status"] == ""


@pytest.mark.parametrize("patch", [{"Mã đơn hàng": ""}, {"Mã đơn hàng": "1.234E+18"}, {"Mã số khiếu nại": ""}, {"Số lượng Hoàn": "-1"}, {"Số lượng Hoàn": "x"},
                                   {"Thời gian khiếu nại": ""}, {"Thời gian khiếu nại": "2026-02-30 10:00"}, {"Tổng Giá Trị": "12.5"},
                                   {"Mã vận đơn trả hàng": "a!"}])
def test_malformed_shopee_rows_are_errors_not_guesses(patch):
    r = intake.analyze(shopee_returns(returned(**patch)), "customer_return")
    assert r["errors"] and not r["rows"], patch


def test_failed_rows_need_shipping_evidence_and_the_rest_is_excluded_not_errored():
    ok_row = cancelled()
    status_only = cancelled(**{"Mã đơn hàng": "SHOPEE-B", "Trạng Thái Đơn Hàng": "Giao hàng không thành công", "Thời gian giao hàng": ""})
    in_transit = cancelled(**{"Mã đơn hàng": "SHOPEE-C", "Trạng Thái Đơn Hàng": "Đang giao hàng"})
    never_shipped = cancelled(**{"Mã đơn hàng": "SHOPEE-D", "Thời gian giao hàng": "", "Mã vận đơn": ""})
    r = intake.analyze(shopee_failed(ok_row, status_only, in_transit, never_shipped), "delivery_failed")
    assert [x["order"] for x in r["rows"]] == ["SHOPEE-FAIL", "SHOPEE-B"] and not r["errors"]
    assert {e["code"] for e in r["excluded"]} == {"shopee_not_failed"} and len(r["excluded"]) == 2
    assert intake.exclusion_summary(r["excluded"])[0]["count"] == 1
    forced = intake.analyze(shopee_failed(in_transit), "delivery_failed", options={"include_excluded": True})
    assert forced["rows"][0]["logistics_group"] == "Ngoài điều kiện · Cần xác minh" and forced["rows"][0]["v25"]["delivery_status"] == "Cần xác minh kho vận"
    assert intake.analyze(shopee_failed(in_transit), "delivery_failed", options={"include_excluded": "yes"})["fatal"]
    row = r["rows"][0]
    assert row["request"] == "DF:SHOPEE-FAIL" and row["seller_sku"] == "MIU07" and row["v25"]["product_code_source"] == "SKU phân loại"
    assert row["v25"]["package_id"] == "PKG-ONE" and row["v25"]["reporting_date_source"] == "Cancelled Time" and row["quantity"] == 1
    assert row["meta"]["cancelled_at"].startswith("2026-11-19") and row["meta"]["shipped_at"].startswith("2026-11-11")


def test_unit_rows_are_summed_and_packages_stay_apart():
    three = intake.analyze(shopee_failed(cancelled(), cancelled(), cancelled()), "delivery_failed")
    assert len(three["rows"]) == 1 and three["rows"][0]["quantity"] == 3 and not three["errors"]
    other_variant = intake.analyze(shopee_failed(cancelled(), cancelled(**{"Tên phân loại hàng": "Trắng, M"})), "delivery_failed")
    assert len(other_variant["rows"]) == 2
    split = intake.analyze(shopee_failed(cancelled(), cancelled(**{"Mã Kiện Hàng": "PKG-OTHER", "Mã vận đơn": "TRACK-OTHER"})), "delivery_failed")
    assert len(split["rows"]) == 2 and {r["tracking"] for r in split["rows"]} == {"TRACK-ONE", "TRACK-OTHER"}
    clash = intake.analyze(shopee_failed(cancelled(), cancelled(**{"Tổng giá trị đơn hàng (VND)": "999"})), "delivery_failed")
    assert clash["errors"] and "mâu thuẫn" in clash["errors"][0]["message"]


def test_product_code_comes_from_the_sku_the_variation_or_the_name():
    code = intake.shopee_product_code
    assert code("ABC-1", "HH-MIU07-1", "Áo MIU99") == ("ABC-1", "SKU sản phẩm")
    assert code("", "HH0284MIU07-003", "Áo") == ("MIU07", "SKU phân loại")
    assert code("", "ZZ-1", "Áo COMSFLOW MAN12 đen") == ("MAN12", "Tên sản phẩm")
    assert code("", "ZZ-1", "Áo trơn") == ("ZZ-1", "SKU phân loại")
    temp, source = code("", "", "Áo không có mã A")
    assert temp.startswith("Chưa có SKU") and source == "Định danh tạm từ tên sản phẩm" and code("", "", "Áo không có mã A")[0] == temp
    assert code("", "", "Áo không có mã B")[0] != temp
    with pytest.raises(ValueError):
        code("", "", "")


# ---------------------------------------------------------------- the whole flow through the API

def test_shopee_returns_commit_preview_fingerprint_and_the_stored_extras(client, auth, db_session):
    wh = mk_wh(client, auth)
    rows = shopee_returns(returned(**{"Trạng thái trả hàng__2": "Giao hàng hoàn trả thành công"}),
                          returned(**{"Mã số khiếu nại": "REQ-TWO", "Mã đơn hàng": "SHOPEE-TWO", "Phương án": "Hoàn tiền ngay", "Mã vận đơn trả hàng": "",
                                      "Mã vận đơn giao hàng": "OUT-TWO", "Trạng thái Trả hàng/Hoàn tiền": "Đã hoàn tiền cho Người mua"}))
    data = book(rows)
    p = ok(up(client, auth, wh, data, "customer_return", step="preview"))
    assert p["can_commit"] and p["shopee"] == "returns" and p["summary"]["requests"] == 2 and p["summary"]["new_requests"] == 2 and not p["tiktok"]
    assert cases(client, auth) == []                                                                    # a preview writes nothing
    assert up(client, auth, wh, data, "customer_return", channel="tiktok", step="preview").status_code == 422     # wrong marketplace
    assert up(client, auth, wh, data, "delivery_failed", step="preview").status_code == 422                       # wrong source kind
    r = ok(up(client, auth, wh, data, "customer_return", fingerprint=p["fingerprint"]))
    assert (r["created"], r["updated"]) == (2, 0)
    by = {c["external_id"]: c for c in cases(client, auth)}
    one, two = by["REQ-ONE"], by["REQ-TWO"]
    assert one["tracking_codes"] == ["BACK-ONE"] and one["obligation"] == "required" and one["primary_state"] == "needs_check" and one["order_channel"] == "shopee"
    assert (two["obligation"], two["primary_state"], two["refund_only"]) == ("not_required", "not_required", True)
    assert one["items"][0]["product_code"] == "MIU15" and one["order_amount"] == 300000
    with db_session() as s:
        e = s.scalar(select(ReturnCaseExtras).join(ReturnCase, ReturnCase.id == ReturnCaseExtras.case_id).where(ReturnCase.external_id == "REQ-ONE"))
        assert e.buyer_username == "buyer.fixture" and e.platform_return_reported is True and e.delivery_status == "Sàn báo đã trả nhưng ĐVVC chưa trả"
        assert e.v25_return_tracking_id == "BACK-ONE" and e.v25_tracking_id == "OUT-ONE" and e.source_return_logistics_status == "Không · Giao hàng hoàn trả thành công"
        e.delivery_status = "Đang đòi đơn"                                                              # work done on the case after the import
        s.commit()
    # the same file again is reused; a changed file never overwrites the follow-up
    assert ok(up(client, auth, wh, data, "customer_return"))["reused"]
    changed = shopee_returns(returned(**{"Trạng thái trả hàng__2": "Giao hàng hoàn trả thành công", "Lí do Trả hàng/Hoàn tiền": "Lỗi hàng"}))
    ok(up(client, auth, wh, changed, "customer_return"))
    case = hub(client, auth, q="REQ-ONE")["items"][0]
    assert case["extras"]["delivery"]["status"] == "Đang đòi đơn" and case["hub"]["reported"] and case["reason_text"] == "Lỗi hàng"
    assert case["extras"]["buyer_username"] == "buyer.fixture"
    # the platform's own return and outbound codes both find the parcel at the scan
    assert ok(scan(client, auth, "OUT-ONE", wh))["outcome"] == "received"


def test_shopee_failed_delivery_import_and_scan(client, auth):
    wh = mk_wh(client, auth)
    rows = shopee_failed(cancelled(), cancelled(), cancelled(**{"Tên phân loại hàng": "Trắng, M"}),
                         cancelled(**{"Mã đơn hàng": "SHOPEE-NOT", "Trạng Thái Đơn Hàng": "Đang giao hàng"}))
    p = ok(up(client, auth, wh, rows, "delivery_failed", step="preview"))
    assert p["summary"]["excluded"] == 1 and p["excluded"][0]["code"] == "shopee_not_failed" and p["summary"]["requests"] == 1
    r = ok(up(client, auth, wh, rows, "delivery_failed", fingerprint=p["fingerprint"]))
    assert r["created"] == 1 and r["excluded"] == 1
    c = cases(client, auth)[0]
    assert c["external_id"] == "DF:SHOPEE-FAIL" and c["workflow"] == "delivery_failed" and c["expected_qty"] == 3 and c["obligation"] == "required"
    assert c["primary_state"] == "needs_check" and datetime.fromisoformat(c["cancelled_at"]).astimezone(VN).date().isoformat() == "2026-11-19"
    got = hub(client, auth, q="SHOPEE-FAIL")["items"][0]
    assert got["extras"]["package_id"] == "PKG-ONE" and got["report_date"]["source"] == "Cancelled Time" and got["extras"]["customer_name"] == "Người Nhận Giả"
    assert ok(scan(client, auth, "SHOPEE-FAIL", wh))["outcome"] == "received"                          # the order code finds it too
    # the user may import the excluded row: it waits for a manager's verification
    forced = ok(up(client, auth, wh, rows, "delivery_failed", include_excluded="true"))
    assert forced["created"] == 1 and forced["updated"] == 0
    extra = hub(client, auth, q="SHOPEE-NOT")["items"][0]
    assert extra["extras"]["delivery"]["status"] == "Cần xác minh kho vận" and extra["extras"]["logistics_import_group"] == "Ngoài điều kiện · Cần xác minh"
    assert extra["hub"]["needs_followup"]


def test_xls_named_xlsx_and_decimal_money_text_are_accepted():
    wb = Workbook()
    for row in shopee_returns(returned()):
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    assert read_workbook(out.getvalue(), "Shopee.xls")[0]["rows"][1][1] == "SHOPEE-ONE"
    with pytest.raises(SheetError):
        read_workbook(b"\xd0\xcf\x11\xe0 old binary", "old.xls")
    assert intake.shopee_money("300000.00") == 300000 and intake.shopee_money("1.500.000") == 1500000 and intake.shopee_money("") is None
    with pytest.raises(ValueError):
        intake.shopee_money("100.5")


# ---------------------------------------------------------------- TikTok failed-delivery files and the logistics source

TT_FAIL = ["Order ID", "Order Status", "Order Substatus", "Cancel Reason", "Cancelled Time", "Created Time", "Shipped Time", "Quantity", "Seller SKU",
           "Order Amount", "Tracking ID"]


def tt_fail(order, status="Đã hủy", sub="Giao thất bại", reason="Giao gói hàng thất bại", cancelled="18/11/2026 10:00:00", created="10/11/2026 08:00:00",
            shipped="12/11/2026 10:11:56", tracking="GHN200000001"):
    return [order, status, sub, reason, cancelled, created, shipped, "1", "MIU25-SET", "77.900", tracking]


def test_tiktok_failed_orders_follow_the_v25_cancelled_order_filter():
    rows = [TT_FAIL, tt_fail("O1"), tt_fail("O2", reason="Khách đổi ý", shipped="12/11/2026 10:11:56"),
            tt_fail("O3", reason="Khách đổi ý", shipped=""), tt_fail("O4", status="Đã vận chuyển", sub="Đang trung chuyển", cancelled="")]
    r = intake.analyze(rows, "delivery_failed")
    assert [x["order"] for x in r["rows"]] == ["O1", "O2"] and not r["errors"]
    assert {(e["code"], e["status"]) for e in r["excluded"]} == {("cancelled_before_shipping", "Đã hủy"), ("not_cancelled", "Đã vận chuyển")}
    everything = intake.analyze(rows, "delivery_failed", options={"include_excluded": True})
    assert len(everything["rows"]) == 4 and not everything["excluded"]
    # without the Shipped Time column the rule cannot be evaluated: nothing is dropped (previous behaviour)
    plain = intake.analyze([["Order ID", "Order Status", "Cancel Reason", "Quantity", "Cancelled Time"], ["O9", "Delivery Failed", "x", "1", "18/11/2026 10:00:00"]], "delivery_failed")
    assert len(plain["rows"]) == 1 and not plain["excluded"]


def test_logistics_issue_source_needs_confirmation_and_labels_the_group(client, auth):
    wh = mk_wh(client, auth)
    rows = book([TT_FAIL, tt_fail("L1", status="Đã vận chuyển", sub="Đang trung chuyển", reason="", cancelled="\t", created="10/11/2026 23:59:59\t"),
            tt_fail("L2", status="Đã vận chuyển", sub="Đang trung chuyển", reason="", cancelled="", created="11/11/2026 00:00:00", tracking="GHN200000002")])   # one set of bytes: a new workbook carries a new timestamp
    bad = up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", step="preview", source_mode="logistics")
    assert bad.status_code == 422 and "xác nhận" in bad.json()["detail"]["message"].lower()
    assert up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", step="preview", source_mode="x").status_code == 422
    assert up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", step="preview", source_mode="logistics",
              logistics_confirmed="true", logistics_group="khong-co").status_code == 422
    # as a normal file both rows are excluded (not cancelled); in the logistics source they are the point of the file
    assert ok(up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", step="preview"))["summary"]["excluded"] == 2
    p = ok(up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", step="preview", source_mode="logistics",
               logistics_confirmed="true", logistics_group="returning"))
    assert p["summary"]["excluded"] == 0 and p["summary"]["requests"] == 2 and p["options"]["source_mode"] == "logistics"
    r = ok(up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", source_mode="logistics", logistics_confirmed="true",
              logistics_group="delivery_failed"))
    assert r["created"] == 2
    items = hub(client, auth)["items"]
    assert {i["extras"]["logistics_import_group"] for i in items} == {"Giao hàng đến khách hàng không thành công"}
    assert all(i["report_date"]["source"] == "Created Time" and i["report_date"]["fallback"] for i in items)       # dated by creation, flagged
    assert all(i["hub"]["needs_followup"] for i in items)                                                         # a logistics problem is chased
    assert sorted(i["report_date"]["day"] for i in items) == ["2026-11-10", "2026-11-11"]
    # the same file read as a standard file is another import (the options are part of its identity)
    again = ok(up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", source_mode="logistics", logistics_confirmed="true",
                  logistics_group="delivery_failed"))
    assert again["reused"]
    returning = ok(up(client, auth, wh, rows, "delivery_failed", channel="tiktok", shop="TTShop", source_mode="logistics", logistics_confirmed="true",
                      logistics_group="returning"))
    assert not returning["reused"]
