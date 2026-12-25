"""Worked examples of the deck (slides 10, 22, 25, 27, 29, 31, 33, 35, 36), the negative cases of the slide-45 notes and
the remaining rules of samples, standards, schedules, closing, QC, defect cases and the dashboard. Synthetic data only."""
import csv
import io
import json
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.engines import production as eng
from app.engines import production_qc as qc_rules
from app.engines import production_samples as sample_rules
from app.models_inventory import StockMovement
from app.models_production import Receipt
from app.models_production_quality import (Acceptance, DefectCase, DeliveryBatch, QcDisposition, QcMeasurement, QcSource,
                                           SampleReview)
from tests import prd_helpers as h
from tests.prd_helpers import P, ok
from tests.prd_legacy import legacy_order, legacy_receipt
from tests.test_production_uat import CODE, COLOR, counts, delivered_100_with_10_to_repair, numbers, race, world  # noqa: F401

today = lambda: eng.vn_today().isoformat()  # noqa: E731


def inspected_source(client, auth, world, qty=100):
    world.standard()
    o = world.order(qty)
    world.receive(o, qty)
    [source] = h.sources_of(client, auth, o["id"])
    return o, source


# ---------------------------------------------------------------- the deck's worked examples

def test_slide_10_hundred_due_on_the_10th_60_on_time_40_late():
    day = lambda d: qc_rules.end_of_day(datetime(2026, 12, d).date())  # noqa: E731
    [batch] = qc_rules.assign_receipts([{"id": 1, "qty": 100, "due_at": day(10), "batch_no": 1}],
                                       [{"qty": 60, "received_at": day(10)}, {"qty": 40, "received_at": day(11)}])
    result = qc_rules.otd([batch], day(31))
    assert (result["qty_pct"], result["batch_pct"], result["on_time_qty"], result["due_qty"]) == (60, 0, 60, 100)
    assert qc_rules.otd([batch], day(9))["qty_pct"] is None  # nothing due yet: no data, not 0 %
    # one received unit is never counted for two batches
    two = qc_rules.assign_receipts([{"id": 1, "qty": 50, "due_at": day(10), "batch_no": 1}, {"id": 2, "qty": 50, "due_at": day(15), "batch_no": 2}],
                                   [{"qty": 70, "received_at": day(9)}])
    assert [(b["assigned"], b["on_time"]) for b in two] == [(50, 50), (20, 20)]


def test_slide_25_preview_writes_nothing_then_300_becomes_two_allocations(client, auth, world, db_session):
    world.standard()
    a, b = world.order(150, "2026-11-01"), world.order(200, "2026-11-02")
    d, f = world.draft(), world.form([world.row(300)])
    plan = world.allocate(d, f)
    assert [(x["qty"], x["pending_before"], x["pending_after"]) for x in plan["allocations"]] == [(150, 150, 0), (150, 200, 50)]
    assert counts(db_session, Receipt, QcSource) == [0, 0] and world.get(a["id"])["totals"]["received"] == 0
    key_result = world.confirm(d, f, plan)
    assert world.confirm(d, f, plan) == key_result  # a retry returns the stored result
    assert [world.get(x["id"])["lines"][0]["received"] for x in (a, b)] == [150, 150]
    with db_session() as s:
        assert [int(x) for x in s.execute(select(func.sum(QcSource.qty), func.count()).select_from(QcSource)).one()] == [300, 2]
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["pending_delivery"]["value"], metrics["quality_short"]["value"], metrics["accepted"]["value"]) == (50, 350, None)


def test_slide_27_quality_allocation_follows_the_frozen_physical_order(client, auth, world, db_session):
    world.standard()
    a, b = world.order(150, "2026-11-01"), world.order(200, "2026-11-02")
    d, f = world.draft(), world.form([world.row(300)])
    world.confirm(d, f, world.allocate(d, f))
    sa, sb = h.sources_of(client, auth, a["id"])[0], h.sources_of(client, auth, b["id"])[0]
    preview = ok(client.post(f"{P}/qc-batches/allocate-preview", headers=auth, json={
        "source_ids": [sb["id"], sa["id"]],  # the order of the request does not matter
        "totals": [{"disposition": "rework", "qty": 60, "defect_codes": ["LOI-MAY"]}, {"disposition": "accept", "qty": 240}]}))
    split = [(x["source_id"], x["checked_qty"], [(p["disposition"], p["qty"]) for p in x["dispositions"]]) for x in preview["lines"]]
    assert split == [(sa["id"], 150, [("accept", 150)]), (sb["id"], 150, [("accept", 90), ("rework", 60)])]
    assert counts(db_session, QcDisposition) == [0]
    lines = [{k: x[k] for k in ("source_id", "checked_qty", "dispositions")} for x in preview["lines"]]
    h.inspect(client, auth, lines)
    rows = []
    for order in (a, b):
        got = world.get(order["id"])["lines"][0]
        q = got["quality"]
        rows.append((got["qty"], got["received"], q["accepted"], q["rework_open"], q["quality_short"]))
    assert rows == [(150, 150, 150, 0, 0), (200, 150, 90, 60, 110)]
    assert [sum(r[i] for r in rows) for i in range(5)] == [350, 300, 240, 60, 110]
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["pending_delivery"]["value"], metrics["rework_open"]["value"], metrics["quality_short"]["value"]) == (50, 60, 110)


