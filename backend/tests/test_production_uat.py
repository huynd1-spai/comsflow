"""Acceptance cases UAT-01 .. UAT-12 of the production hand-off deck (slides 44-45), as API tests with data assertions.
Synthetic fixtures only; the numbers are the slides' own."""
import hashlib
import threading
import time
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.engines import production as eng
from app.main import init_db
from app.models_inventory import StockMovement
from app.models_production import (InspectionImage, Order, OrderLine, OrderRevision, Receipt, ReceiptLine, UnmatchedReceipt,
                                   VariantSnapshot)
from app.models_production_quality import (Acceptance, DefectAction, DefectCase, LineBinding, QcBatch, QcDisposition, QcSource,
                                           SampleVersion)
from tests import prd_helpers as h
from tests.prd_helpers import P, ok
from tests.prd_legacy import OLD_PHOTO, legacy_order, legacy_receipt, legacy_unmatched

CODE, COLOR = "MIU-A", "Đen"


@pytest.fixture()
def world(client, auth):
    """MIU-A / Đen in S, M, L, XL (the SKU of the slide examples) and small helpers."""
    ok(client.post(f"{P}/catalogue", headers=auth, json={"mode": "new", "product_code": CODE, "colors": [COLOR], "sizes": h.SIZES}), 201)
    skus = {v["size"]: v for v in ok(client.get(f"{P}/forecast", headers=auth))["items"]}

    class World:
        sku = skus["M"]

        @staticmethod
        def standard(versions=1, **kw):
            """Lock MIU-A / Đen; ``versions`` > 1 locks further versions. Returns the list of approval results."""
            out = [h.approve_standard(client, auth, CODE, [COLOR], **kw)]
            for _ in range(versions - 1):
                out.append(h.next_version(client, auth, out[0]["sample_id"], [COLOR]))
            return out

        @staticmethod
        def order(qty, day="2026-11-01", supplier="Xưởng A", status="Đang sản xuất", variant=None, **over):
            return h.create_order(client, auth, [{"variant_id": (variant or skus["M"])["id"], "qty": qty}], supplier=supplier,
                                  status=status, ordered_at=f"{day}T08:00:00+07:00", **over)

        @staticmethod
        def get(oid):
            return h.get_order(client, auth, oid)

        @staticmethod
        def receive(order, qty, **kw):
            return h.receive(client, auth, World.get(order["id"]), [(order["lines"][0]["id"], qty)], **kw)

        @staticmethod
        def row(qty, mode="auto", **over):
            return {"id": uuid.uuid4().hex, "sku": CODE, "color": COLOR, "size": "M", "qty": qty, "bag": "", "variant_id": skus["M"]["id"],
                    "order_id": None, "remember": False, "mode": mode, "excess_order_id": None, **over}

        @staticmethod
        def form(rows, supplier="Xưởng A", **over):
            return {"date": eng.vn_today().isoformat(), "note": "", "supplier": supplier, "include_drafts": False,
                    "include_paused": False, "rows": rows, **over}

        @staticmethod
        def draft():
            return ok(client.post(f"{P}/incoming", headers=auth), 201)

        @staticmethod
        def allocate(d, f, status=200):
            return ok(client.post(f"{P}/incoming/{d['id']}/allocate", headers=auth, json={"version": d["version"], "form": f}), status)

        @staticmethod
        def confirm_body(d, f, plan, **over):
            return {"version": d["version"], "form": f, "checked": True, "preview_id": plan["id"], "orders": plan["orders"], **over}

        @staticmethod
        def confirm(d, f, plan, status=200, **over):
            return ok(client.post(f"{P}/incoming/{d['id']}/confirm", headers=auth, json=World.confirm_body(d, f, plan, **over)), status)

    return World


def counts(db_session, *models):
    with db_session() as s:
        return [s.scalar(select(func.count()).select_from(model)) for model in models]


# ---------------------------------------------------------------- UAT-01

def test_uat_01_incomplete_sample_cannot_be_locked_but_can_be_saved(client, auth, world, db_session):
    s = ok(client.post(f"{P}/samples", headers=auth, json={"name": "Mẫu MIU-A", "product_code": CODE, "goods_type": "In"}), 201)
    v = h.draft_of(s)
    v = h.upload(client, auth, v, "reference", COLOR)
    v = h.upload(client, auth, v, "actual")
    v = h.upload(client, auth, v, "measure_guide")
    guide = next(f["id"] for f in v["files"] if f["kind"] == "measure_guide")
    content = h.content_for([COLOR], guide)
    content["material"] = ""  # missing material
    content["measurements"][0]["sizes"]["M"]["plus"] = None  # missing tolerance of one size
    content["measurements"][1]["unit"] = ""  # missing unit
    saved = ok(client.put(f"{P}/sample-versions/{v['id']}", headers=auth, json={"version": v["version"], "content": content}))
    draft = h.draft_of(saved)  # an incomplete draft is saved
    assert draft["content"]["measurements"][0]["sizes"]["M"]["plus"] is None and draft["state"] == "draft"
    in_review = h.to_review(client, auth, s["id"])
    refused = h.approve_draft(client, auth, s["id"], status=422)
    fields = {g["field"] for g in refused["detail"]["gaps"]}
    assert fields == {"material", "measurements.A.sizes.M", "measurements.B.unit"}
    assert any("size M" in message for message in refused["detail"]["errors"])
    after = h.sample_detail(client, auth, s["id"])
    assert after["status"] == "Nghiệm thu mẫu" and after["effective_version_id"] is None and after["version"] == in_review["version"]
    assert [x["state"] for x in after["versions"]] == ["draft"] and after["versions"][0]["snapshot"] is None
    # the status field cannot be used to skip the approval gate
    ok(client.post(f"{P}/samples/{s['id']}/status", headers=auth, json={"version": after["version"], "status": "Chốt sản xuất"}), 409)
    with db_session() as db:
        assert db.scalar(select(func.count()).select_from(SampleVersion).where(SampleVersion.state == "approved")) == 0


