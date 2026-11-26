"""Pure rules of the returns module (no database): source parsing, derived facts, primary state, inspection."""
from datetime import date

import pytest

from app.engines import returns as eng
from app.engines import returns_facts as facts
from app.engines import returns_intake as intake

# Column names of a TikTok "return / refund" export, with the outbound tracking column FIRST (the order that broke the old parser).
TT_HEAD = ["Return Order ID", "Order ID", "SKU ID", "Seller SKU", "Product Name", "SKU Name", "Return Quantity",
           "Original Logistics Tracking ID", "Return Logistics Tracking ID", "Time Requested", "Return Status", "Return Sub Status",
           "Return Type", "Order Amount", "Return unit price", "Return Reason"]


def tt_row(request="4000000000000000001", order="586000000000000001", sku="1700000000000000001", seller="MIU25-SET", qty="2",
           original="862000000001", tracking="862000000999", when="18/11/2026 10:00:00", status="Request approved", sub="",
           kind="Return and refund", amount="199.000", unit="99.000", reason="Item too big or too small"):
    return [request, order, sku, seller, "Áo khoác MIU25", "Đen, M", qty, original, tracking, when, status, sub, kind, amount, unit, reason]


def parse(rows, kind="customer_return", head=TT_HEAD, mapping=None):
    return intake.analyze([head, *rows], kind, mapping)


# ---------------------------------------------------------------- the reported parser bug

def test_tiktok_return_columns_are_matched_by_full_name_never_by_substring():
    r = parse([tt_row(), tt_row(request="4000000000000000002", sku="1700000000000000002", seller="MIU88-X", qty="1",
                                tracking="862000000777", when="19/11/2026 10:00:00", reason="Poor quality")])
    assert not r["fatal"] and not r["errors"] and r["tiktok"]
    assert r["mapping"]["tracking"] == "Return Logistics Tracking ID"          # never the "Original ..." outbound code
    assert r["mapping"]["originalTracking"] == "Original Logistics Tracking ID"
    assert r["mapping"]["request"] == "Return Order ID" and r["mapping"]["requested"] == "Time Requested"
    a, b = r["rows"]
    assert (a["request"], b["request"]) == ("4000000000000000001", "4000000000000000002")   # two requests stay two cases
    assert a["order"] == b["order"] == "586000000000000001"
    assert (a["tracking"], b["tracking"]) == ("862000000999", "862000000777")
    assert a["meta"]["original_tracking"] == "862000000001"
    assert (a["seller_sku"], a["sku"], a["variant"], a["quantity"]) == ("MIU25-SET", "1700000000000000001", "Đen, M", 2)
    assert a["requested"] == "2026-11-18T10:00:00+07:00" and a["status"] == "Request approved"
    assert a["order_amount"] == 199000 and a["unit_amount"] == 99000


@pytest.mark.parametrize("value", [586000000000000001, 5.86e17, "5.86E+17", "5,86E+17", True, "mã có dấu", ""])
def test_identifiers_never_lose_or_invent_digits(value):
    with pytest.raises(ValueError):
        intake.identifier(value, required=True)


def test_identifiers_accept_exact_text_and_small_excel_numbers():
    assert intake.identifier("  000586000000000001 ") == "000586000000000001"
    assert intake.identifier(2600000001.0) == "2600000001"
    assert intake.identifier(None) == ""


def test_dates_and_money_are_strict():
    assert intake.parse_date("5/1/2026") == "2026-01-05T00:00:00+07:00"
    assert intake.parse_date("2026-11-18 08:30:00") == "2026-11-18T08:30:00+07:00"
    assert intake.parse_date("2026-11-18T01:30:00Z") == "2026-11-18T08:30:00+07:00"
    assert intake.parse_date("46344") == "2026-11-18T00:00:00+07:00"
    assert intake.parse_date("") is None
    for bad in ("31/02/2026", "18-11-2026", "hôm qua"):
        with pytest.raises(ValueError):
            intake.parse_date(bad)
    assert intake.money("1.234.567 ₫") == 1234567 and intake.money(0) == 0 and intake.money("") is None
    for bad in ("199,000", "12.5", -1, 1.5):
        with pytest.raises(ValueError):
            intake.money(bad)