def test_slide_29_measurements_against_the_locked_bounds_and_override(client, auth, world, make_user, db_session):
    inspector = make_user("qc@x.vn", "warehouse")
    me = next(x for x in ok(client.get(f"{P}/permissions", headers=auth))["members"] if x["email"] == "qc@x.vn")
    ok(client.put(f"{P}/permissions/{me['user_id']}", headers=auth, json={"version": 0, "capabilities": ["qc_record", "receive"], "reason": "QC kiêm kho"}))
    _, source = inspected_source(client, auth, world, 10)
    batch = h.new_batch(client, inspector, [source["id"]])
    bounds = {m["code"]: (m["sizes"]["M"]["lower"], m["sizes"]["M"]["upper"]) for m in batch["standard"]["snapshot"]["measurements"]}
    assert bounds == {"A": ("63.5", "64.5"), "B": ("49.5", "50.5"), "C": ("20.5", "21.5")}
    values = [{"sample_no": 1, "code": c, "size": "M", "value": v, "unit": "cm"} for c, v in (("A", "64.2"), ("B", "49.1"), ("C", "21.2"))]
    checklist = [{"code": "NQ1", "result": "ok"}, {"code": "NQ2", "result": "ok"}]
    all_good = {"lines": [h.qc_line(source["id"], [("accept", 1, [])])], "measurements": values, "checklist": checklist}
    saved = h.save_batch(client, inspector, batch, all_good)
    refused = h.submit_batch(client, inspector, saved, expect=422)  # a failing piece cannot be classified as accepted
    assert any("đo không đạt" in e for e in refused["detail"]["errors"])
    with_override = {**all_good, "measurements": [values[0], {**values[1], "override": {"reason": "sai cách đặt thước", "evidence_id": ""}}, values[2]]}
    h.save_batch(client, inspector, saved, with_override, expect=403)  # an override needs the approval right
    h.save_batch(client, auth, saved, with_override, expect=422)  # ... a reason and evidence of this lot
    evidence = h.qc_files(client, inspector, saved, "evidence")
    eid = evidence["files"][-1]["id"]
    no_reason = {**with_override, "measurements": [values[0], {**values[1], "override": {"reason": " ", "evidence_id": eid}}, values[2]]}
    h.save_batch(client, auth, evidence, no_reason, expect=422)
    with_override["measurements"][1]["override"]["evidence_id"] = eid
    done = h.save_batch(client, auth, evidence, with_override)
    sent = h.submit_batch(client, inspector, done)
    h.approve_batch(client, auth, batch["id"], sent["version"])
    with db_session() as s:
        kept = {m.code: (float(m.value), m.passed, bool(m.override)) for m in s.scalars(select(QcMeasurement))}
    assert kept == {"A": (64.2, True, False), "B": (49.1, False, True), "C": (21.2, True, False)}  # the computed result stays
    result = ok(client.get(f"{P}/qc-batches/{batch['id']}", headers=auth))
    assert result["result"]["overrides"] == 1 and result["standard"]["hash"] == batch["standard"]["hash"]
    ok(client.put(f"{P}/qc-batches/{batch['id']}", headers=auth, json={"version": result["version"], "content": all_good}), 409)
    for statement in ("UPDATE prd_qc_batches SET content = '{}' WHERE state='approved'", "UPDATE prd_qc_measurements SET passed = true",
                      "DELETE FROM prd_acceptances", "UPDATE prd_qc_sources SET qty = 999", "DELETE FROM prd_events"):
        with db_session() as s, pytest.raises(DBAPIError):
            s.execute(text(statement))


def test_slide_31_full_delivery_does_not_complete_the_order(client, auth, make_user, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    got = world.get(o["id"])
    assert (got["totals"]["percent"], got["lines"][0]["quality"]["accepted"], got["lines"][0]["quality"]["quality_short"],
            got["totals"]["pending"], got["lines"][0]["quality"]["rework_open"]) == (100, 90, 10, 0, 10)
    cid = result["cases"][0]["id"]
    # a short close needs the 10 to be decided first, then an approved exception with a reason
    h.case_action(client, auth, cid, "approve_plan", plan="SCRAP", reason="không sửa được")
    h.case_action(client, auth, cid, "scrap", 422, qty=10, reason="hỏng vải")  # the record is a required attachment
    evidence = h.case_file(client, auth, cid)
    h.case_action(client, auth, cid, "scrap", qty=10, reason="hỏng vải", file_ids=[evidence])
    h.case_action(client, auth, cid, "close", reason="đã loại đủ 10")
    keeper = make_user("w@x.vn", "warehouse")
    url = f"{P}/orders/{o['id']}/close"
    current = world.get(o["id"])
    ok(client.post(url, headers=keeper, json={"version": current["version"], "reason": "kho chốt", "accept_shortage": True}), 403)
    refused = ok(client.post(url, headers=auth, json={"version": current["version"], "reason": "chốt thiếu 10"}), 422)
    assert "chốt thiếu" in refused["detail"]["errors"][0]
    ok(client.post(url, headers=auth, json={"version": current["version"], "reason": "x", "accept_shortage": True}), 422)
    closed = ok(client.post(url, headers=auth, json={"version": current["version"], "reason": "Duyệt chốt thiếu 10 do hỏng vải", "accept_shortage": True}))
    assert closed["stage"] == "Hoàn tất có duyệt" and closed["closure"]["summary"]["totals"]["shortage_quality"] == 10
    assert closed["lines"][0]["received"] == 100 and closed["lines"][0]["qty"] == 100  # receipts and commitment stay
    h.receive(client, auth, closed, [(closed["lines"][0]["id"], 1)], expect=409)
    ok(client.post(f"{P}/orders/{o['id']}/cancel", headers=auth, json={"version": closed["version"], "reason": "hủy sau chốt"}), 409)
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["released"]["value"], metrics["quality_short"]["value"], metrics["ordered"]["value"]) == (0, 0, 100)
    back = ok(client.post(f"{P}/orders/{o['id']}/reopen-closure", headers=auth, json={"version": closed["version"], "reason": "mở lại đối soát"}))
    assert back["closure"] is None and back["lines"][0]["quality"]["quality_short"] == 10


def test_slide_35_table_10_sent_6_back_5_still_open(client, auth, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    cid = result["cases"][0]["id"]
    rows = []

    def row(label):
        c, n = h.case(client, auth, cid), numbers(world, o["id"])
        rows.append((label, n["physical"], n["accepted"], c["held"], c["workshop"], c["reqc"], c["open"]))

    row("qc lần đầu")
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="gửi xưởng sửa")
    h.case_action(client, auth, cid, "send_repair", 422, qty=10)  # where the goods are and when they return are required
    h.case_action(client, auth, cid, "send_repair", qty=10, location="Xưởng A", due_date=today())
    row("gửi 10")
    h.case_action(client, auth, cid, "rework_return", 422, qty=6)  # a slip number is required
    h.case_action(client, auth, cid, "rework_return", qty=6, document_ref="PS-6")
    row("về 6")
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 5, []), ("rework", 1, ["LOI-MAY"])])], round="re_qc", case_id=cid)
    row("tái QC 6")
    assert rows == [("qc lần đầu", 100, 90, 10, 0, 0, 10), ("gửi 10", 100, 90, 0, 10, 0, 10), ("về 6", 100, 90, 0, 4, 6, 10),
                    ("tái QC 6", 100, 95, 1, 4, 0, 5)]
    # more than the 4 still at the workshop cannot come back, and a second round is possible
    h.case_action(client, auth, cid, "rework_return", 409, qty=5, document_ref="PS-7")
    ok(client.post(f"{P}/qc-batches", headers=auth, json={"source_ids": [source["id"]], "round": "re_qc", "case_id": cid}), 409)
    h.case_action(client, auth, cid, "send_repair", qty=1)
    h.case_action(client, auth, cid, "rework_return", qty=5, document_ref="PS-8")
    batch = h.new_batch(client, auth, [source["id"]], round="re_qc", case_id=cid)
    h.save_batch(client, auth, batch, {"lines": [h.qc_line(source["id"], [("accept", 6, [])])]}, expect=422)  # only 5 are waiting
    ok(client.post(f"{P}/qc-batches/{batch['id']}/discard", headers=auth, json={"version": batch["version"], "reason": "bỏ lô nháp"}))
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 5, [])])], round="re_qc", case_id=cid)
    final = h.case(client, auth, cid)
    assert (final["status"], final["open"], final["accepted"], numbers(world, o["id"])["accepted"]) == ("RESOLVED", 0, 10, 100)
    h.case_action(client, auth, cid, "close", reason="đủ 100 đạt")
    assert h.case(client, auth, cid)["status"] == "CLOSED"
    h.case_action(client, auth, cid, "assign", 409, assignee="x")
    h.case_action(client, auth, cid, "reopen", reason="mở lại để ghi chú")
    assert counts(db_session, Receipt, QcSource, DefectCase) == [1, 1, 1] and counts(db_session, StockMovement) == [0]


