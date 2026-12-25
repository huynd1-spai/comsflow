"""Pure V25 rules (no database): dates, ratio, denominator key, refund classification, delivery validation."""
from datetime import datetime, timedelta, timezone

import pytest

from app.engines import returns_v25 as r

VN = timezone(timedelta(hours=7))


def test_range_rules_are_v25s():
    assert r.range_error("", "", required=True) == "Chọn đủ ngày bắt đầu và kết thúc."
    assert r.range_error("2026-02-30", "2026-03-01") == "Ngày lọc không hợp lệ."
    assert r.range_error("2026-03-02", "2026-03-01") == "Từ ngày phải trước hoặc bằng Đến ngày."
    assert r.range_error("2026-01-01", "2026-12-31") == ""                      # 365 days
    assert r.range_error("2026-01-01", "2027-01-01") == ""                      # 366 days: the maximum
    assert r.range_error("2026-01-01", "2027-01-02") == "Chọn tối đa 366 ngày cho mỗi báo cáo."
    assert r.range_days("2026-11-01", "2026-11-30") == 30 and r.range_days("2026-11-01", "2026-11-01") == 1


def test_denominator_key_is_byte_for_byte_v25():
    assert r.denominator_key("2026-11-01", "2026-11-30") == '["shop","2026-11-01","2026-11-30",""]'
    assert r.denominator_key("2026-11-01", "2026-11-30", channel="shopee") == '["shopee","shop","2026-11-01","2026-11-30",""]'
    assert r.denominator_key("2026-11-01", "2026-11-30", "username:abc", "all") == '["all","customer","2026-11-01","2026-11-30","username:abc"]'
    assert r.channel_of_key('["shop","a","b",""]') == "tiktok" and r.channel_of_key('["shopee","shop","a","b",""]') == "shopee"
    assert r.channel_of_key("không phải json") == ""


@pytest.mark.parametrize("n,d,minimum,expected", [(5, 100, None, 5.0), (0, 100, None, 0.0), (5, 0, None, None), (5, None, None, None), (5, -3, None, None),
                                                  (5, 100, 101, None), (101, 100, None, None), (5, 10, 10, 50.0), (-1, 10, None, None)])
def test_ratio_needs_a_sound_denominator(n, d, minimum, expected):
    assert r.ratio(n, d, minimum) == expected


def date(**kw):
    base = dict(workflow="delivery_failed", requested_at=None, cancelled_at=None, ordered_at=None)
    return r.event_date_info(**{**base, **kw})


def test_return_requests_use_the_request_time_in_vietnam_time():
    late = datetime(2026, 11, 18, 23, 59, 59, tzinfo=VN)
    assert date(workflow="customer_return", requested_at=late, ordered_at=datetime(2026, 10, 1, tzinfo=VN)) == \
           {"day": "2026-11-18", "source": "Time Requested", "fallback": False}
    assert date(workflow="customer_return", requested_at=datetime(2026, 11, 18, 17, 0, tzinfo=timezone.utc))["day"] == "2026-11-19"   # UTC+7 boundary
    assert date(workflow="customer_return")["source"] == "missing"


def test_cancelled_orders_fall_back_to_creation_time_with_a_flag_and_never_to_anything_else():
    cancelled, created = datetime(2026, 12, 1, 10, tzinfo=VN), datetime(2026, 11, 10, 8, tzinfo=VN)
    assert date(cancelled_at=cancelled, ordered_at=created) == {"day": "2026-12-01", "source": "Cancelled Time", "fallback": False}
    assert date(ordered_at=created) == {"day": "2026-11-10", "source": "Created Time", "fallback": True}
    assert date(date_source="Created Time", requested_at=created) == {"day": "2026-11-10", "source": "Created Time", "fallback": True}
    assert date(date_source="missing", requested_at=created)["source"] == "missing"
    assert date(logistics_group="Vấn đề gửi hàng và kho vận · x", requested_at=created)["day"] is None
    assert date(sub_type="Kho vận · mất", requested_at=created)["day"] is None
    assert date(requested_at=created) == {"day": "2026-11-10", "source": "Cancelled Time", "fallback": False}   # V25 legacy convention
    assert date() == {"day": None, "source": "missing", "fallback": False}


