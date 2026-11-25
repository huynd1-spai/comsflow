"""Pure-function tests of engines/production.py (no DB). Every expected number is computed by hand in the comment next to it."""
from datetime import date, timedelta

import pytest

from app.engines import production as e

TODAY = date(2026, 11, 25)


def daily(per_day: int, days: int, end: date = TODAY, skip_last: int = 0) -> dict[str, int]:
    return {(end - timedelta(days=k)).isoformat(): per_day for k in range(skip_last, days)}


# ---------------------------------------------------------------- velocity, trend, cover

def test_window_velocity_and_blend():
    d = daily(2, 30)  # 2 units every day for 30 days
    assert e.window_units(d, TODAY, 7) == 14 and e.window_units(d, TODAY, 30) == 60
    assert e.window_velocity(d, TODAY, 7) == 2.0 and e.window_velocity(d, TODAY, 14) == 2.0 and e.window_velocity(d, TODAY, 30) == 2.0
    assert e.blended_velocity(2, 2, 2) == pytest.approx(2.0)
    # v7=30, v14=15, v30=7  ->  0.5*30 + 0.3*15 + 0.2*7 = 15 + 4.5 + 1.4 = 20.9
    assert e.blended_velocity(30, 15, 7) == pytest.approx(20.9)
    assert e.pick_velocity(30, 15, 7, "7") == 30 and e.pick_velocity(30, 15, 7, 14) == 15 and e.pick_velocity(30, 15, 7, "30") == 7
    assert e.pick_velocity(30, 15, 7, "blend") == pytest.approx(20.9)


def test_trend_compares_last_7_with_previous_7():
    assert e.trend_pct(21, 14) == pytest.approx(0.5)      # (21-14)/14
    assert e.trend_pct(7, 14) == pytest.approx(-0.5)      # (7-14)/14
    assert e.trend_pct(10, 0) is None                      # nothing to compare with


def test_days_of_cover_and_reorder_point():
    assert e.days_of_cover(40, 10, 2.0) == 25.0            # (40+10)/2
    assert e.days_of_cover(40, 10, 0) is None              # zero velocity => no cover figure
    assert e.reorder_point(2.0, 14, 20) == 48              # 2*14 + 20
    assert e.reorder_point(1.5, 10, 5) == 20               # 15 + 5
    assert e.reorder_point(0.3, 10, 0) == 3                # 3.0000000000000004 must not round up to 4


# ---------------------------------------------------------------- suggested quantity

def test_suggested_qty_hand_computed():
    # v=2, lead 14, cover 30, on hand 40, incoming 10 -> raw = 2*44 - 50 = 38
    assert e.raw_need(2.0, 14, 30, 40, 10) == 38
    assert e.suggested_qty(2.0, 14, 30, 40, 10) == 38                       # moq 1 / batch 1: exactly the need
    assert e.suggested_qty(2.0, 14, 30, 40, 10, moq=50, batch_size=10) == 50  # need 38 -> batch 40 -> raised to MOQ 50
    assert e.suggested_qty(2.0, 14, 30, 40, 10, moq=1, batch_size=12) == 48   # ceil(38/12)=4 batches = 48
    assert e.suggested_qty(2.0, 14, 30, 40, 10, moq=100, batch_size=30) == 120  # MOQ 100 itself rounds up to 4 batches of 30
    assert e.suggested_qty(2.0, 14, 30, 90, 10, moq=50, batch_size=10) == 0     # raw = 88 - 100 < 0 -> nothing to order
    assert e.suggested_qty(2.0, 14, 30, 88, 0, moq=50, batch_size=10) == 0      # raw exactly 0 -> nothing
    assert e.suggested_qty(0, 14, 30, 0, 0, moq=50, batch_size=10) == 0         # zero velocity => no suggestion even with MOQ


def test_classify_status():
    # v=2, lead=10, safety=20, cover=30 -> lead demand 20, reorder point 40, overstock above 2*40*2 = 160 units
    args = dict(lead_time_days=10, safety_stock=20, target_cover_days=30)
    assert e.classify(0, 0, 0, **args) == "ok"                  # nothing sells: nothing to flag
    assert e.classify(2.0, 0, 0, **args) == "stockout-risk"     # selling with nothing at all
    assert e.classify(2.0, 10, 5, **args) == "stockout-risk"    # 15 < 20 lead-time demand
    assert e.classify(2.0, 30, 0, **args) == "low"              # 20 <= 30 <= 40
    assert e.classify(2.0, 40, 0, **args) == "low"              # exactly at the reorder point
    assert e.classify(2.0, 100, 0, **args) == "ok"
    assert e.classify(2.0, 160, 0, **args) == "ok"              # 80 days of cover == threshold, not above
    assert e.classify(2.0, 161, 0, **args) == "overstock"