# ---------------------------------------------------------------- UAT-02

def test_uat_02_order_keeps_version_3_after_version_4_is_approved(client, auth, world, db_session):
    v1, v2, v3 = world.standard(versions=3)
    a = world.order(100)
    assert a["lines"][0]["standard"]["version_id"] == v3["version_id"] and a["lines"][0]["standard"]["label"].endswith("v3")

    def frozen():
        d = h.sample_detail(client, auth, v3["sample_id"])
        x = next(x for x in d["versions"] if x["seq"] == 3)
        return x["snapshot_hash"], x["snapshot"]["measurements"], [(f["id"], f["sha256"]) for f in x["snapshot"]["files"]]

    before = frozen()
    v4 = h.next_version(client, auth, v3["sample_id"], [COLOR], nominal_shift=1)  # new ranges and new photos
    assert v4["seq"] == 4 and v4["hash"] != v3["hash"]
    assert frozen() == before
    world.receive(a, 100)
    source = h.sources_of(client, auth, a["id"])[0]
    assert (source["standard"]["id"], source["standard"]["hash"]) == (v3["version_id"], v3["hash"])
    ok(client.post(f"{P}/qc-batches", headers=auth, json={"source_ids": [source["id"]], "standard_hash": v4["hash"]}), 409)  # wrong standard
    batch = h.new_batch(client, auth, [source["id"]])
    length = next(m for m in batch["standard"]["snapshot"]["measurements"] if m["code"] == "A")["sizes"]["M"]
    assert (batch["standard"]["hash"], length["lower"], length["upper"]) == (v3["hash"], "63.5", "64.5")  # v4 would be 64.5 - 65.5
    assert sorted((f["id"], f["sha256"]) for f in batch["standard"]["files"]) == sorted(before[2])
    assert hashlib.sha256(client.get(f"/api{batch['standard']['files'][0]['url']}", headers=auth).content).hexdigest() == batch["standard"]["files"][0]["sha256"]
    assert world.get(a["id"])["lines"][0]["standard"]["version_id"] == v3["version_id"]
    b = world.order(10)  # a new order takes the version in force when it is approved
    assert b["lines"][0]["standard"]["version_id"] == v4["version_id"]
    # the locked version cannot be edited, neither through the API nor in the database
    ok(client.put(f"{P}/sample-versions/{v3['version_id']}", headers=auth, json={"version": 99, "content": {}}), 409)
    for statement in ("UPDATE prd_sample_versions SET snapshot_hash='x' WHERE state='approved'",
                      "DELETE FROM prd_sample_versions WHERE state='approved'", "UPDATE prd_files SET name='x'",
                      "UPDATE prd_line_bindings SET reason='x'"):
        with db_session() as s, pytest.raises(DBAPIError):
            s.execute(text(statement))


# ---------------------------------------------------------------- UAT-03

def test_uat_03_new_order_without_locked_sample_stays_draft_while_legacy_receipt_is_accepted(client, auth, world, db_session):
    draft = world.order(100, status="Nháp")
    assert draft["stage"] == "Nháp" and draft["legacy"] is False and draft["lines"][0]["standard"] is None
    refused = h.confirm_order(client, auth, draft, expect=422)
    assert "chưa có mẫu chốt" in refused["detail"]["errors"][0]
    # no side door: neither editing, bulk status nor creating directly as confirmed gets past the gate
    ok(client.post(f"{P}/orders/bulk-status", headers=auth, json={"orders": [{"id": draft["id"], "version": draft["version"]}],
                                                                  "status": "Đã xác nhận", "reason": "thử bỏ qua cổng"}), 409)
    body = {"code": draft["code"], "supplier": draft["supplier"], "requested_by": "Lan", "status": "Đang sản xuất",
            "lines": [{"id": draft["lines"][0]["id"], "variant_id": world.sku["id"], "qty": 100}]}
    ok(client.put(f"{P}/orders/{draft['id']}", headers=auth, json={"version": draft["version"], "reason": "thử", "order": body}), 409)
    ok(client.post(f"{P}/orders", headers=auth, json={**body, "code": None, "lines": [{"variant_id": world.sku["id"], "qty": 1}]}), 422)
    assert world.get(draft["id"])["status"] == "Nháp" and world.get(draft["id"])["confirmation"] is None
    # an order from before the upgrade still takes the goods that really arrived
    old = legacy_order(db_session, auth["X-Workspace-Id"], [(world.sku["id"], 100)])
    h.receive(client, auth, world.get(old["id"]), [(old["lines"][0]["id"], 40)])
    got = world.get(old["id"])
    assert got["legacy"] and got["totals"]["received"] == 40 and got["quality"]["blocked"] == 40
    [source] = h.sources_of(client, auth, old["id"])
    assert source["state"] == "blocked" and source["standard"] is None
    ok(client.post(f"{P}/qc-batches", headers=auth, json={"source_ids": [source["id"]]}), 409)  # QC waits for a baseline
    assert counts(db_session, QcBatch, Acceptance) == [0, 0]
    # a standard approved later is not applied by itself
    world.standard()
    assert h.sources_of(client, auth, old["id"])[0]["standard"] is None


