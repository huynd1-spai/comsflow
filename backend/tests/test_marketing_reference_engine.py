"""Pure tests (no DB) of the reference-flow rules: usernames, profile, KOC import cells, Creator List parser, GMV classification,
recorded-cost report and SKU matrix. Numbers are computed by hand; all data is synthetic."""
from datetime import date, datetime, timezone

import pytest

from app.engines import marketing_affiliate as aff
from app.engines import marketing_costs as costs
from app.engines import marketing_koc as koc


# ------------------------------------------------------------------ usernames & profile
def test_username_normalisation():
    assert koc.normalize_username("  @Shop.Test_99 ") == "shop.test_99"
    assert koc.normalize_username("https://www.tiktok.com/@Ten.Kenh?lang=vi") == "ten.kenh"
    assert koc.normalize_username("tiktok.com/@abc/video/1") == "abc"
    for bad in ("ten kenh", "a", "", None, "tên", "x" * 81):
        assert koc.normalize_username(bad) == ""


def test_channel_metrics_rules_and_period():
    assert koc.validate_channel({}) == []
    assert koc.validate_channel({"channel_gmv_30d": 0})                                    # 0 is a value: needs the as-of date
    assert koc.validate_channel({"channel_gmv_30d": 5, "channel_metrics_as_of": date(2026, 11, 30)}) == []
    assert koc.validate_channel({"channel_gmv_30d": -1, "channel_metrics_as_of": date(2026, 11, 30)})
    assert koc.validate_channel({"channel_metrics_source_url": "http://x.vn/a"})            # https only
    assert koc.validate_channel({"channel_metrics_source_url": "https://u:p@x.vn"})
    assert koc.channel_period(date(2026, 11, 30)) == (date(2026, 11, 1), date(2026, 11, 30))
    assert koc.channel_period(None) is None


def test_agency_consistency_and_bulk_patch():
    assert koc.source_errors("AGENCY", False) and koc.source_errors("SHOP", True) and not koc.source_errors("AGENCY", True)
    assert koc.validate_bulk_patch({}) and koc.validate_bulk_patch({"channel_gmv_30d": 1})
    assert koc.validate_bulk_patch({"source_type": "SHOP", "agency_partner_id": "x"})
    cur = {"source_type": "AGENCY", "agency_partner_id": "a1", "owner_name": "A", "crm_status": "Mới"}
    assert koc.apply_bulk_patch(cur, {"source_type": "SHOP"})["agency_partner_id"] is None          # leaving agency clears it
    assert koc.apply_bulk_patch(cur, {"owner_name": "  B "}) == {**cur, "owner_name": "B"}


def test_import_cells():
    assert koc.parse_whole("1.250.000") == (1_250_000, True) and koc.parse_whole("1,250,000 ₫") == (1_250_000, True)
    assert koc.parse_whole("") == (None, True) and koc.parse_whole(12.0) == (12, True)
    for bad in ("12.5", "1.25.000", "-3", "abc", 1.5, -1):
        assert koc.parse_whole(bad)[1] is False
    for raw in ("2026-11-05", "05/11/2026", "2026-11-05 00:00:00", "46331"):
        assert koc.parse_import_date(raw) == (date(2026, 11, 5), True), raw
    assert koc.parse_import_date("31/02/2026")[1] is False
    assert koc.parse_booking_word("") == "ORGANIC" and koc.parse_booking_word("KOC Shop Booking") == "SHOP"
    assert koc.parse_booking_word("Chưa phân loại") == "ORGANIC" and koc.parse_booking_word("khác") is None
    assert len(koc.IMPORT_COLUMNS) == 20 and koc.IMPORT_COLUMNS[12][1] == "GMV toàn kênh 30 ngày (VND)"


# ------------------------------------------------------------------ Creator List parser
HEADERS = [label for _, label, _ in aff.COLUMNS]


def row(username="creator.a", gmv="118.334.395₫", orders="247", **kw):
    values = {"username": username, "gmv": gmv, "orders": orders, "live_gmv": "70.000.000₫", "video_gmv": "30.000.000₫", "card_gmv": "18.334.395₫",
              "ctor": "4.34%", "ctr": "2,15%", **kw}
    return [values.get(k, "0") for k in aff.KEYS]