def test_slide_36_repaired_goods_and_replacement_goods_are_different_actions(client, auth, world, db_session):
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 90, []), ("rework", 9, ["LOI-MAY"]), ("reject", 1, ["BAN-HONG"])])])
    repair = next(c for c in result["cases"] if c["origin"] == "rework")["id"]
    reject = next(c for c in result["cases"] if c["origin"] == "reject")["id"]
    h.case_action(client, auth, repair, "approve_plan", plan="REPAIR", reason="sửa")
    h.case_action(client, auth, repair, "send_repair", qty=9, location="Xưởng A", due_date=today())
    h.case_action(client, auth, repair, "approve_replacement", 409, qty=1, reason="không có hàng loại")  # nothing rejected there
    h.case_action(client, auth, repair, "rework_return", qty=9, document_ref="PS-9")
    assert numbers(world, o["id"])["physical"] == 100  # repaired goods: not new, no receipt
    assert counts(db_session, Receipt) == [1]
    h.case_action(client, auth, reject, "rework_return", 409, qty=1, document_ref="PS-X")  # nothing at the workshop
    h.case_action(client, auth, reject, "approve_replacement", qty=1, reason="giao bù theo thỏa thuận",
                  due_date=(eng.vn_today() + timedelta(days=5)).isoformat())
    plan = ok(client.post(f"{P}/defect-cases/{reject}/replacement/preview", headers=auth, json={"qty": 1, "date": today()}))
    ok(client.post(f"{P}/defect-cases/{reject}/replacement/confirm", headers=h.keyed(auth), json={"preview_id": plan["id"]}), 201)
    got = world.get(o["id"])
    assert (got["lines"][0]["qty"], got["lines"][0]["received"]) == (100, 101)  # beyond physical capacity, with approval
    [replacement] = [b for b in got["schedule"] if b["kind"] == "replacement"]
    assert (replacement["qty"], replacement["assigned"], replacement["case_id"]) == (1, 1, reject)
    assert counts(db_session, Receipt, QcSource) == [2, 2] and counts(db_session, StockMovement) == [0]
    assert len(ok(client.get(f"{P}/orders", headers=auth))) == 1  # no extra order was invented


def test_slide_33_split_keeps_the_total_and_codes_are_not_multiplied(client, auth, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    cid = result["cases"][0]["id"]
    h.case_action(client, auth, cid, "split", 409, qty=10, reason="tách hết")  # the parent keeps a part
    out = h.case_action(client, auth, cid, "split", qty=4, reason="4 cái đổi phương án")
    child = out["child_case"]["id"]
    parent, kid = h.case(client, auth, cid), h.case(client, auth, child)
    assert (parent["open"], parent["split"], kid["open"], kid["initial"], kid["parent"]) == (6, 4, 4, 4, parent["code"])
    assert numbers(world, o["id"])["repair"] == 10
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["open_defects"]["value"], metrics["defect_rate"]["numerator"]) == (10, 10)


def test_slide_22_formula_with_moq_lot_and_the_five_day_window():
    policy = {**eng.DEFAULT_POLICY, "moq": 50, "round_to": 12}
    row = {"size": "M", "health": "Tăng trưởng", "day1": 4, "day2": 4, "rate5": 10, "stock": 5, "inbound": 3, "abnormal": False,
           "manual_rate": 0, "pilot_qty": 0}
    two = eng.forecast(row, policy)  # 4 x 5 - 5 - 3 = 12 -> MOQ 50 -> lot 12 -> 60
    assert (two["raw"], two["need"], two["window"]) == (12, 60, 2)
    five = eng.forecast(row, {**policy, "window_days": 5})  # 10 x 5 - 8 = 42 -> 50 -> 60
    assert (five["raw"], five["need"], five["window"]) == (42, 60, 5)
    missing = eng.forecast({**row, "rate5": None}, {**policy, "window_days": 5})
    assert (missing["raw"], missing["window"]) == (12, 2) and "Chưa đủ 5 ngày" in missing["window_note"]
    assert eng.forecast({**row, "stock": 500}, policy)["need"] == 0  # no need: no MOQ order
    assert eng.policy_errors({**policy, "window_days": 3}) and eng.policy_errors({**policy, "moq": 0})


def test_five_day_speed_is_used_only_when_enabled_and_five_complete_days_exist(client, auth, db_session):
    from tests.test_production_data import confirm, order_line, preview
    end = eng.vn_today() - timedelta(days=1)
    rows = [order_line(f"O{n}", end - timedelta(days=n), "Đen, M", qty) for n, qty in ((0, 2), (1, 2), (3, 10), (4, 6))]  # day -2: none

    def load(start, mode="replace"):
        res = preview(client, auth, rows, start, end, mode=mode, exported=f"{eng.vn_today().isoformat()}T00:10:00+07:00")
        confirm(client, auth, res)
        ok(client.post(f"{P}/sales/sync", headers=auth, json={"mode": "2"}))

    def forecast():
        t = ok(client.get(f"{P}/forecast", headers=auth))
        return t["five_day"], next(v for v in t["items"] if v["size"] == "M")

    load(end - timedelta(days=1))  # the imported period covers two days only (older rows are outside it)
    sku = forecast()[1]
    ok(client.put(f"{P}/variants/{sku['id']}", headers=auth, json={"version": sku["version"], "health": "Tăng trưởng", "stock": 0}))
    assert forecast()[1]["forecast"]["window"] == 2  # not enabled
    policy = {"target_days": 5, "lead_days": 3, "safe_days": 0, "include_lead": False, "round_to": 1, "moq": 1, "window_days": 5, "version": 0}
    ok(client.put(f"{P}/policy", headers=auth, json=policy))
    five, sku = forecast()
    assert five["complete"] is False and len(five["missing"]) == 3 and sku["forecast"]["window"] == 2
    load(end - timedelta(days=4))
    five, sku = forecast()
    assert five["complete"] is True and (sku["forecast"]["window"], sku["forecast"]["sale"]) == (5, 4)  # (2+2+0+10+6)/5
    assert sku["forecast"]["need"] == 20


