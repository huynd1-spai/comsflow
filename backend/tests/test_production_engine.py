"""Pure rules of the production module, reproduced from the production app the team uses (expected values worked by hand)."""
import math
from datetime import date, datetime

import pytest

from app.engines import production as eng
from app.engines import production_caps as caps

POLICY = dict(eng.DEFAULT_POLICY)


def row(**patch):
    return {"size": "S", "health": "Tăng trưởng", "day1": 20, "day2": 20, "stock": 30, "inbound": 10, "abnormal": False,
            "manual_rate": 0, "pilot_qty": 0, **patch}


def test_growth_example_does_not_add_lead_days_unless_enabled():
    assert eng.forecast(row(), POLICY)["need"] == 60  # 20 x 5 - 30 - 10
    assert eng.forecast(row(), {**POLICY, "include_lead": True})["need"] == 120  # 20 x 8 - 40


def test_need_is_ceiled_then_rounded_up_to_the_multiple():
    f = eng.forecast(row(day1=1.1, day2=2.2, stock=0, inbound=0), {**POLICY, "round_to": 6})
    assert (f["raw"], f["need"]) == (9, 12)
    assert f["basis"].endswith("(bội 6)")


def test_opening_stage_uses_the_manual_test_quantity_without_stock_or_rounding():
    f = eng.forecast(row(health="Mở bán", pilot_qty=7, stock=1000), {**POLICY, "round_to": 10})
    assert (f["need"], f["flag"]) == (7, "new")


@pytest.mark.parametrize("health,flag", [("Giảm sút", "paused"), ("Xả kho", "clear")])
def test_declining_and_clearance_never_reorder(health, flag):
    f = eng.forecast(row(health=health, pilot_qty=50), POLICY)
    assert (f["need"], f["flag"]) == (0, flag)


def test_unknown_stock_is_not_zero_stock():
    f = eng.forecast(row(stock=None), POLICY)
    assert (f["need"], f["flag"], f["basis"], f["cover"]) == (0, "unknown", "CHƯA NHẬP TỒN", None)
    assert eng.forecast(row(stock=0), POLICY)["need"] == 90


def test_abnormal_day_uses_the_manual_rate_and_zero_rate_is_flagged():
    assert eng.forecast(row(abnormal=True, manual_rate=4), POLICY)["need"] == 0
    assert eng.forecast(row(day1=0, day2=0), POLICY)["flag"] == "unknown"


def test_invalid_policy_blocks_every_suggestion_even_the_test_quantity():
    for bad in ({**POLICY, "round_to": 0}, {**POLICY, "target_days": 46}, {**POLICY, "lead_days": 31}, {**POLICY, "safe_days": 21}):
        assert eng.policy_errors(bad)
        f = eng.forecast(row(health="Mở bán", pilot_qty=100), bad)
        assert (f["need"], f["flag"]) == (0, "invalid")


def test_critical_when_days_of_cover_at_most_lead_plus_two_and_inbound_is_not_cover():
    # lead 3 -> threshold 5 days of cover; cover ignores incoming goods
    assert eng.forecast(row(day1=10, day2=10, stock=50, inbound=0), {**POLICY, "target_days": 10})["flag"] == "critical"
    assert eng.forecast(row(day1=10, day2=10, stock=51, inbound=0), {**POLICY, "target_days": 10})["flag"] == "warning"
    f = eng.forecast(row(day1=10, day2=10, stock=50, inbound=500), {**POLICY, "target_days": 10})
    assert (f["cover"], f["flag"], f["need"]) == (5, "ok", 0)
    assert eng.suggested_priority("critical") == "CẤP BÁCH" and eng.suggested_priority("warning") == "THƯỜNG"


def test_retired_size_is_never_planned():
    assert eng.forecast(row(size="XS"), POLICY)["flag"] == "retired"
    assert eng.SIZES == ("S", "M", "L", "XL")


def _v9_calc(r, p):
    """Independent transcription of the original V9 calc() used as an oracle."""
    effective = p["target_days"] + p["safe_days"] + (p["lead_days"] if p["include_lead"] else 0)
    sale = r["manual_rate"] if r["abnormal"] else (r["day1"] + r["day2"]) / 2
    known, stock = r["stock"] is not None, r["stock"] or 0
    cover = stock / sale if known and sale > 0 else None
    need = raw = target = 0
    flag = "new"
    if r["health"] == "Xả kho":
        flag = "clear"
    elif r["health"] == "Giảm sút":
        flag = "paused"
    elif r["health"] == "Mở bán":
        raw = need = max(0, math.floor(r["pilot_qty"]))
    elif not known or not sale:
        flag = "unknown"
    else:
        target = math.ceil(sale * p["target_days"])
        raw = max(0, math.ceil(sale * effective - stock - r["inbound"]))
        need = math.ceil(raw / p["round_to"]) * p["round_to"]
        flag = ("critical" if cover is not None and cover <= p["lead_days"] + 2 else "warning") if need > 0 else "ok"
    return need, sale, raw, target, cover, flag