# ---------------------------------------------------------------- UAT-04

def test_uat_04_300_received_fills_a_150_then_150_of_b(client, auth, world, db_session):
    [v] = world.standard()
    a, b = world.order(150, "2026-11-01"), world.order(200, "2026-11-02")
    before = counts(db_session, VariantSnapshot, StockMovement, Receipt)
    stock_before = ok(client.get(f"{P}/forecast", headers=auth))["items"]
    d, f = world.draft(), world.form([world.row(300)])
    plan = world.allocate(d, f)
    assert [(x["code"], x["qty"], x["pending_after"]) for x in plan["allocations"]] == [(a["code"], 150, 0), (b["code"], 150, 50)]
    assert plan["pending_before"] == 350 and plan["pending_after"] == 50
    assert counts(db_session, VariantSnapshot, StockMovement, Receipt, QcSource) == [*before, 0]  # the preview writes nothing
    assert world.get(a["id"])["totals"]["received"] == 0
    result = world.confirm(d, f, plan)
    assert result["received"] == 300 and len(result["receipts"]) == 2
    got_a, got_b = world.get(a["id"]), world.get(b["id"])
    assert (got_a["lines"][0]["received"], got_b["lines"][0]["received"]) == (150, 150)
    assert (got_a["totals"]["pending"], got_b["totals"]["pending"]) == (0, 50)
    assert counts(db_session, Receipt, ReceiptLine, QcSource) == [2, 2, 2]
    with db_session() as s:
        assert s.scalar(select(func.sum(QcSource.qty))) == 300  # one physical lot, not copied
    assert counts(db_session, VariantSnapshot, StockMovement) == before[:2]  # no inventory snapshot, no ledger movement
    assert ok(client.get(f"{P}/forecast", headers=auth))["items"][1]["stock"] == stock_before[1]["stock"]
    # nothing is "accepted" by receiving: not inspected, which is shown as not assessed rather than as a result of zero
    assert counts(db_session, QcBatch, Acceptance) == [0, 0]
    for order, short in ((got_a, 150), (got_b, 200)):
        quality = order["lines"][0]["quality"]
        assert (quality["accepted"], quality["assessed"], quality["quality_short"]) == (0, False, short)
        assert order["stage"] != "Hoàn tất có duyệt"
    metrics, _ = h.dashboard(client, auth)
    assert (metrics["pending_delivery"]["value"], metrics["pending_qc"]["value"], metrics["quality_short"]["value"]) == (50, 300, 350)
    assert metrics["accepted"]["value"] is None
    assert {s["standard"]["id"] for s in h.sources(client, auth)} == {v["version_id"]}


# ---------------------------------------------------------------- UAT-05

def test_uat_05_several_workshops_or_standards_are_never_guessed(client, auth, world, db_session):
    first = world.standard()[0]
    a = world.order(150, "2026-11-01", "Xưởng A")
    other = world.order(80, "2026-11-02", "Xưởng B")
    # two workshops owe the same SKU and none is chosen
    d = world.draft()
    f = world.form([world.row(60)], supplier="")
    plan = world.allocate(d, f)
    [stuck] = plan["unallocated"]
    assert plan["allocations"] == [] and stuck["can_record_unmatched"] is False and "nhiều xưởng" in stuck["reason"]
    world.confirm(d, f, plan, status=409, accept_unmatched=True)  # not silently turned into "unmatched" goods
    assert counts(db_session, Receipt, UnmatchedReceipt, QcSource) == [0, 0, 0]
    assert [x["qty"] for x in world.allocate(d, world.form([world.row(60)], supplier="Xưởng A"))["allocations"]] == [60]
    # same workshop, but two different locked standards are waiting
    second = h.next_version(client, auth, first["sample_id"], [COLOR], nominal_shift=1)
    b = world.order(200, "2026-11-03", "Xưởng A")
    assert b["lines"][0]["standard"]["version_id"] == second["version_id"]
    f = world.form([world.row(300)])
    plan = world.allocate(d, f)
    [stuck] = plan["unallocated"]
    assert plan["allocations"] == [] and "chuẩn mẫu khác nhau" in stuck["reason"] and stuck["can_record_unmatched"] is False
    world.confirm(d, f, plan, status=409, accept_unmatched=True)
    assert counts(db_session, Receipt, UnmatchedReceipt, QcSource) == [0, 0, 0]
    # the person confirms splitting into separate lots: the goods are kept, each part with its own standard
    f = world.form([world.row(300, split_by_standard=True)])
    plan = world.allocate(d, f)
    assert [(x["code"], x["qty"]) for x in plan["allocations"]] == [(a["code"], 150), (b["code"], 150)]
    assert world.confirm(d, f, plan)["received"] == 300
    sa, sb = h.sources_of(client, auth, a["id"])[0], h.sources_of(client, auth, b["id"])[0]
    assert (sa["standard"]["id"], sb["standard"]["id"]) == (first["version_id"], second["version_id"])
    refused = h.new_batch(client, auth, [sa["id"], sb["id"]], expect=422)  # never one inspection lot across standards
    assert "chuẩn mẫu khác nhau" in refused["detail"]["message"]
    assert world.get(other["id"])["totals"]["received"] == 0
    # goods that belong to no order can still be kept, explicitly
    d, f = world.draft(), world.form([world.row(7, mode="unmatched")])
    plan = world.allocate(d, f)
    assert world.confirm(d, f, plan, accept_unmatched=True)["unmatched_received"] == 7
    kept = [s for s in h.sources(client, auth, "blocked") if s["unmatched_id"]]
    assert [(s["qty"], s["standard"]) for s in kept] == [(7, None)]