def test_stock_not_entered_is_not_zero_and_market_notes_never_become_sales(client, auth, world):
    [v] = world.standard()
    sku = world.sku
    now = next(x for x in ok(client.get(f"{P}/forecast", headers=auth))["items"] if x["id"] == sku["id"])
    ok(client.put(f"{P}/variants/{sku['id']}", headers=auth, json={"version": now["version"], "health": "Tăng trưởng", "day1": 9, "day2": 9}))
    before = ok(client.get(f"{P}/forecast", headers=auth))["items"]
    me = next(x for x in before if x["id"] == sku["id"])
    assert (me["stock"], me["forecast"]["need"], me["forecast"]["basis"]) == (None, 0, "CHƯA NHẬP TỒN")
    sales_before = ok(client.get(f"{P}/sales/report", headers=auth))
    note = {"source": "Trang đối thủ (quan sát tay)", "observed_on": today(), "confidence": "thấp", "competitor": "Shop X",
            "price": 150000, "observed_sold": 99999}
    d = ok(client.post(f"{P}/samples/{v['sample_id']}/market-notes", headers=auth, json=note), 201)
    assert d["market_notes"][0]["observed_sold"] == 99999 and d["internal_sales"]["total"] == 0
    assert ok(client.get(f"{P}/forecast", headers=auth))["items"] == before
    assert ok(client.get(f"{P}/sales/report", headers=auth)) == sales_before
    for bad in ({"source": " "}, {"observed_on": (eng.vn_today() + timedelta(days=1)).isoformat()}, {"confidence": "chắc chắn"}):
        ok(client.post(f"{P}/samples/{v['sample_id']}/market-notes", headers=auth, json={**note, **bad}), 422)


# ---------------------------------------------------------------- negative cases of the slide-45 notes

def test_qc_quantities_standards_colour_size_unit_and_attachments(client, auth, world, db_session):
    _, source = inspected_source(client, auth, world, 10)
    batch = h.new_batch(client, auth, [source["id"]])
    values, checklist = h.passing_values(batch)

    def save(lines, measurements=values, answers=checklist, expect=422, **over):
        return h.save_batch(client, auth, batch, {"lines": lines, "measurements": measurements, "checklist": answers}, expect=expect, **over)

    assert "vượt số còn chờ" in save([h.qc_line(source["id"], [("accept", 11, [])])])["detail"]["errors"][0]  # more than the source
    save([h.qc_line(source["id"], [("accept", 6, [])], checked=5)])  # more classified than checked
    save([h.qc_line(str(uuid.uuid4()), [("accept", 1, [])])])  # a source that is not part of this lot
    save([h.qc_line(source["id"], [("accept", 1, [])])], [{**values[0], "size": "L"}])  # wrong size
    save([h.qc_line(source["id"], [("accept", 1, [])])], [{**values[0], "unit": "mm"}])  # wrong unit
    save([h.qc_line(source["id"], [("accept", 1, [])])], [{**values[0], "code": "Z"}])  # not in the standard
    save([h.qc_line(source["id"], [("rework", 1, ["KHONG-CO"])])])  # unknown defect code
    h.save_batch(client, auth, batch, {"lines": []}, expect=409, standard_hash="f" * 64)  # a different standard
    # unbalanced classification, missing measurement and missing checklist block submission, not the draft
    saved = save([h.qc_line(source["id"], [("accept", 4, [])], checked=5)], values[:2], checklist[:1], expect=200)
    errors = " ".join(h.submit_batch(client, auth, saved, expect=422)["detail"]["errors"])
    assert "phải bằng số thực kiểm" in errors and "Thiếu kết quả đo bắt buộc: C" in errors and "tiêu chí bắt buộc: NQ2" in errors
    # a defective unit needs a code and the required photo
    saved = h.save_batch(client, auth, saved, {"lines": [h.qc_line(source["id"], [("accept", 4, []), ("rework", 1, [])])],
                                               "measurements": values, "checklist": checklist})
    errors = " ".join(h.submit_batch(client, auth, saved, expect=422)["detail"]["errors"])
    assert "mã lỗi" in errors and "ảnh lỗi" in errors
    # a failed checklist item cannot be passed in silence
    saved = h.save_batch(client, auth, saved, {"lines": [h.qc_line(source["id"], [("accept", 5, [])])], "measurements": values,
                                               "checklist": [checklist[0], {"code": "NQ2", "result": "fail"}]})
    assert "tiêu chí không đạt" in " ".join(h.submit_batch(client, auth, saved, expect=422)["detail"]["errors"])
    # evidence of another lot is refused
    other = h.new_batch(client, auth, [source["id"]])
    foreign = h.qc_files(client, auth, other, "evidence")["files"][0]["id"]
    h.save_batch(client, auth, saved, {"lines": [], "measurements": [{**values[0], "value": "10", "override": {"reason": "lý do đủ", "evidence_id": foreign}}]},
                 expect=422)
    assert counts(db_session, QcDisposition, Acceptance, DefectCase) == [0, 0, 0]


def test_two_lots_cannot_consume_the_same_units_even_concurrently(client, auth, world, db_session, engine):
    _, source = inspected_source(client, auth, world, 10)
    lots = [h.prepare_batch(client, auth, [h.qc_line(source["id"], [("accept", 10, [])])]) for _ in range(2)]
    clients = (client, TestClient(client.app))
    calls = [lambda c=c, b=b, s=s: c.post(f"{P}/qc-batches/{b['id']}/approve", headers=h.keyed(auth), json={"version": s["version"], "note": "Duyệt"})
             for c, (b, s) in zip(clients, lots)]
    responses = race(engine, "SELECT id FROM prd_qc_sources WHERE id = :i FOR UPDATE", {"i": source["id"]}, calls)
    assert sorted(r.status_code for r in responses) == [200, 409]
    with db_session() as s:
        assert s.scalar(select(func.sum(Acceptance.qty))) == 10 and s.scalar(select(func.sum(QcDisposition.qty))) == 10