def test_forecast_matches_the_v9_formula_on_400_inputs():
    for n in range(400):
        r = row(health=["Mở bán", "Tăng trưởng", "Giảm sút", "Xả kho"][n % 4], stock=None if n % 9 == 0 else n % 43, inbound=n % 8,
                day1=(n % 25) / 2, day2=(n % 37) / 2, abnormal=n % 3 == 0, manual_rate=n % 19, pilot_qty=n % 53)
        p = {**POLICY, "round_to": n % 5 + 1, "include_lead": n % 7 == 0, "safe_days": n % 3}
        f = eng.forecast(r, p)
        assert (f["need"], f["sale"], f["raw"], f["target"], f["cover"], f["flag"]) == _v9_calc(r, p), n


def test_totals_count_shortage_and_surplus_per_line():
    lines = [{"qty": 100, "received": 130}, {"qty": 100, "received": 80}]
    t = eng.totals(lines, False, "Đang sản xuất")
    assert (t["pending"], t["excess"], t["percent"], t["delivery_status"]) == (20, 30, 105.0, "Đã giao một phần")
    assert eng.totals([{"qty": 5, "received": 0}], False, "Tạm dừng")["delivery_status"] == "Tạm dừng"
    assert eng.totals([{"qty": 5, "received": 5}], False, "Nháp")["delivery_status"] == "Đã giao đủ"
    assert eng.totals([{"qty": 5, "received": 9}], False, "Nháp")["delivery_status"] == "Đã giao vượt"
    cancelled = eng.totals(lines, True, "Nháp")
    assert (cancelled["pending"], cancelled["delivery_status"]) == (0, "Đã hủy phần còn lại")
    t = eng.totals([{"qty": 1000, "received": 750}], False, "Nháp")
    assert (t["pending"], t["percent"]) == (250, 75.0)


def test_order_codes_never_reuse_a_number():
    used = ["lsx-20261126-01", "LSX-20261126-07", "lsx-20261126-abc", "lsx-20261125-30"]
    assert eng.next_code("LSX-20261126-", used) == "LSX-20261126-08"
    assert eng.next_code("LSX-20261126-", []) == "LSX-20261126-01"
    assert eng.next_code("LSX-20261126-", ["LSX-20261126-99"]) == "LSX-20261126-100"


def test_vietnam_day_boundary():
    assert eng.vn_day(datetime.fromisoformat("2026-10-14T17:30:00+00:00")) == date(2026, 10, 15)


def test_permissions_by_role():
    legacy = lambda role: caps.legacy_permissions(caps.effective(role, None))  # noqa: E731
    assert legacy("owner") == legacy("admin") == {p: True for p in caps.LEGACY_KEYS}
    manager = legacy("manager")
    assert manager["plan"] and manager["order"] and manager["archive"] and manager["receive"] and not manager["admin"]
    assert [k for k, v in legacy("warehouse").items() if v] == ["receive"]
    assert not any(legacy("accountant").values()) and not any(legacy("viewer").values())
    # slide 37: approvals belong to the manager, QC recording is a new right nobody gets by default
    assert {"sample_approve", "order_approve", "qc_approve", "defect_approve"} <= caps.effective("manager", None)
    assert "qc_record" not in caps.effective("manager", None) and "admin" not in caps.effective("manager", ["admin", "qc_record"])
    assert caps.effective("warehouse", ["qc_record", "receive"]) == {"qc_record", "receive"}
    assert caps.effective("owner", []) == set(caps.ALL)


def test_text_keys_keep_vietnamese_accents_in_colour_identity():
    assert eng.color_key(" Đỏ Mận ") == "đỏ mận" != eng.color_key("Đỏ")
    assert eng.normalize_label("Xám (phối tay xanh-than)") == "xam phoi tay xanh than"


def test_sample_needs_the_core_measurement_points_before_acceptance():
    from app.engines import production_samples as rules
    names = ["Dài áo", "Ngang ngực", "Dài tay"]
    full = [{"name": n} for n in names]
    assert rules.missing_core_points(full) == []
    assert rules.missing_core_points([{"name": "RỘNG NGỰC (đo phẳng)"}, {"name": "dai ao"}, {"name": "Dài tay áo"}]) == []
    assert rules.missing_core_points([{"name": "Dài áo"}]) == ["Rộng ngực (ngang ngực)", "Dài tay"]
    gaps = rules.review_gaps({"measurements": [{"name": "Dài áo"}], "checklist": []}, [{"kind": "actual"}])
    assert any(g["field"] == "measurements.core" and "Dài tay" in g["message"] for g in gaps)
    assert not any(g["field"] == "measurements.core" for g in rules.review_gaps({"measurements": full, "checklist": []}, [{"kind": "actual"}]))