# ---------------------------------------------------------------- UAT-06

def race(engine, lock_sql: str, params: dict, calls: list) -> list:
    """Run ``calls`` in real threads while a separate database connection holds the row lock they all need. The lock is
    released only after every request is provably waiting inside the database, so their transactions truly overlap."""
    results: list = [None] * len(calls)

    def run(i):
        try:
            results[i] = calls[i]()
        except Exception as e:  # surfaced by the assertions below
            results[i] = e

    hextra = engine.connect()
    try:
        tx = hextra.begin()
        hextra.execute(text(lock_sql), params)
        threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
        for t in threads:
            t.start()
        deadline = time.time() + 20
        waiting = 0
        while time.time() < deadline:
            with engine.connect() as probe:
                waiting = probe.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                             "AND wait_event_type = 'Lock'")).scalar()
            if waiting >= len(calls):
                break
            time.sleep(0.05)
        tx.rollback()  # releases the lock
    finally:
        hextra.close()
    for t in threads:
        t.join(30)
    assert waiting >= len(calls), f"only {waiting} requests were waiting at the same time"
    assert not any(isinstance(r, Exception) or r is None for r in results), results
    return results


def test_uat_06_resend_and_stale_preview_with_really_concurrent_requests(client, auth, world, db_session, engine):
    world.standard()
    a, b = world.order(150, "2026-11-01"), world.order(200, "2026-11-02")
    second_client = TestClient(client.app)

    # 1. the order changes after the preview: 409 and nothing of the slip is written
    d, f = world.draft(), world.form([world.row(300)])
    plan = world.allocate(d, f)
    world.receive(a, 10)
    world.confirm(d, f, plan, status=409)
    assert [world.get(x["id"])["totals"]["received"] for x in (a, b)] == [10, 0]
    assert counts(db_session, Receipt, ReceiptLine, QcSource, UnmatchedReceipt) == [1, 1, 1, 0]
    assert ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["state"] == "draft"

    # 1b. another matching order appears after the preview (a newer one, so the proposed split itself would not change):
    #     the picture the person checked is no longer the current one, so 409
    plan = world.allocate(d, f)
    extra = world.order(5, "2026-11-20")
    world.confirm(d, f, plan, status=409, accept_unmatched=True)
    assert [world.get(x["id"])["totals"]["received"] for x in (a, b, extra)] == [10, 0, 0]
    assert counts(db_session, Receipt, QcSource, UnmatchedReceipt) == [1, 1, 0]
    extra = world.get(extra["id"])
    ok(client.post(f"{P}/orders/{extra['id']}/cancel", headers=auth, json={"version": extra["version"], "reason": "bỏ lệnh thử"}))

    # 2. two truly concurrent confirmations of the same slip with the same content
    plan = world.allocate(d, f, status=200)
    f2 = world.form([world.row(300)])
    body = world.confirm_body(d, f, plan, accept_unmatched=True)
    url = f"{P}/incoming/{d['id']}/confirm"
    one, two = race(engine, "SELECT id FROM prd_incoming_drafts WHERE id = :i FOR UPDATE", {"i": d["id"]},
                    [lambda: client.post(url, headers=auth, json=body), lambda: second_client.post(url, headers=auth, json=body)])
    assert (one.status_code, two.status_code) == (200, 200) and one.json() == two.json()  # one committed result, replayed once
    assert [world.get(x["id"])["totals"]["received"] for x in (a, b)] == [150, 160]
    assert counts(db_session, Receipt, ReceiptLine, QcSource) == [3, 3, 3]
    # sent again later: still the same result, nothing added
    assert ok(client.post(url, headers=auth, json=body)) == one.json()
    ok(client.post(url, headers=auth, json={**body, "form": f2}), 409)  # same slip, different content
    assert counts(db_session, Receipt, QcSource) == [3, 3]

    # 3. two different slips competing for the same outstanding quantity, truly concurrently: one wins, one gets 409
    slips = []
    for _ in range(2):
        d, f = world.draft(), world.form([world.row(40)])
        slips.append((d, world.confirm_body(d, f, world.allocate(d, f))))
    calls = [lambda c=c, d=d, body=body: c.post(f"{P}/incoming/{d['id']}/confirm", headers=auth, json=body)
             for c, (d, body) in zip((client, second_client), slips)]
    responses = race(engine, "SELECT id FROM prd_orders WHERE id = :i FOR UPDATE", {"i": b["id"]}, calls)
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert world.get(b["id"])["lines"][0]["received"] == 200
    assert counts(db_session, Receipt, QcSource) == [4, 4]
    states = sorted(ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["state"] for d, _ in slips)
    assert states == ["confirmed", "draft"]  # the loser rolled back completely

    # 4. the direct receipt endpoint: the same key sent twice at the same moment books once
    c = world.order(30, "2026-11-03")
    send = {"version": c["version"], "date": eng.vn_today().isoformat(), "lines": [{"line_id": c["lines"][0]["id"], "qty": 30}]}
    headers = h.keyed(auth, "same-key-for-both-requests")
    calls = [lambda x=x: x.post(f"{P}/orders/{c['id']}/receipts", headers=headers, json=send) for x in (client, second_client)]
    responses = race(engine, "SELECT id FROM prd_orders WHERE id = :i FOR UPDATE", {"i": c["id"]}, calls)
    assert sorted(r.status_code for r in responses) == [200, 201] and responses[0].json() == responses[1].json()
    assert world.get(c["id"])["lines"][0]["received"] == 30

    # 5. changing the standard of a line after the preview also makes it stale
    e = world.order(25, "2026-11-04")
    d, f = world.draft(), world.form([world.row(25)])
    plan = world.allocate(d, f)
    newer = h.next_version(client, auth, h.sample_detail(client, auth, e["lines"][0]["standard"]["sample_id"])["id"], [COLOR])
    now = world.get(e["id"])
    ok(client.put(f"{P}/orders/{e['id']}/bindings", headers=auth, json={
        "version": now["version"], "reason": "đổi sang bản mới", "bindings": [{"line_id": now["lines"][0]["id"], "sample_version_id": newer["version_id"]}]}))
    world.confirm(d, f, plan, status=409)
    assert world.get(e["id"])["totals"]["received"] == 0