def test_qc_and_case_actions_are_idempotent(client, auth, world, db_session):
    _, source = inspected_source(client, auth, world, 10)
    batch, sent = h.prepare_batch(client, auth, [h.qc_line(source["id"], [("accept", 7, []), ("rework", 3, ["LOI-IN"])])])
    first = h.approve_batch(client, auth, batch["id"], sent["version"], k="approve-key-1")
    again = h.approve_batch(client, auth, batch["id"], sent["version"], k="approve-key-1")
    assert again["replayed"] and again["cases"] == first["cases"]
    h.approve_batch(client, auth, batch["id"], sent["version"] + 1, expect=409, k="approve-key-1")  # same key, other content
    h.approve_batch(client, auth, batch["id"], sent["version"], expect=409, k="approve-key-2")  # a new key does not book twice
    ok(client.post(f"{P}/qc-batches/{batch['id']}/approve", headers=auth, json={"version": sent["version"]}), 422)  # no key
    cid = first["cases"][0]["id"]
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="sửa")
    version = h.case(client, auth, cid)["version"]
    send = dict(qty=2, location="Xưởng A", due_date=today())
    one = h.case_action(client, auth, cid, "send_repair", k="send-key-0001", version=version, **send)
    two = h.case_action(client, auth, cid, "send_repair", k="send-key-0001", version=version, **send)
    assert two["replayed"] and one["buckets"] == two["buckets"] and h.case(client, auth, cid)["workshop"] == 2
    h.case_action(client, auth, cid, "send_repair", 409, version=version, **send)  # stale version
    assert counts(db_session, Acceptance, DefectCase) == [1, 1]


def test_dates_need_a_time_zone_and_backdating_needs_permission(client, auth, make_user, world, db_session):
    world.standard()
    keeper, manager = make_user("w@x.vn", "warehouse"), make_user("m@x.vn", "manager")
    o = world.order(100)
    line = o["lines"][0]["id"]
    plan = lambda due, expect: ok(client.put(f"{P}/orders/{o['id']}/schedule", headers=auth, json={  # noqa: E731
        "version": world.get(o["id"])["version"], "reason": "lịch xưởng", "lines": [{"line_id": line, "batches": [{"qty": 100, "due": due}]}]}), expect)
    plan("2026-12-10T17:00:00", 422)  # no time zone
    plan("10/12/2026", 422)
    yesterday = (eng.vn_today() - timedelta(days=1)).isoformat()
    h.receive(client, keeper, world.get(o["id"]), [(line, 1)], day=yesterday, expect=403)  # backdating without the right
    h.receive(client, auth, world.get(o["id"]), [(line, 1)], received_at=f"{today()}T00:00:01", expect=422)  # naive
    two_days = (eng.vn_today() - timedelta(days=2)).isoformat()
    # 18:00 UTC two days ago is already the next day in Vietnam
    h.receive(client, auth, world.get(o["id"]), [(line, 1)], day=two_days, received_at=f"{two_days}T18:00:00Z", expect=422)
    h.receive(client, auth, world.get(o["id"]), [(line, 1)], day=(eng.vn_today() + timedelta(days=1)).isoformat(), expect=422)
    assert counts(db_session, Receipt) == [0]
    h.receive(client, manager, world.get(o["id"]), [(line, 2)], day=yesterday)
    h.receive(client, keeper, world.get(o["id"]), [(line, 3)])
    got = world.get(o["id"])["receipts"]
    assert [(r["backdated"], r["total"]) for r in got] == [(True, 2), (False, 3)]
    d, f = world.draft(), {**world.form([world.row(1, mode="unmatched")]), "date": yesterday}
    d = ok(client.post(f"{P}/incoming", headers=keeper), 201)
    pl = ok(client.post(f"{P}/incoming/{d['id']}/allocate", headers=keeper, json={"version": d["version"], "form": f}))
    ok(client.post(f"{P}/incoming/{d['id']}/confirm", headers=keeper, json=world.confirm_body(d, f, pl, accept_unmatched=True)), 403)


def test_files_of_another_object_are_refused(client, auth, world):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    a = ok(client.get(f"{P}/samples", headers=auth))["items"][0]
    a["sample_id"] = a["id"]
    s2 = ok(client.post(f"{P}/samples", headers=auth, json={"name": "Mẫu khác", "product_code": CODE, "goods_type": "In"}), 201)
    v = h.draft_of(s2)
    foreign = h.sample_detail(client, auth, a["sample_id"])["versions"][0]["files"][0]["id"]
    content = h.content_for([COLOR], foreign)
    refused = ok(client.put(f"{P}/sample-versions/{v['id']}", headers=auth, json={"version": v["version"], "content": content}), 422)
    assert "không thuộc phiên bản" in refused["detail"]["message"]
    bad_file = h.upload(client, auth, v, "actual", data=b"<svg xmlns='http://www.w3.org/2000/svg'/>", status=422)
    assert "chỉ nhận ảnh" in bad_file["detail"]["message"]
    cid = result["cases"][0]["id"]
    h.case_action(client, auth, cid, "approve_plan", plan="SCRAP", reason="loại")
    h.case_action(client, auth, cid, "scrap", 422, qty=1, reason="hỏng", file_ids=[foreign])
    other_ws = client.post("/api/auth/register", json={"email": "other@x.vn", "password": "another-pass-1", "workspace_name": "Khác"}).json()
    outsider = {"Authorization": f"Bearer {other_ws['token']}", "X-Workspace-Id": other_ws["me"]["workspaces"][0]["id"]}
    for url in (f"{P}/files/{foreign}/data", f"{P}/samples/{a['sample_id']}", f"{P}/defect-cases/{cid}", f"{P}/orders/{o['id']}"):
        assert client.get(url, headers=outsider).status_code == 404, url
    ok(client.post(f"{P}/qc-batches", headers=outsider, json={"source_ids": [source["id"]]}), 404)
    assert ok(client.get(f"{P}/sources", headers=outsider, params={"state": "all"}))["items"] == []


# ---------------------------------------------------------------- samples, standards, schedules, baselines

