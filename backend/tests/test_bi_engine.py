"""BI pure rules: attainment, RAG, weighted score, trends, periods, anomaly rules, import parsing, CSV hygiene, rate limiter."""
from datetime import date

import pytest

from app.engines import bi, bi_export, bi_import
from app.services import bi_apikeys

TH = {"green_min": 100.0, "amber_min": 80.0, "cap": 120.0}


# ------------------------------------------------------------------ attainment & RAG

def test_attainment_up_down_range_hand_computed():
    assert bi.attainment(120, 100, "up") == pytest.approx(120.0)
    assert bi.attainment(50, 100, "up") == pytest.approx(50.0)
    assert bi.attainment(-10, 100, "up") == 0.0                    # losing money never gives negative attainment
    assert bi.attainment(20, 25, "down") == pytest.approx(125.0)   # ceiling 25, spent 20 -> better than target
    assert bi.attainment(50, 25, "down") == pytest.approx(50.0)
    assert bi.attainment(0, 25, "down") == 999.0                   # nothing against a ceiling is perfect
    assert bi.attainment(95, 80, "range", 100) == 100.0            # inside the band
    assert bi.attainment(40, 80, "range", 100) == pytest.approx(50.0)
    assert bi.attainment(125, 80, "range", 100) == pytest.approx(80.0)   # 100/125
    assert bi.attainment(None, 100, "up") is None                  # missing actual is not 0
    assert bi.attainment(5, 0, "up") is None                       # unusable target


def test_rag_thresholds_default_and_custom():
    assert [bi.rag(x, 100, 80) for x in (None, 130, 100, 99.9, 80, 79.9, 0)] == ["none", "green", "green", "amber", "amber", "red", "red"]
    assert bi.rag(90, 90, 70) == "green" and bi.rag(69, 90, 70) == "red"


def test_department_score_weights_cap_and_missing_data():
    items = [
        bi.score_item({"direction": "up", "target": 100, "weight": 2}, 150, "count", TH) | {"weight": 2},   # 150% -> capped 120
        bi.score_item({"direction": "up", "target": 100, "weight": 1}, 60, "count", TH) | {"weight": 1},    # 60%
        bi.score_item({"direction": "up", "target": 100, "weight": 5}, None, "count", TH) | {"weight": 5},  # no data -> excluded
    ]
    assert items[0]["attainment"] == pytest.approx(150) and items[0]["attainment_capped"] == 120
    assert items[2]["status"] == "none" and "chưa có dữ liệu" in items[2]["explain"].lower()
    sc = bi.department_score(items, TH)
    assert sc["score"] == pytest.approx((2 * 120 + 1 * 60) / 3)   # 100.0, the weight-5 item without data is NOT counted as zero
    assert sc["scored"] == 2 and sc["missing"] == 1 and sc["status"] == "green"
    assert "Σ" in sc["explain"] and "1 chỉ số chưa có dữ liệu" in sc["explain"]
    assert bi.department_score([items[2]], TH)["score"] is None
    assert bi.department_score([], TH)["status"] == "none"


def test_explanations_name_the_numbers():
    s = bi.score_item({"direction": "down", "target": 25, "weight": 1}, 20, "pct", TH)
    assert "25,0%" in s["explain"] and "20,0%" in s["explain"] and "125,0%" in s["explain"]
    assert bi.fmt_value(1234567, "vnd") == "1.234.567 ₫" and bi.fmt_num(12.345, 1) == "12,3"


def test_thresholds_clean_and_validate():
    assert bi.clean_thresholds({"green_min": "95", "amber_min": None, "cap": "x"}) == {"green_min": 95.0, "amber_min": 80.0, "cap": 120.0}
    assert bi.validate_thresholds(100, 80, 120) == []
    assert len(bi.validate_thresholds(80, 90, 70)) == 2


# ------------------------------------------------------------------ trends & periods

def test_trend_direction_and_tone():
    t = bi.trend(120, 100, "up")
    assert (t["trend"], t["tone"], t["delta_abs"]) == ("up", "good", 20) and t["delta_pct"] == pytest.approx(20)
    assert bi.trend(120, 100, "down")["tone"] == "bad"            # cost KPI that grew
    assert bi.trend(80, 100, "down")["tone"] == "good"
    assert bi.trend(100.2, 100, "up")["trend"] == "flat"           # <0.5% is noise
    assert bi.trend(5, 0, "up")["delta_pct"] is None and bi.trend(5, 0, "up")["trend"] == "up"
    assert bi.trend(None, 5, "up")["trend"] is None and bi.trend(5, None, "up")["tone"] == "neutral"
    assert bi.trend(10, 5, None)["tone"] == "neutral"


