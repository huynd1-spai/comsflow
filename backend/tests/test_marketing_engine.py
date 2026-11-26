"""Pure unit tests (no DB) of the marketing rules and the TikTok file parser; numbers are computed by hand."""
from datetime import date

from app.engines import marketing as eng
from app.engines import marketing_import as mi


# ------------------------------------------------------------------ money
def test_commission_hand_computed_and_never_negative():
    assert eng.commission_due(5_000_000, 10) == 500_000
    assert eng.commission_due(12_345_678, 7.5) == 925_926      # 925925.85 rounds half-up
    assert eng.commission_due(0, 10) == 0
    assert eng.commission_due(-1_000_000, 10) == 0
    assert eng.commission_due(1_000_000, 0) == 0


def test_booking_money_due_paid_outstanding():
    # fee 2.000.000 + 10% of verified GMV 5.000.000 (=500.000) + bonus 300.000
    m = eng.booking_money(2_000_000, 10, 5_000_000, {"fee": 2_000_000, "commission": 200_000, "bonus": 0, "refund": 100_000}, bonus_agreed=300_000)
    assert m["commission_due"] == 500_000 and m["total_due"] == 2_800_000
    assert m["paid"] == 2_000_000 + 200_000 - 100_000 == 2_100_000
    assert m["outstanding"] == 700_000 and m["overpaid"] == 0
    over = eng.booking_money(1_000_000, 0, 0, {"fee": 1_500_000})
    assert over["outstanding"] == -500_000 and over["overpaid"] == 500_000
    assert eng.booking_money(0, 0, 0)["total_due"] == 0


def test_ratios_guard_zero_division():
    assert eng.ratio(1, 0) is None and eng.ratio(0, 0) is None
    p = eng.perf_metrics(spend=2_000_000, gmv=9_000_000, orders=30, views=100_000, likes=3_000, comments=500, shares=500)
    assert p["roi"] == 4.5 and p["cpo"] == 66_667 and p["engagement"] == 0.04
    z = eng.perf_metrics(0, 5_000_000, 0, 0, 10, 0, 0)
    assert z["roi"] is None and z["cpo"] is None and z["engagement"] is None
    assert eng.perf_metrics(1_000_000, 0, 0, 10, 0, 0, 0)["roi"] == 0.0     # spend but no sales: ROI 0, CPO not defined


# ------------------------------------------------------------------ state machines
def test_booking_transitions_are_free_like_the_reference():
    t = eng.BOOKING_TRANSITIONS
    for a in eng.BOOKING_STATUSES:
        assert all(eng.can_transition(t, a, b) for b in eng.BOOKING_STATUSES if a != b)
        assert not eng.can_transition(t, a, a)
    assert [eng.BOOKING_LABEL[s] for s in ("draft", "confirmed", "in_progress", "delivered", "cancelled")] == [
        "Chờ xác nhận", "Đã xác nhận", "Đang triển khai", "Hoàn thành", "Đã hủy"]


def test_content_and_campaign_transitions():
    assert eng.can_transition(eng.CONTENT_TRANSITIONS, "posted", "verified") and not eng.can_transition(eng.CONTENT_TRANSITIONS, "planned", "verified")
    assert eng.can_transition(eng.CAMPAIGN_TRANSITIONS, "active", "closed") and not eng.can_transition(eng.CAMPAIGN_TRANSITIONS, "closed", "active")


def test_validation_rules():
    ok = {"fixed_fee": 1000, "commission_percent": 5, "deliverables": {"videos": 1}, "booked_at": "2026-11-01", "due_date": "2026-11-30"}
    assert eng.validate_booking(ok) == []
    assert eng.validate_booking({**ok, "commission_percent": 101})
    assert eng.validate_booking({**ok, "fixed_fee": -1})
    assert eng.validate_booking({**ok, "due_date": "2026-10-01"})
    assert eng.validate_booking({**ok, "deliverables": {}, "due_date": None}) == []     # neither is required any more
    assert eng.validate_booking({**ok, "booking_type": "AGENCY"})                       # agency booking needs an agency
    assert eng.validate_booking({**ok, "booking_type": "AGENCY", "has_agency": True, "agency_fee": 200}) == []
    assert eng.validate_booking({**ok, "booking_type": "SHOP", "has_agency": True})
    assert eng.validate_booking({**ok, "booking_type": "SHOP", "agency_fee": 200})
    assert eng.validate_booking({**ok, "start_date": "2026-11-10", "end_date": "2026-11-01"})
    c = {"type": "video", "post_date": "2026-11-02", "views": 10, "gmv": 0}
    assert eng.validate_content(c, "posted") == [] and eng.validate_content(c, "verified") == []
    assert eng.validate_content({**c, "post_date": None}, "posted")
    assert eng.validate_content({"type": "video", "post_date": "2026-11-02"}, "verified")   # no numbers: cannot verify
    assert eng.validate_content({**c, "views": -1})
    assert eng.validate_campaign({"code": "C", "name": "x", "start_date": "2026-11-05", "end_date": "2026-11-01", "budget": 0})


