"""BR-01 / BR-09 / FR-TT-03..04 and the Shopee order grouping rules."""
import pytest

from app.engines import shopee, tiktok
from app.engines.variant_cost import make_cost_map, make_resolver

COST_MAP = make_cost_map([("MIU88", 32400), ("MIU25", 0)])
RESOLVER = make_resolver(COST_MAP, {})

HEAD = ["Loại giao dịch", "Ngày tạo giao dịch", "ID đơn hàng/điều chỉnh", "Số tiền quyết toán ước tính", "Số lượng",
        "Tên sản phẩm", "Tên SKU", "Tổng doanh thu", "Tổng phụ sau giảm giá của người bán",
        "Tổng phụ của khoản hoàn tiền sau giảm giá của người bán", "Phí giao dịch ước tính", "Phí hoa hồng của TikTok Shop"]


def sheet():
    return [
        ["Báo cáo"], HEAD,
        ["Đơn hàng", "2026-10-01 10:00", "O1", 80000, 2, "Áo thun MIU88", "2 Áo Đen", 100000, 100000, 0, -2000, -8000],
        ["Đơn hàng", "2026-10-01 11:00", "O2", 40000, 1, "Áo thun MIU88", "Đen M", 50000, 50000, 0, -1000, -4000],
        ["Đơn hàng", "2026-10-02 11:00", "O3", 0, 1, "Áo thun MIU88", "Đen M", 0, 50000, -50000, 0, 0],
        ["Điều chỉnh", "2026-10-02", "A1", 5, 1, "x", "y", 5, 5, 0, 0, 0],
    ]


def test_parse_groups_by_day_and_bundles():
    p = tiktok.parse_rows(sheet(), RESOLVER)
    d1 = next(d for d in p["dates"] if d["date"] == "2026-10-01")
    assert d1["gmv"] == 150000 and d1["settle"] == 120000
    assert d1["shirts"] == 5                      # qty 2 x '2 Áo' combo + 1 single shirt
    assert d1["cogs"] == 32400 * 5
    assert d1["orderCount"] == 2
    assert p["diagnostics"]["refundedRows"] == 1 and p["diagnostics"]["totalRows"] == 3   # adjustment skipped


def test_br01_formulas():
    a = tiktok.default_assumptions(returnRate=0.1, opsRate=0.02, adsVat=0.1, adsTotal=10000, taxPolicyScope="off")
    day = {"date": "2026-10-01", "gmv": 1000.0, "settle": 800.0, "cogs": 300.0, "shirts": 3, "taxFeeBase": 0}
    row = tiktok.day_row(day, 10000, a)
    assert row["adsActual"] == pytest.approx(11000)
    assert row["gmvAfter"] == pytest.approx(900) and row["settleAfter"] == pytest.approx(720)
    assert row["ops"] == pytest.approx(900 * 0.02)
    assert row["profitPre"] == pytest.approx(800 - 300 - 11000 - 18)
    assert row["profitAfter"] == pytest.approx(720 - 270 - 11000 - 18)


def test_tax_increment_and_reserve_treatment():
    base = {"date": "2026-10-05", "gmv": 1000, "settle": 800, "cogs": 0, "shirts": 0, "taxFeeBase": 200000}
    a = tiktok.default_assumptions(taxTreatment="reserve")
    r = tiktok.day_row(base, 0, a)
    expected = 200000 * 0.005 / 1.10
    assert r["taxExtra"] == pytest.approx(expected) and r["taxDeduction"] == pytest.approx(expected)
    # LN dự phòng thuế is its own metric: it must not subtract T twice
    assert r["profitAfterReserve"] == pytest.approx(r["profitAfterBase"] - expected)
    assert r["profitAfter"] == pytest.approx(r["profitAfterBase"] - expected)
    before_policy = tiktok.day_row({**base, "date": "2026-09-28"}, 0, a)
    assert before_policy["taxExtra"] == 0
    assert tiktok.calc_tax_increment(1000, "2026-01-01", tiktok.default_assumptions(taxPolicyScope="all")) > 0