def test_ambiguous_columns_need_a_manual_mapping():
    head = ["Return Order ID", "Order ID", "Quantity", "Return Quantity", "Time Requested", "Return Status", "Return Type"]
    row = ["R1", "O1", "5", "1", "18/11/2026", "Approved", "Return and refund"]
    r = parse([row], head=head)
    assert r["ambiguous"]["quantity"] == ["Quantity", "Return Quantity"] and "Có nhiều cột" in r["errors"][0]["message"]
    r = parse([row], head=head, mapping={"quantity": "Return Quantity"})
    assert not r["errors"] and r["rows"][0]["quantity"] == 1


def test_exact_copies_are_dropped_and_contradictions_reject_the_whole_request():
    r = parse([tt_row(), tt_row()])
    assert r["duplicates"] == 1 and len(r["rows"]) == 1 and not r["errors"]
    r = parse([tt_row(), tt_row(qty="1")])                                       # same SKU line twice with another quantity
    assert not r["rows"] and len(r["errors"]) == 2
    r = parse([tt_row(), tt_row(sku="1700000000000000009", seller="X", status="Rejected")])
    assert not r["rows"] and len(r["errors"]) == 2


def test_header_may_follow_title_lines_and_file_level_problems_are_fatal():
    r = intake.analyze([["Báo cáo trả hàng"], [], TT_HEAD, tt_row()], "customer_return")
    assert not r["fatal"] and len(r["rows"]) == 1 and r["rows"][0]["row"] == 4
    assert "Không tìm thấy dòng tiêu đề" in intake.analyze([["a", "b"], ["1", "2"]], "customer_return")["fatal"]
    assert "không có dòng dữ liệu" in intake.analyze([TT_HEAD], "customer_return")["fatal"]


def test_delivery_failed_uses_order_status_and_builds_the_request_id():
    head = ["Order ID", "Order Status", "Order Substatus", "Quantity", "Tracking ID", "Created Time", "Cancelled Time", "Cancel Reason", "Handover Time"]
    row = ["586000000000000005", "Cancelled", "Delivery failed", "1", "862000000005", "10/11/2026 09:00:00", "15/11/2026 09:00:00",
           "Giao hàng thất bại", "11/11/2026 08:00:00"]
    r = parse([row], "delivery_failed", head)
    x = r["rows"][0]
    assert x["request"] == "DF:586000000000000005" and x["type"] == "Giao hàng thất bại"
    assert x["requested"] == "2026-11-15T09:00:00+07:00"                          # falls back to the cancel time


def test_warehouse_receipt_rows():
    head = ["Mã vận đơn", "Mã đơn hàng", "SKU", "Số lượng", "Thời gian nhận", "Nhân viên", "Người giao hàng"]
    r = parse([["862000000999", "", "MIU25-SET", "2", "20/11/2026 15:00:00", "Lan", "Tuấn"], ["", "", "A", "1", "20/11/2026", "", ""]],
              "warehouse_receipt", head)
    assert r["rows"][0]["received_at"] == "2026-11-20T15:00:00+07:00" and r["rows"][0]["courier"] == "Tuấn"
    assert "Cần mã vận đơn hoặc mã đơn hàng" in r["errors"][0]["message"]


# ---------------------------------------------------------------- facts

def src(status="Approved", type_="Return and refund", sub="", **meta):
    return {"item_key": "k", "status": status, "substatus": sub, "type": type_, "quantity": 2, "unit_amount": 50000, "order_amount": 120000, "meta": meta}