# ---------------------------------------------------------------- UAT-07 / 08

def delivered_100_with_10_to_repair(client, auth, world):
    """Slide 31: one SKU, one order of 100; 100 received; first inspection 90 accepted, 10 to repair."""
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 90, []), ("rework", 10, ["LOI-MAY"])])])
    return o, source, result


def numbers(world, order_id):
    o = world.get(order_id)
    q = o["lines"][0]["quality"]
    return {"physical": o["lines"][0]["received"], "accepted": q["accepted"], "repair": q["rework_open"], "reqc": q["pending_qc"],
            "rejected": q["rejected"], "pending_delivery": o["totals"]["pending"], "quality_short": q["quality_short"]}


def test_uat_07_full_delivery_with_90_accepted_and_10_to_repair(client, auth, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    assert (result["checked"], result["accept"], result["rework"], result["reject"]) == (100, 90, 10, 0)
    assert numbers(world, o["id"]) == {"physical": 100, "accepted": 90, "repair": 10, "reqc": 0, "rejected": 0, "pending_delivery": 0,
                                       "quality_short": 10}
    got = world.get(o["id"])
    assert got["totals"]["percent"] == 100 and got["stage"] == "Đã giao đủ, chờ chốt" and got["closure"] is None
    [opened] = result["cases"]
    assert (opened["qty"], opened["origin"]) == (10, "rework")
    metrics, _ = h.dashboard(client, auth)
    assert [metrics[k]["value"] for k in ("received_new", "accepted", "rework_open", "pending_delivery", "quality_short", "pending_qc")] \
        == [100, 90, 10, 0, 10, 0]
    assert metrics["fpy"]["value"] == 90 and metrics["acc_over_received"]["value"] == 90
    # the order does not complete itself and cannot be closed while the 10 are undecided
    check = ok(client.get(f"{P}/orders/{o['id']}/closing-check", headers=auth))
    assert check["blockers"] and check["totals"]["open_defects"] == 10
    ok(client.post(f"{P}/orders/{o['id']}/close", headers=auth, json={"version": got["version"], "reason": "thử chốt", "accept_shortage": True}), 409)
    assert counts(db_session, Receipt, QcSource, DefectCase, StockMovement) == [1, 1, 1, 0]


def test_uat_08_ten_sent_six_back_five_accepted_one_again(client, auth, world, db_session):
    o, source, result = delivered_100_with_10_to_repair(client, auth, world)
    cid = result["cases"][0]["id"]
    table = []  # slide 35: cumulative new received, cumulative accepted, units still being handled

    def row():
        n, c = numbers(world, o["id"]), h.case(client, auth, cid)
        table.append((n["physical"], n["accepted"], c["open"]))
        return n, c

    row()
    h.case_action(client, auth, cid, "send_repair", 409, qty=10, location="Xưởng A", due_date=eng.vn_today().isoformat())  # no plan yet
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="sửa đường may")
    h.case_action(client, auth, cid, "send_repair", qty=10, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=3)).isoformat())
    n, c = row()
    assert (c["workshop"], c["held"], n["pending_delivery"]) == (10, 0, 0)
    h.case_action(client, auth, cid, "rework_return", 409, qty=11, document_ref="PS-1")  # more than is at the workshop
    h.case_action(client, auth, cid, "rework_return", qty=6, document_ref="PS-1")
    assert numbers(world, o["id"])["physical"] == 100  # repaired goods coming back are not new goods
    h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 5, []), ("rework", 1, ["LOI-MAY"])])], round="re_qc", case_id=cid)
    n, c = row()
    assert (c["workshop"], c["held"], c["reqc"], c["accepted"], c["open"], c["status"]) == (4, 1, 0, 5, 5, "IN_ACTION")
    assert table == [(100, 90, 10), (100, 90, 10), (100, 95, 5)]
    row()  # "the case is still open"
    assert table[-1] == (100, 95, 5)
    assert n == {"physical": 100, "accepted": 95, "repair": 5, "reqc": 0, "rejected": 0, "pending_delivery": 0, "quality_short": 5}
    h.case_action(client, auth, cid, "close", 409, reason="đóng sớm")
    assert counts(db_session, Receipt, ReceiptLine, QcSource, DefectCase) == [1, 1, 1, 1]  # no new receipt, source or case
    with db_session() as s:
        assert s.scalar(select(func.sum(Acceptance.qty))) == 95
    metrics, _ = h.dashboard(client, auth)
    assert [metrics[k]["value"] for k in ("received_new", "accepted", "rework_open", "open_defects")] == [100, 95, 5, 5]
    assert metrics["fpy"]["value"] == 90  # re-inspection results never improve first-pass yield


# ---------------------------------------------------------------- UAT-09