def test_sample_rounds_keep_their_history_and_a_new_version_keeps_the_old_one_in_force(client, auth, make_user, world, db_session):
    maker = make_user("mk@x.vn", "accountant")
    member = next(x for x in ok(client.get(f"{P}/permissions", headers=auth))["members"] if x["email"] == "mk@x.vn")
    ok(client.put(f"{P}/permissions/{member['user_id']}", headers=auth, json={"version": 0, "capabilities": ["sample_edit"], "reason": "làm mẫu"}))
    s = ok(client.post(f"{P}/samples", headers=maker, json={"name": "Mẫu ý tưởng", "temp_code": "TAM-1"}), 201)
    assert (s["code"], s["status"], s["product_code"]) == ("SAM-001", "Ý tưởng", "")  # an idea needs no official SKU
    assert ok(client.get(f"{P}/forecast", headers=auth))["items"] and counts(db_session, SampleReview) == [0]
    skip = ok(client.post(f"{P}/samples/{s['id']}/status", headers=maker, json={"version": 1, "status": "Nghiệm thu mẫu"}), 409)
    assert "Không chuyển được" in skip["detail"]["message"]
    ok(client.put(f"{P}/samples/{s['id']}", headers=maker, json={"version": 1, "product_code": CODE, "goods_type": "In"}))
    h.fill_draft(client, maker, s["id"], [COLOR])
    d = h.to_review(client, maker, s["id"])
    v = h.draft_of(d)
    ok(client.put(f"{P}/sample-versions/{v['id']}", headers=maker, json={"version": v["version"], "content": {}}), 409)  # locked in review
    h.approve_draft(client, maker, s["id"], status=403)  # the maker cannot lock
    reject = {"version": v["version"], "failed_points": ["Dài tay lệch 1 cm"], "note": "sửa tay áo", "requested_by": "Chị Duyệt"}
    ok(client.post(f"{P}/sample-versions/{v['id']}/reject", headers=auth, json=reject), 422)  # a photo of the failed point
    with_photo = h.upload(client, auth, v, "reject_evidence")
    [found] = ok(client.get(f"{P}/sample-versions/{v['id']}/evidence", headers=auth))["files"]
    eid = found["id"]
    back = ok(client.post(f"{P}/sample-versions/{v['id']}/reject", headers=auth, json={**reject, "version": with_photo["version"], "evidence_ids": [eid]}))
    assert (back["status"], back["revision_rounds"]) == ("Chỉnh sửa mẫu", 1)
    d = h.to_review(client, maker, s["id"])
    approved = h.approve_draft(client, auth, s["id"])
    detail = h.sample_detail(client, auth, s["id"])
    assert [(r["round"], r["decision"]) for r in detail["reviews"]] == [(1, "submitted"), (1, "rejected"), (2, "submitted"), (2, "approved")]
    assert detail["status"] == "Chốt sản xuất" and detail["effective_version_id"] == approved["version_id"]
    assert approved["self_approved"] is False
    ok(client.put(f"{P}/samples/{s['id']}", headers=auth, json={"version": detail["version"], "product_code": "MIU-B"}), 409)
    ok(client.post(f"{P}/samples/{s['id']}/versions", headers=maker, json={"version": detail["version"], "reason": ""}), 422)
    nxt = ok(client.post(f"{P}/samples/{s['id']}/versions", headers=maker, json={"version": detail["version"], "reason": "đổi form"}), 201)
    assert nxt["status"] == "Chỉnh sửa mẫu" and nxt["effective_version_id"] == approved["version_id"]
    assert [(x["seq"], x["state"]) for x in nxt["versions"]] == [(1, "approved"), (2, "draft")] and nxt["versions"][1]["content"]["sample_check"] == []
    o = world.order(5)  # while v2 is being drafted, orders still take v1
    assert o["lines"][0]["standard"]["version_id"] == approved["version_id"]
    listed = ok(client.get(f"{P}/samples", headers=auth, params={"q": "tam-1", "page_size": 1}))
    assert (listed["total"], listed["items"][0]["working_seq"], listed["items"][0]["effective_seq"]) == (1, 2, 1)
    assert [x["code"] for x in listed["items"][0]["orders"]] == [o["code"]]
    snapshot = detail["versions"][0]["snapshot"]
    assert sample_rules.snapshot_hash(snapshot) == approved["hash"]


def test_an_order_can_go_official_without_a_sample_when_the_approver_accepts_it(client, auth, world):
    draft = world.order(10, status="Nháp")
    line = draft["lines"][0]
    check = ok(client.post(f"{P}/orders/standards-check", headers=auth,
                           json={"lines": [{"sku": line["sku"], "color": line["color"], "size": line["size"]}]}))
    assert [x["how"] for x in check["lines"]] == ["missing"]
    h.confirm_order(client, auth, draft, expect=422)  # still refused unless accepted
    official = ok(client.post(f"{P}/orders/{draft['id']}/confirm", headers=auth,
                              json={"version": draft["version"], "status": "Đã xác nhận", "allow_missing": True}))
    assert official["confirmation"]["lines"][0]["chosen"] == "missing" and official["lines"][0]["standard"] is None
    h.receive(client, auth, official, [(official["lines"][0]["id"], 4)])  # goods are kept, QC waits for a standard
    blocked = ok(client.get(f"{P}/orders/{draft['id']}", headers=auth))
    assert blocked["totals"]["received"] == 4


def test_two_samples_for_one_sku_must_be_chosen_and_a_standard_must_cover_the_sku(client, auth, world):
    first = h.approve_standard(client, auth, CODE, [COLOR])
    second = h.approve_standard(client, auth, CODE, [COLOR], name="Mẫu thứ hai")
    only_l = h.approve_standard(client, auth, CODE, [COLOR], sizes=["L"], name="Chỉ size L")
    draft = world.order(10, status="Nháp")
    info = ok(client.get(f"{P}/orders/{draft['id']}/standards", headers=auth))
    assert not info["ready"] and "2 mẫu chốt" in info["lines"][0]["problem"]
    h.confirm_order(client, auth, draft, expect=422)
    line = draft["lines"][0]["id"]
    bind = lambda version_id, order, expect=200, reason="": ok(client.put(f"{P}/orders/{order['id']}/bindings", headers=auth, json={  # noqa: E731
        "version": order["version"], "reason": reason, "bindings": [{"line_id": line, "sample_version_id": version_id}]}), expect)
    assert "sai mã, màu hoặc size" in bind(only_l["version_id"], draft, 422)["detail"]["message"]
    chosen = bind(first["version_id"], draft)
    confirmed = h.confirm_order(client, auth, chosen)
    assert confirmed["lines"][0]["standard"]["version_id"] == first["version_id"]
    assert confirmed["confirmation"]["lines"][0]["chosen"] == "explicit"
    h.receive(client, auth, confirmed, [(line, 4)])
    now = world.get(draft["id"])
    bind(second["version_id"], now, 422)  # changing the standard of a confirmed order needs a reason
    changed = bind(second["version_id"], now, reason="đổi chuẩn theo biên bản")
    h.receive(client, auth, changed, [(line, 6)])
    got = [s["standard"]["id"] for s in h.sources_of(client, auth, draft["id"])]
    assert got == [first["version_id"], second["version_id"]]  # goods already received keep their standard
    assert [e["action"] for e in world.get(draft["id"])["events"]].count("binding") == 2


def test_schedule_baselines_are_kept_and_cannot_exceed_the_order(client, auth, make_user, world, db_session):
    world.standard()
    planner = make_user("m@x.vn", "manager")
    o = world.order(250, status="Nháp")
    line = o["lines"][0]["id"]
    put = lambda order, batches, expect=200, reason="", who=auth: ok(client.put(f"{P}/orders/{order['id']}/schedule", headers=who, json={  # noqa: E731
        "version": order["version"], "reason": reason, "lines": [{"line_id": line, "batches": batches}]}), expect)
    put(o, [{"qty": 200, "due": "2026-12-10"}, {"qty": 51, "due": "2026-12-15"}], 422)
    planned = put(o, [{"qty": 150, "due": "2026-12-10"}, {"qty": 100, "due": "2026-12-15"}])
    confirmed = h.confirm_order(client, auth, planned)
    put(confirmed, [{"qty": 250, "due": "2026-12-20"}], 422)  # a reason is required after approval
    moved = put(confirmed, [{"qty": 250, "due": "2026-12-20"}], reason="xưởng xin lùi", who=planner)
    assert [(b["qty"], b["due_date"], b["baseline"]) for b in moved["schedule"]] == [(250, "2026-12-20", 2)]
    assert counts(db_session, DeliveryBatch) == [3]  # the earlier baseline stays on record
    lower = {"code": moved["code"], "supplier": moved["supplier"], "requested_by": "Lan", "status": moved["status"],
             "lines": [{"id": line, "variant_id": world.sku["id"], "qty": 200}]}
    ok(client.put(f"{P}/orders/{o['id']}", headers=auth, json={"version": moved["version"], "reason": "giảm số", "order": lower}), 409)