def test_plan_product_values_and_explanation():
    d = daily(2, 30)  # steady 2 units/day
    p = e.plan_product(d, TODAY, 40, 10, {"lead_time_days": 14, "safety_stock_units": 20, "target_cover_days": 30, "moq": 50, "batch_size": 10})
    assert p["velocity"]["used"] == pytest.approx(2.0) and p["days_of_cover"] == pytest.approx(25.0)
    # position 40+10 = 50 is just above the reorder point 48 -> "ok"; the need 38 is still suggested (batch 10 -> 40, raised to MOQ 50)
    assert p["reorder_point"] == 48 and p["suggested_qty"] == 50 and p["status"] == "ok"
    assert any("25,0 ngày" in s for s in p["explain"]) and any("48" in s for s in p["explain"])


def test_plan_product_zero_velocity_has_no_cover_and_no_suggestion():
    p = e.plan_product({}, TODAY, 100, 0, {"moq": 50})
    assert p["days_of_cover"] is None and p["suggested_qty"] == 0 and p["status"] == "ok" and p["trend_pct"] is None
    assert p["settings"]["lead_time_days"] == 14 and p["settings"]["target_cover_days"] == 30   # defaults when no setting row
    assert "Không có doanh số" in p["explain"][-1]


def test_plan_product_uses_chosen_window_and_extra_incoming():
    d = {TODAY.isoformat(): 210}      # 210 units today -> v7=30, v14=15, v30=7
    s = {"lead_time_days": 10, "safety_stock_units": 50, "target_cover_days": 20, "moq": 100, "batch_size": 50}
    p7 = e.plan_product(d, TODAY, 200, 0, s, "7")
    assert p7["velocity"]["used"] == 30 and p7["reorder_point"] == 350                      # 30*10 + 50
    assert p7["raw_need"] == 700 and p7["suggested_qty"] == 700 and p7["status"] == "stockout-risk"   # 30*30-200 ; 200 < 300
    p30 = e.plan_product(d, TODAY, 200, 0, s, "30")
    assert p30["velocity"]["used"] == pytest.approx(7.0) and p30["suggested_qty"] == 100    # raw 7*30-200 = 10 -> batch 50 -> MOQ 100
    covered = e.plan_product(d, TODAY, 200, 0, s, "7", extra_incoming=500)                   # open drafts counted as incoming
    assert covered["incoming"] == 500 and covered["suggested_qty"] == 200                    # 900-700 = 200 (multiple of 50, >= MOQ)


# ---------------------------------------------------------------- analysis helpers

def test_abc_classification_by_cumulative_share():
    # total 100: P1 70 (before 0%) -> A; P2 20 (before 70%) -> A; P3 6 (before 90%) -> B; P4 4 (before 96%) -> C; P5 0 -> C
    got = e.abc_classes({"P1": 70, "P2": 20, "P3": 6, "P4": 4, "P5": 0})
    assert got == {"P1": "A", "P2": "A", "P3": "B", "P4": "C", "P5": "C"}
    assert e.abc_classes({"X": 0, "Y": 0}) == {"X": "C", "Y": "C"}


def test_sell_through_and_week_start():
    assert e.sell_through(30, 70) == pytest.approx(0.3)     # 30 / (30 + 70)
    assert e.sell_through(0, 0) is None
    assert e.sell_through(10, -5) == 1.0                    # negative ledger stock is not counted as available
    assert e.week_start("2026-11-25") == "2026-11-23"        # Wednesday -> Monday


# ---------------------------------------------------------------- state machine & orders

def test_status_machine_rules():
    ok = [("draft", "issued"), ("draft", "cancelled"), ("issued", "in_production"), ("issued", "cancelled"), ("in_production", "cancelled"),
          ("partially_received", "closed"), ("received", "closed")]
    for a, b in ok:
        assert e.can_transition(a, b), (a, b)
    bad = [("draft", "received"), ("draft", "in_production"), ("issued", "draft"), ("issued", "closed"), ("in_production", "issued"),
           ("received", "cancelled"), ("partially_received", "cancelled"), ("closed", "draft"), ("cancelled", "draft"), ("cancelled", "issued")]
    for a, b in bad:
        assert not e.can_transition(a, b), (a, b)


def test_validate_order():
    good = {"lines": [{"product_code": "A", "qty_ordered": 5, "unit_cost": 100}], "planned_start": date(2026, 11, 1), "due_date": date(2026, 11, 20)}
    assert e.validate_order(good) == []
    assert any("ít nhất một dòng" in x for x in e.validate_order({"lines": []}))
    assert any("số lượng" in x for x in e.validate_order({"lines": [{"product_code": "A", "qty_ordered": 0}]}))
    assert any("trùng" in x for x in e.validate_order({"lines": [{"product_code": "A", "qty_ordered": 1}, {"product_code": "a", "qty_ordered": 2}]}))
    assert any("Hạn giao" in x for x in e.validate_order({**good, "due_date": date(2026, 10, 1)}))
    issue = e.validate_order(good, for_issue=True)
    assert any("nhà cung cấp" in x for x in issue)
    assert e.validate_order({**good, "supplier_partner_id": "s"}, for_issue=True) == []