def test_ac14_manual_day_replaces_automatic_day():
    p = tiktok.parse_rows(sheet(), RESOLVER)
    a = tiktok.default_assumptions(taxPolicyScope="off")
    auto_only = tiktok.calc_pnl(p["dates"], a)
    manual = [{"date": "2026-10-01", "enabled": True, "gmv": 999, "settle": 888, "cogs": 111, "ads": 0, "shirts": 1, "orders": 1,
               "fee_base": 0, "ads_in_file_total": 0}]
    mixed = tiktok.calc_pnl(p["dates"], a, manual_days=manual)
    assert mixed["total"]["gmv"] == 999 + 0                 # day 2 had no active GMV
    assert auto_only["total"]["gmv"] == 150000
    assert [r["source"] for r in mixed["daily"] if r["date"] == "2026-10-01"] == ["manual"]


def test_ac15_ads_in_file_reduces_pool():
    dates = [{"date": "2026-10-01", "gmv": 1000.0, "settle": 0.0, "cogs": 0.0, "shirts": 0},
             {"date": "2026-10-02", "gmv": 1000.0, "settle": 0.0, "cogs": 0.0, "shirts": 0}]
    a = tiktok.default_assumptions(adsTotal=1000, taxPolicyScope="off")
    manual = [{"date": "2026-10-03", "enabled": True, "gmv": 10, "settle": 10, "cogs": 0, "ads": 400, "ads_in_file_total": 400}]
    r = tiktok.calc_pnl(dates, a, manual_days=manual)
    auto_ads = sum(d["adsRaw"] for d in r["daily"] if d["source"] == "auto")
    assert auto_ads == pytest.approx(600)                    # 1000 pool - 400 already inside the file


def test_campaign_parse():
    rows = [["Tên chiến dịch", "Chi phí", "Doanh thu gộp", "Trạng thái"],
            ["GMV Max MIU88", 1000, 5000, "Đang chạy"], ["Không mã", 200, 0, "Đang chạy"], ["MIU88 MIU25", 300, 0, "Đang chạy"],
            ["MIU99 cũ", 0, 0, "Tạm dừng"]]
    c = tiktok.parse_campaign_rows(rows)
    assert [g["code"] for g in c["groups"]] == ["MIU88"] and len(c["warnings"]) == 2


# ---------------------------------------------------------------- Shopee

def shopee_rows():
    base = {"Mã đơn hàng": "S1", "Ngày đặt hàng": "2026-10-01", "Trạng Thái Đơn Hàng": "Hoàn thành", "Tên sản phẩm": "Áo MIU88",
            "Tên phân loại hàng": "Đen", "Số lượng": 1, "Tổng số tiền Người mua thanh toán": 100000, "Phí cố định": 5000,
            "Phí Dịch Vụ": 3000, "Phí xử lý giao dịch": 2000}
    return [dict(base), {**base, "Tên phân loại hàng": "Trắng"},               # same order, 2 SKU rows → fees once
            {**base, "Mã đơn hàng": "S2", "Trạng Thái Đơn Hàng": "Đã hủy"}]


def test_shopee_order_fee_counted_once_and_cancel_excluded():
    r = shopee.estimate(shopee_rows(), [], date_from="2026-10-01", date_to="2026-10-01", resolver=RESOLVER, return_rate=0)
    assert r["total"]["orders"] == 1 and r["total"]["canceledOrders"] == 1
    assert r["total"]["fees"] == 10000
    assert r["total"]["gmv"] == 200000
    assert r["total"]["cogs"] == 32400 * 2
    assert r["quality"]["adsComplete"] is False and not r["quality"]["ready"]
    assert r["total"]["adsActual"] == 0                                         # missing ADS must NOT look like paid


def test_shopee_ads_need_full_unique_period():
    ads = [{"periodVerified": True, "periodStart": "2026-10-01", "periodEnd": "2026-10-01", "fields": {"Tên chiến dịch": "MIU88", "Chi phí": 5000}}]
    r = shopee.estimate(shopee_rows(), ads, date_from="2026-10-01", date_to="2026-10-01", resolver=RESOLVER, return_rate=0)
    assert r["quality"]["adsComplete"] and r["total"]["adsActual"] == pytest.approx(5000)
    wide = [{**ads[0], "periodEnd": "2026-10-02"}, {**ads[0], "periodStart": "2026-10-02", "periodEnd": "2026-10-02"}]
    r2 = shopee.estimate(shopee_rows(), wide, date_from="2026-10-01", date_to="2026-10-02", resolver=RESOLVER, return_rate=0)
    assert r2["quality"]["adsOverlapping"] and r2["total"]["adsActual"] == 0