@pytest.mark.parametrize("rows,workflow,obligation,shipping", [
    ([src(type_="Return and refund")], "customer_return", "required", "unknown"),
    ([src(type_="Refund only")], "customer_return", "not_required", "unknown"),
    ([src(status="Request rejected")], "customer_return", "not_required", "unknown"),
    ([src(status="Cancelled")], "customer_return", "not_required", "unknown"),
    ([src(sub="Awaiting buyer shipment")], "customer_return", "required", "awaiting_customer"),
    ([src(sub="Returning in transit")], "customer_return", "required", "returning"),
    ([src(status="Chờ", type_="Khác")], "customer_return", "verify", "unknown"),
    ([src(status="Cancelled before shipment", type_="")], "delivery_failed", "not_required", "cancelled_before_handover"),
    ([src(status="Cancelled", type_="Giao hàng thất bại")], "delivery_failed", "verify", "unknown"),   # a word is no proof
    ([src(status="Cancelled", type_="", handed_at="2026-11-11T08:00:00+07:00")], "delivery_failed", "required", "failed"),
    ([src(status="Delivery failed", type_="")], "delivery_failed", "required", "failed"),
    ([src(status="Đang hoàn", type_="")], "delivery_failed", "required", "returning"),
    ([src(status="Lost in transit", type_="")], "delivery_failed", "required", "reported_lost"),
    ([src(status="Return delivered", type_="")], "delivery_failed", "required", "delivered"),
])
def test_obligation_and_shipping_state(rows, workflow, obligation, shipping):
    d = facts.derive_facts(rows, workflow)
    assert (d["obligation"], d["shipping_state"]) == (obligation, shipping)


def test_money_is_only_taken_when_the_lines_agree():
    d = facts.derive_facts([src(refund_amount=100000), src(refund_amount=100000)])
    assert d["order_amount"] == 120000 and d["refund_amount"] == 100000 and d["goods_value"] == 200000 and not d["financial_conflict"]
    d = facts.derive_facts([src(), {**src(), "order_amount": 999}])
    assert d["order_amount"] is None and d["financial_conflict"]


@pytest.mark.parametrize("kw,expected", [
    (dict(processing_status="completed"), "closed"), (dict(processing_status="lost"), "lost"),
    (dict(no_return_required=True), "not_required"), (dict(no_return_required=True, has_receipt=True), "verify"),
    (dict(data_conflict=True, has_receipt=True), "verify"), (dict(has_receipt=True, shipping_state="returning"), "received"),
    (dict(shipping_state="returning"), "in_transit"), (dict(shipping_state="awaiting_customer"), "awaiting_customer"),
    (dict(shipping_state="reported_lost"), "suspected_lost"), (dict(processing_status="suspected_lost"), "suspected_lost"),
    (dict(obligation="required"), "needs_check"), (dict(obligation="verify"), "verify"),
])
def test_primary_state_order_of_checks(kw, expected):
    base = dict(processing_status="pending", no_return_required=False, has_receipt=False, data_conflict=False, shipping_state="unknown",
                obligation="required")
    assert facts.primary_state(**{**base, **kw}) == expected


def test_source_merge_keeps_known_values_and_real_zeros():
    old = [{"item_key": "a", "status": "s1", "substatus": "", "type": "t", "tracking": "T1", "order_amount": 5, "meta": {"reason": "x", "refund_amount": 9}},
           {"item_key": "b", "status": "s1", "substatus": "", "type": "t", "tracking": "", "order_amount": 5, "meta": {}}]
    new = [{"item_key": "a", "status": "s2", "substatus": "", "type": "t", "tracking": "", "order_amount": None, "meta": {"reason": "", "refund_amount": 0}}]
    merged = {r["item_key"]: r for r in facts.merge_source(old, new)}
    assert set(merged) == {"a", "b"} and merged["b"]["status"] == "s2"
    assert merged["a"]["tracking"] == "T1" and merged["a"]["order_amount"] == 5 and merged["a"]["meta"] == {"reason": "x", "refund_amount": 0}
    changed = {(c["field"], c["financial"]) for c in facts.source_changes(old, list(merged.values()))}
    assert ("status", False) in changed and ("refund_amount", True) in changed


