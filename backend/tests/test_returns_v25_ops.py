"""V25 work inside the returns module: delivery hub, contacts, redelivery, refund-only classification, denominators, the V25 report
and the header-strip overview. Real PostgreSQL through the API; people and phones are fictional."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models_returns import ReturnCase
from app.models_returns_v25 import ReturnCaseExtras

from .test_returns import B, REQ1, REQ2, T1, T2, TT_HEAD, ok, mk_wh, tt_row, upload

V = "/api/returns/v25"
FAIL_HEAD = ["Order ID", "Order Status", "Order Substatus", "Quantity", "Seller SKU", "SKU ID", "Tracking ID", "Cancelled Time", "Created Time",
             "Cancel Reason", "Shipping Provider Name", "Order Amount"]
VN = timezone(timedelta(hours=7))
NOW = datetime.now(VN)


def fail_row(order="587000000000000001", tracking="GHN100000001", cancelled="12/11/2026 09:00:00", created="10/11/2026 08:00:00", seller="MIU25-SET",
             status="Delivery Failed", carrier="GHN"):
    return [order, status, "", "1", seller, "1700000000000000009", tracking, cancelled, created, "Giao hàng thất bại", carrier, "150.000"]


def fail_upload(client, h, wh, rows, **kw):
    return upload(client, h, wh, [FAIL_HEAD, *rows], kind="delivery_failed", **kw)


def hub(client, h, **params):
    return ok(client.get(f"{V}/cases", headers=h, params=params))


def put_delivery(client, h, case_id, revision=0, **kw):
    body = {"revision": revision, "status": "Đang giao hoàn", **kw}
    return client.put(f"{V}/cases/{case_id}/delivery", headers=h, json=body)


@pytest.fixture()
def world(client, auth):
    """A warehouse and: two return requests (REQ1 refund only? no - both with goods), one failed-delivery order, one refund-only request."""
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(), tt_row(request=REQ2, sku="1700000000000000002", seller="MIU88", qty="1", tracking=T2),
                                 tt_row(request="4000000000000000003", order="586000000000000003", tracking="862000000333", kind="Refund only",
                                        reason="Missing item")]))
    ok(fail_upload(client, auth, wh, [fail_row()]))
    return wh


def case_of(client, auth, external):
    return next(c for c in ok(client.get(f"{B}/cases", headers=auth, params={"limit": 500}))["items"] if c["external_id"] == external)


# ============================================================ delivery hub

def test_hub_lists_cases_that_need_a_parcel_and_counts_every_status(client, auth, world):
    r = hub(client, auth)
    assert r["total"] == 3                                                       # two returns + the failed order; the refund-only one is out
    assert set(r["counts"]) == {"Chưa xác minh", "Đang giao hoàn", "Cần xác minh kho vận", "Sàn báo đã trả nhưng ĐVVC chưa trả",
                                "Đã xác minh chưa nhận", "Đang đòi đơn", "Hẹn giao lại", "Đang khiếu nại", "Phát lại hàng thành công",
                                "Đã bồi thường", "Đã đóng đối soát", "Đã nhận tại kho"}
    assert r["counts"]["Chưa xác minh"] == 3 and r["awaiting_receipt"] == 3
    assert r["metrics"]["total"] == 3 and r["metrics"]["received"] == 0
    item = next(i for i in r["items"] if i["external_id"] == REQ1)
    assert item["hub"]["status"] == "Chưa xác minh" and item["hub"]["stage"] == "waiting" and not item["hub"]["can_redeliver"]
    assert item["extras"]["delivery"]["revision"] == 0 and "lines" not in item["extras"]
    assert item["refund"]["applicable"] is False and item["report_date"]["source"] == "Time Requested"
    assert hub(client, auth, include_all=True)["total"] == 4
    assert hub(client, auth, q=T2)["total"] == 1 and hub(client, auth, q="khong-co")["total"] == 0
    assert hub(client, auth, stage="waiting")["total"] == 3 and hub(client, auth, stage="inspected")["total"] == 0
    assert hub(client, auth, carrier="GHN")["total"] == 1 and hub(client, auth, carrier="Không có")["total"] == 0  # carrier of the parcels
    assert client.get(f"{V}/cases", headers=auth, params={"delivery_status": "ngoài danh sách"}).status_code == 422
    assert client.get(f"{V}/cases", headers=auth, params={"followup": "x"}).status_code == 422
    failed = next(i for i in r["items"] if i["workflow"] == "delivery_failed")
    assert failed["hub"]["can_redeliver"] and failed["report_date"] == {**failed["report_date"], "day": "2026-11-12", "source": "Cancelled Time",
                                                                           "fallback": False}


def test_physical_receipt_moves_the_case_to_received_at_the_warehouse(client, auth, world):
    ok(client.post(f"{B}/receiving/scan", headers=auth, json={"code": T1, "warehouse_id": world}))
    r = hub(client, auth)
    assert r["counts"]["Đã nhận tại kho"] == 1 and r["awaiting_receipt"] == 2 and r["metrics"]["received"] == 1
    got = hub(client, auth, delivery_status="Đã nhận tại kho")["items"][0]
    assert got["external_id"] == REQ1 and got["hub"]["received"] and got["hub"]["stage"] == "received_unchecked"
    assert got["hub"]["status_options"] == ["Đã nhận tại kho"]
    assert put_delivery(client, auth, got["id"], status="Đang đòi đơn").status_code == 422     # only the receiving flow decides this


def test_delivery_update_checks_revision_status_basis_and_evidence(client, auth, world):
    c = case_of(client, auth, REQ1)
    url = f"{V}/cases/{c['id']}"
    assert put_delivery(client, auth, c["id"], status="Tự đặt").status_code == 422
    assert put_delivery(client, auth, c["id"], status="Đã xác minh chưa nhận").status_code == 422          # needs a documented basis
    assert put_delivery(client, auth, c["id"], status="Đã bồi thường", note=" ").status_code == 422
    assert put_delivery(client, auth, c["id"], evidence_url="http://x.test/a").status_code == 422          # https only
    assert put_delivery(client, auth, c["id"], evidence_url="javascript:alert(1)").status_code == 422
    assert put_delivery(client, auth, c["id"], followup_at="không phải ngày").status_code == 422
    assert put_delivery(client, auth, c["id"], status="Sàn báo đã trả nhưng ĐVVC chưa trả", reported=False).status_code == 422
    assert put_delivery(client, auth, c["id"], courier_phone="abc").status_code == 422
    stale = put_delivery(client, auth, c["id"], revision=5)
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["extras"]["delivery"]["revision"] == 0
    follow = (NOW + timedelta(days=1)).isoformat()
    saved = ok(put_delivery(client, auth, c["id"], status="Đang đòi đơn", note="Đã gọi bưu cục", evidence_url="https://example.test/p",
                            claim_no="KN-1", followup_at=follow, return_tracking="GHN987654321"))
    d = saved["extras"]["delivery"]
    assert (d["status"], d["revision"], d["claim_no"], d["evidence_url"], d["note"]) == ("Đang đòi đơn", 1, "KN-1", "https://example.test/p", "Đã gọi bưu cục")
    assert saved["hub"]["needs_followup"] and not saved["hub"]["overdue"] and saved["hub"]["status"] == "Đang đòi đơn"
    assert saved["audit"][0]["action"] == "delivery_update" and saved["audit"][0]["before"]["delivery_status"] == ""
    assert saved["audit"][0]["after"]["delivery_status"] == "Đang đòi đơn" and saved["audit"][0]["performed_by_name"] == "Owner"
    assert "GHN987654321" in saved["tracking_codes"]                      # the return tracking becomes a parcel the scan can find
    assert ok(client.get(url, headers=auth))["audit"][0]["event_id"]
    assert put_delivery(client, auth, c["id"], revision=0, status="Đang đòi đơn", note="x").status_code == 409
    assert put_delivery(client, auth, c["id"], revision=1, status="Sàn báo đã trả nhưng ĐVVC chưa trả").status_code == 200   # reported inferred
    again = ok(client.get(url, headers=auth))
    assert again["hub"]["reported"] and again["hub"]["mismatch"] and again["hub"]["needs_followup"]
    assert again["extras"]["platform_return_reported"] is True and hub(client, auth)["metrics"]["mismatch"] == 1


def test_followup_filters_and_header_metrics(client, auth, world):
    a, b, f = case_of(client, auth, REQ1), case_of(client, auth, REQ2), next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    ok(put_delivery(client, auth, a["id"], status="Đang đòi đơn", followup_at=(NOW - timedelta(hours=2)).isoformat(), note="gọi lại"))
    ok(put_delivery(client, auth, b["id"], status="Hẹn giao lại", followup_at=(NOW + timedelta(days=3)).isoformat()))
    ok(put_delivery(client, auth, f["id"], status="Cần xác minh kho vận"))
    assert [i["external_id"] for i in hub(client, auth, followup="overdue")["items"]] == [REQ1]
    assert hub(client, auth, followup="none")["total"] == 1 and hub(client, auth, followup="needed")["total"] == 3
    assert hub(client, auth, followup="due")["total"] == (1 if NOW.date() == (NOW - timedelta(hours=2)).date() else 0)
    m = hub(client, auth)["metrics"]
    assert m["followup"] == 3 and m["overdue"] == 1 and m["unassigned"] == 3
    # a case closed by an outcome stops being chased
    ok(put_delivery(client, auth, b["id"], revision=1, status="Đã đóng đối soát", note="ĐVVC xác nhận mất, đã đền"))
    assert hub(client, auth)["metrics"]["followup"] == 2 and hub(client, auth)["counts"]["Đã đóng đối soát"] == 1
    assert ok(client.get(f"{V}/overview", headers=auth))["delivery_issues"] == 2


def test_contacts_are_linked_by_key_and_copied_into_the_case(client, auth, world, make_user):
    a, b = case_of(client, auth, REQ1), case_of(client, auth, REQ2)
    first = ok(put_delivery(client, auth, a["id"], carrier="GHN", courier_name="Người giao A", courier_phone="0900 000 000",
                            branch_name="Bưu cục Q1", branch_phone="028.000.0000"))
    d = first["extras"]["delivery"]
    assert (d["carrier"], d["courier_name"], d["branch_name"], d["courier_phone"]) == ("GHN", "Người giao A", "Bưu cục Q1", "0900 000 000")
    book_ = ok(client.get(f"{V}/contacts", headers=auth))
    assert len(book_) == 1 and book_[0]["contact_id"] == d["contact_id"] and book_[0]["revision"] == 1 and book_[0]["active"]
    # the same key (case and spaces ignored) links the same entry instead of creating a second one
    second = ok(put_delivery(client, auth, b["id"], carrier="ghn ", courier_name="người giao a", courier_phone="0900 000 000", branch_name="BƯU CỤC Q1"))
    assert second["extras"]["delivery"]["contact_id"] == d["contact_id"] and len(ok(client.get(f"{V}/contacts", headers=auth))) == 1
    assert client.post(f"{V}/contacts", headers=auth, json={"carrier": "GHN", "courier_name": "Người giao A", "courier_phone": "0900 000 000",
                                                           "branch_name": "Bưu cục Q1"}).status_code == 409
    created = ok(client.post(f"{V}/contacts", headers=auth, json={"carrier": "GHN", "courier_name": "Người giao B", "branch_name": "Bưu cục Q3"}), 201)
    assert client.post(f"{V}/contacts", headers=auth, json={"carrier": "GHN", "courier_name": " "}).status_code == 422
    assert client.post(f"{V}/contacts", headers=auth, json={"carrier": "GHN", "courier_name": "X", "courier_phone": "tel"}).status_code == 422
    # the directory changes, the case keeps what it copied until it is refreshed explicitly
    upd = ok(client.put(f"{V}/contacts/{d['contact_id']}", headers=auth, json={"revision": 1, "branch_name": "Bưu cục mới"}))
    assert upd["revision"] == 2 and upd["branch_name"] == "Bưu cục mới"
    assert client.put(f"{V}/contacts/{d['contact_id']}", headers=auth, json={"revision": 1, "branch_name": "Cũ"}).status_code == 409
    keep = ok(put_delivery(client, auth, a["id"], revision=1, contact_id=d["contact_id"], note="lần hai"))
    assert keep["extras"]["delivery"]["branch_name"] == "Bưu cục Q1"
    fresh = ok(put_delivery(client, auth, a["id"], revision=2, contact_id=d["contact_id"], refresh_contact=True))
    assert fresh["extras"]["delivery"]["branch_name"] == "Bưu cục mới"
    # a retired contact cannot be given to another case; clearing the contact clears the assignment
    ok(client.put(f"{V}/contacts/{created['contact_id']}", headers=auth, json={"revision": 1, "active": False}))
    assert put_delivery(client, auth, b["id"], revision=1, contact_id=created["contact_id"]).status_code == 409
    assert put_delivery(client, auth, b["id"], revision=1, contact_id="không-có").status_code == 409
    cleared = ok(put_delivery(client, auth, b["id"], revision=1, contact_id=""))
    assert cleared["extras"]["delivery"]["contact_id"] == "" and cleared["extras"]["delivery"]["carrier"] == ""
    assert len(ok(client.get(f"{V}/contacts", headers=auth, params={"active": "true"}))) == 1
    # a warehouse member works with the hub but never sees names and phones
    worker = make_user("kho@example.com", "warehouse")
    seen = ok(client.get(f"{V}/contacts", headers=worker))
    assert all(c["courier_phone"] is None and c["courier_name"] is None and c["personal_masked"] for c in seen)
    got = ok(client.get(f"{V}/cases/{a['id']}", headers=worker))
    assert got["extras"]["delivery"]["courier_phone"] is None and got["extras"]["personal_masked"]
    assert got["extras"]["delivery"]["branch_name"] == "Bưu cục mới"
    assert all(e["before"].get("Delivery_Courier_Phone") in (None, "") for e in got["audit"])
    assert ok(put_delivery(client, worker, a["id"], revision=3, status="Hẹn giao lại"))["extras"]["delivery"]["status"] == "Hẹn giao lại"


def test_a_case_that_needs_no_parcel_is_not_in_the_chase_list(client, auth, world):
    refund = case_of(client, auth, "4000000000000000003")
    r = put_delivery(client, auth, refund["id"])
    assert r.status_code == 422 and "nghĩa vụ nhận kiện" in r.json()["detail"]["message"]
    assert client.get(f"{V}/cases/{refund['id']}", headers=auth).status_code == 200
    assert client.get(f"{V}/cases/{uuid.uuid4()}", headers=auth).status_code == 404


# ============================================================ redelivery

def test_redelivery_confirm_and_reopen_follow_the_v25_rules(client, auth, world):
    f = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    url = f"{V}/cases/{f['id']}/redelivery"
    ret = case_of(client, auth, REQ1)
    assert client.post(f"{V}/cases/{ret['id']}/redelivery", headers=auth, json={"action": "confirm", "note": "khách nhận"}).status_code == 422   # a return, not a failure
    assert client.post(url, headers=auth, json={"action": "confirm"}).status_code == 422                                    # a basis is mandatory
    assert client.post(url, headers=auth, json={"action": "confirm", "note": "khách xác nhận", "delivered_at": "2999-01-01T00:00:00Z"}).status_code == 422
    assert client.post(url, headers=auth, json={"action": "reopen", "note": "x" * 12}).status_code == 409                    # nothing to reopen
    done = ok(client.post(url, headers=auth, json={"action": "confirm", "note": "Khách xác nhận đã nhận hàng phát lại",
                                                   "delivered_at": "2026-11-20T10:00:00+07:00"}))
    assert done["hub"]["redelivered"] and done["hub"]["status"] == "Phát lại hàng thành công" and done["hub"]["closed"]
    assert done["hub"]["stage"] == "redelivered" and done["hub"]["needs_followup"] is False
    r = done["extras"]["redelivery"]
    assert r["confirmed"] and r["source"] == "Xác minh thủ công" and r["confirmed_by_name"] == "Owner" and datetime.fromisoformat(r["delivered_at"]) == datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc)
    assert done["audit"][0]["action"] == "redelivery_confirmed" and done["no_physical_return"] and done["primary_state"] == "not_required"
    assert hub(client, auth)["counts"]["Phát lại hàng thành công"] == 1 and hub(client, auth)["metrics"]["redelivered"] == 1
    # the warehouse scan refuses it (see the receiving tests); reopening needs a reason and goes back to chasing
    reopened = ok(client.post(url, headers=auth, json={"action": "reopen", "note": "Đối chiếu lại: khách chưa nhận được hàng"}))
    assert not reopened["hub"]["redelivered"] and reopened["extras"]["redelivery"]["confirmed"] is False
    assert reopened["extras"]["redelivery"]["source"] == "Xác minh thủ công" and reopened["audit"][0]["action"] == "redelivery_reopened"
    assert not reopened["no_physical_return"] and reopened["hub"]["status"] == "Cần xác minh kho vận" and reopened["hub"]["needs_followup"]
    assert client.post(url, headers=auth, json={"action": "reopen"}).status_code == 409


def test_redelivery_through_the_delivery_update_needs_explicit_confirmation(client, auth, world):
    f = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    s = "Phát lại hàng thành công"
    assert put_delivery(client, auth, f["id"], status=s, note="đã đối chiếu").status_code == 422                 # redelivery_confirmed missing
    ok(put_delivery(client, auth, f["id"], status=s, note="đã đối chiếu", redelivery_confirmed=True))
    # editing the note afterwards keeps the original confirmation
    kept = ok(put_delivery(client, auth, f["id"], revision=1, status=s, note="bổ sung ghi chú", redelivery_confirmed=True))
    assert kept["extras"]["redelivery"]["confirmed_by_name"] == "Owner" and kept["audit"][0]["action"] == "delivery_update"
    assert put_delivery(client, auth, f["id"], revision=2, status="Đang đòi đơn", note="mở lại").status_code == 422        # explicit consent needed
    ok(put_delivery(client, auth, f["id"], revision=2, status="Đang đòi đơn", note="mở lại", reopen_redelivery=True))


def test_redelivery_is_blocked_after_any_warehouse_receipt(client, auth, world):
    f = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    ok(client.post(f"{B}/receiving/scan", headers=auth, json={"code": "GHN100000001", "warehouse_id": world}))
    r = client.post(f"{V}/cases/{f['id']}/redelivery", headers=auth, json={"action": "confirm", "note": "khách xác nhận"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "REDELIVERY_WAREHOUSE_CONFLICT"


# ============================================================ refund-only classification

def op():
    return str(uuid.uuid4())


def classify(client, h, case_id, revision=0, **kw):
    return client.put(f"{V}/cases/{case_id}/refund-classification", headers=h, json={"revision": revision, "operation_id": op(), **kw})


def test_refund_only_classification_rules_and_effective_reason(client, auth, world):
    r = case_of(client, auth, "4000000000000000003")
    normal = case_of(client, auth, REQ1)
    detail = ok(client.get(f"{V}/cases/{r['id']}", headers=auth))
    assert detail["refund"]["applicable"] and detail["refund"]["kind"] == "regular_refund" and detail["refund"]["group"] == "refund_only"
    assert detail["refund"]["effective_reason"] == "Missing item" and not detail["refund"]["check"]["checked"]
    assert detail["refund"]["check"]["label"] == "Đơn chưa check"
    # a request that returns goods cannot be classified; bad input is refused before anything is written
    assert classify(client, auth, normal["id"], group="sample").status_code == 409
    assert classify(client, auth, r["id"], group="return_refund").status_code == 422
    assert classify(client, auth, r["id"]).status_code == 422
    assert classify(client, auth, r["id"], group="refund_only").status_code == 422                       # a reason is needed
    assert classify(client, auth, r["id"], group="refund_only", manual_reason="other", custom_reason="ab").status_code == 422
    assert classify(client, auth, r["id"], group="refund_only", manual_reason="lạ").status_code == 422
    assert classify(client, auth, r["id"], check_status="khác").status_code == 422
    assert client.put(f"{V}/cases/{r['id']}/refund-classification", headers=auth,
                      json={"revision": 0, "operation_id": "abc", "group": "sample"}).status_code == 422
    first = ok(classify(client, auth, r["id"], group="refund_only", manual_reason="wrong_items"))
    assert first["refund"]["effective_reason"] == "Hoàn tiền không hoàn hàng do gửi sai hàng" and first["refund"]["check"]["checked"]
    assert first["refund"]["manual"] == {"group": "ordinary", "reason_code": "wrong_items", "reason_text": "Hoàn tiền không hoàn hàng do gửi sai hàng",
                                         "valid": True}
    assert first["refund"]["revision"] == 1 and first["refund"]["source_reason"] == "Missing item"
    assert first["audit"][0]["action"] == "ordinary" and first["audit"][0]["after"]["request"]["code"] == "wrong_items"
    assert classify(client, auth, r["id"], revision=0, group="sample").status_code == 409                # stale revision
    other = ok(classify(client, auth, r["id"], revision=1, group="refund_only", manual_reason="other", custom_reason="Khách báo hàng lỗi mốc"))
    assert other["refund"]["effective_reason"] == "Hoàn tiền do lý do khác: Khách báo hàng lỗi mốc"
    sample = ok(classify(client, auth, r["id"], revision=2, group="sample"))
    assert sample["refund"]["kind"] == "sample_refund" and sample["refund"]["group"] == "sample"
    assert sample["refund"]["effective_reason"] == "Đủ điều kiện hoàn tiền cho sản phẩm mẫu"
    review = ok(classify(client, auth, r["id"], revision=3, check_status="pending_review"))
    assert review["refund"]["kind"] == "sample_refund" and not review["refund"]["check"]["checked"]      # the classification stays
    assert review["refund"]["check"]["code"] == "pending_review"
    cleared = ok(classify(client, auth, r["id"], revision=4, group="source"))
    assert cleared["refund"]["kind"] == "regular_refund" and cleared["refund"]["effective_reason"] == "Missing item"
    assert cleared["refund"]["manual"]["group"] == "" and not cleared["refund"]["check"]["checked"]
    actions = [a["action"] for a in ok(client.get(f"{V}/cases/{r['id']}", headers=auth))["audit"]]
    assert actions == ["source", "review", "sample", "ordinary", "ordinary"]                           # newest first, nothing lost


def test_refund_classification_is_idempotent_by_operation_id(client, auth, world):
    r = case_of(client, auth, "4000000000000000003")
    key = op()
    body = {"revision": 0, "operation_id": key, "group": "refund_only", "manual_reason": "missing_items"}
    first = ok(client.put(f"{V}/cases/{r['id']}/refund-classification", headers=auth, json=body))
    again = ok(client.put(f"{V}/cases/{r['id']}/refund-classification", headers=auth, json=body))        # the same click twice
    assert not first["replayed"] and again["replayed"] and again["refund"]["revision"] == 1
    assert len(again["audit"]) == 1
    changed = {**body, "manual_reason": "wrong_items"}
    assert client.put(f"{V}/cases/{r['id']}/refund-classification", headers=auth, json=changed).status_code == 409   # same id, other content
    ok(classify(client, auth, r["id"], revision=1, group="sample"))
    assert client.put(f"{V}/cases/{r['id']}/refund-classification", headers=auth, json=body).status_code == 409        # state moved on


def test_refund_summary_counts_by_group_and_overview_counts_unchecked(client, auth, world):
    r = case_of(client, auth, "4000000000000000003")
    s = ok(client.get(f"{V}/refund/summary", headers=auth, params={"from": "2026-11-01", "to": "2026-11-30"}))
    by = {g["group"]: g["cases"] for g in s["groups"]}
    assert by == {"return_refund": 2, "refund_only": 1, "sample": 0} and s["unchecked"] == 1 and s["checked"] == 0
    assert ok(client.get(f"{V}/overview", headers=auth))["refund_only_unclassified"] == 1
    ok(classify(client, auth, r["id"], group="sample"))
    s = ok(client.get(f"{V}/refund/summary", headers=auth, params={"from": "2026-11-01", "to": "2026-11-30"}))
    assert {g["group"]: g["cases"] for g in s["groups"]} == {"return_refund": 2, "refund_only": 0, "sample": 1}
    assert s["checked"] == 1 and s["manual_classified"] == 1
    assert ok(client.get(f"{V}/overview", headers=auth))["refund_only_unclassified"] == 0
    assert client.get(f"{V}/refund/summary", headers=auth, params={"from": "2026-11-30", "to": "2026-11-01"}).status_code == 422
    assert client.get(f"{V}/refund/summary", headers=auth, params={"from": "2025-01-01", "to": "2026-11-01"}).status_code == 422   # > 366 days


# ============================================================ denominators and the V25 report

def den(client, h, **kw):
    return client.post(f"{V}/denominators", headers=h, json={"from": "2026-11-01", "to": "2026-11-30", "channel": "tiktok", "total_orders": 100, **kw})


def report(client, h, **kw):
    return ok(client.get(f"{V}/report", headers=h, params={"from": "2026-11-01", "to": "2026-11-30", **kw}))


def test_report_counts_three_units_by_v25_dates_and_says_when_there_is_no_denominator(client, auth, world):
    r = report(client, auth)
    c = r["counts"]
    # REQ1 (2 SKU units on one line), REQ2, the refund-only request and one failed order: 3 requests on one order + 1 failed order
    assert c["returns"] == {"sku_lines": 3, "cases": 3, "orders": 2} and c["all"]["cases"] == 4
    assert c["return_with_goods"]["cases"] == 2 and c["refund_only"]["cases"] == 1 and c["regular_refund"]["cases"] == 1
    assert c["failed"] == {"sku_lines": 1, "cases": 1, "orders": 1} and c["redelivered"]["cases"] == 0 and c["affected_orders"] == 3
    assert r["denominator"]["exists"] is False and r["denominator"]["reason"] == "missing" and "Chưa có mẫu số" in r["denominator"]["message"]
    assert r["ratios"] == {"return_order_rate": None, "failed_order_rate": None, "denominator_missing": True, "shown": False}
    assert r["unfiltered"] and r["date_fallback"]["cases"] == 0 and r["coverage"]["undated"] == 0
    assert [d["day"] for d in r["daily"] if d["returns"]["cases"]] == ["2026-11-18"]
    assert [d["day"] for d in r["daily"] if d["failed"]["cases"]] == ["2026-11-12"]                      # cancelled time, not creation or import time
    assert {x["channel"] for x in r["by_channel"]} == {"tiktok"}
    # channel, source and date filters
    assert report(client, auth, channel="shopee")["counts"]["all"]["cases"] == 0
    assert report(client, auth, source="failed")["counts"]["all"]["cases"] == 1
    assert report(client, auth, source="sample_refund")["counts"]["all"]["cases"] == 0
    assert report(client, auth, **{"from": "2026-11-13"})["counts"]["failed"]["cases"] == 0
    assert report(client, auth, **{"from": "2026-11-12", "to": "2026-11-12"})["counts"]["failed"]["cases"] == 1   # the end day is inclusive
    for bad in ({"from": "2026-11-30", "to": "2026-11-01"}, {"from": "2025-01-01"}, {"from": "2026-13-01"}, {"channel": "xyz"}, {"source": "xyz"}):
        assert client.get(f"{V}/report", headers=auth, params={"from": "2026-11-01", "to": "2026-11-30", **bad}).status_code == 422


def test_return_ratio_is_orders_over_the_manual_denominator_and_only_when_unfiltered(client, auth, world):
    d = ok(den(client, auth, total_orders=3), 201)
    assert d["channel"] == "tiktok" and d["revision"] == 1 and d["scope_type"] == "shop"
    assert d["scope_key"] == '["shop","2026-11-01","2026-11-30",""]'                                       # V25 key, byte for byte
    r = report(client, auth, channel="tiktok")
    assert r["denominator"]["exists"] and r["denominator"]["total_orders"] == 3
    assert r["ratios"]["return_order_rate"] == pytest.approx(2 / 3 * 100) and r["ratios"]["failed_order_rate"] == pytest.approx(1 / 3 * 100)
    assert r["ratios"]["denominator_missing"] is False
    # filtering by anything else drops the ratio (there is no denominator for that slice)
    f = report(client, auth, channel="tiktok", source="failed")
    assert f["ratios"]["return_order_rate"] is None and f["denominator"]["reason"] == "filtered" and f["unfiltered"] is False
    assert report(client, auth, channel="tiktok", sku="MIU88")["ratios"]["return_order_rate"] is None
    assert report(client, auth, channel="tiktok", sku="MIU88")["counts"]["all"]["cases"] == 1
    assert report(client, auth, channel="tiktok", carrier="GHN")["counts"]["all"]["cases"] == 1
    # an exact period only: another period or channel has no denominator
    assert report(client, auth, channel="tiktok", **{"to": "2026-11-29"})["denominator"]["exists"] is False
    assert report(client, auth, channel="all")["denominator"]["exists"] is False          # "all channels" is its own scope (V25)
    ok(den(client, auth, channel="all", total_orders=10), 201)
    assert report(client, auth, channel="all")["ratios"]["return_order_rate"] == pytest.approx(20.0)


def test_denominator_crud_rules(client, auth, world, make_user):
    assert den(client, auth, total_orders=2).status_code == 422                       # below the 3 different orders already in the period
    assert den(client, auth, total_orders=-1).status_code == 422
    assert den(client, auth, channel="x").status_code == 422
    assert den(client, auth, **{"from": "2026-11-30", "to": "2026-11-01"}).status_code == 422
    assert den(client, auth, revision=3).status_code == 409
    assert den(client, auth, customer_key="tên khách").status_code == 422
    assert den(client, auth, customer_key="username:b***").status_code == 422
    created = ok(den(client, auth, total_orders=50, note="Số liệu sàn tháng 11"), 201)
    assert den(client, auth).status_code == 409                                       # the same scope again: update instead
    did = created["id"]
    assert client.put(f"{V}/denominators/{did}", headers=auth, json={"revision": 9, "total_orders": 60}).status_code == 409
    assert client.put(f"{V}/denominators/{did}", headers=auth, json={"revision": 1, "total_orders": 2}).status_code == 422
    up = ok(client.put(f"{V}/denominators/{did}", headers=auth, json={"revision": 1, "total_orders": 60, "note": "điều chỉnh"}))
    assert up["total_orders"] == 60 and up["revision"] == 2 and up["note"] == "điều chỉnh"
    listed = ok(client.get(f"{V}/denominators", headers=auth, params={"from": "2026-11-01", "to": "2026-11-30"}))
    assert [x["total_orders"] for x in listed] == [60] and listed[0]["updated_by_name"] == "Owner"
    assert ok(client.get(f"{V}/denominators", headers=auth, params={"channel": "shopee"})) == []
    # a customer scope needs a buyer account found in the period: none here (no personal data was imported)
    assert den(client, auth, customer_key="username:khach.mot", total_orders=5).status_code == 422
    # the warehouse role may type totals but not delete; viewers cannot do anything
    worker = make_user("kho@example.com", "warehouse")
    assert client.delete(f"{V}/denominators/{did}", headers=worker, params={"revision": 2}).status_code == 403
    assert client.delete(f"{V}/denominators/{did}", headers=auth, params={"revision": 1}).status_code == 409
    assert ok(client.delete(f"{V}/denominators/{did}", headers=auth, params={"revision": 2})) == {"deleted": True}
    assert ok(client.get(f"{V}/denominators", headers=auth)) == []
    viewer = make_user("xem@example.com", "viewer")
    assert client.get(f"{V}/denominators", headers=viewer).status_code == 403 and client.get(f"{V}/report", headers=viewer,
                                                                                                params={"from": "2026-11-01", "to": "2026-11-02"}).status_code == 403
    with_audit = [a["action"] for a in ok(client.get(f"{V}/cases/{case_of(client, auth, REQ1)['id']}", headers=auth))["audit"]]
    assert with_audit == []                                                            # denominator events are not case events


def test_customer_scope_denominator_uses_the_stored_buyer_account(client, auth, world, make_user, db_session):
    with db_session() as s:
        case = s.scalar(select(ReturnCase).where(ReturnCase.external_id == REQ1))
        s.add(ReturnCaseExtras(case_id=case.id, workspace_id=case.workspace_id, buyer_username="khach.mot", customer_name="Nguyễn Văn Khách"))
        s.commit()
    worker = make_user("kho@example.com", "warehouse")
    assert den(client, worker, customer_key="username:khach.mot", total_orders=5).status_code == 403   # a buyer account is personal data
    c = ok(den(client, auth, customer_key="username:khach.mot", total_orders=5), 201)
    assert c["scope_type"] == "customer" and c["customer_key"] == "username:khach.mot"
    shown = ok(client.get(f"{V}/denominators", headers=worker))
    assert shown[0]["customer_key"] is None and shown[0]["scope_key"] is None and shown[0]["personal_masked"]
    assert den(client, auth, customer_key="username:khach.mot", total_orders=0).status_code == 409    # already exists
    d2 = den(client, auth, customer_key="username:nguoi.la", total_orders=5)
    assert d2.status_code == 422


def test_report_never_uses_creation_date_without_flagging_it(client, auth, world, db_session):
    """A cancelled order without a cancel time uses its creation time and is flagged; one V25 could not date is counted as undated."""
    with db_session() as s:
        failed = s.scalar(select(ReturnCase).where(ReturnCase.workflow == "delivery_failed"))
        failed.cancelled_at = None
        failed.ordered_at = datetime(2026, 11, 5, 10, 0, tzinfo=VN)
        s.commit()
    r = report(client, auth)
    assert [d["day"] for d in r["daily"] if d["failed"]["cases"]] == ["2026-11-05"]
    assert r["date_fallback"] == {"cases": 1, "orders": 1} and r["counts"]["failed_created_date"]["cases"] == 1
    assert [d["day"] for d in r["daily"] if d["failed_created_date"]["cases"]] == ["2026-11-05"]
    item = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    assert item["report_date"]["fallback"] and item["report_date"]["source"] == "Created Time"
    with db_session() as s:
        failed = s.scalar(select(ReturnCase).where(ReturnCase.workflow == "delivery_failed"))
        failed.ordered_at = None
        failed.requested_at = None
        s.add(ReturnCaseExtras(case_id=failed.id, workspace_id=failed.workspace_id, reporting_date_source="missing"))
        s.commit()
    r = report(client, auth)
    assert r["counts"]["failed"]["cases"] == 0 and r["coverage"]["undated"] == 1


def test_redelivered_orders_are_reported_apart_from_failed(client, auth, world):
    f = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    ok(client.post(f"{V}/cases/{f['id']}/redelivery", headers=auth, json={"action": "confirm", "note": "khách xác nhận nhận hàng"}))
    c = report(client, auth)["counts"]
    assert c["failed"]["cases"] == 0 and c["redelivered"] == {"sku_lines": 1, "cases": 1, "orders": 1} and c["observed_failed"]["cases"] == 1
    assert c["affected_orders"] == 2
    assert report(client, auth, source="redelivered")["counts"]["all"]["cases"] == 1


def test_overview_strip_counts_what_needs_doing(client, auth, world):
    o = ok(client.get(f"{V}/overview", headers=auth))
    assert o["waiting_receipt"] == 3 and o["delivery_issues"] == 0 and o["refund_only_unclassified"] == 1
    assert o["denominators_missing"]["month"] == datetime.now(VN).strftime("%Y-%m") and "denominators_missing" in o
    a = case_of(client, auth, REQ1)
    soon = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    ok(put_delivery(client, auth, a["id"], status="Đang đòi đơn", followup_at=(datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(), note="x"))
    o = ok(client.get(f"{V}/overview", headers=auth))
    assert o["delivery_issues"] == 1 and o["followups_overdue"] == 1 and o["unassigned"] == 1 and o["followups_due_today"] == 0
    ok(client.post(f"{B}/receiving/scan", headers=auth, json={"code": T1, "warehouse_id": world}))
    o = ok(client.get(f"{V}/overview", headers=auth))
    assert o["waiting_receipt"] == 2 and o["delivery_issues"] == 0                       # a received parcel is no longer chased
    assert soon


# ============================================================ access

def test_roles_on_the_v25_endpoints(client, auth, world, make_user):
    acc, worker, viewer = make_user("kt@example.com", "accountant"), make_user("kho@example.com", "warehouse"), make_user("xem@example.com", "viewer")
    a = case_of(client, auth, REQ1)
    for h in (acc, worker):                                                             # read: every member with returns access
        assert client.get(f"{V}/cases", headers=h).status_code == 200 and client.get(f"{V}/overview", headers=h).status_code == 200
        assert client.get(f"{V}/report", headers=h, params={"from": "2026-11-01", "to": "2026-11-30"}).status_code == 200
        assert client.get(f"{V}/refund/summary", headers=h, params={"from": "2026-11-01", "to": "2026-11-30"}).status_code == 200
    for h in (viewer,):
        for url in ("/cases", "/overview", "/contacts", "/denominators"):
            assert client.get(f"{V}{url}", headers=h).status_code == 403
        assert put_delivery(client, h, a["id"]).status_code == 403
    assert put_delivery(client, acc, a["id"]).status_code == 403                         # the accountant reads only
    assert client.post(f"{V}/contacts", headers=acc, json={"carrier": "GHN", "courier_name": "A"}).status_code == 403
    assert classify(client, acc, a["id"], group="sample").status_code == 403
    assert ok(den(client, acc, total_orders=10), 201)["revision"] == 1                    # but the accountant may type the sales totals
    for h in (auth, worker):                                                              # work: managers and warehouse
        c = case_of(client, auth, REQ2 if h is worker else REQ1)
        assert put_delivery(client, h, c["id"]).status_code == 200
    # another workspace sees none of it
    reg = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1"}).json()
    other = {"Authorization": f"Bearer {reg['token']}", "X-Workspace-Id": reg["me"]["workspaces"][0]["id"]}
    assert hub(client, other)["total"] == 0 and client.get(f"{V}/cases/{a['id']}", headers=other).status_code == 404
    assert put_delivery(client, other, a["id"]).status_code == 404 and ok(client.get(f"{V}/denominators", headers=other)) == []
    assert classify(client, other, a["id"], group="sample").status_code == 404
    assert report(client, other)["counts"]["all"]["cases"] == 0


def test_masking_in_the_list_and_the_report_for_a_warehouse_member(client, auth, world, make_user, db_session):
    with db_session() as s:
        case = s.scalar(select(ReturnCase).where(ReturnCase.external_id == REQ1))
        s.add(ReturnCaseExtras(case_id=case.id, workspace_id=case.workspace_id, buyer_username="khach.mot", customer_name="Nguyễn Văn Khách",
                               delivery_courier_phone="0900000000", delivery_branch_phone="0280000000"))
        s.commit()
    worker = make_user("kho@example.com", "warehouse")
    mine = next(i for i in hub(client, auth)["items"] if i["external_id"] == REQ1)
    theirs = next(i for i in hub(client, worker)["items"] if i["external_id"] == REQ1)
    assert mine["extras"]["customer_name"] == "Nguyễn Văn Khách" and mine["extras"]["delivery"]["courier_phone"] == "0900000000"
    assert theirs["extras"]["customer_name"] is None and theirs["extras"]["buyer_username"] is None and theirs["extras"]["personal_masked"]
    assert theirs["extras"]["delivery"]["courier_phone"] is None and theirs["extras"]["delivery"]["branch_phone"] is None
    assert hub(client, worker, q="Nguyễn")["total"] == 0 and hub(client, auth, q="Nguyễn")["total"] == 1       # search cannot reveal a hidden name
    assert hub(client, worker, q="khach.mot")["total"] == 0
    blob = str(ok(client.get(f"{V}/cases/{mine['id']}", headers=worker))) + str(report(client, worker)) + str(hub(client, worker))
    assert "Nguyễn" not in blob and "khach.mot" not in blob and "0900000000" not in blob


# ============================================================ the Returns overview ratio

def overview_report(client, h):
    return ok(client.get(f"{B}/reports/overview", headers=h, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}))


def test_overview_keeps_the_sales_figure_and_flags_a_missing_denominator(client, auth, world):
    t = overview_report(client, auth)["totals"]
    assert t["denominator_missing"] is True and t["return_rate_basis"] == "sales" and t["return_rate"] is None       # nothing sold in the ERP: no figure
    assert t["return_rate_sales_based"] is None and t["denominator_orders"] is None and t["return_orders"] == 2
    ch = overview_report(client, auth)["by_channel"][0]
    assert ch["name"] == "tiktok" and ch["denominator_missing"] is True and ch["return_rate_basis"] == "sales"
    assert "mẫu số" in " ".join(overview_report(client, auth)["notes"])


def test_overview_uses_the_v25_ratio_when_a_denominator_matches_the_period(client, auth, world):
    ok(den(client, auth, channel="all", total_orders=4), 201)
    ok(den(client, auth, channel="tiktok", total_orders=8), 201)
    ov = overview_report(client, auth)
    t = ov["totals"]
    assert t["denominator_missing"] is False and t["return_rate_basis"] == "denominator" and t["denominator_orders"] == 4
    assert t["return_rate"] == 0.5 and t["return_orders"] == 2                                  # a fraction like before: 2 orders / 4
    assert ov["by_channel"][0]["return_rate"] == 0.25 and ov["by_channel"][0]["return_rate_basis"] == "denominator"
    # another period has no denominator: back to the sales figure, flagged
    other = ok(client.get(f"{B}/reports/overview", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-29"}))["totals"]
    assert other["denominator_missing"] is True and other["return_rate_basis"] == "sales"
