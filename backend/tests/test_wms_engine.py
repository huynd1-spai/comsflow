"""WMS pure rules (no DB): code normalisation, carrier inference, scan decision, handover rules, reconcile matching."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.engines import wms as eng
from app.engines import wms_reconcile as rec

VN = eng.VN_TZ


def test_normalize_code_strips_whitespace_controls_and_uppercases():
    assert eng.normalize_code("  spx vn 012\t345\r\n") == "SPXVN012345"
    assert eng.normalize_code(None) == ""
    assert eng.normalize_code(123) == "123"


def test_valid_code():
    assert eng.valid_code("") == "Mã vận đơn trống."
    assert eng.valid_code("A" * 81) is not None
    assert eng.valid_code("A" * 80) is None


def test_parse_prefixes_accepts_list_and_string():
    assert eng.parse_prefixes({"tracking_prefixes": ["spx", " GHN ", ""]}) == ["SPX", "GHN"]
    assert eng.parse_prefixes({"tracking_prefixes": "spx, ghn;vtp"}) == ["SPX", "GHN", "VTP"]
    assert eng.parse_prefixes({}) == []
    assert eng.parse_prefixes(None) == []
    assert eng.parse_prefixes({"tracking_prefixes": 5}) == []


def test_infer_carrier_longest_prefix_and_ambiguity():
    carriers = [{"id": 1, "name": "SPX", "prefixes": ["SPX"]}, {"id": 2, "name": "SPX Instant", "prefixes": ["SPXI"]},
                {"id": 3, "name": "GHN", "prefixes": ["GHN"]}, {"id": 4, "name": "Other", "prefixes": ["GHN"]}]
    assert eng.infer_carrier("SPXVN1", carriers)["id"] == 1
    assert eng.infer_carrier("SPXI99", carriers)["id"] == 2      # longest prefix wins
    assert eng.infer_carrier("GHN1", carriers) is None            # two carriers share the same prefix -> ambiguous
    assert eng.infer_carrier("ZZZ", carriers) is None
    assert eng.infer_carrier("SPX1", []) is None


@pytest.mark.parametrize("status,create,expected", [
    (None, True, "ok_new"), (None, False, "not_found"), ("created", True, "ok"), ("created", False, "ok"),
    ("scanned", True, "duplicate"), ("handed_over", True, "duplicate"), ("cancelled", True, "rejected")])
def test_decide_scan(status, create, expected):
    assert eng.decide_scan(status, create) == expected


def test_pick_shift_prefers_current_window_including_night_shift():
    day = {"shift_id": "day", "start": time(8), "end": time(16), "warehouse_id": None}
    night = {"shift_id": "night", "start": time(22), "end": time(6), "warehouse_id": None}
    at = lambda h: datetime(2026, 11, 20, h, 30, tzinfo=VN)  # noqa: E731
    assert eng.pick_shift([day, night], at(10))["shift_id"] == "day"
    assert eng.pick_shift([day, night], at(23))["shift_id"] == "night"
    assert eng.pick_shift([day, night], at(3))["shift_id"] == "night"      # after midnight
    assert eng.pick_shift([day, night], at(18))["shift_id"] == "day"       # none matches -> first
    assert eng.pick_shift([], at(10)) is None


def test_pick_shift_prefers_matching_warehouse():
    a = {"shift_id": "a", "start": time(8), "end": time(16), "warehouse_id": 1}
    b = {"shift_id": "b", "start": time(8), "end": time(16), "warehouse_id": 2}
    assert eng.pick_shift([a, b], datetime(2026, 1, 1, 9, tzinfo=VN), warehouse_id=2)["shift_id"] == "b"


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
    assert eng.handover_add_error(HANDOVER, ship(carrier_id=None, carrier_name="")) is None               # no carrier -> adopts the handover's
    assert "chưa được quét" in eng.handover_add_error(HANDOVER, ship(status="created"))
    assert "hủy" in eng.handover_add_error(HANDOVER, ship(status="cancelled"))
    assert "BG-0" in eng.handover_add_error(HANDOVER, ship(status="handed_over", handover_number="BG-0"))
    assert "BG-2" in eng.handover_add_error(HANDOVER, ship(handover_id="h2", handover_number="BG-2"))
    assert eng.handover_add_error(HANDOVER, ship(handover_id="h1")) is None                               # already in THIS handover is not an error here
    assert "vận chuyển khác" in eng.handover_add_error(HANDOVER, ship(carrier_id="c2", carrier_name="GHN"))
    assert "kho khác" in eng.handover_add_error(HANDOVER, ship(warehouse_id=2))
    assert eng.handover_add_error({**HANDOVER, "warehouse_id": None}, ship(warehouse_id=2)) is None


def test_discrepancy_and_confirm_errors():
    assert eng.handover_discrepancy(10, 8) == -2
    assert eng.handover_discrepancy(10, 12) == 2
    assert eng.confirm_errors(10, 10, "") == []
    assert len(eng.confirm_errors(10, 9, "")) == 1                      # note required on any difference
    assert eng.confirm_errors(10, 9, "  thiếu 1 kiện  ") == []
    assert eng.confirm_errors(0, 0, "x")                                # empty handover cannot be confirmed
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
    # 2026-11-20 18:00 UTC is already the 21st in Vietnam
    assert eng.local_date(datetime(2026, 11, 20, 18, tzinfo=timezone.utc)) == date(2026, 11, 21)


# ---------------------------------------------------------------- reconcile engine

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=VN)


def order(ref, number, d="2026-11-24", status="completed", channel="tiktok"):
    return {"channel": channel, "ref": ref, "number": number, "date": d, "customer": "", "qty": 1, "status": status}


def sh(code, status="scanned", ref="", number=""):
    return {"tracking_code": code, "status": status, "order_ref": ref, "order_number": number}


def test_order_age_hours_from_local_midnight():
    assert rec.order_age_hours("2026-11-24", NOW) == 36.0
    assert rec.order_age_hours("2026-11-25", NOW) == 12.0
    assert rec.order_age_hours("2026-12-30", NOW) == 0.0       # future dates never negative


def test_match_by_ref_number_case_insensitive_and_status_rules():
    orders = [order("1001", "1001"), order("uuid-2", "SI-001", channel="wholesale"), order("1003", "1003"), order("1004", "1004"),
              order("1005", "1005", status="cancelled"), order("1006", "1006", status="draft"), order("1007", "1007", status="returned")]
    ships = [sh("T1", ref="1001"), sh("T2", status="handed_over", number="si-001"), sh("T3", status="created", ref="1003"),
             sh("T4", status="cancelled", ref="1004")]
    r = rec.match(orders, ships, None, NOW)
    assert r["expected"] == 4                                        # cancelled / draft / returned never need shipping
    assert r["shipped"] == 2
    un = {o["ref"]: o for o in r["unshipped"]}
    assert set(un) == {"1003", "1004"}
    assert un["1003"]["has_pending_shipment"] is True               # a 'created' shipment exists but was never scanned
    assert un["1004"]["has_pending_shipment"] is False              # cancelled shipments are ignored entirely
    assert un["1004"]["age_hours"] == 36.0


def test_match_by_tracking_column_and_sort_oldest_first():
    orders = [order("S1", "S1", d="2026-11-20", channel="shopee"), order("S2", "S2", d="2026-11-23", channel="shopee"),
              order("S3", "S3", d="2026-11-22", channel="shopee")]
    ships = [sh("VN123")]
    r = rec.match(orders, ships, {"S1": {"VN123"}, "S2": {"NOPE"}}, NOW)
    assert r["shipped"] == 1 and "VN123" in r["matched_codes"]
    assert [o["ref"] for o in r["unshipped"]] == ["S3", "S2"]         # oldest first


def test_is_unlinked():
    assert rec.is_unlinked(sh("A"), set())
    assert not rec.is_unlinked(sh("A", ref="1"), set())
    assert not rec.is_unlinked(sh("A", number="X"), set())
    assert not rec.is_unlinked(sh("A"), {"A"})                        # tracking found in an imported marketplace file