def test_settle_blockers():
    m = eng.booking_money(1000, 0, 0, {"fee": 400})
    errs = eng.settle_blockers(m, {"planned": 2}, pending_payments=1)
    assert len(errs) == 3
    assert eng.settle_blockers(eng.booking_money(1000, 0, 0, {"fee": 1000}), {"posted": 1, "verified": 2}) == []


# ------------------------------------------------------------------ budget helpers
def test_budget_allocation_pro_rata_sums_to_budget():
    a = eng.allocate_budget_by_month(3_100_000, date(2026, 1, 15), date(2026, 2, 14))   # 17 + 14 = 31 days
    assert a == {"2026-01": 1_700_000, "2026-02": 1_400_000}
    b = eng.allocate_budget_by_month(1_000_000, date(2026, 1, 20), date(2026, 3, 10))
    assert sum(b.values()) == 1_000_000 and list(b) == ["2026-01", "2026-02", "2026-03"]
    assert eng.allocate_budget_by_month(0, date(2026, 1, 1), date(2026, 1, 2)) == {}


def test_budget_flags_and_periods():
    f = eng.budget_flags(1_000_000, 1_200_000, 100_000)
    assert f["over_committed"] and f["over_budget"] and not f["over_spent"] and f["remaining"] == -200_000
    assert not eng.budget_flags(0, 5_000_000, 5_000_000)["over_budget"]       # no budget set = no warning
    assert eng.month_keys(date(2026, 11, 20), date(2027, 2, 1)) == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert eng.prev_period(date(2026, 11, 1), date(2026, 11, 30)) == (date(2026, 10, 2), date(2026, 10, 31))
    assert eng.safe_csv("=HYPERLINK(1)") == "'=HYPERLINK(1)" and eng.safe_csv("an") == "an" and eng.safe_csv(5) == 5


# ------------------------------------------------------------------ import parser
def test_parse_count_formats():
    assert mi.parse_count("1.234") == (1234, None) and mi.parse_count("1,234") == (1234, None)
    assert mi.parse_count("12,5K") == (12500, None) and mi.parse_count("1.2M") == (1_200_000, None)
    assert mi.parse_count("1.250.000 ₫") == (1_250_000, None) and mi.parse_count(None) == (0, None) and mi.parse_count("-") == (0, None)
    assert mi.parse_count(2500.0) == (2500, None)
    assert mi.parse_count("abc")[1] and mi.parse_count(-5)[1]


def test_parse_rows_aliases_and_errors():
    rows = [["Báo cáo Creator"], ["Tài khoản", "ID video", "Ngày đăng", "Lượt xem", "Thích", "Bình luận", "Chia sẻ", "Đơn hàng", "GMV (VND)", "Cột lạ"],
            ["@Linh.Beauty", 7301234567890123456, "2026-11-02", "10.000", 500, 20, 10, 3, "1.500.000", "x"],
            ["linh.beauty", None, "", 5, 0, 0, 0, 0, 0, ""],                                   # no id, no url -> error
            ["", "999", "2026-11-03", 1, 0, 0, 0, 0, 0, ""],                                    # no handle -> error
            ["bob", None, "31/02/2026", 1, 0, 0, 0, 0, 0, ""]]                                  # URL missing as well
    p = mi.parse_rows(rows)
    assert p["header_row"] == 2 and p["columns"]["gmv"] == "GMV (VND)" and p["ignored_headers"] == ["Cột lạ"]
    assert len(p["records"]) == 1 and len(p["errors"]) == 3
    r = p["records"][0]
    assert (r["handle"], r["external_id"], r["post_date"], r["views"], r["gmv"], r["type"]) == ("linh.beauty", "7301234567890123456", "2026-11-02", 10000, 1_500_000, "video")


def test_parse_rows_url_gives_id_and_type_and_header_errors():
    rows = [["handle", "url", "post date", "views"], ["a", "https://www.tiktok.com/@a/video/7300000000000000001", "2026-11-05", 10],
            ["a", "https://www.tiktok.com/@a/live/7300000000000000002", "2026-11-05", 20]]
    p = mi.parse_rows(rows)
    assert [r["external_id"] for r in p["records"]] == ["7300000000000000001", "7300000000000000002"] and p["records"][1]["type"] == "live"
    assert mi.parse_rows([["a", "b"], [1, 2]])["header_row"] == -1
    no_key = mi.parse_rows([["handle", "views"], ["a", 1]])
    assert no_key["records"] == [] and "ID video" in no_key["errors"][0]["message"]


def test_plan_booking_prefers_campaign_window():
    c1 = {"id": 1, "campaign_start": "2026-11-01", "campaign_end": "2026-11-30"}
    c2 = {"id": 2, "campaign_start": "2026-12-01", "campaign_end": "2026-12-31"}
    assert mi.plan_booking([], "2026-11-05")[0] == "no_booking"
    assert mi.plan_booking([c1], "2027-01-01") == ("matched", c1)
    assert mi.plan_booking([c1, c2], "2026-12-05") == ("matched", c2)
    assert mi.plan_booking([c1, c2], None)[0] == "ambiguous"
