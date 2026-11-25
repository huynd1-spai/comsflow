"""Pure rules of the returns module (no DB): state machine, inspection invariants, rates, ageing, import header mapping."""
from datetime import date, datetime, timezone

from app.engines import returns as eng
from app.engines import returns_import as imp

COND = {1: {"label": "Nguyên vẹn", "restockable": True, "default_disposition": "restock"},
        2: {"label": "Hư hỏng", "restockable": False, "default_disposition": "scrap"}}


def item(**kw):
    base = {"product_code": "MIU25", "variation": "", "qty_expected": 2, "qty_received": 2, "qty_good": 2, "qty_damaged": 0, "qty_missing": 0,
            "condition_id": 1, "disposition": "pending", "restocked_qty": 0}
    return {**base, **kw}


def test_state_machine_allows_only_the_documented_flow():
    ok = [("expected", "received"), ("received", "inspecting"), ("inspecting", "inspected"), ("inspected", "resolved"), ("resolved", "closed"),
          ("expected", "cancelled"), ("inspected", "inspecting"), ("resolved", "inspected")]
    for a, b in ok:
        assert eng.can_transition(a, b), (a, b)
    bad = [("expected", "inspected"), ("received", "resolved"), ("inspected", "cancelled"), ("resolved", "cancelled"), ("closed", "resolved"),
           ("closed", "inspected"), ("cancelled", "received"), ("received", "closed")]
    for a, b in bad:
        assert not eng.can_transition(a, b), (a, b)


def test_physical_and_variance():
    it = item(qty_expected=5, qty_received=4, qty_good=2, qty_damaged=1, qty_missing=1)
    assert eng.physical_qty(it) == 3 and eng.variance(it) == -2
    assert eng.variance(item(qty_expected=0, qty_good=1, qty_received=1)) == 1


def test_inspection_validation_collects_every_problem():
    assert eng.validate_inspection([item()], COND) == []
    errs = eng.validate_inspection([item(qty_good=1), item(product_code="B", condition_id=None), item(product_code="C", qty_damaged=-1, qty_received=1, qty_good=2)], COND)
    assert len(errs) == 3
    assert "phải bằng số thực nhận" in errs[0] and "chưa chọn tình trạng" in errs[1] and "không âm" in errs[2]
    assert eng.validate_inspection([], COND)[0].startswith("Kiện chưa có dòng hàng")
    assert eng.validate_inspection([item(condition_id=99)], COND)[0].endswith("không tồn tại.")
    # nothing received: no condition needed
    assert eng.validate_inspection([item(qty_received=0, qty_good=0, condition_id=None)], COND) == []


def test_default_disposition_rules():
    assert eng.apply_default_disposition(item(), COND[1]) == "restock"
    assert eng.apply_default_disposition(item(condition_id=2, qty_good=0, qty_damaged=2), {**COND[2], "default_disposition": "scrap"}) == "scrap"
    assert eng.apply_default_disposition(item(qty_good=0, qty_missing=2), COND[1]) == "pending"          # restock default but nothing good
    assert eng.apply_default_disposition(item(disposition="repair"), COND[1]) == "repair"               # a decision already taken is kept
    assert eng.apply_default_disposition(item(), {"restockable": False, "default_disposition": "restock"}) == "pending"


def test_disposition_and_restock_limits():
    assert eng.restock_remaining(item(qty_good=5, restocked_qty=2)) == 3
    assert eng.restock_remaining(item(qty_good=2, restocked_qty=3)) == 0
    assert eng.validate_disposition(item(), "restock", COND[1]) is None
    assert "không được phép nhập lại kho" in eng.validate_disposition(item(condition_id=2), "restock", COND[2])
    assert "không có hàng tốt" in eng.validate_disposition(item(qty_good=0, qty_received=0), "restock", COND[1])
    assert "đã nhập kho 1" in eng.validate_disposition(item(restocked_qty=1), "scrap", COND[1])
    assert eng.validate_disposition(item(), "scrap", None) is None


def test_resolve_needs_decisions_and_full_restock():
    assert len(eng.validate_resolve([item(), item(disposition="scrap")])) == 1
    assert "còn 1" in eng.validate_resolve([item(disposition="restock", restocked_qty=1)])[0]
    assert eng.validate_resolve([item(disposition="restock", restocked_qty=2), item(disposition="claim")]) == []


def test_claim_validation():
    assert eng.validate_claim(1000, "ảnh") == []
    assert len(eng.validate_claim(0, "")) == 2 and len(eng.validate_claim("1000", "x")) == 1
    assert eng.CLAIM_TRANSITIONS["none"] == {"filed"} and "paid" in eng.CLAIM_TRANSITIONS["approved"] and not eng.CLAIM_TRANSITIONS["paid"]


def test_rates_and_none_without_sales():
    assert eng.rate(5, 20) == 0.25 and eng.rate(5, 0) is None and eng.pct(1, 3) == 0.3333 and eng.pct(1, 0) is None


