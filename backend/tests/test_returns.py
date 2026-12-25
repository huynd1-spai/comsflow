"""Returns API on real PostgreSQL: sources, receipt ledger and matching, inspection, processing, claims, evidence,
extras (restock, orders), reports, role limits and tenant isolation."""
import io
import threading
from datetime import datetime, timedelta, timezone

from openpyxl import Workbook, load_workbook
from sqlalchemy import select, update

from app.models_inventory import StockMovement
from app.models_returns import ReturnCase, ReturnEvent, ReturnReceipt
from app.services import returns_kpis

from .test_returns_engine import TT_HEAD, tt_row

B = "/api/returns"
VN = timezone(timedelta(hours=7))
TODAY = datetime.now(VN).date()
T1, T2 = "862000000999", "862000000777"
REQ1, REQ2 = "4000000000000000001", "4000000000000000002"


# ---------------------------------------------------------------- helpers

def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text}"
    return r.json()


def mk_wh(client, h, code="HN"):
    return ok(client.post("/api/master/warehouses", headers=h, json={"code": code, "name": f"Kho {code}"}), 201)["id"]


def open_shift(client, h, wh):
    return ok(client.post("/api/wms/shifts/start-self", headers=h, json={"warehouse_id": wh}))


def give_shift(client, auth, user, wh, code="NV1"):
    """A manager creates the staff profile and today's all-day assignment (how a warehouse account gets a shift)."""
    me = ok(client.get("/api/auth/me", headers=user))
    staff = ok(client.post("/api/wms/staff", headers=auth, json={"code": code, "name": f"Nhân viên {code}", "user_id": me["id"]}), 201)
    shift = ok(client.post("/api/wms/shifts", headers=auth, json={"name": f"Cả ngày {code}", "start_time": "00:00", "end_time": "23:59"}), 201)
    ok(client.post("/api/wms/schedule", headers=auth, json={"date": TODAY.isoformat(), "staff_id": staff["id"], "shift_id": shift["id"],
                                                          "warehouse_id": wh}), 201)
    return me["id"]