def test_uat_09_ten_units_with_two_defect_codes_are_ten_defective_units(client, auth, world, db_session):
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 90, []), ("rework", 10, ["LOI-MAY", "BAN-HONG"])])])
    assert [c["qty"] for c in result["cases"]] == [10]  # one case with two codes, not one per code
    metrics, d = h.dashboard(client, auth)
    assert (metrics["defect_rate"]["numerator"], metrics["defect_rate"]["denominator"], metrics["defect_rate"]["value"]) == (10, 100, 10)
    assert metrics["open_defects"]["value"] == 10 and metrics["rework_open"]["value"] == 10
    assert metrics["defect_observations"]["value"] == 20 and metrics["defect_observations"]["unit"] == "lượt"
    assert d["defect_codes"] == [{"code": "BAN-HONG", "units": 10}, {"code": "LOI-MAY", "units": 10}]
    for code in ("LOI-MAY", "BAN-HONG"):  # both kinds can be traced
        found = ok(client.get(f"{P}/defect-cases", headers=auth, params={"defect_code": code}))
        assert found["open_units"] == 10 and [x["defect_codes"] for x in found["items"]] == [["LOI-MAY", "BAN-HONG"]]
    assert ok(client.get(f"{P}/defect-cases", headers=auth, params={"defect_code": "LOI-IN"}))["items"] == []
    with db_session() as s:
        assert s.scalar(select(func.sum(QcDisposition.qty)).where(QcDisposition.disposition == "rework")) == 10


# ---------------------------------------------------------------- UAT-10

def test_uat_10_replacement_of_one_rejected_unit(client, auth, world, db_session):
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    result = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 99, []), ("reject", 1, ["BAN-HONG"])])])
    cid = result["cases"][0]["id"]
    assert numbers(world, o["id"]) == {"physical": 100, "accepted": 99, "repair": 0, "reqc": 0, "rejected": 1, "pending_delivery": 0,
                                       "quality_short": 1}
    preview_url = f"{P}/defect-cases/{cid}/replacement/preview"
    send = {"qty": 1, "date": eng.vn_today().isoformat()}
    ok(client.post(preview_url, headers=auth, json=send), 409)  # not approved yet
    # the normal FIFO flow finds no outstanding quantity and does not take the new piece by itself
    d, f = world.draft(), world.form([world.row(1)])
    assert world.allocate(d, f)["allocations"] == []
    h.case_action(client, auth, cid, "approve_replacement", qty=1, reason="xưởng giao bù sản phẩm hỏng")
    ok(client.post(preview_url, headers=auth, json={**send, "qty": 2}), 409)  # beyond what was approved
    preview = ok(client.post(preview_url, headers=auth, json=send))
    assert (preview["ordered"], preview["received_before"], preview["received_after"], preview["physical_excess_after"]) == (100, 100, 101, 1)
    assert counts(db_session, Receipt)[0] == 1  # preview only
    key = h.key()
    url = f"{P}/defect-cases/{cid}/replacement/confirm"
    done = ok(client.post(url, headers=h.keyed(auth, key), json={"preview_id": preview["id"]}), 201)
    again = ok(client.post(url, headers=h.keyed(auth, key), json={"preview_id": preview["id"]}), 201)
    assert again["replayed"] and again["receipt_id"] == done["receipt_id"]
    got = world.get(o["id"])
    assert (got["lines"][0]["qty"], got["lines"][0]["received"], got["totals"]["excess"]) == (100, 101, 1)
    assert [r["kind"] for r in got["receipts"]] == ["new", "replacement"]
    new_source = next(s for s in h.sources_of(client, auth, o["id"]) if s["origin"] == "replacement")
    assert new_source["case_id"] == cid and new_source["standard"]["hash"] == source["standard"]["hash"] and new_source["accepted"] == 0
    h.inspect(client, auth, [h.qc_line(new_source["id"], [("accept", 1, [])])])
    assert numbers(world, o["id"]) == {"physical": 101, "accepted": 100, "repair": 0, "reqc": 0, "rejected": 1, "pending_delivery": 0,
                                       "quality_short": 0}
    final = world.get(o["id"])["lines"][0]
    assert final["qty"] == 100 and final["quality"]["accepted_excess"] == 0
    metrics, _ = h.dashboard(client, auth)
    assert [metrics[k]["value"] for k in ("ordered", "received_new", "accepted", "excess", "accepted_excess", "quality_short")] \
        == [100, 101, 100, 1, 0, 0]
    ok(client.post(preview_url, headers=auth, json=send), 409)  # the approved quantity is used up
    assert counts(db_session, Receipt, StockMovement) == [2, 0]


# ---------------------------------------------------------------- UAT-11

LEGACY_TABLES = ("prd_orders", "prd_order_lines", "prd_order_codes", "prd_order_revisions", "prd_receipts", "prd_receipt_lines",
                 "prd_incoming_drafts", "prd_unmatched_receipts", "prd_variants", "prd_variant_snapshots", "stock_movements")
NEW_QC_TABLES = ("prd_qc_sources", "prd_source_standards", "prd_qc_batches", "prd_qc_dispositions", "prd_acceptances",
                 "prd_defect_cases", "prd_order_meta", "prd_line_bindings", "prd_order_confirmations", "prd_receipt_meta")


