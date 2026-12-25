"""Decisions of the reference LOGIC.md that the product owner made binding: on-time delivery against the BASELINE schedule,
"thiếu đạt QC" identical in the order detail and the dashboard (with a "chưa đánh giá" label), the pending quantities split by
where the goods are, the dashboard filter by order, defect-case colour / size filters, the "Chờ giao" stage and the negative-number
cases (UAT U14). Synthetic data only."""
import csv
import io
from datetime import datetime, timedelta

from app.engines import production as eng
from app.models_production import Preview, Receipt
from app.models_production_quality import Acceptance, DefectAction, DefectCase, DeliveryBatch, QcBatch, QcDisposition
from tests import prd_helpers as h
from tests.prd_helpers import P, ok
from tests.prd_legacy import legacy_order, legacy_receipt
from tests.test_production_uat import CODE, COLOR, counts, delivered_100_with_10_to_repair, world  # noqa: F401
from tests.test_production_quality import inspected_source


def schedule(client, auth, order, due, reason="", owner="", qty=100, line=None):
    line = line or order["lines"][0]["id"]
    return ok(client.put(f"{P}/orders/{order['id']}/schedule", headers=auth, json={
        "version": order["version"], "reason": reason, "lines": [{"line_id": line, "batches": [{"qty": qty, "due": due, "owner": owner}]}]}))


# ---------------------------------------------------------------- 1. OTD against the baseline schedule

def test_otd_is_measured_against_the_baseline_and_the_promise_history_is_listed(client, auth, world, monkeypatch):
    monkeypatch.setattr(eng, "vn_now", lambda: datetime(2026, 12, 12, 10, 0, tzinfo=eng.VN_TZ))  # "today" is 12/12 in Vietnam
    world.standard()
    o = world.order(100, "2026-12-01")
    line = o["lines"][0]["id"]
    o = schedule(client, auth, o, "2026-12-10", "xưởng cam kết ngày giao", "Anh Tuấn")
    h.receive(client, auth, o, [(line, 60)], day="2026-12-10")  # on time
    h.receive(client, auth, world.get(o["id"]), [(line, 40)], day="2026-12-11")  # one day late
    figures = lambda: h.dashboard(client, auth, date_from="2026-12-01", date_to="2026-12-31")  # noqa: E731
    metrics, _ = figures()
    assert [(metrics[k]["numerator"], metrics[k]["denominator"]) for k in ("otd_qty", "otd_batch", "otd_latest_qty", "otd_latest_batch")] \
        == [(60, 100), (0, 1), (60, 100), (0, 1)]  # one promise only: both views agree (the slide-10 example)

    # the workshop re-promises the batch for the 11th: the latest view looks perfect, the baseline keeps the lateness
    o = schedule(client, auth, world.get(o["id"]), "2026-12-11", "xưởng xin lùi 1 ngày", "Chị Hà")
    metrics, d = figures()
    assert (metrics["otd_qty"]["value"], metrics["otd_batch"]["value"]) == (60, 0)
    assert (metrics["otd_latest_qty"]["value"], metrics["otd_latest_batch"]["value"]) == (100, 100)
    assert metrics["otd_qty"]["date_axis"] == "Ngày hẹn giao" and "GỐC" in metrics["otd_qty"]["basis"]
    assert "mới nhất" in metrics["otd_latest_qty"]["date_axis"]
    assert d["suppliers"][0]["otd_pct"] == 60.0  # the workshop ranking uses the baseline as well
    for key, qty, base, word in (("otd_qty", 60, 100, "lịch gốc"), ("otd_latest_qty", 100, 100, "lời hẹn mới nhất")):
        drill = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"metric": key, "date_from": "2026-12-01", "date_to": "2026-12-31"}))
        assert [(r["qty"], r["base"]) for r in drill["rows"]] == [(qty, base)] and word in drill["rows"][0]["note"]

    # the history of promises, per line: who, when, why, and the batches (with the owner) of every version
    got = world.get(o["id"])
    [history] = got["schedule_history"]
    assert (history["line_id"], history["changes"], history["slip_days"], history["sku"]) == (line, 1, 1, CODE)
    first, last = history["versions"]
    assert (first["version"], first["is_baseline"], first["is_current"], first["reason"]) == (1, True, False, "xưởng cam kết ngày giao")
    assert (last["version"], last["is_baseline"], last["is_current"], last["reason"]) == (2, False, True, "xưởng xin lùi 1 ngày")
    assert first["by"] and first["by_id"] and first["at"]
    assert [(b["qty"], b["due_date"], b["owner"]) for b in first["batches"]] == [(100, "2026-12-10", "Anh Tuấn")]
    assert [(b["qty"], b["due_date"], b["owner"]) for b in last["batches"]] == [(100, "2026-12-11", "Chị Hà")]
    assert [(b["baseline"], b["due_date"], b["owner"]) for b in got["schedule"]] == [(2, "2026-12-11", "Chị Hà")]
    assert [(b["baseline"], b["due_date"], b["on_time"], b["assigned"]) for b in got["schedule_baseline"]] == [(1, "2026-12-10", 60, 100)]

    # promising a date that is still ahead leaves the latest view with nothing due ("not enough data"), the baseline unchanged
    schedule(client, auth, world.get(o["id"]), "2026-12-20", "lùi tiếp theo thỏa thuận")
    metrics, _ = figures()
    assert (metrics["otd_qty"]["value"], metrics["otd_batch"]["value"]) == (60, 0)
    assert metrics["otd_latest_qty"]["value"] is None and metrics["otd_latest_qty"]["excluded"]["reasons"] == {"Đợt chưa đến hạn": 100}
    assert world.get(o["id"])["schedule_history"][0]["changes"] == 2