def test_previous_window_equal_length_and_cut_at_today():
    assert bi.previous_window("2026-11-01", "2026-11-10", today=date(2026, 12, 1)) == ("2026-10-22", "2026-10-31")
    # a month in progress is compared with the same number of days, not with a full month
    assert bi.previous_window("2026-11-01", "2026-11-30", today=date(2026, 11, 10)) == ("2026-10-22", "2026-10-31")
    assert bi.previous_window("2026-12-01", "2026-12-31", today=date(2026, 11, 10)) is None
    assert bi.month_bounds("2026-02") == ("2026-02-01", "2026-02-28") and bi.month_bounds("2026-12")[1] == "2026-12-31"
    assert bi.valid_month("2026-11") and not bi.valid_month("2026-13") and not bi.valid_month("26-11")


# ------------------------------------------------------------------ provider rows

def test_sanitize_kpi_rejects_malformed_rows_and_normalises():
    ok, why = bi.sanitize_kpi({"key": "k", "label": "L", "value": 3, "unit": "weird", "department": "kho", "good_direction": "sideways"}, "wms")
    assert ok["unit"] == "count" and ok["department"] == "Kho vận" and ok["good_direction"] is None and ok["module"] == "wms" and why == ""
    assert bi.sanitize_kpi({"key": "k", "label": "L", "value": "12"})[0] is None
    assert bi.sanitize_kpi({"key": "", "label": "L", "value": 1})[0] is None
    assert bi.sanitize_kpi("nope")[0] is None
    assert bi.sanitize_kpi({"key": "k", "label": "L", "value": None})[0]["value"] is None          # "no data" is a legal answer
    assert bi.sanitize_kpi({"key": "k", "label": "L", "value": float("nan")})[0]["value"] is None
    assert bi.sanitize_kpi({"key": "k", "label": "L", "value": 1, "prev": "x"})[0]["prev"] is None
    a, _ = bi.sanitize_alert({"code": "c", "message": "m", "severity": "oops", "module": "x"})
    assert a["severity"] == "info" and len(a["fingerprint"]) == 16 and bi.sanitize_alert({"code": "c"})[0] is None


def test_fingerprint_changes_with_condition():
    a = bi.fingerprint("wms", "late", "warning", "3 đơn trễ")
    assert a == bi.fingerprint("wms", "late", "warning", "3 đơn trễ")
    assert a != bi.fingerprint("wms", "late", "warning", "4 đơn trễ") and a != bi.fingerprint("wms", "late", "danger", "3 đơn trễ")


def test_normalize_department_aliases():
    assert bi.normalize_department("kinh doanh") == "Kinh doanh" and bi.normalize_department("WMS") == "Kho vận"
    assert bi.normalize_department("Hoàn hàng") == "Hàng hoàn" and bi.normalize_department("") == "Vận hành chung"
    assert bi.normalize_department("Pháp chế") == "Pháp chế"
    assert bi.department_order("Tài chính") < bi.department_order("Vận hành chung") < bi.department_order("Pháp chế")


# ------------------------------------------------------------------ anomaly rules

RULE = {"id": "r1", "name": "Doanh thu giảm", "kpi_key": "rev", "mode": "change_pct", "operator": "lt", "warn_threshold": -10, "danger_threshold": -30}
KPI = {"key": "rev", "label": "Doanh thu", "value": 80, "unit": "vnd", "module": "orders", "department": "Kinh doanh", "prev": 100}


def test_rule_change_pct_states():
    assert bi.evaluate_rule(RULE, KPI, 100)["state"] == "warn" and bi.evaluate_rule(RULE, KPI, 100)["x"] == pytest.approx(-20)
    assert bi.evaluate_rule(RULE, {**KPI, "value": 60}, 100)["state"] == "danger"
    assert bi.evaluate_rule(RULE, {**KPI, "value": 95}, 100)["state"] == "ok"
    assert bi.evaluate_rule(RULE, {**KPI, "value": 90}, 100)["state"] == "ok"        # exactly -10% is not below the threshold


def test_rule_skips_instead_of_guessing():
    assert bi.evaluate_rule(RULE, KPI, None)["state"] == "skipped"
    r = bi.evaluate_rule(RULE, KPI, 0)
    assert r["state"] == "skipped" and "bằng 0" in r["reason"]
    assert bi.evaluate_rule(RULE, None, 100)["state"] == "skipped"
    assert bi.evaluate_rule(RULE, {**KPI, "value": None}, 100)["state"] == "skipped"


def test_rule_absolute_gt_and_messages():
    rule = {**RULE, "id": "r2", "name": "ADS cao", "kpi_key": "ads", "mode": "absolute", "operator": "gt", "warn_threshold": 30, "danger_threshold": 40}
    k = {"key": "ads", "label": "Tỷ lệ ADS", "value": 42, "unit": "pct"}
    r = bi.evaluate_rule(rule, k, None)
    assert r["state"] == "danger"
    msg = bi.rule_alert_message(r, rule)
    assert "42,0%" in msg and "40,0%" in msg and "cao hơn" in msg
    assert bi.evaluate_rule(rule, {**k, "value": 35}, None)["state"] == "warn" and bi.evaluate_rule(rule, {**k, "value": 30}, None)["state"] == "ok"
    only_danger = {**rule, "warn_threshold": None}
    assert bi.evaluate_rule(only_danger, {**k, "value": 35}, None)["state"] == "ok"