def book(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def two_requests():
    return [TT_HEAD, tt_row(), tt_row(request=REQ2, sku="1700000000000000002", seller="MIU88", qty="1", tracking=T2, reason="Poor quality")]


def upload(client, h, wh, rows, *, kind="customer_return", channel="tiktok", shop="ComsMiu", step="commit", mapping="", fingerprint="",
           name="hoan.xlsx"):
    data = rows if isinstance(rows, bytes) else book(rows)
    return client.post(f"{B}/import/{step}", headers=h, files={"file": (name, data)},
                       data={"kind": kind, "channel": channel, "shop": shop, "warehouse_id": str(wh), "mapping": mapping, "fingerprint": fingerprint})


def cases(client, h, **params):
    return ok(client.get(f"{B}/cases", headers=h, params={"limit": 500, **params}))["items"]


def by_request(client, h, request=REQ1):
    return next(c for c in cases(client, h) if c["external_id"] == request)


def detail(client, h, cid):
    return ok(client.get(f"{B}/cases/{cid}", headers=h))


def scan(client, h, code, wh, **kw):
    return client.post(f"{B}/receiving/scan", headers=h, json={"code": code, "warehouse_id": wh, **kw})


def inspect(client, h, c, quantities=None, condition="full", **kw):
    c = detail(client, h, c["id"])
    items = [i for i in c["items"] if i["active"]]
    quantities = quantities if quantities is not None else [i["qty_expected"] for i in items]
    body = {"version": c["version"], "condition": condition, "note": "đã đếm tại kho",
            "items": [{"id": i["id"], "quantity": q} for i, q in zip(items, quantities)], **kw}
    return client.post(f"{B}/cases/{c['id']}/inspection", headers=h, json=body)


def processing(client, h, c, note="cập nhật xử lý hồ sơ", **kw):
    return client.put(f"{B}/cases/{c['id']}", headers=h, json={"version": detail(client, h, c["id"])["version"], "note": note, **kw})


def claim(client, h, c, claim_id=None, **kw):
    body = {"version": detail(client, h, c["id"])["version"], "status": "open", "reason": "Kiện hàng bị rách hộp", **kw}
    url = f"{B}/cases/{c['id']}/claims" + (f"/{claim_id}" if claim_id else "")
    return (client.put if claim_id else client.post)(url, headers=h, json=body)


def setup(client, auth):
    wh = mk_wh(client, auth)
    open_shift(client, auth, wh)
    return wh


# ---------------------------------------------------------------- sources

def test_preview_writes_nothing_and_commit_creates_one_case_per_request(client, auth):
    wh = setup(client, auth)
    p = ok(upload(client, auth, wh, two_requests(), step="preview"))
    assert p["can_commit"] and p["summary"]["requests"] == 2 and p["summary"]["new_requests"] == 2 and p["summary"]["orders"] == 1
    assert p["tiktok"] and p["mapping"]["tracking"] == "Return Logistics Tracking ID"
    assert cases(client, auth) == []
    data = book(two_requests())                          # the same bytes: openpyxl stamps the current time into new files
    r = ok(upload(client, auth, wh, data, fingerprint=p["fingerprint"]))
    assert (r["created"], r["updated"], r["reused"]) == (2, 0, False)
    a, b = by_request(client, auth), by_request(client, auth, REQ2)
    assert a["tracking_codes"] == [T1] and b["tracking_codes"] == [T2] and a["order_number"] == b["order_number"]
    assert a["return_date"] == "2026-11-18" and a["carrier"] == "" and a["warehouse_id"] == wh
    assert a["obligation"] == "required" and a["primary_state"] == "needs_check" and not a["has_receipt"]
    assert a["reason_group"] == "size" and b["reason_group"] == "quality"
    assert a["order_amount"] == 199000 and a["goods_value"] == 198000
    item = a["items"][0]
    assert (item["product_code"], item["seller_sku"], item["sku_id"], item["qty_expected"], item["variation"]) == \
           ("MIU25-SET", "MIU25-SET", "1700000000000000001", 2, "Đen, M")
    again = ok(upload(client, auth, wh, data))
    assert again["reused"] and len(cases(client, auth)) == 2
    reexport = ok(upload(client, auth, wh, two_requests(), name="khac.xlsx"))            # another file, same content
    assert (reexport["created"], reexport["updated"]) == (0, 0) and len(cases(client, auth)) == 2


def test_a_file_with_any_bad_row_saves_nothing(client, auth):
    wh = setup(client, auth)
    rows = [TT_HEAD, tt_row(), tt_row(request="", seller="Z")]
    p = ok(upload(client, auth, wh, rows, step="preview"))
    assert not p["can_commit"] and p["summary"]["errors"] == 1 and p["errors"][0]["row"] == 3
    assert upload(client, auth, wh, rows).status_code == 422
    assert cases(client, auth) == []
    assert upload(client, auth, wh, [["a"], ["1"]], step="preview").status_code == 422
    assert upload(client, auth, wh, two_requests(), channel="shopee", step="preview").status_code == 422   # TikTok layout
    assert upload(client, auth, wh, two_requests(), shop=" ", step="preview").status_code == 200   # a blank shop is allowed (V25 has no shop)
    assert upload(client, auth, wh, two_requests(), shop="x" * 121, step="preview").status_code == 422
    assert upload(client, auth, wh, two_requests(), mapping='{"nope": "x"}', step="preview").status_code == 422


def test_newer_export_updates_source_only_and_flags_reinspection(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    ok(scan(client, auth, T1, wh))
    ok(inspect(client, auth, c))
    ok(processing(client, auth, c, assigned_to=ok(client.get("/api/auth/me", headers=auth))["id"]))
    newer = [TT_HEAD, tt_row(status="Completed", qty="3", reason="", amount="0")]
    p = ok(upload(client, auth, wh, newer, step="preview"))
    assert p["summary"]["existing_requests"] == 1 and p["summary"]["status_changes"] == 1 and p["summary"]["financial_changes"] == 1
    assert {"status", "quantity", "order_amount"} <= {x["field"] for x in p["rows"][0]["changes"]}
    assert ok(upload(client, auth, wh, newer, fingerprint=p["fingerprint"]))["updated"] == 1
    after = detail(client, auth, c["id"])
    assert after["platform_status"] == "Completed" and after["order_amount"] == 0          # zero is a real value
    assert after["reason_text"] == "Item too big or too small"                             # an empty cell erases nothing
    assert after["inspection_stale"] and after["inspection_status"] == "full" and after["has_receipt"] and after["assigned_to"]
    assert after["items"][0]["qty_expected"] == 3 and after["items"][0]["qty_received"] == 2
    assert not after["received_full"]
    history = ok(client.get(f"{B}/import/history", headers=auth))
    assert len(history) == 2 and history[0]["summary"]["updated"] == 1
    changes = ok(client.get(f"{B}/import/history/{history[0]['id']}/changes", headers=auth))
    assert changes[0]["external_id"] == REQ1 and any(x["field"] == "quantity" for x in changes[0]["changes"])


def test_stale_preview_and_order_conflicts_are_refused(client, auth):
    wh = setup(client, auth)
    other = mk_wh(client, auth, "SG")
    ok(upload(client, auth, wh, two_requests()))
    newer = [TT_HEAD, tt_row(status="Completed")]
    p = ok(upload(client, auth, wh, newer, step="preview"))
    ok(processing(client, auth, by_request(client, auth)))
    assert upload(client, auth, wh, newer, fingerprint=p["fingerprint"]).status_code == 409
    clash = ok(upload(client, auth, wh, [TT_HEAD, tt_row(order="586000000000000009")], step="preview"))
    assert "đơn gốc khác" in clash["errors"][0]["message"]
    moved = ok(upload(client, auth, other, [TT_HEAD, tt_row(status="X")], step="preview"))
    assert "kho khác" in moved["errors"][0]["message"]


def test_older_platform_timestamp_never_rolls_status_back(client, auth):
    wh = setup(client, auth)
    head = [*TT_HEAD, "Return Updated Time"]
    ok(upload(client, auth, wh, [head, [*tt_row(status="Completed"), "20/11/2026 09:00:00"]]))
    p = ok(upload(client, auth, wh, [head, [*tt_row(status="Approved"), "19/11/2026 09:00:00"]], step="preview"))
    assert not p["can_commit"] and "cũ hơn" in p["errors"][0]["message"]


def test_refund_only_is_not_a_missing_parcel(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(kind="Refund only")]))
    c = by_request(client, auth)
    assert (c["obligation"], c["primary_state"], c["refund_only"]) == ("not_required", "not_required", True)
    assert cases(client, auth, state="needs_check") == [] and len(cases(client, auth, state="refund_only")) == 1
    r = scan(client, auth, T1, wh)                                                          # V25 rule (f): refused with a clear message
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NO_RECEIPT_CANDIDATES"
    assert "Chỉ hoàn tiền" in r.json()["detail"]["message"] and r.json()["detail"]["skipped"][0]["reason"] == "refund_only"
    assert ok(client.get(f"{B}/receipts", headers=auth))["total"] == 0                       # nothing was written


# ---------------------------------------------------------------- receiving

