"""WMS pure rules (no DB): code normalisation, carrier recognition, scan classification, hand-over rules, order file,
label PDF analysis, reconcile matching."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.engines import wms as eng
from app.engines import wms_carriers, wms_orders_file, wms_pdf
from app.engines import wms_reconcile as rec
from tests import pdf_fixture as fx

VN = eng.VN_TZ


def test_normalize_code_strips_whitespace_controls_and_uppercases():
    assert eng.normalize_code("  spx vn 012\t345\r\n") == "SPXVN012345"
    assert eng.normalize_code(None) == ""
    assert eng.normalize_code(123) == "123"


def test_normalize_code_unwraps_qr_json():
    assert eng.normalize_code('{"tracking_code":"spxvn01"}') == "SPXVN01"
    assert eng.normalize_code('{"tracking_number":"862000000001"}') == "862000000001"
    assert eng.normalize_code('{"tracking_code":862000000001}') == ""       # a number may already have lost digits
    assert eng.normalize_code('{"other":"x"}') == ""
    assert eng.normalize_code("{broken") == ""


def test_valid_code_is_4_to_80_ascii_and_rejects_vietnamese_keyboard_output():
    assert eng.valid_code("") == "Mã vận đơn trống."
    assert eng.valid_code("A" * 81) is not None
    assert eng.valid_code("A" * 80) is None
    assert eng.valid_code("ABC") is not None
    assert eng.valid_code("AB-1.2_3") is None
    assert "UniKey" in eng.valid_code(eng.normalize_code("SPXVNƠ123"))
    assert eng.valid_code("-ABCD") is not None
    assert eng.valid_code("AB/CD") is not None


def test_parse_prefixes_accepts_list_and_string():
    assert eng.parse_prefixes({"tracking_prefixes": ["spx", " GHN ", ""]}) == ["SPX", "GHN"]
    assert eng.parse_prefixes({"tracking_prefixes": "spx, ghn;vtp"}) == ["SPX", "GHN", "VTP"]
    assert eng.parse_prefixes({}) == []
    assert eng.parse_prefixes(None) == []
    assert eng.parse_prefixes({"tracking_prefixes": 5}) == []


CARRIERS = [{"id": 1, "name": "SPX Express", "code": "SPX", "prefixes": ["SPX"], "aliases": []},
            {"id": 2, "name": "J&T Express", "code": "JT", "prefixes": [], "aliases": ["JNT"]},
            {"id": 3, "name": "Giao Hàng Nhanh", "code": "GHN", "prefixes": ["GHNX"], "aliases": []}]


def test_carrier_recognition_priority_and_hints():
    assert wms_carriers.match_name("jt express", CARRIERS)["id"] == 2
    assert wms_carriers.match_name("Shopee Express", CARRIERS)["id"] == 1
    assert wms_carriers.match_name("GHN", CARRIERS)["id"] == 3
    assert wms_carriers.match_name("Hãng lạ", CARRIERS) is None
    full = wms_carriers.identify("862000000001", CARRIERS)
    assert (full["carrier_id"], full["origin"]) == (2, "format")
    assert full["hint"] == {"carrier_name": "J&T Express", "source": "format"}
    assert wms_carriers.identify("SPXZZZZ", CARRIERS)["origin"] == "prefix"
    # the name written in the file wins over the code; an unknown name is kept as written, never replaced by a guess
    named = wms_carriers.identify("862000000001", CARRIERS, "Hãng lạ")
    assert (named["carrier_id"], named["carrier_name"], named["origin"]) == (None, "Hãng lạ", "file")
    clash = wms_carriers.identify("SPX123456", CARRIERS, "J&T")
    assert clash["carrier_id"] == 2 and clash["conflict"] is True
    # a known format never invents a carrier that is not in Master Data
    missing = wms_carriers.identify("VTPVN0000000001", CARRIERS)
    assert missing["carrier_id"] is None and missing["missing_catalog"] == "Viettel Post"


def shipment(**kw):
    return {"status": "created", "hold": "", "scanned_at": None, "warehouse_id": 1, "carrier_id": "c1", **kw}


def test_classify_scan_order_of_checks():
    c = lambda s, wh=1, carrier=None: eng.classify_scan("ABCD1", s, wh, carrier)  # noqa: E731
    assert eng.classify_scan("AB", None, 1) == "invalid"
    assert c(None) == "pending"                                            # an unknown code never creates a parcel
    assert c(shipment()) == "ok"
    assert c(shipment(warehouse_id=None)) == "ok"
    assert c(shipment(scanned_at=datetime.now(VN), status="cancelled", hold="blocked"), 9) == "duplicate"
    assert c(shipment(status="cancelled", hold="blocked"), 9) == "cancelled"
    assert c(shipment(hold="review"), 9) == "blocked"
    assert c(shipment(), 2, "c2") == "warehouse_mismatch"
    assert c(shipment(), 1, "c2") == "carrier_mismatch"
    assert c(shipment(carrier_id=None), 1, "c2") == "ok"


def test_adjust_rules_keep_history():
    kw = {"scanned": False, "handed_over": False, "in_handover": False}
    assert eng.adjust_error("blocked", **kw) is None
    assert eng.adjust_error("weird", **kw)
    assert eng.adjust_error("scanned", **kw)                                # cannot invent a scan
    assert eng.adjust_error("awaiting_scan", **{**kw, "scanned": True})     # cannot erase a scan
    assert eng.adjust_error("scanned", **{**kw, "scanned": True}) is None
    assert eng.adjust_error("blocked", **{**kw, "handed_over": True})
    assert eng.adjust_error("cancelled", **{**kw, "in_handover": True})


def test_shift_window_crosses_midnight():
    a, b = eng.shift_window(date(2026, 11, 20), time(22), time(6))
    assert (b - a) == timedelta(hours=8) and b.date() == date(2026, 11, 21)
    a, b = eng.shift_window(date(2026, 11, 20), time(8), time(16))
    assert a.hour == 8 and b.date() == date(2026, 11, 20)
    a, b = eng.shift_window(date(2026, 11, 20), time(13, 5), time(0, 0))      # "Mở ca cho tôi": until the end of the day
    assert b == datetime(2026, 11, 21, tzinfo=VN)


def test_can_cancel_and_can_delete():
    assert eng.can_cancel("created", False) is None
    assert eng.can_cancel("scanned", False) is None
    assert eng.can_cancel("scanned", True) is not None
    assert eng.can_cancel("handed_over", False) is not None
    assert eng.can_cancel("cancelled", False) is not None
    assert eng.can_delete("created", None) is None
    assert eng.can_delete("created", datetime.now(VN)) is not None
    assert eng.can_delete("scanned", datetime.now(VN)) is not None


def test_same_carrier():
    assert eng.same_carrier("a", "SPX", "a", "SPX")
    assert not eng.same_carrier("a", "SPX", "b", "GHN")
    assert eng.same_carrier(None, "Giao Hàng Nhanh", None, "giao hang nhanh")        # accent / case-insensitive
    assert not eng.same_carrier(None, "GHN", None, "SPX")
    assert eng.same_carrier(None, "", "b", "GHN")                                    # unknown side is compatible


HANDOVER = {"id": "h1", "number": "BG-1", "carrier_id": "c1", "carrier_name": "SPX", "warehouse_id": 1}


def ship(**kw):
    return {"status": "scanned", "handover_id": None, "handover_number": None, "carrier_id": "c1", "carrier_name": "SPX", "warehouse_id": 1,
            "tracking_code": "X", **kw}


def test_handover_add_error_rules():
    assert eng.handover_add_error(HANDOVER, ship()) is None
    assert eng.handover_add_error(HANDOVER, ship(carrier_id=None, carrier_name="")) is None
    assert "chưa được quét" in eng.handover_add_error(HANDOVER, ship(status="created"))
    assert "hủy" in eng.handover_add_error(HANDOVER, ship(status="cancelled"))
    assert "Chặn" in eng.handover_add_error(HANDOVER, ship(hold="blocked"))
    assert "Cần kiểm tra" in eng.handover_add_error(HANDOVER, ship(hold="review"))
    assert "BG-0" in eng.handover_add_error(HANDOVER, ship(status="handed_over", handover_number="BG-0"))
    assert "BG-2" in eng.handover_add_error(HANDOVER, ship(handover_id="h2", handover_number="BG-2"))
    assert eng.handover_add_error(HANDOVER, ship(handover_id="h1")) is None
    assert "vận chuyển khác" in eng.handover_add_error(HANDOVER, ship(carrier_id="c2", carrier_name="GHN"))
    assert "kho khác" in eng.handover_add_error(HANDOVER, ship(warehouse_id=2))
    assert eng.handover_add_error({**HANDOVER, "warehouse_id": None}, ship(warehouse_id=2)) is None


def test_carrier_count_is_optional_but_a_difference_needs_a_note():
    assert eng.handover_discrepancy(10, 8) == -2
    assert eng.confirm_errors(10, None, "") == []
    assert eng.confirm_errors(10, 10, "") == []
    assert len(eng.confirm_errors(10, 9, "")) == 1
    assert eng.confirm_errors(10, 9, "  thiếu 1 kiện  ") == []
    assert eng.confirm_errors(0, None, "x")
    assert eng.confirm_errors(5, -1, "x")
    assert eng.confirm_errors(5, "5", "x")
    assert eng.confirm_errors(5, True, "x")


def test_handover_number_format():
    assert eng.format_handover_number(date(2026, 11, 5), 7) == "BG-20261105-007"


def test_rate_and_hours():
    assert eng.rate(1, 3) == 0.3333
    assert eng.rate(5, 0) == 0.0
    a = datetime(2026, 1, 1, 8, tzinfo=VN)
    assert eng.hours_between(a, a + timedelta(hours=5, minutes=30)) == 5.5
    assert eng.hours_between(None, a) is None


def test_day_bounds_are_vietnam_local_days():
    s, e = eng.day_bounds(date(2026, 11, 20), date(2026, 11, 21))
    assert s.isoformat() == "2026-11-20T00:00:00+07:00" and e.isoformat() == "2026-11-22T00:00:00+07:00"
    assert eng.local_date(datetime(2026, 11, 20, 18, tzinfo=timezone.utc)) == date(2026, 11, 21)


# ---------------------------------------------------------------- full order file

LINE = {"tracking_code": "862000000001", "order_id": "586000000000000001", "channel": "TikTok Shop", "shop": "MIU", "carrier": "J&T",
        "due_date": "2026-11-26", "status": "", "sku": "A-1", "product_name": "Áo", "color": "Đen", "size": "M", "quantity": "2",
        "warehouse": "HN"}


def _rows(*overrides):
    return wms_orders_file.validate_rows([(i + 2, ({**LINE, **o}).get) for i, o in enumerate(overrides)])


def test_order_file_valid_lines_and_defaults():
    valid, errors = _rows({}, {"sku": "A-2"})
    assert not errors and len(valid) == 2
    assert valid[0][1]["status"] == "awaiting_scan" and valid[0][1]["channel_key"] == "tiktok" and valid[0][1]["quantity"] == 2


def test_order_file_one_bad_line_rejects_the_whole_order_only():
    valid, errors = _rows({}, {"sku": "A-2", "quantity": "0"}, {"order_id": "586000000000000002", "tracking_code": "862000000002"})
    assert [r["order_id"] for _, r in valid] == ["586000000000000002"]
    assert {e["row"] for e in errors} == {2, 3}


@pytest.mark.parametrize("bad", [{"due_date": "26/11/2026"}, {"status": "scanned"}, {"quantity": "1.5"}, {"shop": ""},
                                 {"order_id": 586000000000000001}, {"tracking_code": "862ơ00"}])
def test_order_file_rejects_unsafe_values(bad):
    valid, errors = _rows(bad)
    assert not valid and errors


def test_order_file_contradicting_lines_of_one_parcel_are_rejected():
    valid, errors = _rows({}, {"sku": "A-2", "carrier": "SPX"})
    assert not valid and len(errors) == 2


def test_order_file_header_mapping():
    headers = [label for label, _ in wms_orders_file.FIELDS.values()]
    assert set(wms_orders_file.auto_mapping(headers)) == set(wms_orders_file.FIELDS)
    manual = wms_orders_file.auto_mapping(["Cột lạ"], {"tracking_code": "Cột lạ"})
    assert manual == {"tracking_code": "Cột lạ"}


# ---------------------------------------------------------------- label PDF rules (text in, parcels out)

def test_pdf_counts_unique_tracking_codes_not_pages():
    r = wms_pdf.analyze_pages([fx.label_text(), fx.continuation_text(), fx.label_text("862000000002", "586000000000000002"), fx.label_text()])
    assert not r["errors"]
    assert [x["tracking_code"] for x in r["labels"]] == ["862000000001", "862000000002"]
    assert r["page_count"] == 4 and r["duplicate_pages"] == 1 and r["continuation_pages"] == 1 and r["order_count"] == 2
    assert r["carriers"] == ["J&T Express"] and r["channels"] == ["tiktok"]
    assert r["labels"][0]["pages"] == [1, 2, 4]


def test_pdf_doubtful_pages_are_errors():
    orphan = wms_pdf.analyze_pages([fx.continuation_text()])
    assert orphan["errors"] and not orphan["labels"]
    other_order = wms_pdf.analyze_pages([fx.label_text(), fx.continuation_text("586000000000000009")])
    assert [e["page"] for e in other_order["errors"]] == [2]
    assert wms_pdf.analyze_pages(["some unrelated text"])["errors"]
    two_ids = wms_pdf.analyze_pages([fx.label_text() + "\nOrder ID: 586000000000000777"])
    assert two_ids["errors"]
    clash = wms_pdf.analyze_pages([fx.label_text(), fx.label_text(order="586000000000000002")])
    assert clash["errors"]


def test_pdf_mixed_carriers_are_refused_and_best_and_shopee_are_recognised():
    mixed = wms_pdf.analyze_pages([fx.label_text(), fx.best_label_text(order="586000000000000002")])
    assert mixed["errors"][-1]["page"] == 0 and "nhiều hãng" in mixed["errors"][-1]["message"]
    best = wms_pdf.analyze_pages([fx.best_label_text()])
    assert not best["errors"] and best["carriers"] == ["BEST Express"]
    shopee = wms_pdf.analyze_pages([fx.shopee_label_text(), fx.shopee_continuation_text()])
    assert not shopee["errors"], shopee["errors"]
    assert shopee["channels"] == ["shopee"] and shopee["carriers"] == ["SPX Express"] and shopee["continuation_pages"] == 1


def test_pdf_text_is_extracted_from_a_real_file():
    r = wms_pdf.parse_pdf(fx.make_pdf([fx.label_text(), fx.continuation_text()]))
    assert not r["errors"], r["errors"]
    assert r["labels"][0]["tracking_code"] == "862000000001" and r["page_count"] == 2 and len(r["hash"]) == 64
    s = wms_pdf.parse_pdf(fx.make_pdf([fx.shopee_label_text()]))       # lines rebuilt from glyph positions
    assert not s["errors"], s["errors"]
    assert s["labels"][0]["tracking_code"] == "SPXVN00000000001A" and s["labels"][0]["order_id"] == "261020TEST0001"


def test_pdf_rejects_non_pdf_bytes():
    for data in (b"", b"hello", b"%PDF-1.4 broken"):
        with pytest.raises(wms_pdf.PdfError):
            wms_pdf.parse_pdf(data)


# ---------------------------------------------------------------- reconcile engine

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=VN)


def order(ref, number, d="2026-11-24", status="completed", channel="tiktok"):
    return {"channel": channel, "ref": ref, "number": number, "date": d, "customer": "", "qty": 1, "status": status}


def sh(code, status="scanned", ref="", number=""):
    return {"tracking_code": code, "status": status, "order_ref": ref, "order_number": number}


def test_order_age_hours_from_local_midnight():
    assert rec.order_age_hours("2026-11-24", NOW) == 36.0
    assert rec.order_age_hours("2026-11-25", NOW) == 12.0
    assert rec.order_age_hours("2026-12-30", NOW) == 0.0


def test_match_by_ref_number_case_insensitive_and_status_rules():
    orders = [order("1001", "1001"), order("uuid-2", "SI-001", channel="wholesale"), order("1003", "1003"), order("1004", "1004"),
              order("1005", "1005", status="cancelled"), order("1006", "1006", status="draft"), order("1007", "1007", status="returned")]
    ships = [sh("T1", ref="1001"), sh("T2", status="handed_over", number="si-001"), sh("T3", status="created", ref="1003"),
             sh("T4", status="cancelled", ref="1004")]
    r = rec.match(orders, ships, None, NOW)
    assert r["expected"] == 4
    assert r["shipped"] == 2
    un = {o["ref"]: o for o in r["unshipped"]}
    assert set(un) == {"1003", "1004"}
    assert un["1003"]["has_pending_shipment"] is True
    assert un["1004"]["has_pending_shipment"] is False
    assert un["1004"]["age_hours"] == 36.0


def test_match_by_tracking_column_and_sort_oldest_first():
    orders = [order("S1", "S1", d="2026-11-20", channel="shopee"), order("S2", "S2", d="2026-11-23", channel="shopee"),
              order("S3", "S3", d="2026-11-22", channel="shopee")]
    ships = [sh("VN123")]
    r = rec.match(orders, ships, {"S1": {"VN123"}, "S2": {"NOPE"}}, NOW)
    assert r["shipped"] == 1 and "VN123" in r["matched_codes"]
    assert [o["ref"] for o in r["unshipped"]] == ["S3", "S2"]


def test_is_unlinked():
    assert rec.is_unlinked(sh("A"), set())
    assert not rec.is_unlinked(sh("A", ref="1"), set())
    assert not rec.is_unlinked(sh("A", number="X"), set())
    assert not rec.is_unlinked(sh("A"), {"A"})
