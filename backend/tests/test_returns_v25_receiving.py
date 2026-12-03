"""Receiving the V25 way: no shift, a scan matches tracking / order / request id, one scan receives everything still waiting,
unknown codes are errors, several cases need a confirmation, cases that need no parcel are refused."""
import uuid

from sqlalchemy import select

from app.models_returns import ReturnReceipt
from app.models_returns_v25 import ReturnCaseExtras

from .test_returns import B, REQ1, REQ2, T1, T2, TT_HEAD, by_request, detail, mk_wh, ok, scan, tt_row, upload
from .test_returns_v25_ops import V, fail_row, fail_upload, hub

ORDER = "586000000000000001"


def two_parcel_case():
    """One request, two SKU lines shipped in two parcels (two tracking codes)."""
    return [TT_HEAD, tt_row(), tt_row(sku="1700000000000000002", seller="MIU88", qty="1", tracking=T2)]


def test_a_scan_matches_tracking_order_code_or_request_id(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(), tt_row(request=REQ2, order="586000000000000002", sku="1700000000000000002", seller="MIU88",
                                                              qty="1", tracking=T2, kind="Return and refund"),
                                 tt_row(request="4000000000000000003", order="586000000000000003", sku="1700000000000000003", seller="MIU77", qty="1",
                                        tracking="862000000333")]))
    by_tracking = ok(scan(client, auth, T1.lower(), wh))                         # normalised like any scanner input
    assert by_tracking["outcome"] == "received" and by_tracking["cases"][0]["matched_by"] == "tracking"
    by_order = ok(scan(client, auth, "586000000000000002", None))
    assert by_order["outcome"] == "received" and by_order["cases"][0]["matched_by"] == "order" and by_order["case_number"]
    by_request = ok(scan(client, auth, "4000000000000000003", wh))
    assert by_request["cases"][0]["matched_by"] == "request"
    assert all(detail(client, auth, c["id"])["has_receipt"] for c in ok(client.get(f"{B}/cases", headers=auth))["items"])
    assert ok(scan(client, auth, "586000000000000002", wh))["outcome"] == "duplicate"


def test_one_scan_receives_every_parcel_still_waiting_for_the_case(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, two_parcel_case()))
    c = by_request(client, auth)
    assert c["parcel_count"] == 2
    one = ok(scan(client, auth, T1, wh))                                          # a tracking code receives its own parcel
    assert one["received_count"] == 1 and detail(client, auth, c["id"])["received_parcels"] == 1
    rest = ok(scan(client, auth, ORDER, wh, request_id="req-rest"))             # the order code receives what is still waiting
    assert rest["outcome"] == "received" and rest["received_count"] == 1 and rest["received"][0]["tracking_code"] == T2
    full = detail(client, auth, c["id"])
    assert full["received_parcels"] == 2 and all(p["received_at"] for p in full["parcels"])
    assert ok(scan(client, auth, ORDER, wh))["outcome"] == "duplicate"
    # a fresh case: the request id receives both parcels in one scan, with one event per parcel
    wh2 = mk_wh(client, auth, "SG")
    ok(upload(client, auth, wh2, [TT_HEAD, tt_row(request=REQ2, order="586000000000000009", tracking="862000000444"),
                                  tt_row(request=REQ2, order="586000000000000009", sku="1700000000000000005", seller="MIU55", qty="1",
                                         tracking="862000000555")], shop="Shop2"))
    both = ok(scan(client, auth, REQ2, wh2))
    assert both["received_count"] == 2 and len(both["event_ids"]) == 2 and {r["tracking_code"] for r in both["received"]} == {"862000000444", "862000000555"}
    # undoing the first parcel of the batch is allowed even though the second was received after it by the same scan
    ok(client.post(f"{B}/receiving/undo", headers=auth, json={"event_id": both["event_ids"][0], "reason": "quét nhầm kiện hàng"}))
    assert detail(client, auth, both["case_id"])["received_parcels"] == 1


def test_a_case_without_any_tracking_code_is_received_as_a_whole(client, auth, db_session):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(tracking="")]))
    c = by_request(client, auth)
    assert c["parcel_count"] == 0 and c["tracking_codes"] == []
    r = ok(scan(client, auth, ORDER, wh, request_id="req-order"))
    assert r["outcome"] == "received" and r["parcel_id"] is None and r["received"][0]["tracking_code"] == ""
    full = detail(client, auth, c["id"])
    assert full["has_receipt"] and full["primary_state"] == "received" and full["receipts"][0]["match_state"] == "matched"
    assert ok(scan(client, auth, ORDER, wh))["outcome"] == "duplicate"
    assert ok(scan(client, auth, ORDER, wh, request_id="req-order"))["replayed"]
    ok(client.post(f"{B}/receiving/undo", headers=auth, json={"event_id": r["event_id"], "reason": "quét nhầm kiện hàng"}))
    assert not detail(client, auth, c["id"])["has_receipt"]
    assert ok(scan(client, auth, ORDER, wh))["outcome"] == "received"