def test_receiving_needs_no_shift_but_a_valid_known_code(client, auth):
    wh = mk_wh(client, auth)                                                                 # no shift is opened anywhere (V25 has none)
    assert ok(client.get(f"{B}/receiving/context", headers=auth))["shift_required"] is False
    unknown = scan(client, auth, T1, wh)
    assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "UNKNOWN_CODE"   # unknown code: an error, nothing written
    assert ok(client.get(f"{B}/receipts", headers=auth))["total"] == 0 and ok(client.get(f"{B}/receiving/recent", headers=auth)) == []
    assert cases(client, auth) == []
    ok(upload(client, auth, wh, two_requests()))
    assert scan(client, auth, "ÂBC-123", wh).status_code == 422
    assert scan(client, auth, "ab", wh).status_code == 422
    other = mk_wh(client, auth, "SG")
    assert scan(client, auth, T1, other).status_code == 404                                  # the case belongs to another warehouse
    assert ok(scan(client, auth, T1, None))["outcome"] == "received"                          # warehouse omitted: taken from the case
    assert detail(client, auth, by_request(client, auth)["id"])["warehouse_id"] == wh


def test_receive_duplicate_and_request_id_replay(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    first = ok(scan(client, auth, f'{{"tracking_number": "{T1}"}}', wh, request_id="req-1", method="hid"))
    assert first["outcome"] == "received" and first["items"][0]["product_code"] == "MIU25-SET"
    c = detail(client, auth, first["case_id"])
    assert c["primary_state"] == "received" and c["has_receipt"] and c["inspection_status"] == "pending" and not c["received_full"]
    assert c["parcels"][0]["received_at"] and c["receipts"][0]["match_state"] == "matched"
    replay = ok(scan(client, auth, f'{{"tracking_number": "{T1}"}}', wh, request_id="req-1", method="hid"))
    assert replay["replayed"] and replay["outcome"] == "received" and replay["event_id"] == first["event_id"]
    assert scan(client, auth, T2, wh, request_id="req-1").status_code == 409
    dup = ok(scan(client, auth, T1, wh))
    assert dup["outcome"] == "duplicate" and dup["at"] == first["at"]
    assert ok(client.get(f"{B}/receipts", headers=auth))["total"] == 1
    assert [e["result"] for e in ok(client.get(f"{B}/receiving/recent", headers=auth))] == ["duplicate", "received"]
    assert ok(client.get(f"{B}/receiving/pending", headers=auth))["total"] == 1


WH_HEAD = ["Mã vận đơn", "Mã đơn hàng", "SKU", "Số lượng", "Thời gian nhận", "Nhân viên"]


def test_receipt_evidence_before_the_source_is_matched_later_with_the_original_receiver(client, auth, db_session):
    """A parcel can no longer be "scanned before its source" (unknown codes are errors); the warehouse's own file still can."""
    wh = setup(client, auth)
    ok(upload(client, auth, wh, [WH_HEAD, [T1, "", "", "", "18/11/2026 15:00:00", "Lan (SaleWork)"]], kind="warehouse_receipt"))
    assert cases(client, auth) == []                                                          # no ghost case
    assert ok(client.get(f"{B}/receipts", headers=auth, params={"match_state": "waiting"}))["total"] == 1
    result = ok(upload(client, auth, wh, two_requests()))
    assert result["matched"] == 1
    c = by_request(client, auth)
    assert c["has_receipt"] and c["primary_state"] == "received"
    full = detail(client, auth, c["id"])
    assert full["parcels"][0]["received_at"].startswith("2026-11-18T08:00") and full["receipts"][0]["by"] == "Lan (SaleWork)"
    assert full["items"][0]["qty_received"] is None and full["inspection_status"] == "pending"
    assert any(e["action"] == "source_reconcile" for e in full["events"])
    assert ok(scan(client, auth, T1, wh))["outcome"] == "duplicate"


def test_scan_of_an_unknown_code_writes_nothing_even_when_repeated(client, auth, db_session):
    wh = setup(client, auth)
    for _ in range(2):
        assert scan(client, auth, T1, wh, request_id="req-unknown").status_code == 404
    with db_session() as s:
        assert list(s.scalars(select(ReturnReceipt))) == [] and list(s.scalars(select(ReturnEvent))) == []


def test_receipt_in_another_warehouse_is_not_matched(client, auth):
    wh = setup(client, auth)
    other = mk_wh(client, auth, "SG")
    ok(upload(client, auth, other, [WH_HEAD, [T1, "", "", "", "18/11/2026 15:00:00", "Lan"]], kind="warehouse_receipt"))
    assert ok(upload(client, auth, wh, two_requests()))["matched"] == 0
    waiting = ok(client.get(f"{B}/receipts", headers=auth, params={"match_state": "waiting"}))
    assert waiting["total"] == 1 and waiting["items"][0]["match_state"] == "unmatched"


def shared_code_rows():
    return [TT_HEAD, tt_row(), tt_row(request=REQ2, seller="MIU88", sku="1700000000000000002")]


def test_shared_tracking_code_needs_confirmation_and_a_manager_can_pick_one(client, auth, make_user, db_session):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, shared_code_rows()))
    a = by_request(client, auth)
    assert a["data_conflict"] and a["primary_state"] == "verify"
    r = ok(scan(client, auth, T1, wh))
    assert r["outcome"] == "needs_confirmation" and r["requires_confirmation"] and len(r["candidates"]) == 2 and r["case_id"] is None
    with db_session() as s:                                                                   # asking for confirmation writes nothing
        assert list(s.scalars(select(ReturnReceipt))) == [] and list(s.scalars(select(ReturnEvent).where(ReturnEvent.action == "received"))) == []
    chosen = r["candidates"][0]
    assert scan(client, auth, T1, wh, parcel_id=chosen["parcel_id"]).status_code == 422        # the manager's pick needs a verification note
    worker = make_user("kho@example.com", "warehouse")
    assert scan(client, worker, T1, wh, parcel_id=chosen["parcel_id"], note="đã kiểm tra tem hàng").status_code == 403
    done = ok(scan(client, auth, T1, wh, parcel_id=chosen["parcel_id"], note="đã kiểm tra tem hàng"))
    assert done["outcome"] == "received" and done["match_state"] == "matched" and done["case_id"] == chosen["case_id"]
    second = r["candidates"][1]
    assert scan(client, auth, T1, wh, parcel_id=second["parcel_id"], note="đã kiểm tra tem hàng").status_code == 409