def test_amounts_and_ratios():
    assert aff.parse_amount("118.334.395₫") == 118_334_395 and aff.parse_amount("(1.250₫)") == -1250 and aff.parse_amount("") == 0
    assert aff.parse_amount("--") == 0 and aff.parse_amount("2.557") == 2557 and aff.parse_amount(2557) == 2557
    # decimals are rounded, not glued to the integer part (the reference read "1.234,5" as 12345)
    assert aff.parse_amount("1.234,5") == 1235 and aff.parse_amount("12.4") == 12 and aff.parse_amount("1,234.50") == 1235
    for bad in ("abc", "1.2.3,4.5", True):
        with pytest.raises(ValueError):
            aff.parse_amount(bad)
    assert aff.parse_ratio("4.34%") == 0.0434 and aff.parse_ratio("2,5%") == 0.025 and aff.parse_ratio("") == 0


def test_parse_creator_list_skips_description_row_and_maps_22_columns():
    description = ["Chú thích"] + ["Tổng giá trị đơn hàng từ nhà sáng tạo"] * 21
    p = aff.parse_sheet([HEADERS, description, row("@Creator.A"), row("creator.b", "100.000₫", "2")])
    assert p["errors_total"] == 0 and p["description_rows"] == 1 and sum(1 for i in p["mapping"].values() if i >= 0) == 22
    a = p["records"][0]
    assert (a["username_norm"], a["gmv"], a["orders"], a["ctor"], a["row_no"]) == ("creator.a", 118_334_395, 247, 0.0434, 3)
    assert a["live_gmv"] + a["video_gmv"] + a["card_gmv"] == a["gmv"] and a["raw"]["GMV nhờ nhà sáng tạo"] == "118.334.395₫"
    t = aff.totals_of(p["records"])
    assert t["gmv"] == 118_434_395 and t["orders"] == 249 and t["rows"] == 2 and t["positive"] == 2


def test_parse_creator_list_errors_block_and_manual_mapping():
    p = aff.parse_sheet([HEADERS, row("a.one"), row("A.One"), row("has space"), row("c.c", "abc")])
    assert p["errors_total"] == 3 and len(p["records"]) == 1 and "nhiều lần" in p["errors"][0]["message"]
    renamed = ["Creator", "Doanh số", "Đơn"]
    missing = aff.parse_sheet([renamed, ["x.y", "5", "1"]])
    assert len(missing["errors"]) == 3 and missing["records"] == []
    ok = aff.parse_sheet([renamed, ["x.y", "5", "1"]], {"username": 0, "gmv": 1, "orders": 2})
    assert ok["errors_total"] == 0 and ok["records"][0]["gmv"] == 5 and ok["records"][0]["commission"] == 0
    dup = aff.parse_sheet([renamed, ["x.y", "5", "1"]], {"username": 0, "gmv": 1, "orders": 1})
    assert "nhiều chỉ số" in dup["errors"][0]["message"]
    assert aff.dates_from_filename("List_20261016-20261018.xlsx") == ("2026-10-16", "2026-10-18")
    assert aff.dates_from_filename("report.xlsx") is None


# ------------------------------------------------------------------ classification
NOV = (date(2026, 11, 1), date(2026, 11, 30))


def booking(k, t, start=date(2026, 11, 1), end=date(2026, 11, 30), status="confirmed", ok=False):
    return aff.BookingPeriod(k, t, start, end, status, ok)


def classifier(bookings, decisions=None):
    aliases = {"u1": {"k1"}, "u1b": {"k1"}, "u2": {"k2"}, "shared": {"k1", "k2"}, "u3": {"k3"}}
    return aff.Classifier(aliases, decisions or {}, bookings, {"k1": "SHOP", "k2": "AGENCY"})