def fingerprint(db_session) -> dict:
    """A hash of every row (ids, numbers, quantities, text) and of every old photo's bytes."""
    out = {}
    with db_session() as s:
        for table in LEGACY_TABLES:
            rows = s.execute(text(f"SELECT md5(t::text) FROM {table} t ORDER BY 1")).scalars().all()
            out[table] = (len(rows), hashlib.sha256("".join(rows).encode()).hexdigest())
        out["photos"] = sorted((str(i), sha, hashlib.sha256(data).hexdigest()) for i, sha, data in
                               s.execute(select(InspectionImage.id, InspectionImage.sha256, InspectionImage.data)))
    return out


def test_uat_11_legacy_receipts_and_photos_survive_and_are_never_passed(client, auth, world, db_session, engine):
    ws = auth["X-Workspace-Id"]
    old = legacy_order(db_session, ws, [(world.sku["id"], 100)], code="LSX-CU-77")
    receipt = legacy_receipt(db_session, ws, old, [(old["lines"][0]["id"], 60)], number="GR-CU-077")
    legacy_unmatched(db_session, ws, CODE, COLOR, "M", 4)
    before = fingerprint(db_session)
    assert before["photos"][0][1] == hashlib.sha256(OLD_PHOTO).hexdigest()

    init_db(engine)  # what the new code does at start-up
    got = world.get(old["id"])
    assert (got["id"], got["code"], got["legacy"], got["confirmation"]) == (old["id"], "LSX-CU-77", True, None)
    assert [(r["id"], r["number"], r["total"], r["legacy"]) for r in got["receipts"]] == [(receipt["id"], "GR-CU-077", 60, True)]
    assert got["lines"][0]["received"] == 60
    assert got["quality"] == {"accepted": 0, "pending_qc": 0, "pending_first_qc": 0, "awaiting_reqc": 0, "blocked": 0, "rework_open": 0,
                              "at_workshop": 0, "rework_unsent": 0, "rejected": 0, "legacy_unassessed": 60, "quality_short": 40 + 60,
                              "shortage_unassessed": 100, "accepted_excess": 0, "assessed": False, "unassessed_lines": 1}
    assert got["lines"][0]["quality"]["unassessed"] is True and got["stage"] == "Chờ giao / giao dở"
    listed = h.sources(client, auth, "legacy")
    assert sorted((x["qty"], x["state"], x["standard"], x["id"]) for x in listed) == [(4, "legacy", None, None), (60, "legacy", None, None)]
    metrics, _ = h.dashboard(client, auth)
    assert metrics["legacy_unassessed"]["value"] == 60 and metrics["accepted"]["value"] is None
    assert metrics["fpy"]["value"] is None and metrics["defect_rate"]["value"] is None
    assert metrics["fpy"]["excluded"]["reasons"] == {"Hàng cũ chưa đánh giá (LEGACY_UNASSESSED)": 60}
    # the shortage is the same number as in the order detail (nothing is accepted yet); it is labelled "chưa đánh giá", not "failed"
    assert (metrics["quality_short"]["value"], metrics["shortage_unassessed"]["value"], metrics["quality_short"]["excluded"]["count"]) == (100, 100, 0)
    rows = ok(client.get(f"{P}/dashboard/rows", headers=auth, params={"metric": "quality_short"}))["rows"]
    assert [(r["order_code"], r["qty"], r["flag"]) for r in rows] == [("LSX-CU-77", 100, "legacy_unassessed")]
    unmatched, _ = h.dashboard(client, auth, basis="receipt")
    assert unmatched["legacy_unassessed"]["value"] == 64
    photo = got["images"][0]
    served = client.get(f"{P}/images/{photo['id']}/data", headers=auth)
    assert served.status_code == 200 and served.content == OLD_PHOTO
    ok(client.get(f"{P}/receipts", headers=auth))
    for url in (f"{P}/export/orders", f"{P}/incoming-report", f"{P}/images"):
        assert client.get(url, headers=auth).status_code == 200
    assert fingerprint(db_session) == before  # reading and starting up changed nothing
    with db_session() as s:
        assert {t: s.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in NEW_QC_TABLES} == {t: 0 for t in NEW_QC_TABLES}

    # assessing old goods needs an approved baseline; even that is no pass, and the old rows stay untouched
    [v] = world.standard()
    before = fingerprint(db_session)
    r = client.post(f"{P}/baselines", headers=auth, data={"data": __import__("json").dumps({
        "kind": "sample_version", "sample_version_id": v["version_id"], "reason": "đối soát lô cũ với mẫu chốt",
        "sources": [{"receipt_line_id": receipt["line_ids"][0]}]})})
    ok(r, 201)
    [source] = h.sources_of(client, auth, old["id"])
    assert (source["origin"], source["qty"], source["accepted"], source["pending_first"]) == ("legacy", 60, 0, 60)
    after = fingerprint(db_session)
    assert {k: after[k] for k in LEGACY_TABLES if k not in ("prd_variants", "prd_variant_snapshots")} == \
           {k: before[k] for k in LEGACY_TABLES if k not in ("prd_variants", "prd_variant_snapshots")}
    assert after["photos"] == before["photos"] and counts(db_session, Acceptance, QcBatch) == [0, 0]


# ---------------------------------------------------------------- UAT-12