def test_exception_baseline_for_unmatched_goods(client, auth, world, db_session):
    world.standard()
    d, f = world.draft(), world.form([world.row(5, mode="unmatched", color="den (ghi trên phiếu)", variant_id=None)])
    pl = world.allocate(d, f)
    world.confirm(d, f, pl, accept_unmatched=True)
    [stuck] = h.sources(client, auth, "blocked")
    ok(client.post(f"{P}/qc-batches", headers=auth, json={"source_ids": [stuck["id"]]}), 409)
    data = {"kind": "exception", "reason": "lô sửa cũ, kiểm theo biên bản", "sources": [{"source_id": stuck["id"]}],
            "mapped": {"sku": CODE, "color": COLOR}, "checklist": [{"code": "X1", "text": "Đường may đạt theo biên bản"}]}
    send = lambda payload, files=True: client.post(f"{P}/baselines", headers=auth, data={"data": json.dumps(payload)},  # noqa: E731
                                                   files=[("files", ("bien-ban.png", h.png("evidence"), "image/png"))] if files else None)
    ok(send(data, files=False), 422)  # evidence is required
    ok(send({**data, "checklist": []}), 422)
    ok(send({**data, "mapped": {"sku": CODE, "color": "Không có"}}), 422)
    made = ok(send(data), 201)
    [source] = h.sources(client, auth, "pending")
    assert source["standard"]["type"] == "baseline" and source["standard"]["hash"] == made["hash"]
    assert source["color"] == "den (ghi trên phiếu)"  # the physical description is kept as received
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 5, [])])])
    ok(send(data), 409)  # a standard is never changed after results exist


def test_void_and_discard_around_qc(client, auth, world, db_session):
    o, source = inspected_source(client, auth, world, 10)
    receipt = world.get(o["id"])["receipts"][0]["id"]
    batch = h.new_batch(client, auth, [source["id"]])
    url = f"{P}/receipts/{receipt}/void"
    assert "lô QC" in ok(client.post(url, headers=auth, json={"reason": "nhập nhầm"}), 409)["detail"]["message"]
    ok(client.post(f"{P}/qc-batches/{batch['id']}/discard", headers=auth, json={"version": batch["version"], "reason": "tạo nhầm"}))
    assert ok(client.get(f"{P}/qc-batches", headers=auth)) == []
    ok(client.post(url, headers=auth, json={"reason": "nhập nhầm"}))
    assert h.sources_of(client, auth, o["id"]) == [] and h.dashboard(client, auth)[0]["received_new"]["value"] == 0
    world.receive(o, 10)
    [source] = h.sources_of(client, auth, o["id"])
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 10, [])])])
    again = world.get(o["id"])["receipts"][1]["id"]
    assert "kết quả QC" in ok(client.post(f"{P}/receipts/{again}/void", headers=auth, json={"reason": "đảo sau QC"}), 409)["detail"]["message"]


# ---------------------------------------------------------------- dashboard: reconciliation, filters, export

def mixed_data(client, auth, world, db_session):
    """Two workshops, a schedule, an inspected order with defects, an uninspected one, legacy goods and unmatched goods."""
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    o = world.get(o["id"])
    line = o["lines"][0]["id"]
    ok(client.put(f"{P}/orders/{o['id']}/schedule", headers=auth, json={"version": o["version"], "reason": "bổ sung lịch",
                                                                        "lines": [{"line_id": line, "batches": [
                                                                            {"qty": 100, "due": (eng.vn_today() - timedelta(days=1)).isoformat()}]}]}))
    other = world.order(80, "2026-11-20", "Xưởng B")
    world.receive(other, 30)
    old = legacy_order(db_session, auth["X-Workspace-Id"], [(world.sku["id"], 50)])
    legacy_receipt(db_session, auth["X-Workspace-Id"], old, [(old["lines"][0]["id"], 20)])
    d, f = world.draft(), world.form([world.row(6, mode="unmatched")])
    world.confirm(d, f, world.allocate(d, f), accept_unmatched=True)
    return o, other


def test_every_dashboard_figure_matches_its_drilldown_and_export_under_the_same_filters(client, auth, world, db_session):
    o, other = mixed_data(client, auth, world, db_session)
    filter_sets = [{}, {"supplier": "Xưởng A"}, {"supplier": "Xưởng B"}, {"sku": CODE, "color": COLOR, "size": "M"}, {"size": "L"},
                   {"basis": "receipt"}, {"basis": "receipt", "date_from": today(), "date_to": today()}, {"basis": "qc", "date_from": today()},
                   {"date_from": "2026-11-15", "date_to": "2026-11-30"}, {"status": "Chờ giao / giao dở"}, {"status": "Chờ giao"},
                   {"order": o["code"]}, {"order": other["id"]}, {"order": o["code"].lower(), "supplier": "Xưởng A"},
                   {"basis": "receipt", "order": o["code"]}, {"basis": "qc", "order": o["code"], "date_from": today()}]
    for params in filter_sets:
        metrics, _ = h.dashboard(client, auth, **params)
        for key, m in metrics.items():
            drill = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={**params, "metric": key}))
            assert round(sum(r["qty"] for r in drill["rows"]), 2) == m["numerator"] == drill["total_qty"], (params, key)
            if m["denominator"] is not None:
                assert sum(r["base"] for r in drill["rows"]) == m["denominator"] == drill["total_base"], (params, key)
            raw = client.get(f"{P}/dashboard/export", headers=auth, params={**params, "metric": key})
            table = list(csv.reader(io.StringIO(raw.content.decode("utf-8-sig"))))
            total = next(r for r in table if r and r[0] == "TỔNG")
            assert float(total[10]) == m["numerator"] and table.index(total) - 1 == len(drill["rows"]), (params, key)
        # conservation on the physical items of the same cohort (slide 30)
        if params.get("basis") != "qc":
            value = lambda k: metrics[k]["numerator"]  # noqa: E731
            assert value("received_new") == value("accepted") + value("pending_qc") + value("rework_open") + value("rejected") \
                + value("legacy_unassessed"), params
    book = load_workbook(io.BytesIO(client.get(f"{P}/dashboard/export", headers=auth, params={"metric": "received_new", "format": "xlsx"}).content))
    values = [[c.value for c in row] for row in book.active.iter_rows()]
    assert next(r for r in values if r[0] == "TỔNG")[10] == 150
    everything, d = h.dashboard(client, auth)
    assert [everything[k]["value"] for k in ("ordered", "received_new", "accepted", "pending_qc", "rework_open", "legacy_unassessed",
                                             "pending_delivery")] == [230, 150, 90, 30, 10, 20, 80]
    # legacy goods waiting for a baseline are in no pass / fail figure
    assert (everything["fpy"]["numerator"], everything["fpy"]["denominator"]) == (90, 100)
    assert everything["fpy"]["excluded"]["reasons"] == {"Chưa kiểm lần đầu": 30, "Hàng cũ chưa đánh giá (LEGACY_UNASSESSED)": 20}
    # due yesterday, delivered today: 0 % on time; lines without a schedule are "not enough data", never 0 %
    assert (everything["otd_qty"]["value"], everything["otd_qty"]["denominator"], everything["no_schedule"]["value"]) == (0, 100, 130)
    by_receipt, _ = h.dashboard(client, auth, basis="receipt")
    assert (by_receipt["received_new"]["value"], by_receipt["pending_qc"]["value"], by_receipt["ordered"]["value"]) == (156, 36, None)
    assert "Không áp dụng" in by_receipt["ordered"]["note"]
    assert [(s["supplier"], s["otd_pct"], s["fpy_pct"]) for s in d["suppliers"]] == [("Xưởng A", 0.0, 90.0), ("Xưởng B", None, None), ("Xưởng Cũ", None, None)]
    assert sum(d["samples"].values()) >= 1 and "samples" in d
    ok(client.get(f"{P}/dashboard", headers=auth, params={"basis": "mixed"}), 422)
    ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"metric": "nope"}), 422)