def test_ageing_buckets_edges():
    assert [eng.ageing_bucket(d) for d in (0, 3, 4, 7, 8, 14, 15, 30, 31, 400)] == ["0-3", "0-3", "4-7", "4-7", "8-14", "8-14", "15-30", "15-30", ">30", ">30"]
    b = {x["bucket"]: x["count"] for x in eng.ageing_buckets([0, 1, 5, 20, 100, -2])}
    assert b == {"0-3": 3, "4-7": 1, "8-14": 0, "15-30": 1, ">30": 1}


def test_days_and_week_start():
    assert eng.days_between(date(2026, 11, 1), date(2026, 11, 11)) == 10
    assert eng.days_between(datetime(2026, 11, 1, 23, tzinfo=timezone.utc), datetime(2026, 11, 2, 1, tzinfo=timezone.utc)) == 1
    assert eng.days_between(None, date(2026, 1, 1)) == 0 and eng.days_between(date(2026, 11, 5), date(2026, 11, 1)) == 0
    assert eng.week_start("2026-11-12") == "2026-11-09" and eng.week_start("2026-11-09") == "2026-11-09" and eng.week_start("2026-11-15") == "2026-11-09"


def test_returned_and_lost_units():
    assert eng.returned_units(item(qty_expected=3)) == 3 and eng.returned_units(item(qty_expected=0, qty_received=2)) == 2
    assert eng.lost_units(item(qty_damaged=2, qty_missing=1)) == 3


def test_code_family():
    fam = {"MIU25-SET": "MIU25"}
    assert eng.code_family("miu25-set", fam) == "MIU25" and eng.code_family("MIU68-COC-L", fam) == "MIU68" and eng.code_family("ABC", fam) == "ABC"


# ----------------------------------------------------------------------------- import parsing

def test_header_mapping_vietnamese_and_english():
    mp = imp.map_headers(["Mã vận đơn", "Mã đơn hàng", "Kênh bán", "Lý do hoàn", "Mã sản phẩm", "Tên phân loại hàng", "Số lượng hoàn", "Ngày hoàn", "Đơn vị vận chuyển"])
    assert mp == {"tracking": 0, "order": 1, "channel": 2, "reason": 3, "product": 4, "variation": 5, "qty": 6, "date": 7, "carrier": 8}
    mp = imp.map_headers(["Tracking Number", "Order ID", "Platform", "Reason", "SKU", "Qty", "Date"])
    assert mp == {"tracking": 0, "order": 1, "channel": 2, "reason": 3, "product": 4, "qty": 5, "date": 6}
    assert imp.map_headers(["a", "b"]) == {}


def test_header_row_is_found_below_a_title():
    hi, mp = imp.find_header_row([["Báo cáo"], [None], ["Mã vận đơn", "SKU"], ["X", "Y"]])
    assert hi == 2 and set(mp) == {"tracking", "product"}
    assert imp.find_header_row([["Mã vận đơn"], ["x"]])[0] == -1                   # one recognised column is not enough


def test_normalize_channel_and_codes():
    assert [imp.normalize_channel(x) for x in ("TikTok Shop", "shopee", "SPX", "Bán lẻ", "Lazada", "", "Zalo Shop")] == \
        ["tiktok", "shopee", "shopee", "retail", "lazada", "", "zalo-shop"]
    assert imp.clean_code(" vn 001 ") == "VN001" and imp.clean_code(8800123.0) == "8800123" and imp.clean_code(None) == ""


def test_parse_rows_groups_dedupes_and_reports_errors():
    rows = [["Mã vận đơn", "Mã đơn hàng", "SKU", "Số lượng", "Ngày"],
            ["a1", "O1", "miu25", 2, "2026-11-02"], ["A1", "O1", "MIU68", 1, "2026-11-01"], ["A1", "O1", "MIU25", 2, "2026-11-02"],
            [None, None, "MIU1", 1, None], ["B1", None, "MIU2", 0, None], ["B2", None, "MIU2", 1, "xx"], [None, "O9", "MIU3", None, None]]
    p = imp.parse_rows(rows, today=date(2026, 11, 20))
    keys = {g["key"]: g for g in p["groups"]}
    assert set(keys) == {"T:A1", "O::O9"}
    a1 = keys["T:A1"]
    assert [(i["product_code"], i["qty"]) for i in a1["items"]] == [("MIU25", 2), ("MIU68", 1)] and a1["return_date"] == "2026-11-01"      # earliest date
    assert keys["O::O9"]["items"][0]["qty"] == 1 and keys["O::O9"]["return_date"] == "2026-11-20"
    assert p["duplicate_rows"] == 1 and [e["row"] for e in p["errors"]] == [5, 6, 7]
    assert imp.parse_rows([["x"]], today=date(2026, 1, 1))["fatal"].startswith("Không tìm thấy dòng tiêu đề")