# ---------------------------------------------------------------- 2. "thiếu đạt QC" is one number

def test_never_assessed_shortage_is_counted_flagged_and_equals_the_order_detail(client, auth, world, db_session):
    ws = auth["X-Workspace-Id"]
    world.standard()
    never = legacy_order(db_session, ws, [(world.sku["id"], 100)], code="LSX-CU-01")  # nothing received, never in QC
    part = legacy_order(db_session, ws, [(world.sku["id"], 50)], code="LSX-CU-02")
    legacy_receipt(db_session, ws, part, [(part["lines"][0]["id"], 20)])  # received before QC existed
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 90, []), ("rework", 10, ["LOI-MAY"])])])

    details = {x["code"]: world.get(x["id"]) for x in (never, part, o)}
    assert {c: (d["quality"]["quality_short"], d["quality"]["shortage_unassessed"], d["lines"][0]["quality"]["unassessed"])
            for c, d in details.items()} == {"LSX-CU-01": (100, 100, True), "LSX-CU-02": (50, 50, True), o["code"]: (10, 0, False)}
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["quality_short"]["value"], metrics["shortage_unassessed"]["value"]) == (160, 150)
    assert metrics["quality_short"]["excluded"]["count"] == 0  # nothing is silently left out any more
    assert metrics["quality_short"]["value"] == sum(d["quality"]["quality_short"] for d in details.values())
    assert metrics["shortage_unassessed"]["value"] == sum(d["quality"]["shortage_unassessed"] for d in details.values())
    rows = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"metric": "quality_short"}))["rows"]
    assert {(r["order_code"], r["qty"], r["flag"]) for r in rows} \
        == {("LSX-CU-01", 100, "legacy_unassessed"), ("LSX-CU-02", 50, "legacy_unassessed"), (o["code"], 10, "")}
    assert all("chưa đánh giá" in r["note"].lower() for r in rows if r["flag"])
    sub = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"metric": "shortage_unassessed"}))
    assert sub["total_qty"] == 150 and len(sub["rows"]) == 2
    # a filter by order shows the same number as that order's detail
    for code, expected in (("LSX-CU-02", 50), (o["code"], 10)):
        m, _ = h.dashboard(client, auth, order=code)
        assert m["quality_short"]["value"] == expected == details[code]["quality"]["quality_short"]
    # a closed order owes nothing in either place
    closed = ok(client.post(f"{P}/orders/{never['id']}/close", headers=auth, json={
        "version": world.get(never["id"])["version"], "reason": "xưởng không làm", "accept_shortage": True, "accept_unassessed": True}))
    assert closed["quality"]["quality_short"] == 0
    assert h.dashboard(client, auth)[0]["quality_short"]["value"] == 60


# ---------------------------------------------------------------- 3. pending quantities by where the goods are