def test_reason_groups():
    assert facts.classify_reason("Item too big or too small") == "size"
    assert facts.classify_reason("Poor quality") == "quality"
    assert facts.classify_reason("Wrong size and damaged") == "other"            # two groups: never guessed
    assert facts.classify_reason("") == "other"


# ---------------------------------------------------------------- inspection and guards

ITEMS = [{"id": 1, "qty_expected": 2, "product_code": "A"}, {"id": 2, "qty_expected": 1, "product_code": "B"}]


def lines(first, second, **kw):
    return [{"id": 1, "quantity": first, **kw.get("a", {})}, {"id": 2, "quantity": second, **kw.get("b", {})}]


def test_inspection_rules():
    assert eng.validate_inspection(ITEMS, lines(2, 1), "full", True) == []
    assert "đủ mọi SKU" in eng.validate_inspection(ITEMS, lines(2, 1)[:1], "full", True)[0]
    assert eng.validate_inspection(ITEMS, lines(1, 1), "full", True)
    assert eng.validate_inspection(ITEMS, lines(2, 1), "short", True)
    assert eng.validate_inspection(ITEMS, lines(0, 1), "empty", True)
    assert eng.validate_inspection(ITEMS, lines(1, 1, a={"condition": "full"}), "damaged", True)
    assert eng.validate_inspection(ITEMS, lines(1, 0), "full", False) == []        # a single parcel need not hold everything
    assert eng.validate_inspection(ITEMS, lines(2, 1, a={"qty_good": 3}), "full", True)


def test_inspection_result_and_parcel_aggregation():
    state, out = eng.inspection_result(ITEMS, "full", lines(2, 1, b={"condition": "dirty"}))
    assert state == "dirty" and [x["condition"] for x in out] == ["full", "dirty"]
    obs = [{"condition": "full", "lines": lines(1, 0)}]
    state, q = eng.aggregate_parcels(ITEMS, obs, partial=True)
    assert state == "pending" and [x["quantity"] for x in q] == [1, 0]
    obs.append({"condition": "full", "lines": lines(1, 1)})
    state, q = eng.aggregate_parcels(ITEMS, obs, partial=False)
    assert state == "full" and [x["quantity"] for x in q] == [2, 1]
    state, _ = eng.aggregate_parcels(ITEMS, obs[:1], partial=False)
    assert state == "short"


def test_stock_split():
    assert eng.stock_split(2, 3, True, None, False) == (2, 0, 1)
    assert eng.stock_split(2, 2, False, None, False) == (0, 2, 0)
    assert eng.stock_split(3, 3, False, 1, False) == (1, 2, 0)
    assert eng.stock_split(1, 3, True, None, True) == (1, 0, 0)                    # partial: nothing is "missing" yet


def test_processing_guards_and_claims():
    base = dict(has_paid_claim=False, has_open_claim=False, no_physical_return=False, inspection_status="full", inspection_partial=False,
                inspection_stale=False, parcels_total=1, parcels_received=1, has_receipt=True)
    assert eng.processing_errors("completed", **base) is None
    assert eng.processing_errors("compensated", **base)
    assert eng.processing_errors("compensated", **{**base, "has_paid_claim": True}) is None
    assert eng.processing_errors("completed", **{**base, "has_open_claim": True})
    assert eng.processing_errors("completed", **{**base, "inspection_stale": True})
    assert eng.processing_errors("completed", **{**base, "inspection_status": "pending", "no_physical_return": True}) is None
    assert eng.processing_errors("lost", **{**base, "inspection_status": "pending"}) is None     # otherwise free
    ok = eng.claim_errors("open", "Kiện bị rách hộp", 100, None, None, None)
    assert ok == []
    assert eng.claim_errors("paid", "Kiện bị rách hộp", 100, 100, None, None)
    assert eng.claim_errors("won", "Kiện bị rách hộp", 100, 100, 50, None)
    assert eng.claim_errors("open", "ngắn", None, None, None, None)
    assert eng.claim_errors("paid", "Kiện bị rách hộp", 100, 100, 100, date(2026, 11, 20)) == []