def test_three_modes_and_groups():
    c = classifier([booking("k1", "SHOP", ok=True), booking("k2", "SHOP"), booking("k2", "AGENCY"), booking("k3", "AGENCY", status="cancelled")])
    assert c.classify("u1", "shop", NOV)[:2] == ("k1", "SHOP") and c.classify("u1b", "shop", NOV)[:2] == ("k1", "SHOP")
    assert c.classify("u2", "shop", NOV)[:2] == ("k2", "UNALLOCATED")          # both types in the period: never counted twice
    assert c.classify("u3", "shop", NOV)[:2] == ("k3", "UNALLOCATED")          # its only booking is cancelled
    assert c.classify("nobody", "shop", NOV)[:2] == (None, "ORGANIC") and c.classify("shared", "shop", NOV)[:2] == (None, "ORGANIC")
    assert c.classify("u2", "shop", NOV, "current")[:2] == ("k2", "AGENCY") and c.classify("u3", "shop", NOV, "current")[1] == "ORGANIC"
    assert c.classify("u1", "shop", NOV, "attribution")[:2] == ("k1", "SHOP")
    assert c.classify("u2", "shop", NOV, "attribution")[1] == "UNALLOCATED"
    october = classifier([booking("k1", "SHOP", date(2026, 10, 1), date(2026, 10, 31))])
    assert october.classify("u1", "shop", NOV)[1] == "UNALLOCATED"
    open_ended = classifier([booking("k1", "AGENCY", None, None)])
    assert open_ended.classify("u1", "shop", NOV)[1] == "AGENCY"


def test_manual_decisions_win_and_can_say_not_ours():
    c = classifier([booking("k1", "SHOP")], {("u2", "*"): "k1", ("u2", "shop b"): "k2", ("u1", "*"): None, ("new", "*"): "k1"})
    assert c.match("u2", "shop a") == ("k1", "manual") and c.match("u2", "shop b") == ("k2", "manual")
    assert c.match("u1", "shop a") == (None, "manual-unmatched") and c.match("new", "x")[0] == "k1"


def test_cost_ratios():
    assert aff.ratios(10_000_000, 3_000_000) == {"gmv_per_cost": 3.33, "cost_per_1000_gmv": 300}
    assert aff.ratios(0, 0) == {"gmv_per_cost": None, "cost_per_1000_gmv": None}


# ------------------------------------------------------------------ recorded cost report
def sample(i, koc_id="k1", day="2026-11-05", status="Đã giao thành công", booking_id=None, items=((2, 50_000),), ship=20_000, pack=3_000, other=2_000, **kw):
    return {"id": i, "code": f"SM-{i}", "koc_id": koc_id, "koc_name": koc_id.upper(), "username": koc_id, "booking_id": booking_id, "status": status,
            "created_date": day, "ship_date": kw.pop("ship_date", None), "delivered_date": None, "ship_cost": ship, "packing_cost": pack,
            "other_cost": other, "source_type": kw.pop("source", "SHOP"), "agency_partner_id": None, "owner": "A", "carrier": "SPX",
            "items": [{"sku_code": f"SKU{n}", "qty": q, "unit_cost": c} for n, (q, c) in enumerate(items)], **kw}


BOOKINGS = {"b1": {"koc_id": "k1", "fee": 500_000, "agency_fee": 100_000, "status": "confirmed"},
            "b2": {"koc_id": "k2", "fee": 300_000, "agency_fee": 0, "status": "draft"},
            "bx": {"koc_id": "k1", "fee": 999_999, "agency_fee": 0, "status": "cancelled"}}


def test_recorded_cost_all_time_includes_unlinked_fees_and_excludes_cancelled():
    rows = [sample("1", booking_id="b1"), sample("2", booking_id="b1", items=((1, 70_000), (1, None)), ship=10_000, pack=0, other=0),
            sample("3", "k2", status="Đã hủy", booking_id="b2")]
    r = costs.summarize(rows, BOOKINGS, {}, None, None)
    k = r["kpis"]
    # goods 2x50.000 + 70.000 = 170.000; ship 30.000; extra 5.000; fees b1 once (600.000) + b2 unlinked (300.000)
    assert (k["goods_cost"], k["ship_cost"], k["extra_cost"], k["booking_fee"], k["agency_fee"]) == (170_000, 30_000, 5_000, 800_000, 100_000)
    assert k["total"] == 1_105_000 and k["orders"] == 2 and k["units"] == 4 and k["kocs"] == 1 and k["avg_per_order"] == 552_500
    assert r["fee_mode"] == "all-bookings" and r["unallocated_fee"] == 300_000 and r["excluded_cancelled"] == 1 and r["missing_cost_orders"] == 1
    assert r["kocs"][0]["fee"] == 600_000 and r["kocs"][0]["total"] == 805_000 and len(r["rows"]) == 3