def test_refund_only_is_recognised_from_the_source_type_only():
    for t in ("Refund only", "refund_only", "Hoàn tiền không trả hàng", "  Chỉ hoàn tiền. ", "REFUND (ONLY)"):
        assert r.is_refund_only_type(t), t
    for t in ("Return and refund", "", None, "Refund"):
        assert not r.is_refund_only_type(t), t
    assert r.is_sample_reason("Congrats on meeting your refundable sample criteria!") and not r.is_sample_reason("Missing item")


def test_effective_reason_and_kind():
    args = dict(refund_only=True, manual_group="", manual_code="", manual_reason="", source_reason="Missing item")
    assert r.effective_reason(**args) == "Missing item"
    assert r.effective_reason(**{**args, "manual_group": "sample", "manual_code": "sample"}) == r.SAMPLE_MANUAL_REASON
    assert r.effective_reason(**{**args, "manual_group": "ordinary", "manual_code": "other", "manual_reason": "hàng lỗi"}) == "Hoàn tiền do lý do khác: hàng lỗi"
    assert r.effective_reason(**{**args, "manual_group": "ordinary", "manual_code": "wrong_items", "manual_reason": "x"}).endswith("gửi sai hàng")
    assert r.effective_reason(**{**args, "manual_group": "ordinary", "manual_code": "nope", "manual_reason": "x"}) == "Missing item"   # not valid: ignored
    assert r.effective_reason(**{**args, "refund_only": False, "manual_group": "sample"}) == "Missing item"                          # only for refund-only
    assert r.refund_kind(refund_only=False, manual_group="sample", manual_valid=True, reason="") == r.RETURN_WITH_GOODS
    assert r.refund_kind(refund_only=True, manual_group="", manual_valid=False, reason="Đủ điều kiện hoàn tiền") == r.SAMPLE_REFUND
    assert r.refund_kind(refund_only=True, manual_group="ordinary", manual_valid=True, reason="Đủ điều kiện hoàn tiền") == r.REGULAR_REFUND   # manual wins


def test_check_state_follows_inhouse_check():
    assert r.check_state("") == {"code": "", "checked": False, "label": "Đơn chưa check", "status_label": ""}
    assert r.check_state("pending_review")["checked"] is False and r.check_state("platform_approved")["checked"] is True
    assert r.check_state("sample")["label"] == "Đơn đã check" and r.check_state("lạ")["code"] == ""


def test_delivery_validation_helpers():
    assert r.https_url(" https://example.test/a ") == "https://example.test/a" and r.https_url("") == "" and r.https_url(None) == ""
    for bad in ("http://example.test", "javascript:alert(1)", "ftp://x.test", "https://", "not a url"):
        with pytest.raises(r.RuleError):
            r.https_url(bad)
    assert r.phone("+84 (90) 000-0000", "SĐT") == "+84 (90) 000-0000"
    with pytest.raises(r.RuleError):
        r.phone("09x", "SĐT")
    with pytest.raises(r.RuleError):
        r.text("x" * 11, "Ghi chú", 10)
    assert r.parse_instant("2026-11-20T10:00:00", "x") == datetime(2026, 11, 20, 10, tzinfo=VN)         # no offset = Vietnam time
    assert r.parse_instant("2026-11-20T03:00:00Z", "x") == datetime(2026, 11, 20, 10, tzinfo=VN)
    assert r.parse_instant("", "x") is None
    with pytest.raises(r.RuleError):
        r.parse_instant("hôm qua", "x")
    assert r.contact_key(" GHN ", "Người A", "Q1", "0900") == "ghn|người a|q1|0900"
    assert r.delivery_status_options(received=True, can_redeliver=True) == ["Đã nhận tại kho"]
    assert r.REDELIVERED in r.delivery_status_options(received=False, can_redeliver=True)
    assert r.REDELIVERED not in r.delivery_status_options(received=False, can_redeliver=False)
    assert len(r.DELIVERY_STATUSES) == 11
