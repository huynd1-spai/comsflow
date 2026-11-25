"""SRS section 10.2: the reference retail order (AC-07) and status rules (AC-08, AC-09)."""
from app.engines.retail import order_amounts, summarize, validate_order


def reference_order(**over):
    o = {
        "date": "2026-11-20", "customer_name": "Khách A", "status": "completed",
        "lines": [
            {"product_code": "MIU25", "quantity": 1, "unit_price": 200000, "discount_type": "percent",
             "discount_value": 10, "unit_cost": 115000, "shirts_per_unit": 1, "pants_per_unit": 1},
            {"product_code": "MIU68", "quantity": 2, "unit_price": 100000, "discount_type": "amount",
             "discount_value": 10000, "unit_cost": 68000, "shirts_per_unit": 2},
        ],
        "discount_type": "percent", "discount_value": 5,
        "shipping_charged": 20000, "shipping_cost": 25000, "other_cost": 5000, "paid_amount": 100000,
    }
    o.update(over)
    return o


def test_reference_order_numbers():
    a = order_amounts(reference_order())
    assert a["gross"] == 400000
    assert a["line_discount"] == 30000
    assert a["order_discount"] == 18500
    assert a["revenue"] == 371500
    assert a["cogs"] == 251000
    assert a["direct_other"] == 30000
    assert a["profit_before_allocation"] == 90500
    assert a["remaining"] == 271500
    assert (a["shirts"], a["pants"]) == (5, 1)


def test_allocated_expenses_example():
    # fixed 50.000 + variable 2% of revenue (7.430) + packaging 1.000 = 58.430
    a = order_amounts(reference_order(), allocated_expense=50000 + 7430 + 1000)
    assert a["profit"] == 32070


def test_ac08_missing_cost_only_draft():
    o = reference_order()
    o["lines"][1]["unit_cost"] = None
    assert any("thiếu giá vốn" in e for e in validate_order(o, target_status="completed"))
    assert validate_order({**o, "status": "draft"}, target_status="draft") == []


def test_valid_reference_order_completes():
    assert validate_order(reference_order()) == []


def test_paid_cannot_exceed_total():
    assert validate_order(reference_order(paid_amount=999999999))


def test_manual_cost_needs_note():
    o = reference_order()
    o["lines"][0].update(cost_mode="manual", cost_note="")
    assert validate_order(o)


def test_only_completed_orders_feed_pnl():
    done, draft, cancelled = reference_order(), reference_order(status="draft"), reference_order(status="cancelled")
    s = summarize([done, draft, cancelled])
    assert s["kpi"]["orders"] == 1 and s["kpi"]["revenue"] == 371500
    assert s["counts"] == {"draft": 1, "completed": 1, "cancelled": 1}


def test_percent_discount_bounds():
    assert validate_order(reference_order(discount_type="percent", discount_value=101))