def test_pending_figures_are_split_by_location_and_keep_their_sums(client, auth, world):
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 70, []), ("rework", 10, ["LOI-MAY"])])])  # 20 never checked
    cid = result["cases"][0]["id"]
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="sửa đường may")
    h.case_action(client, auth, cid, "send_repair", qty=6, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=3)).isoformat())
    h.case_action(client, auth, cid, "rework_return", qty=2, document_ref="PS-1")  # back from the workshop, waiting for re-QC

    keys = ("pending_first_qc", "awaiting_reqc", "pending_qc", "at_workshop", "rework_unsent", "rework_open", "qc_blocked", "open_defects")
    for params in ({}, {"basis": "receipt"}, {"order": o["code"]}):
        metrics, _ = h.dashboard(client, auth, **params)
        assert [metrics[k]["value"] for k in keys] == [20, 2, 22, 4, 4, 8, 0, 10], params
        assert metrics["pending_qc"]["value"] == metrics["pending_first_qc"]["value"] + metrics["awaiting_reqc"]["value"]
        assert metrics["rework_open"]["value"] == metrics["at_workshop"]["value"] + metrics["rework_unsent"]["value"]
        for key in keys[:6]:
            drill = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={**params, "metric": key}))
            assert drill["total_qty"] == metrics[key]["numerator"] and len(drill["rows"]) == metrics[key]["rows"] >= 1, (params, key)
    q = world.get(o["id"])["lines"][0]["quality"]
    assert (q["pending_first_qc"], q["awaiting_reqc"], q["at_workshop"], q["rework_unsent"]) == (20, 2, 4, 4)
    assert (q["pending_qc"], q["rework_open"]) == (22, 8)
    by_qc, _ = h.dashboard(client, auth, basis="qc")
    assert all(by_qc[k]["value"] is None for k in ("pending_first_qc", "awaiting_reqc", "at_workshop", "rework_unsent"))


# ---------------------------------------------------------------- 4. the order filter, on every figure and every export

def test_order_filter_reaches_every_figure_table_and_export(client, auth, world, db_session):
    from tests.test_production_quality import mixed_data

    o, other = mixed_data(client, auth, world, db_session)
    everything, _ = h.dashboard(client, auth)
    for ref in (o["code"], o["code"].lower(), o["id"]):
        metrics, d = h.dashboard(client, auth, order=ref)
        assert d["filters"]["order"] == ref
        assert (metrics["ordered"]["value"], metrics["received_new"]["value"], metrics["accepted"]["value"]) == (100, 100, 90), ref
        assert [s["supplier"] for s in d["suppliers"]] == ["Xưởng A"]  # the other workshops have nothing on this order
        rows = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"order": ref, "metric": "received_new"}))["rows"]
        assert rows and all(r["order_code"] == o["code"] for r in rows)
        assert d["defect_codes"] == [{"code": "LOI-MAY", "units": 10}]
    other_metrics, other_d = h.dashboard(client, auth, order=other["code"])
    assert (other_metrics["ordered"]["value"], other_metrics["received_new"]["value"], other_metrics["otd_qty"]["value"]) == (80, 30, None)
    assert other_metrics["open_defects"]["value"] == 0 and other_d["defect_codes"] == []
    # goods that belong to no order (legacy, unmatched) fall out as soon as an order is chosen, on the receipt axis too
    by_receipt, _ = h.dashboard(client, auth, basis="receipt", order=o["code"])
    assert (by_receipt["received_new"]["value"], by_receipt["legacy_unassessed"]["value"]) == (100, 0)
    assert h.dashboard(client, auth, basis="receipt")[0]["received_new"]["value"] > 100
    nothing, nd = h.dashboard(client, auth, order="KHONG-CO-LENH")
    assert nothing["ordered"]["value"] == 0 and nothing["received_new"]["value"] == 0 and nd["alerts"] == []
    # the export carries the same totals and says which filter it used
    raw = client.get(f"{P}/dashboard/export", headers=auth, params={"order": o["code"], "metric": "received_new"}).content.decode("utf-8-sig")
    table = list(csv.reader(io.StringIO(raw)))
    assert next(r for r in table if r and r[0] == "TỔNG")[10] == "100"
    assert any(r[:1] == ["Bộ lọc"] and f"order={o['code']}" in r[1] for r in table)
    assert everything["received_new"]["value"] > 100
    assert o["code"] in [x["code"] for x in h.dashboard(client, auth)[1]["options"]["orders"]]


# ---------------------------------------------------------------- 5. defect case list: colour and size