def test_recorded_cost_with_filter_counts_only_linked_fees_once():
    rows = [sample("1", booking_id="b1"), sample("2", booking_id="b1", day="2026-11-06"), sample("3", "k2", booking_id="b2", day="2026-10-01"),
            sample("4", day="2026-11-07", ship_date=None)]
    r = costs.summarize(rows, BOOKINGS, {}, date(2026, 11, 1), date(2026, 11, 30))
    assert r["fee_mode"] == "linked-only" and r["kpis"]["booking_fee"] == 500_000 and r["kpis"]["agency_fee"] == 100_000
    assert r["unlinked_fee"] == 300_000 and r["unlinked_bookings"] == 1 and r["unallocated_fee"] == 0
    by_ship = costs.summarize(rows, BOOKINGS, {"date_field": "ship_date"}, date(2026, 11, 1), date(2026, 11, 30))
    assert by_ship["excluded_no_date"] == 4 and by_ship["kpis"]["total"] == 0
    assert costs.summarize(rows, BOOKINGS, {"sku": "sku0"}, None, None)["fee_mode"] == "linked-only"
    assert [x["id"] for x in costs.summarize(rows, BOOKINGS, {}, None, None, "@k2")["rows"]] == ["3"]


def test_presets_use_vietnam_time_and_timeline_grouping():
    assert costs.vn_today(datetime(2026, 10, 22, 20, 1, tzinfo=timezone.utc)) == date(2026, 10, 23)
    today = date(2026, 10, 23)
    assert costs.preset_range("7D", today) == (date(2026, 10, 17), today)
    assert costs.preset_range("30D", date(2026, 1, 10)) == (date(2025, 12, 12), date(2026, 1, 10))
    assert costs.preset_range("PREV_MONTH", date(2026, 1, 23)) == (date(2025, 12, 1), date(2025, 12, 31))
    assert costs.preset_range("QUARTER", today) == (date(2026, 10, 1), today) and costs.preset_range("ALL", today) == (None, None)
    line = [{"day": d, "orders": 1, "units": 1, "goods_cost": 1, "ship_cost": 0, "total": 1} for d in ("2026-01-05", "2026-01-07", "2026-03-10")]
    assert costs.group_timeline(line) == ("week", [{"key": "2026-01-05", "orders": 2, "units": 2, "goods_cost": 2, "ship_cost": 0, "total": 2},
                                                    {"key": "2026-03-09", "orders": 1, "units": 1, "goods_cost": 1, "ship_cost": 0, "total": 1}])
    assert costs.group_timeline(line, "month")[1][0]["key"] == "2026-01" and costs.group_timeline(line[:2])[0] == "day"


def test_order_status_mapping_and_matrix():
    assert set(costs.ORDER_TARGET) == set(costs.SAMPLE_STATUSES) and len(costs.SAMPLE_STATUSES) == 10
    assert costs.ORDER_TARGET["Hoàn hàng"] is None
    m = costs.build_matrix("miu37", "Đen:DEN, Ghi tây", "s m, M", existing=["MIU37-DEN-S"])
    assert [v["sku_code"] for v in m] == ["MIU37-DEN-M", "MIU37-GHITAY-S", "MIU37-GHITAY-M"] and m[1]["color"] == "Ghi tây"
    for args in (("x", "Đen", "S"), ("MIU37", "", "S"), ("MIU37", ",".join(f"c{i}" for i in range(101)), "S M")):
        with pytest.raises(ValueError):
            costs.build_matrix(*args)