def test_empty_workspace_shows_no_made_up_figures(client, auth):
    metrics, d = h.dashboard(client, auth)
    assert all(metrics[k]["value"] is None for k in ("accepted", "acc_over_received", "fpy", "defect_rate", "otd_qty", "otd_batch", "handling_days"))
    assert metrics["ordered"]["value"] == 0 and d["alerts"] == [] and d["suppliers"] == []


def test_defect_export_uses_the_list_filters_and_legacy_material_stays_reachable(client, auth, make_user, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    for params, total in (({}, 10), ({"defect_code": "LOI-MAY"}, 10), ({"supplier": "Không có"}, 0), ({"status": "unresolved"}, 10)):
        shown = ok(client.get(f"{P}/defect-cases", headers=auth, params=params))
        raw = client.get(f"{P}/export/defects", headers=auth, params=params).content.decode("utf-8-sig")
        table = list(csv.reader(io.StringIO(raw)))
        assert (shown["open_units"], int(table[-1][13]), len(table) - 2) == (total, total, len(shown["items"])), params
    # an old bag slip with its photo, and a receipt written by the previous version
    photo = h.png("old-bag-slip")
    d = ok(client.post(f"{P}/incoming", headers=auth, files=[("images", ("bao-1.png", photo, "image/png"))]), 201)
    f = world.form([world.row(3, mode="unmatched", bag="BAO-1")])
    world.confirm(d, f, world.allocate(d, f), accept_unmatched=True)
    old = legacy_order(db_session, auth["X-Workspace-Id"], [(world.sku["id"], 9)])
    legacy_receipt(db_session, auth["X-Workspace-Id"], old, [(old["lines"][0]["id"], 9)])
    reader = make_user("a@x.vn", "accountant")
    found = ok(client.get(f"{P}/legacy-lookup", headers=reader))
    assert [(x["kind"], x["state"], x["received"]) for x in found["slips"]] == [("bag", "confirmed", 3)]
    assert [(x["number"], x["total"], len(x["images"])) for x in found["receipts"]] == [("GR-CU-001", 9, 1)]  # new receipts are not legacy
    opened = ok(client.get(f"{P}/legacy-lookup/slips/{d['id']}", headers=reader))
    assert opened["form"]["rows"][0]["bag"] == "BAO-1"
    image = found["slips"][0]["images"][0]["id"]
    assert client.get(f"{P}/images/{image}/data", headers=reader).content == photo


def test_closed_orders_owe_nothing_to_the_formula_exports_and_reconcile(client, auth, world):
    world.standard()
    o = world.order(40, delivery=(eng.vn_today() + timedelta(days=1)).isoformat())
    waiting = lambda: next(v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"] if v["id"] == world.sku["id"])  # noqa: E731
    assert waiting()["valid_pending"] == 40 and waiting()["pending_sources"][0]["code"] == o["code"]
    closed = ok(client.post(f"{P}/orders/{o['id']}/close", headers=auth, json={"version": o["version"], "reason": "xưởng không làm nữa", "accept_shortage": True}))
    assert closed["totals"]["pending"] == 0 and waiting()["valid_pending"] == 0
    preview = ok(client.post(f"{P}/inbound/preview", headers=auth, json={"ids": [world.sku["id"]]}))
    assert preview["rows"][0]["inbound"] == 0 and preview["ignored"] == [{"code": o["code"], "reason": "Đã chốt hoàn tất"}]
    flat = list(csv.reader(io.StringIO(client.get(f"{P}/export/orders", headers=auth).content.decode("utf-8-sig"))))
    row = dict(zip(flat[0], flat[1]))
    assert (row["Còn chờ"], row["Trạng thái"], row["Chuẩn mẫu"].startswith("SAM-001 v1")) == ("0", "Hoàn tất có duyệt", True)
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["released"]["value"], metrics["pending_delivery"]["value"]) == (40, 0)


def test_withdrawn_replacement_is_no_longer_waiting_goods(client, auth, world):
    o, source = inspected_source(client, auth, world, 10)
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 7, []), ("reject", 3, ["BAN-HONG"])])])
    cid = result["cases"][0]["id"]
    due = (eng.vn_today() + timedelta(days=2)).isoformat()
    h.case_action(client, auth, cid, "approve_replacement", qty=3, reason="xưởng giao bù", due_date=due)
    sku = lambda: next(v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"] if v["id"] == world.sku["id"])  # noqa: E731
    assert sku()["valid_pending"] == 3
    h.case_action(client, auth, cid, "cancel_replacement", qty=2, reason="xưởng chỉ bù được 1")
    assert sku()["valid_pending"] == 1 and [b["qty"] for b in world.get(o["id"])["schedule"]] == [1]
    h.case_action(client, auth, cid, "cancel_replacement", qty=1, reason="không bù nữa")
    assert sku()["valid_pending"] == 0 and world.get(o["id"])["schedule"] == []
