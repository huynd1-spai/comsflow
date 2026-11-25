from app.engines.expenses import (allocate_fixed, calc_expense_amount, channel_shares, validate_shares,
                                  variable_channels, variable_revenue_fee)


def test_ac13_vat_deduction():
    assert round(calc_expense_amount(22000, 10, True, True)) == 20000
    assert calc_expense_amount(22000, 10, True, False) == 22000
    assert calc_expense_amount(22000, 10, False, True) == 22000  # never adds VAT


def test_ac11_variable_rate_on_gmv():
    r = variable_revenue_fee(2, {"2026-11-01": 1_000_000}, ["2026-11-01"])
    assert r["total_fee"] == 20000 and r["rows"][0]["base"] == 1_000_000


def test_ac12_negative_gmv_zero_missing_flagged():
    r = variable_revenue_fee(2, {"2026-11-01": -500, "2026-11-02": None}, ["2026-11-01", "2026-11-02", "2026-11-03"])
    assert r["rows"][0]["base"] == 0
    assert r["missing_days"] == ["2026-11-02", "2026-11-03"] and r["partial"]


def test_ac16_legacy_all_keeps_two_channels_retail_zero():
    sh = channel_shares({"channel": "all"}, tiktok_share_setting=60)
    assert sh == {"tiktok": 60.0, "shopee": 40.0, "retail": 0.0}
    assert variable_channels({"channel": "all"}) == ["tiktok", "shopee"]


def test_shares_must_total_100():
    assert validate_shares({"tiktok": 50, "shopee": 30, "retail": 20})
    assert not validate_shares({"tiktok": 50, "shopee": 30, "retail": 10})


def test_fixed_by_days_prorates_to_view():
    exp = {"amount": 3_000_000, "period_start": "2026-11-01", "period_end": "2026-11-30",
           "allocation_basis": "days", "allocation_shares": {"tiktok": 0, "shopee": 0, "retail": 100}}
    a = allocate_fixed(exp, "2026-11-01", "2026-11-10")
    assert round(a["by_channel"]["retail"]) == 1_000_000
    assert a["by_channel"]["tiktok"] == 0


def test_fixed_gmv_missing_source_is_unmatched_not_shifted():
    exp = {"amount": 1000, "period_start": "2026-11-01", "period_end": "2026-11-02", "allocation_basis": "gmv",
           "allocation_shares": {"tiktok": 50, "shopee": 50, "retail": 0}}
    a = allocate_fixed(exp, "2026-11-01", "2026-11-02", basis={"tiktok": {"2026-11-01": 10, "2026-11-02": 30}})
    assert round(a["by_channel"]["tiktok"]) == 500
    assert a["by_channel"]["shopee"] == 0 and a["unmatched"][0]["channel"] == "shopee"


def test_parse_num_thousands_separators():
    from app.engines.common import parse_num
    assert parse_num("30.000") == 30000 and parse_num("1.234.567") == 1234567
    assert parse_num("30,000") == 30000 and parse_num("1,234,567") == 1234567
    assert parse_num("1.234,5") == 1234.5 and parse_num("1,234.5") == 1234.5
    assert parse_num("12,5") == 12.5 and parse_num("0.5") == 0.5 and parse_num("-2.500") == -2500