def test_confirming_every_case_behind_one_code_receives_them_all_with_one_ledger_row(client, auth, db_session):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, shared_code_rows()))
    r = ok(scan(client, auth, T1, wh))
    ids = [c["case_id"] for c in r["candidates"]]
    assert scan(client, auth, T1, wh, confirm_case_ids=ids[:1]).status_code == 409             # the list must be exactly what matched
    done = ok(scan(client, auth, T1, wh, confirm_case_ids=ids, request_id="req-multi"))
    assert done["outcome"] == "received" and done["received_count"] == 2 and {x["case_id"] for x in done["received"]} == set(ids)
    assert ok(scan(client, auth, T1, wh, confirm_case_ids=ids, request_id="req-multi"))["replayed"]
    assert all(detail(client, auth, i)["has_receipt"] for i in ids)
    assert ok(client.get(f"{B}/receipts", headers=auth))["total"] == 1                          # one ledger row for the one code
    assert ok(scan(client, auth, T1, wh))["outcome"] == "duplicate"
    # the first parcel of the batch can be undone although the second one was received after it by the same scan
    ok(client.post(f"{B}/receiving/undo", headers=auth, json={"event_id": done["event_ids"][0], "reason": "quét nhầm kiện hàng"}))
    assert not detail(client, auth, ids[0])["has_receipt"] and detail(client, auth, ids[1])["has_receipt"]


def test_manual_link_of_a_waiting_receipt(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(), tt_row(request=REQ2, seller="MIU88", sku="1700000000000000002")]))
    ok(upload(client, auth, wh, [WH_HEAD, [T1, "", "", "", "18/11/2026 15:00:00", "Lan"]], kind="warehouse_receipt"))   # shared code: stays waiting
    receipt = ok(client.get(f"{B}/receipts", headers=auth, params={"match_state": "waiting"}))["items"][0]
    target = by_request(client, auth)
    url = f"{B}/receipts/{receipt['id']}/verify"
    assert client.post(url, headers=auth, json={"version": receipt["version"], "case_id": target["id"], "reason": "ngắn"}).status_code == 422
    assert client.post(url, headers=auth, json={"version": 99, "case_id": target["id"], "reason": "đối chiếu tem vận đơn"}).status_code == 409
    ok(client.post(url, headers=auth, json={"version": receipt["version"], "case_id": target["id"], "reason": "đối chiếu tem vận đơn"}))
    assert detail(client, auth, target["id"])["has_receipt"]
    assert ok(client.post(f"{B}/receipts/reconcile", headers=auth))["matched"] == 0