def test_uat_12_on_time_delivery_60_percent_and_forbidden_writes(client, auth, make_user, world, db_session, monkeypatch):
    clock = {"now": datetime(2026, 12, 12, 10, 0, tzinfo=eng.VN_TZ)}
    monkeypatch.setattr(eng, "vn_now", lambda: clock["now"])  # "today" is 12/12 in Vietnam
    accountant, viewer = make_user("a@x.vn", "accountant"), make_user("v@x.vn", "viewer")
    keeper = make_user("w@x.vn", "warehouse")
    world.standard()
    o = world.order(100, "2026-12-01")
    line = o["lines"][0]["id"]
    o = ok(client.put(f"{P}/orders/{o['id']}/schedule", headers=auth, json={
        "version": o["version"], "reason": "xưởng cam kết ngày giao", "lines": [{"line_id": line, "batches": [{"qty": 100, "due": "2026-12-10"}]}]}))
    h.receive(client, auth, o, [(line, 60)], day="2026-12-10")  # on time
    h.receive(client, auth, world.get(o["id"]), [(line, 40)], day="2026-12-11")  # one day late
    metrics, _ = h.dashboard(client, auth, date_from="2026-12-01", date_to="2026-12-31")
    assert (metrics["otd_qty"]["value"], metrics["otd_qty"]["numerator"], metrics["otd_qty"]["denominator"]) == (60, 60, 100)
    assert (metrics["otd_batch"]["value"], metrics["otd_batch"]["numerator"], metrics["otd_batch"]["denominator"]) == (0, 0, 1)
    assert metrics["otd_qty"]["date_axis"] == "Ngày hẹn giao" and metrics["no_schedule"]["value"] == 0

    # people without the right get 403 on every kind of write, and nothing is written
    [source, _] = h.sources_of(client, auth, o["id"])
    batch = h.new_batch(client, auth, [source["id"]])
    sample = ok(client.get(f"{P}/samples", headers=auth))["items"][0]
    tables = (Order, OrderRevision, Receipt, QcBatch, QcSource, DefectCase, DefectAction, SampleVersion, LineBinding)
    before = counts(db_session, *tables)
    current = world.get(o["id"])
    fake = uuid.uuid4()
    writes = [
        ("post", "/samples", {"name": "x"}),
        ("post", f"/samples/{sample['id']}/status", {"version": 1, "status": "Đang làm mẫu"}),
        ("post", f"/sample-versions/{fake}/approve", {"version": 1}),
        ("post", "/orders", {"supplier": "x", "requested_by": "y", "lines": [{"variant_id": world.sku["id"], "qty": 1}]}),
        ("post", f"/orders/{o['id']}/confirm", {"version": current["version"]}),
        ("put", f"/orders/{o['id']}/schedule", {"version": current["version"], "lines": [{"line_id": line, "batches": [{"qty": 1, "due": "2026-12-20"}]}]}),
        ("post", f"/orders/{o['id']}/close", {"version": current["version"], "reason": "chốt thử"}),
        ("post", f"/orders/{o['id']}/receipts", {"version": current["version"], "date": "2026-12-12", "lines": [{"line_id": line, "qty": 1}]}),
        ("post", "/qc-batches", {"source_ids": [source["id"]]}),
        ("put", f"/qc-batches/{batch['id']}", {"version": batch["version"], "content": {}}),
        ("post", f"/qc-batches/{batch['id']}/approve", {"version": batch["version"]}),
        ("post", f"/defect-cases/{fake}/actions", {"action": "approve_plan", "version": 1}),
        ("put", "/policy", {"target_days": 5, "lead_days": 3, "safe_days": 0, "include_lead": False, "round_to": 1, "version": 0}),
        ("put", "/qc-criteria", {"version": 0, "severities": [], "defect_codes": [{"code": "X", "name": "x"}]}),
    ]
    for method, url, payload in writes:
        for who in (accountant, viewer):
            r = getattr(client, method)(f"{P}{url}", headers=h.keyed(who), json=payload)
            assert r.status_code == 403, (method, url, r.status_code, r.text)
    # everyone in the workspace reads the reports (BUILD_PLAN §4), the viewer too; but nothing else of the module
    for url, params in (("/dashboard", {}), ("/dashboard/rows", {"metric": "otd_qty"}), ("/dashboard/export", {"metric": "otd_qty"}),
                        ("/lookups", {})):
        for who in (viewer, accountant):
            assert client.get(f"{P}{url}", headers=who, params=params).status_code == 200, (url, who)
    assert ok(client.get(f"{P}/lookups", headers=viewer))["capabilities"] == []
    assert ok(client.get(f"{P}/lookups", headers=viewer))["reports_only"] is True and ok(client.get(f"{P}/lookups", headers=accountant))["reports_only"] is False
    for url in ("/orders", "/samples", "/defect-cases", "/sources", "/forecast", "/qc-batches"):
        ok(client.get(f"{P}{url}", headers=viewer), 403)
    for method, url, payload in writes:
        if url.endswith("/receipts"):
            continue  # receiving is the warehouse's own job
        r = getattr(client, method)(f"{P}{url}", headers=h.keyed(keeper), json=payload)
        assert r.status_code == 403, (method, url, r.status_code, r.text)
    assert counts(db_session, *tables) == before and world.get(o["id"])["version"] == current["version"]
    # a capability granted to one person works at once, and only that one
    me = next(x for x in ok(client.get(f"{P}/permissions", headers=auth))["members"] if x["email"] == "a@x.vn")
    ok(client.put(f"{P}/permissions/{me['user_id']}", headers=auth, json={"version": 0, "capabilities": ["qc_record"], "reason": "kiêm nhiệm QC"}))
    ok(client.put(f"{P}/qc-batches/{batch['id']}", headers=accountant, json={"version": batch["version"], "content": {}}))
    ok(client.post(f"{P}/qc-batches/{batch['id']}/approve", headers=h.keyed(accountant), json={"version": 2}), 403)
    ok(client.put(f"{P}/permissions/{me['user_id']}", headers=keeper, json={"version": 1, "capabilities": [], "reason": "tự ý sửa"}), 403)