def test_validate_rule():
    assert bi.validate_rule("change_pct", "lt", -10, -30) == []
    assert bi.validate_rule("change_pct", "lt", -30, -10)          # danger must be more extreme
    assert bi.validate_rule("absolute", "gt", 40, 30)
    assert bi.validate_rule("absolute", "gt", None, None)
    assert bi.validate_rule("weird", "eq", 1, None)


# ------------------------------------------------------------------ export hygiene

def test_csv_safe_blocks_formula_injection_but_keeps_numbers_and_phones():
    assert bi_export.csv_safe("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert bi_export.csv_safe("@cmd") == "'@cmd" and bi_export.csv_safe("-cmd|calc") == "'-cmd|calc"
    assert bi_export.csv_safe("+84 909 000 111") == "+84 909 000 111" and bi_export.csv_safe("-5000") == "-5000"
    assert bi_export.csv_safe(-5000) == -5000 and bi_export.csv_safe(None) == "" and bi_export.csv_safe(True) == "true"
    assert bi_export.csv_safe({"a": 1}) == '{"a": 1}'


# ------------------------------------------------------------------ import parsing

HEAD = ["Mã", "Tên", "Danh mục", "SKU", "Phân loại", "Giá niêm yết", "Cột lạ"]


def test_products_parse_groups_rows_and_reports_row_numbers():
    rows = [HEAD,
            ["miu99", "Bộ MIU99", "Bộ", "MIU99-SET", "Set bộ", "199.000", "x"],
            ["MIU99", "", "", "MIU99-AO", "Áo", "99000", ""],
            ["bad code!", "X", "", "", "", "", ""],
            ["MIU77", "Áo 77", "", "MIU77-A", "", "-5", ""],
            ["MIU99", "", "", "MIU99-SET", "", "", ""]]
    p = bi_import.parse("products", rows)
    assert p["rows"] == 5 and p["ignored_columns"] == ["Cột lạ"]
    rec = p["records"][0]
    assert rec["code"] == "MIU99" and rec["fields"]["name"] == "Bộ MIU99" and [s["sku_code"] for s in rec["skus"]] == ["MIU99-SET", "MIU99-AO"]
    assert rec["skus"][0]["list_price"] == 199000 and rec["rows"] == [2, 3]
    errs = {(e["row"], e["field"]) for e in p["errors"]}
    assert errs == {(4, "code"), (5, "list_price"), (6, "sku_code")}


def test_parse_header_errors_and_aliases():
    with pytest.raises(ValueError, match="tiêu đề"):
        bi_import.parse("shops", [["foo", "bar"], [1, 2]])
    p = bi_import.parse("partners", [["Loại", "Mã", "Tên", "SĐT", "Email"], ["NCC", "ncc01", "Xưởng A", 909000111.0, "a@b.vn"],
                                      ["ai đó", "x1", "Y", "", ""], ["koc", "k1", "K", "", "khong-hop-le"]])
    assert p["records"][0]["fields"] == {"type": "supplier", "name": "Xưởng A", "phone": "909000111", "email": "a@b.vn"}
    assert {(e["row"], e["field"]) for e in p["errors"]} == {(3, "type"), (4, "email")}


def test_warehouse_locations_grouped_and_duplicate_code_rows_flagged():
    p = bi_import.parse("warehouses", [["Mã kho", "Tên kho", "Mã vị trí"], ["hn", "Kho HN", "A1"], ["HN", "", "A2"], ["HN", "", "A1"]])
    assert [x["code"] for x in p["records"][0]["locations"]] == ["A1", "A2"] and len(p["errors"]) == 1
    q = bi_import.parse("shops", [["Mã", "Kênh"], ["s1", "tiktok"], ["S1", "shopee"]])
    assert len(q["errors"]) == 1 and "lặp" in q["errors"][0]["message"]
    assert bi_import.digest("shops", p["records"]) != bi_import.digest("shops", q["records"])


# ------------------------------------------------------------------ api key primitives

def test_secret_format_and_hash():
    prefix, secret = bi_apikeys.new_secret()
    assert secret.startswith(f"cfk_{prefix}_") and len(prefix) == 8 and len(secret) > 40
    assert bi_apikeys.hash_secret(secret) == bi_apikeys.hash_secret(secret) and len(bi_apikeys.hash_secret(secret)) == 64
    assert bi_apikeys.new_secret()[1] != secret


def test_sliding_window_limiter():
    lim = bi_apikeys.Limiter()
    assert [lim.hit("k", 3, 60, now=t)[0] for t in (0, 1, 2, 3)] == [True, True, True, False]
    ok, remaining, retry = lim.hit("k", 3, 60, now=10)
    assert not ok and remaining == 0 and 49 <= retry <= 51
    assert lim.hit("k", 3, 60, now=61)[0] is True        # first hit slid out of the window
    assert lim.hit("other", 3, 60, now=3)[0] is True     # keys are independent