def test_warehouse_file_is_evidence_only(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    head = ["Mã vận đơn", "Mã đơn hàng", "SKU", "Số lượng", "Thời gian nhận", "Nhân viên"]
    rows = [head, [T1, "", "MIU25-SET", "2", "20/11/2026 15:00:00", "Lan (SaleWork)"], ["999999999999", "", "A", "1", "20/11/2026 15:00:00", "Lan"]]
    p = ok(upload(client, auth, wh, rows, kind="warehouse_receipt", step="preview"))
    assert p["can_commit"] and p["summary"]["valid"] == 2
    r = ok(upload(client, auth, wh, rows, kind="warehouse_receipt"))
    assert r["receipts"] == 2 and r["matched"] == 1
    c = detail(client, auth, by_request(client, auth)["id"])
    assert c["has_receipt"] and c["items"][0]["qty_received"] == 2 and c["inspection_status"] == "pending"
    assert c["quantity_known"] and c["received_full"] and c["receipts"][0]["by"] == "Lan (SaleWork)"
    conflicting = [head, [T1, "", "MIU25-SET", "1", "20/11/2026 15:00:00", "Lan"]]
    bad = ok(upload(client, auth, wh, conflicting, kind="warehouse_receipt", step="preview"))
    assert not bad["can_commit"] and "khác bằng chứng" in bad["errors"][0]["message"]


def test_undo_window_and_guards(client, auth, make_user, db_session):
    wh = setup(client, auth)
    worker = make_user("kho@example.com", "warehouse")
    give_shift(client, auth, worker, wh)
    ok(upload(client, auth, wh, two_requests()))
    r = ok(scan(client, worker, T1, wh))
    assert client.post(f"{B}/receiving/undo", headers=worker, json={"event_id": r["event_id"], "reason": "ngắn"}).status_code == 422
    with db_session() as s:
        s.execute(update(ReturnEvent).where(ReturnEvent.id == r["event_id"]).values(at=datetime.now(timezone.utc) - timedelta(minutes=11)))
        s.commit()
    undo = {"event_id": r["event_id"], "reason": "quét nhầm kiện hàng"}
    assert client.post(f"{B}/receiving/undo", headers=worker, json=undo).status_code == 403
    ok(client.post(f"{B}/receiving/undo", headers=auth, json=undo))
    c = by_request(client, auth)
    assert not c["has_receipt"] and c["primary_state"] == "needs_check"
    assert client.post(f"{B}/receiving/undo", headers=auth, json=undo).status_code == 409
    r2 = ok(scan(client, worker, T1, wh))
    ok(inspect(client, worker, c))
    assert client.post(f"{B}/receiving/undo", headers=auth, json={"event_id": r2["event_id"], "reason": "quét nhầm kiện hàng"}).status_code == 409


def test_handover_session_collects_receipts(client, auth, make_user):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    s = ok(client.post(f"{B}/sessions", headers=auth, json={"warehouse_id": wh, "courier_name": "Anh Tuấn"}), 201)
    r = ok(scan(client, auth, T1, wh, session_id=s["id"]))
    assert r["outcome"] == "received"
    view = ok(client.get(f"{B}/sessions/{s['id']}", headers=auth))
    assert view["parcels"] == 1 and view["receipts"][0]["courier_name"] == "Anh Tuấn"
    worker = make_user("kho@example.com", "warehouse")
    give_shift(client, auth, worker, wh)
    assert scan(client, worker, T2, wh, session_id=s["id"]).status_code == 404
    assert ok(client.get(f"{B}/sessions", headers=worker)) == []
    assert ok(client.post(f"{B}/sessions/{s['id']}/close", headers=auth))["closed_at"]
    assert scan(client, auth, T2, wh, session_id=s["id"]).status_code == 409


def test_concurrent_receipts_of_one_parcel_record_it_once(client, auth, db_session):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    results = []
    threads = [threading.Thread(target=lambda: results.append(scan(client, auth, T1, wh))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    outcomes = sorted(r.json()["outcome"] for r in results)
    assert outcomes == ["duplicate"] * 5 + ["received"], outcomes
    with db_session() as s:
        assert len(list(s.scalars(select(ReturnReceipt)))) == 1


# ---------------------------------------------------------------- inspection, processing, claims

def test_inspection_whole_case_and_stale_version(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    assert inspect(client, auth, c).status_code == 409                                        # nothing received yet
    ok(scan(client, auth, T1, wh))
    assert inspect(client, auth, c, [1]).status_code == 422                                   # "full" needs exact quantity
    assert inspect(client, auth, c, [2], note="ab").status_code == 422
    assert inspect(client, auth, c, [2], version=1).status_code == 409
    out = ok(inspect(client, auth, c, [1], condition="short", location="Kệ H1"))["case"]
    assert (out["inspection_status"], out["location"]) == ("short", "Kệ H1") and out["goods_problem"] and not out["received_full"]
    item = out["items"][0]
    assert (item["qty_received"], item["qty_good"], item["qty_damaged"], item["qty_missing"], item["disposition"]) == (1, 1, 0, 1, "restock")
    redo = ok(inspect(client, auth, c, [2]))["case"]                                          # re-inspection is always allowed
    assert redo["inspection_status"] == "full" and redo["received_full"] and len(redo["inspections"]) == 2


def test_inspection_is_idempotent_by_request_id(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    ok(scan(client, auth, T1, wh))
    c = detail(client, auth, by_request(client, auth)["id"])
    body = {"version": c["version"], "request_id": "insp-1", "condition": "full", "note": "đã đếm",
            "items": [{"id": c["items"][0]["id"], "quantity": 2}]}
    ok(client.post(f"{B}/cases/{c['id']}/inspection", headers=auth, json=body))
    again = ok(client.post(f"{B}/cases/{c['id']}/inspection", headers=auth, json=body))
    assert again["replayed"] and len(again["case"]["inspections"]) == 1
    assert client.post(f"{B}/cases/{c['id']}/inspection", headers=auth, json={**body, "condition": "damaged"}).status_code == 409


def test_inspect_parcel_by_parcel(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(), tt_row(sku="1700000000000000002", seller="MIU88", qty="1", tracking=T2)]))
    c = by_request(client, auth)
    assert c["parcel_count"] == 2 and c["expected_qty"] == 3
    ok(scan(client, auth, T1, wh))
    assert inspect(client, auth, c).status_code == 409                                         # whole case needs both parcels
    full = detail(client, auth, c["id"])
    first = next(p for p in full["parcels"] if p["tracking_code"] == T1)
    part = ok(inspect(client, auth, c, [2, 0], parcel_id=first["id"]))["case"]
    assert part["inspection_partial"] and part["inspection_status"] == "pending" and part["received_qty"] == 2
    assert all(i["qty_missing"] == 0 for i in part["items"])
    assert processing(client, auth, c, processing_status="completed").status_code == 409
    ok(scan(client, auth, T2, wh))
    second = next(p for p in full["parcels"] if p["tracking_code"] == T2)
    done = ok(inspect(client, auth, c, [0, 1], parcel_id=second["id"]))["case"]
    assert not done["inspection_partial"] and done["inspection_status"] == "full" and done["received_full"]
    redo = ok(inspect(client, auth, c, [0, 0], condition="empty", parcel_id=second["id"]))["case"]   # latest per parcel, not a sum
    assert redo["received_qty"] == 2 and redo["inspection_status"] == "other"     # "empty" cannot describe a non-empty total


def test_processing_status_guards(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    assert processing(client, auth, c, note="ngắn", processing_status="checking").status_code == 422
    assert processing(client, auth, c, processing_status="completed").status_code == 409
    assert processing(client, auth, c, processing_status="compensated").status_code == 409
    assert processing(client, auth, c, processing_status="bogus").status_code == 409
    lost = ok(processing(client, auth, c, processing_status="lost"))
    assert lost["primary_state"] == "lost"
    back = ok(processing(client, auth, c, processing_status="suspected_lost"))
    assert back["primary_state"] == "suspected_lost"
    ok(processing(client, auth, c, processing_status="pending"))
    ok(scan(client, auth, T1, wh))
    assert processing(client, auth, c, no_physical_return=True).status_code == 409
    assert processing(client, auth, c, obligation_override="not_required").status_code == 409
    ok(inspect(client, auth, c))
    closed = ok(processing(client, auth, c, processing_status="completed"))
    assert closed["primary_state"] == "closed"


def test_verified_obligation_survives_the_source_and_flags_a_conflict(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    out = ok(processing(client, auth, c, obligation_override="not_required"))
    assert out["obligation"] == "not_required" and out["obligation_verified"] and out["primary_state"] == "not_required"
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(status="Updated")]))
    after = detail(client, auth, c["id"])
    assert after["obligation"] == "not_required" and after["data_conflict"]
    back = ok(processing(client, auth, c, obligation_override="source"))
    assert back["obligation"] == "required" and back["primary_state"] == "needs_check"


def test_overdue_uses_only_the_expected_date_entered_by_a_manager(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    assert not c["overdue"] and cases(client, auth, state="overdue") == []
    out = ok(processing(client, auth, c, expected_at=(TODAY - timedelta(days=1)).isoformat()))
    assert out["overdue"] and [x["id"] for x in cases(client, auth, state="overdue")] == [c["id"]]


def test_many_claims_and_three_separate_amounts(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    assert claim(client, auth, c, reason="ngắn").status_code == 422
    one = ok(claim(client, auth, c, requested=200000, deadline="2026-12-01"), 201)
    two = ok(claim(client, auth, c, status="submitted", requested=50000, claim_type="missing"), 201)
    assert two["claims"] == {"open": 2, "total": 2, "requested": 250000, "approved": 0, "received": 0}
    first = next(x for x in two["claim_list"] if x["id"] == one["claim_list"][0]["id"])
    assert claim(client, auth, c, first["id"], status="won", requested=200000, approved=150000, received=150000).status_code == 422
    won = ok(claim(client, auth, c, first["id"], status="won", requested=200000, approved=150000))
    assert won["claims"]["approved"] == 150000 and won["claims"]["received"] == 0               # won is not money received
    assert processing(client, auth, c, processing_status="compensated").status_code == 409
    paid = ok(claim(client, auth, c, first["id"], status="paid", requested=200000, approved=150000, received=150000,
                    received_on="2026-11-25"))
    assert paid["claims"]["received"] == 150000
    assert ok(processing(client, auth, c, processing_status="compensated"))["primary_state"] == "closed"
    kp = {k["key"]: k["value"] for k in _kpis(client, auth)}
    assert kp["return_open_claims_value"] == 50000


def _kpis(client, auth):
    from app.core.db import get_db
    gen = client.app.dependency_overrides[get_db]()
    db = next(gen)
    import uuid
    try:
        return returns_kpis.kpis(db, uuid.UUID(auth["X-Workspace-Id"]), "2026-11-01", TODAY.isoformat())  # the sample returns are dated 11/2026
    finally:
        gen.close()


def test_parcel_corrections(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, [WH_HEAD, ["NEWCODE-1", "", "", "", "18/11/2026 15:00:00", "Lan"]], kind="warehouse_receipt"))
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)

    def parcel(**kw):
        return client.post(f"{B}/cases/{c['id']}/parcels", headers=auth,
                           json={"version": detail(client, auth, c["id"])["version"], "reason": "bổ sung theo hãng báo", **kw})

    assert parcel(tracking_code="NEWCODE-1", reason="ngắn").status_code == 422
    added = ok(parcel(tracking_code="NEWCODE-1"))
    assert added["has_receipt"] and added["parcel_count"] == 2                                  # the waiting receipt matched
    received = next(p for p in added["parcels"] if p["tracking_code"] == "NEWCODE-1")
    assert parcel(parcel_id=received["id"], exclude=True).status_code == 409
    original = next(p for p in added["parcels"] if p["tracking_code"] == T1)
    out = ok(parcel(parcel_id=original["id"], exclude=True))
    assert out["parcel_count"] == 1
    ok(upload(client, auth, wh, [TT_HEAD, tt_row(status="Again")]))
    assert detail(client, auth, c["id"])["parcel_count"] == 1                                    # stays excluded after re-import


def test_bulk_assignment_checks_versions(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    me = ok(client.get("/api/auth/me", headers=auth))["id"]
    rows = cases(client, auth)
    body = {"items": [{"id": c["id"], "version": c["version"]} for c in rows], "assigned_to": me, "reason": "chia việc tra soát"}
    assert client.post(f"{B}/assign", headers=auth, json={**body, "reason": "x"}).status_code == 422
    assert ok(client.post(f"{B}/assign", headers=auth, json=body))["updated"] == 2
    assert client.post(f"{B}/assign", headers=auth, json=body).status_code == 409
    assert len(cases(client, auth, assigned_to=me)) == 2


def test_evidence_files_check_content_and_access(client, auth, make_user):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40

    def send(h, data, mime="image/png", **form):
        return client.post(f"{B}/media", headers=h, data=form or {"case_id": c["id"]}, files={"file": ("../../tem.png", data, mime)})

    assert send(auth, b"not a png").status_code == 422
    assert send(auth, png, "text/html").status_code == 422
    assert send(auth, png, case_id=c["id"], session_id=c["id"]).status_code == 422
    m = ok(send(auth, png), 201)
    assert m["filename"] == "tem.png"
    got = client.get(f"{B}/media/{m['id']}", headers=auth)
    assert got.status_code == 200 and got.content == png and got.headers["x-content-type-options"] == "nosniff"
    worker = make_user("kho@example.com", "warehouse")
    assert client.get(f"{B}/media/{m['id']}", headers=worker).status_code == 403
    assert send(worker, png).status_code == 403


# ---------------------------------------------------------------- extras

def test_restock_into_the_shared_ledger_never_double_counts(client, auth, db_session):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    ok(scan(client, auth, T1, wh))
    c = by_request(client, auth)
    item = c["items"][0]

    def restock(qty=None):
        return client.post(f"{B}/cases/{c['id']}/items/{item['id']}/restock", headers=auth,
                           json={"version": detail(client, auth, c["id"])["version"], "qty": qty})

    assert restock().status_code == 409                                                         # inspect first
    ok(inspect(client, auth, c))
    assert restock(3).status_code == 422
    assert ok(restock(1))["restock"]["restocked_total"] == 1
    assert ok(restock())["restock"]["restocked_total"] == 2
    assert restock().status_code == 409
    with db_session() as s:
        moves = list(s.scalars(select(StockMovement).where(StockMovement.reason == "return_restock")))
    assert sorted(x.qty for x in moves) == [1, 1] and all(x.ref_key.startswith("return_restock2:") for x in moves)
    assert all(x.warehouse_id == wh and x.product_code == "MIU25-SET" for x in moves)
    lower = ok(inspect(client, auth, c, [1], condition="short"))                                 # never blocked, but warned
    assert "điều chỉnh tồn kho" in lower["warnings"][0]
    bad = client.put(f"{B}/cases/{c['id']}/dispositions", headers=auth,
                     json={"version": lower["case"]["version"], "items": [{"id": item["id"], "disposition": "scrap"}]})
    assert bad.status_code == 422


def test_manual_case_and_added_line(client, auth):
    wh = setup(client, auth)
    body = {"tracking_code": "manual-0001", "order_number": "SI-1", "warehouse_id": wh, "items": [{"product_code": "miu88", "qty_expected": 2}]}
    c = ok(client.post(f"{B}/cases", headers=auth, json=body), 201)
    assert c["external_id"].startswith("MAN:") and c["obligation"] == "required" and c["tracking_codes"] == ["MANUAL-0001"]
    assert client.post(f"{B}/cases", headers=auth, json=body).status_code == 409
    assert client.post(f"{B}/cases", headers=auth, json={"warehouse_id": wh}).status_code == 422
    out = ok(client.post(f"{B}/cases/{c['id']}/items", headers=auth,
                         json={"version": c["version"], "product_code": "MIU99", "qty_expected": 1, "reason": "khách gửi kèm thêm"}), 201)
    assert out["expected_qty"] == 3


def test_orders_placeholder_is_replaced_by_the_platform_request(client, auth):
    wh = setup(client, auth)
    import uuid

    from app.core.db import get_db
    from app.services import returns_sources
    gen = client.app.dependency_overrides[get_db]()
    db = next(gen)
    me = ok(client.get("/api/auth/me", headers=auth))

    class _Ctx:
        workspace_id = uuid.UUID(auth["X-Workspace-Id"])
        role = "owner"
        user = type("U", (), {"id": uuid.UUID(me["id"])})()

    group = {"key": "O:tiktok:586000000000000001", "tracking_code": "", "order_number": "586000000000000001", "order_channel": "tiktok",
             "carrier": "", "return_date": "2026-11-18", "reason_text": "Hoàn tiền", "order_status": "returned",
             "items": [{"product_code": "MIU25", "variation": "", "qty": 1}]}
    assert returns_sources.commit_orders(db, _Ctx, [group], wh)["created"] == 1
    db.commit()
    assert returns_sources.commit_orders(db, _Ctx, [group], wh)["created"] == 0
    db.commit()
    gen.close()
    placeholder = cases(client, auth)[0]
    assert placeholder["external_id"] == "ORD:586000000000000001" and placeholder["primary_state"] == "verify"
    assert ok(upload(client, auth, wh, two_requests()))["superseded"] == 1
    assert sorted(c["external_id"] for c in cases(client, auth)) == [REQ1, REQ2]
    assert len(cases(client, auth, include_inactive=True)) == 3


# ---------------------------------------------------------------- reports

def test_operations_overview_reconcile_and_carrier_workbook(client, auth):
    wh = setup(client, auth)
    ok(client.post("/api/master/partners", headers=auth, json={"type": "carrier", "code": "JT", "name": "J&T Express", "extra": {}}), 201)
    rows = [TT_HEAD, tt_row(), tt_row(sku="1700000000000000003", seller="MIU99", qty="1"),
            tt_row(request=REQ2, order="586000000000000002", sku="1700000000000000002", seller="=HYPERLINK", qty="1",
                   tracking="TTVN0000000001")]
    rows[3][3] = "MIU88"
    ok(upload(client, auth, wh, rows))
    a = by_request(client, auth)
    assert a["carrier"] == "J&T Express"                                                        # recognised by full code format
    t = ok(client.get(f"{B}/reports/operations", headers=auth))
    assert (t["totals"]["total"], t["totals"]["needs_check"], t["totals"]["received"]) == (2, 2, 0)
    assert t["totals"]["check_value"] == 99000 * 3 + 99000
    assert {r["carrier"] for r in t["carriers"]} == {"J&T Express", "Chưa xác định"}
    res = client.get(f"{B}/reports/needs-check.xlsx", headers=auth)
    assert res.status_code == 200
    wb = load_workbook(io.BytesIO(res.content))
    assert sorted(wb.sheetnames) == ["Chưa xác định", "J&T Express"]
    sheet = wb["J&T Express"]
    assert sheet["B6"].value == "Mã đơn hàng" and sheet["B7"].value == "586000000000000001" and sheet["B7"].number_format == "@"
    assert [sheet.cell(r, 12).value for r in (7, 8)] == [199000, None]                          # order amount only once
    assert sheet["N7"].fill.fgColor.rgb.endswith("FFF3CD") and sheet.max_column == 18
    rec = ok(client.get(f"{B}/reconcile", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}))
    assert rec["summary"]["needs_check"] == 2 and rec["summary"]["required_cases"] == 2 and rec["summary"]["receive_rate"] == 0
    ok(scan(client, auth, T1, wh))
    ok(inspect(client, auth, a, [1, 1], condition="short"))
    rec = ok(client.get(f"{B}/reconcile", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}))
    assert rec["summary"]["mismatch_cases"] == 1 and rec["summary"]["short_units"] == 1
    ov = ok(client.get(f"{B}/reports/overview", headers=auth, params={"date_from": "2026-11-01", "date_to": "2026-11-30"}))
    assert ov["totals"]["returned_units"] == 4 and ov["totals"]["return_rate"] is None


def test_empty_workspace_reports_and_export(client, auth):
    assert ok(client.get(f"{B}/reports/operations", headers=auth))["totals"]["total"] == 0
    assert client.get(f"{B}/reports/needs-check.xlsx", headers=auth).status_code == 422
    assert {k["key"] for k in _kpis(client, auth)} >= {"return_rate", "return_open_cases"}


def test_config_conditions_and_reasons(client, auth, make_user):
    cfg = ok(client.get(f"{B}/config", headers=auth))
    assert [c["code"] for c in cfg["conditions"]][:3] == ["full", "short", "damaged"] and len(cfg["conditions"]) == 12
    c = cfg["conditions"][2]
    patch = {"version": c["version"], "label": "Hỏng", "restockable": False, "default_disposition": "restock"}
    assert client.put(f"{B}/config/conditions/{c['id']}", headers=auth, json=patch).status_code == 422
    assert ok(client.put(f"{B}/config/conditions/{c['id']}", headers=auth, json={**patch, "default_disposition": "repair"}))["label"] == "Hỏng"
    assert client.put(f"{B}/config/conditions/{c['id']}", headers=auth, json=patch).status_code == 409
    worker = make_user("kho@example.com", "warehouse")
    reason = {"code": "moi", "label": "Mới", "side": "seller"}
    assert client.post(f"{B}/config/reasons", headers=worker, json=reason).status_code == 403
    ok(client.post(f"{B}/config/reasons", headers=auth, json=reason), 201)
    assert client.post(f"{B}/config/reasons", headers=auth, json=reason).status_code == 409


# ---------------------------------------------------------------- roles and tenants

def test_warehouse_role_follows_the_reference_staff_limits(client, auth, make_user):
    wh = setup(client, auth)
    worker = make_user("kho@example.com", "warehouse")
    ok(upload(client, auth, wh, two_requests()))
    mine, other = by_request(client, auth), by_request(client, auth, REQ2)
    assert cases(client, worker) == []
    assert client.get(f"{B}/cases/{mine['id']}", headers=worker).status_code == 403
    assert client.post("/api/wms/shifts/start-self", headers=worker, json={"warehouse_id": wh}).status_code == 403
    assert ok(scan(client, worker, T1, wh))["outcome"] == "received"                            # no shift is needed to receive
    assert [c["id"] for c in cases(client, worker)] == [mine["id"]]
    assert client.get(f"{B}/cases/{other['id']}", headers=worker).status_code == 403
    ok(inspect(client, worker, mine))
    ok(processing(client, worker, mine, note="đã cất vào kệ chờ kiểm"))
    assert processing(client, worker, mine, processing_status="completed").status_code == 403
    for response in (upload(client, worker, wh, two_requests(), step="preview"), upload(client, worker, wh, two_requests()),
                     claim(client, worker, mine), client.post(f"{B}/assign", headers=worker, json={"items": [], "reason": "x" * 9}),
                     client.get(f"{B}/reports/operations", headers=worker), client.get(f"{B}/reports/needs-check.xlsx", headers=worker),
                     client.get(f"{B}/reconcile", headers=worker, params={"date_from": "2026-11-01", "date_to": "2026-11-02"}),
                     client.get(f"{B}/import/history", headers=worker), client.post(f"{B}/receipts/reconcile", headers=worker),
                     client.post(f"{B}/cases", headers=worker, json={}), client.get(f"{B}/members", headers=worker)):
        assert response.status_code == 403, response.text
    ok(client.get(f"{B}/receipts", headers=worker))


def test_accountant_reads_and_viewer_has_no_access(client, auth, make_user):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    acc, viewer = make_user("kt@example.com", "accountant"), make_user("xem@example.com", "viewer")
    assert len(cases(client, acc)) == 2
    ok(client.get(f"{B}/reports/operations", headers=acc))
    assert scan(client, acc, T1, wh).status_code == 403
    assert upload(client, acc, wh, two_requests(), step="preview").status_code == 403
    assert client.get(f"{B}/cases", headers=viewer).status_code == 403


def test_tenant_isolation(client, auth):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    ok(scan(client, auth, T1, wh))
    receipt = ok(client.get(f"{B}/receipts", headers=auth))["items"][0]
    reg = client.post("/api/auth/register", json={"email": "other@example.com", "password": "another-pass-1"}).json()
    other = {"Authorization": f"Bearer {reg['token']}", "X-Workspace-Id": reg["me"]["workspaces"][0]["id"]}
    their_wh = mk_wh(client, other)
    open_shift(client, other, their_wh)
    assert cases(client, other) == [] and ok(client.get(f"{B}/receipts", headers=other))["total"] == 0
    assert client.get(f"{B}/cases/{c['id']}", headers=other).status_code == 404
    assert processing_foreign(client, other, c).status_code == 404
    assert scan(client, other, T1, wh).status_code in (404, 409, 422)                          # foreign warehouse
    assert scan(client, other, T1, their_wh).status_code == 404                                 # their data has no such code
    assert client.post(f"{B}/receipts/{receipt['id']}/verify", headers=other,
                       json={"version": 1, "case_id": c["id"], "reason": "đối chiếu tem vận đơn"}).status_code == 404
    assert upload(client, other, wh, two_requests(), step="preview").status_code == 422


def processing_foreign(client, h, c):
    return client.put(f"{B}/cases/{c['id']}", headers=h, json={"version": c["version"], "note": "cập nhật xử lý hồ sơ"})


def test_history_and_audit_are_kept(client, auth, db_session):
    wh = setup(client, auth)
    ok(upload(client, auth, wh, two_requests()))
    c = by_request(client, auth)
    ok(scan(client, auth, T1, wh))
    ok(inspect(client, auth, c))
    actions = [e["action"] for e in detail(client, auth, c["id"])["events"]]
    assert {"import", "received", "inspect"} <= set(actions)
    with db_session() as s:
        assert s.scalar(select(ReturnCase.version).where(ReturnCase.external_id == REQ1)) > 1