def test_numbering_and_totals():
    assert e.next_number("PO-20261125-", []) == "PO-20261125-001"
    assert e.next_number("PO-20261125-", ["PO-20261125-001", "PO-20261125-007", "PO-20261124-099"]) == "PO-20261125-008"
    lines = [{"qty_ordered": 100, "qty_received": 40, "unit_cost": 30000}, {"qty_ordered": 50, "qty_received": 50, "unit_cost": 20000}]
    # ordered 3,000,000 + 1,000,000; received 1,200,000 + 1,000,000; expected (still to come) 60*30,000 = 1,800,000
    assert e.order_value(lines) == {"ordered": 4_000_000, "received": 2_200_000, "expected": 1_800_000}


# ---------------------------------------------------------------- receipts & cost

def test_receipt_tolerance():
    assert e.receipt_limit(100, 5) == 105 and e.receipt_limit(10, 5) == 10 and e.receipt_limit(100, 0) == 100   # floor(0.5) = 0 extra
    ok = e.check_receipt_line(100, 60, 45, 5)       # 105 in total: at the limit
    assert ok["over_ordered"] and not ok["exceeds_tolerance"] and ok["total_after"] == 105
    assert e.check_receipt_line(100, 60, 46, 5)["exceeds_tolerance"]
    exact = e.check_receipt_line(100, 60, 40, 5)
    assert not exact["over_ordered"] and exact["remaining"] == 0


def test_status_after_receipt():
    assert e.status_after_receipt([(100, 100), (50, 50)]) == "received"
    assert e.status_after_receipt([(100, 105), (50, 50)]) == "received"          # over-receipt still completes the line
    assert e.status_after_receipt([(100, 40), (50, 0)]) == "partially_received"
    assert e.status_after_receipt([(100, 0)]) == "issued" and e.status_after_receipt([(100, 0)], had_production=True) == "in_production"


def test_weighted_average_cost():
    # (100*30,000 + 50*36,000) / 150 = 4,800,000 / 150 = 32,000
    assert e.weighted_avg_cost([(100, 30000), (50, 36000)]) == (32000, 150)
    assert e.weighted_avg_cost([(1, 10), (2, 11)]) == (11, 3)             # 32/3 = 10.67 -> 11
    assert e.weighted_avg_cost([(5, None), (0, 100), (4, 0)]) == (None, 0)  # no usable cost
    assert e.weighted_avg_cost([(10, 100), (5, None)]) == (100, 10)        # lines without cost do not dilute the average


# ---------------------------------------------------------------- delivery performance

def test_delivery_stats_hand_computed():
    D = date
    orders = [
        {"status": "received", "due_date": D(2026, 11, 10), "completed_on": D(2026, 11, 8), "lines": [(100, 100)]},    # 2 days early, on time
        {"status": "received", "due_date": D(2026, 11, 10), "completed_on": D(2026, 11, 14), "lines": [(100, 100)]},   # 4 days late
        {"status": "closed", "due_date": D(2026, 11, 10), "completed_on": D(2026, 11, 10), "lines": [(100, 60)]},      # on the day, short: 60 of 100
        {"status": "issued", "due_date": D(2026, 11, 20), "completed_on": None, "lines": [(50, 0)]},                    # overdue as of 25 Nov
        {"status": "in_production", "due_date": D(2026, 12, 1), "completed_on": None, "lines": [(50, 0)]},              # not overdue
        {"status": "draft", "due_date": D(2026, 11, 1), "completed_on": None, "lines": [(50, 0)]},                       # drafts never count
    ]
    s = e.delivery_stats(orders, TODAY)
    assert s["orders_completed"] == 3 and s["on_time"] == 2 and s["on_time_rate"] == pytest.approx(2 / 3)
    assert s["avg_delay_days"] == pytest.approx(4 / 3)                    # (0 + 4 + 0) / 3
    assert s["avg_days_vs_due"] == pytest.approx((-2 + 4 + 0) / 3)
    assert s["fill_rate"] == pytest.approx(260 / 300)                     # min(rec, ord): 100 + 100 + 60 of 300
    assert s["overdue_open"] == 1
    empty = e.delivery_stats([], TODAY)
    assert empty["on_time_rate"] is None and empty["fill_rate"] is None and empty["overdue_open"] == 0