def test_defect_case_list_filters_by_colour_and_size(client, auth, world):
    sizes = {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}
    world.standard()
    for size in ("M", "L"):
        o = world.order(20, variant=sizes[size])
        world.receive(o, 20)
        [source] = h.sources_of(client, auth, o["id"])
        h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 15, []), ("rework", 5, ["LOI-MAY"])])])
    total = ok(client.get(f"{P}/defect-cases", headers=auth))
    assert total["open_units"] == 10 and total["options"]["color"] == [COLOR] and total["options"]["size"] == ["L", "M"]
    for params, units in (({"size": "L"}, 5), ({"size": "m"}, 5), ({"size": "S"}, 0), ({"color": COLOR.lower()}, 10), ({"color": "Đỏ"}, 0),
                          ({"color": COLOR, "size": "L"}, 5)):
        shown = ok(client.get(f"{P}/defect-cases", headers=auth, params=params))
        assert shown["open_units"] == units and all((not params.get("size") or x["size"] == params["size"].upper()) for x in shown["items"]), params
        assert shown["options"]["size"] == ["L", "M"]  # the options do not shrink with the filter
        raw = client.get(f"{P}/export/defects", headers=auth, params=params).content.decode("utf-8-sig")
        assert len(list(csv.reader(io.StringIO(raw)))) - 2 == len(shown["items"]), params  # the export follows the same filters
    # the dashboard's own figures take them too
    assert h.dashboard(client, auth, size="L")[0]["open_defects"]["value"] == 5


# ---------------------------------------------------------------- 6. "Chờ giao"

def test_orders_with_nothing_received_are_cho_giao_and_the_old_wording_is_kept(client, auth, world):
    world.standard()
    draft = world.order(10, status="Nháp")
    confirmed = world.order(10, status="Đã xác nhận")
    producing = world.order(10)
    assert [(x["stage"], x["stage_detail"]) for x in (draft, confirmed, producing)] \
        == [("Nháp", "Nháp"), ("Chờ giao", "Đã xác nhận"), ("Chờ giao", "Đang sản xuất")]
    world.receive(producing, 4)
    assert [world.get(producing["id"])[k] for k in ("stage", "stage_detail")] == ["Chờ giao / giao dở"] * 2  # unchanged label
    world.receive(producing, 6)
    assert world.get(producing["id"])["stage"] == "Đã giao đủ, chờ chốt"
    listed = {x["code"]: x["stage"] for x in ok(client.get(f"{P}/orders", headers=auth))}
    assert listed[confirmed["code"]] == "Chờ giao" and listed[draft["code"]] == "Nháp"
    options = h.dashboard(client, auth)[1]["options"]["statuses"]
    assert "Chờ giao" in options and "Chờ giao / giao dở" in options and "Đã xác nhận" not in options
    # the filter takes the new label and still the two earlier ones
    assert h.dashboard(client, auth, status="Chờ giao")[0]["ordered"]["value"] == 10
    assert h.dashboard(client, auth, status="Đã xác nhận")[0]["ordered"]["value"] == 10
    assert h.dashboard(client, auth, status="Chờ giao / giao dở")[0]["ordered"]["value"] == 0


# ---------------------------------------------------------------- 7. U14: negative and zero quantities, nothing half-written

def refused(r):
    assert r.status_code in (409, 422), f"{r.status_code}: {r.text}"
    return r