def test_several_cases_behind_an_order_code_need_the_exact_list_confirmed(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(), tt_row(request=REQ2, sku="1700000000000000002", seller="MIU88", qty="1", tracking=T2)]))
    r = ok(scan(client, auth, ORDER, wh, request_id="req-ask"))
    assert r["outcome"] == "needs_confirmation" and {c["external_id"] for c in r["candidates"]} == {REQ1, REQ2}
    assert all(c["pending_parcel_ids"] for c in r["candidates"]) and r["event_id"] is None
    assert not any(detail(client, auth, c["case_id"])["has_receipt"] for c in r["candidates"])
    ids = [c["case_id"] for c in r["candidates"]]
    assert scan(client, auth, ORDER, wh, confirm_case_ids=[ids[0]]).status_code == 409
    done = ok(scan(client, auth, ORDER, wh, confirm_case_ids=ids[::-1]))
    assert done["received_count"] == 2 and all(detail(client, auth, i)["has_receipt"] for i in ids)
    # a case that was already received is not asked about again: only the other one is pending
    wh2 = mk_wh(client, auth, "SG")
    ok(upload(client, auth, wh2, [TT_HEAD, tt_row(request="4000000000000000007", order="586000000000000077", tracking="862000000777"),
                                  tt_row(request="4000000000000000008", order="586000000000000077", sku="1700000000000000008", seller="MIU08", qty="1",
                                         tracking="862000000888")], shop="Shop2"))
    ok(scan(client, auth, "862000000777", wh2))
    assert ok(scan(client, auth, "586000000000000077", wh2))["outcome"] == "received"


def test_cases_that_need_no_physical_return_are_refused_with_the_reason(client, auth, db_session):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(request=REQ1, status="Request rejected", tracking="862000000111"),
                                 tt_row(request=REQ2, order="586000000000000002", tracking="862000000222")]))
    ok(fail_upload(client, auth, wh, [fail_row()]))
    rejected = scan(client, auth, "862000000111", wh)
    assert rejected.status_code == 409 and rejected.json()["detail"]["skipped"][0]["reason"] == "rejected"
    assert "bị sàn từ chối" in rejected.json()["detail"]["message"]
    # a manager decided no goods come back
    c = by_request(client, auth, REQ2)
    ok(client.put(f"{B}/cases/{c['id']}", headers=auth, json={"version": c["version"], "note": "khách đã nhận lại tiền, không gửi hàng", "no_physical_return": True}))
    none = scan(client, auth, "862000000222", wh)
    assert none.status_code == 409 and none.json()["detail"]["skipped"][0]["reason"] == "no_return"
    # redelivered to the customer (V25): the parcel never comes back
    failed = next(i for i in hub(client, auth)["items"] if i["workflow"] == "delivery_failed")
    ok(client.post(f"{V}/cases/{failed['id']}/redelivery", headers=auth, json={"action": "confirm", "note": "khách xác nhận đã nhận hàng"}))
    again = scan(client, auth, "GHN100000001", wh)
    assert again.status_code == 409 and again.json()["detail"]["skipped"][0]["reason"] == "redelivered"
    assert "phát lại thành công" in again.json()["detail"]["message"]
    # reopening the redelivery makes the parcel receivable again
    ok(client.post(f"{V}/cases/{failed['id']}/redelivery", headers=auth, json={"action": "reopen", "note": "đối chiếu lại, khách chưa nhận"}))
    assert ok(scan(client, auth, "GHN100000001", wh))["outcome"] == "received"
    with db_session() as s:
        assert len(list(s.scalars(select(ReturnReceipt)))) == 1                     # the refusals wrote nothing


def test_the_original_tracking_code_of_a_v25_case_is_found(client, auth, db_session):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row()]))
    c = by_request(client, auth)
    with db_session() as s:
        s.add(ReturnCaseExtras(case_id=uuid.UUID(c["id"]), workspace_id=uuid.UUID(auth["X-Workspace-Id"]), v25_tracking_id="OUTBOUND-777"))
        s.commit()
    r = ok(scan(client, auth, "outbound-777", wh))
    assert r["outcome"] == "received" and r["case_id"] == c["id"]


def test_the_outbound_code_of_a_source_row_finds_the_case_too(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(original="862000000001")]))
    r = ok(scan(client, auth, "862000000001", wh))                                   # Original Logistics Tracking ID, not the return code
    assert r["outcome"] == "received" and r["cases"][0]["matched_by"] == "tracking"


def test_sessions_stay_optional_and_open_without_a_shift(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, two_parcel_case()))
    s = ok(client.post(f"{B}/sessions", headers=auth, json={"warehouse_id": wh, "courier_name": "Anh Tuấn"}), 201)
    r = ok(scan(client, auth, T1, wh, session_id=s["id"]))
    assert r["outcome"] == "received"
    assert ok(client.get(f"{B}/sessions/{s['id']}", headers=auth))["parcels"] == 1
    assert ok(scan(client, auth, T2, wh))["outcome"] == "received"                  # and a scan without any session is fine too
    assert client.post(f"{B}/sessions", headers=auth, json={"warehouse_id": 99999}).status_code == 422


def test_replayed_request_id_with_other_content_is_refused(client, auth):
    wh = mk_wh(client, auth)
    ok(upload(client, auth, wh, two_parcel_case()))
    ok(scan(client, auth, T1, wh, request_id="req-1"))
    assert scan(client, auth, T2, wh, request_id="req-1").status_code == 409
    assert ok(scan(client, auth, T1, wh, request_id="req-1"))["replayed"]