def test_u14_negative_or_zero_quantities_are_refused_without_a_partial_write(client, auth, world, db_session):
    _, source = inspected_source(client, auth, world, 10)
    tables = (QcBatch, QcDisposition, Acceptance, DefectCase, DefectAction, Receipt, DeliveryBatch)
    before = counts(db_session, *tables)
    batch = h.new_batch(client, auth, [source["id"]])
    before = counts(db_session, *tables)
    values, checklist = h.passing_values(batch)

    # QC lines and dispositions
    def save(lines):
        return client.put(f"{P}/qc-batches/{batch['id']}", headers=auth, json={
            "version": batch["version"], "content": {"lines": lines, "measurements": values, "checklist": checklist}})

    for lines in ([h.qc_line(source["id"], [("accept", -1, [])], checked=5)], [h.qc_line(source["id"], [("accept", 5, []), ("reject", -2, ["BAN-HONG"])])],
                  [h.qc_line(source["id"], [("accept", 1, [])], checked=-3)], [h.qc_line(source["id"], [("accept", -4, [])], checked=-4)]):
        refused(save(lines))
    # zero is a draft at most: it can never be submitted or approved
    zero = h.save_batch(client, auth, batch, {"lines": [h.qc_line(source["id"], [("accept", 0, [])], checked=0)], "measurements": values,
                                                "checklist": checklist})
    assert "lớn hơn 0" in " ".join(h.submit_batch(client, auth, zero, expect=422)["detail"]["errors"])
    refused(client.post(f"{P}/qc-batches/allocate-preview", headers=auth, json={
        "source_ids": [source["id"]], "totals": [{"disposition": "accept", "qty": -5}]}))
    refused(client.post(f"{P}/qc-batches/allocate-preview", headers=auth, json={
        "source_ids": [source["id"]], "totals": [{"disposition": "accept", "qty": 8}, {"disposition": "rework", "qty": -1}]}))
    assert counts(db_session, *tables) == before

    # receiving: a bad line spoils the whole receipt (the order has two lines, the other one is fine)
    sizes = {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}
    two = h.create_order(client, auth, [{"variant_id": sizes["M"]["id"], "qty": 20}, {"variant_id": sizes["L"]["id"], "qty": 20}])
    a, b = (x["id"] for x in two["lines"])
    receipts = counts(db_session, Receipt)
    for bad_lines in ([(a, 5), (b, -5)], [(a, 5), (b, 0)], [(a, -1)], [(a, 0)]):
        refused(client.post(f"{P}/orders/{two['id']}/receipts", headers=h.keyed(auth), json={
            "version": two["version"], "date": eng.vn_today().isoformat(), "note": "", "lines": [{"line_id": i, "qty": q} for i, q in bad_lines]}))
    after = world.get(two["id"])
    assert counts(db_session, Receipt) == receipts and after["version"] == two["version"] and [ln["received"] for ln in after["lines"]] == [0, 0]
    d = world.draft()
    for qty in (-5, 0):
        refused(client.post(f"{P}/incoming/{d['id']}/allocate", headers=auth, json={"version": d["version"], "form": world.form([world.row(qty)])}))
    assert counts(db_session, Receipt) == receipts

    # defect actions
    sixty = world.order(60)
    world.receive(sixty, 60)
    [src] = [s for s in h.sources_of(client, auth, sixty["id"])]
    result = h.inspect(client, auth, [h.qc_line(src["id"], [("accept", 50, []), ("rework", 6, ["LOI-MAY"]), ("reject", 4, ["BAN-HONG"])])])
    rework = next(c for c in result["cases"] if c["qty"] == 6)["id"]
    rejected = next(c for c in result["cases"] if c["qty"] == 4)["id"]
    h.case_action(client, auth, rework, "approve_plan", plan="REPAIR", reason="sửa đường may")
    h.case_action(client, auth, rejected, "approve_plan", plan="SCRAP", reason="hỏng không sửa được")
    h.case_action(client, auth, rework, "send_repair", qty=3, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=3)).isoformat())
    snapshot = lambda: (counts(db_session, DefectAction, Receipt, Acceptance), [h.case(client, auth, c)["version"] for c in (rework, rejected)])  # noqa: E731
    frozen = snapshot()

    def act(case_id, action, **body):
        return client.post(f"{P}/defect-cases/{case_id}/actions", headers=h.keyed(auth), json={
            "action": action, "version": h.case(client, auth, case_id)["version"], **body})

    for qty in (-3, 0):
        refused(act(rework, "send_repair", qty=qty, location="Xưởng A", due_date=eng.vn_today().isoformat()))
        refused(act(rework, "rework_return", qty=qty, document_ref="PS-2"))
        refused(act(rework, "split", qty=qty))
        refused(act(rework, "accept_loss", qty=qty, reason="xưởng làm mất"))
        refused(act(rejected, "return_goods", qty=qty, document_ref="BB-9"))
        refused(act(rejected, "approve_replacement", qty=qty, reason="xưởng giao bù"))
        refused(act(rejected, "cancel_replacement", qty=qty, reason="không bù nữa"))
    assert snapshot() == frozen and h.case(client, auth, rework)["workshop"] == 3

    # replacement preview / confirm
    h.case_action(client, auth, rejected, "approve_replacement", qty=2, reason="xưởng giao bù 2 chiếc")
    url = f"{P}/defect-cases/{rejected}/replacement"
    frozen, previews = snapshot(), counts(db_session, Preview)
    for qty in (-1, 0):
        refused(client.post(f"{url}/preview", headers=auth, json={"qty": qty, "date": eng.vn_today().isoformat()}))
    assert counts(db_session, Preview) == previews  # not even a preview row was written
    ok(client.post(f"{url}/confirm", headers=h.keyed(auth), json={"preview_id": "00000000-0000-0000-0000-000000000000"}), 404)
    assert snapshot() == frozen and counts(db_session, Preview) == previews
