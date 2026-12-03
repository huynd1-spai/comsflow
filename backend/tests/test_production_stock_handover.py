"""Stock-in when QC is approved (setting + posting), who carries out a defect action, the defect hand-over record and the
header of an incoming-goods slip. Synthetic data only; everything goes through the public API."""
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.engines import production as eng
from app.models_inventory import StockMovement
from app.models_production_quality import ActionExecutor, DefectHandover, Event, ProductionSetting
from app.services import inventory
from tests import prd_helpers as h
from tests.prd_helpers import P, ok
from tests.test_production_uat import CODE, COLOR, counts, world  # noqa: F401

M = "/api/master"
today = lambda: eng.vn_today().isoformat()  # noqa: E731


# ---------------------------------------------------------------- helpers

def warehouse(client, auth, code="KHO1", name="Kho thành phẩm", status="active"):
    return ok(client.post(f"{M}/warehouses", headers=auth, json={"code": code, "name": name, "status": status}), 201)


def partner(client, auth, code, name, type="supplier", status="active"):
    return ok(client.post(f"{M}/partners", headers=auth, json={"code": code, "name": name, "type": type, "status": status}), 201)


def stock_in(client, auth, enabled, warehouse_id, version=None, expect=200):
    if version is None:
        version = ok(client.get(f"{P}/settings", headers=auth))["stock_in"]["version"]
    return ok(client.put(f"{P}/settings/stock-in", headers=auth, json={"enabled": enabled, "warehouse_id": warehouse_id, "version": version}), expect)


def movements(db_session):
    with db_session() as s:
        return [(m.product_code, m.variation, m.warehouse_id, m.qty, m.reason, m.ref_type, m.ref_id, m.ref_key, m.note)
                for m in s.scalars(select(StockMovement).order_by(StockMovement.id))]


def level(db_session, auth, warehouse_id=None):
    with db_session() as s:
        return inventory.stock_levels(s, uuid.UUID(auth["X-Workspace-Id"]), warehouse_id).get(CODE, 0)


def two_sources(client, auth, world, a=150, b=200):
    world.standard()
    oa, ob = world.order(a, "2026-11-01"), world.order(b, "2026-11-02")
    world.receive(oa, a)
    world.receive(ob, b)
    return h.sources_of(client, auth, oa["id"])[0], h.sources_of(client, auth, ob["id"])[0]


def other_workspace(client, email="second@example.com"):
    r = client.post("/api/auth/register", json={"email": email, "password": "correct-horse-1", "full_name": "Second"})
    assert r.status_code == 201, r.text
    me = r.json()["me"]
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": me["workspaces"][0]["id"]}


# ================================================================ Task 1: setting

def test_stock_in_setting_default_validation_and_versions(client, auth, make_user, db_session):
    default = ok(client.get(f"{P}/settings", headers=auth))
    assert default == {"stock_in": {"enabled": False, "warehouse_id": None, "warehouse_name": "", "version": 0}, "can_edit": True}
    wh = warehouse(client, auth)
    stopped = warehouse(client, auth, "KHO2", "Kho ngừng", "inactive")
    foreign = warehouse(client, other_workspace(client), "KHO9", "Kho người khác")
    for body in ({"enabled": True, "warehouse_id": None}, {"enabled": True, "warehouse_id": 987654}, {"enabled": True, "warehouse_id": stopped["id"]},
                 {"enabled": True, "warehouse_id": foreign["id"]}, {"enabled": False, "warehouse_id": foreign["id"]}):
        r = ok(client.put(f"{P}/settings/stock-in", headers=auth, json={**body, "version": 0}), 422)
        assert r["detail"]["message"]  # Vietnamese message from the service
    assert ok(client.get(f"{P}/settings", headers=auth))["stock_in"]["version"] == 0
    saved = stock_in(client, auth, True, wh["id"], 0)
    assert saved == {"enabled": True, "warehouse_id": wh["id"], "warehouse_name": "Kho thành phẩm", "version": 1}
    assert ok(client.get(f"{P}/settings", headers=auth))["stock_in"] == saved
    stock_in(client, auth, False, wh["id"], 0, expect=409)  # stale version
    off = stock_in(client, auth, False, None, 1)
    assert (off["enabled"], off["warehouse_id"], off["version"]) == (False, None, 2)
    # who may change it: the "settings" capability (manager yes, warehouse and accountant no); everyone who reads, sees it
    manager, keeper, accountant = make_user("m@x.vn", "manager"), make_user("w@x.vn", "warehouse"), make_user("a@x.vn", "accountant")
    assert ok(client.get(f"{P}/settings", headers=manager))["can_edit"] is True
    for who in (keeper, accountant):
        assert ok(client.get(f"{P}/settings", headers=who))["can_edit"] is False
        ok(client.put(f"{P}/settings/stock-in", headers=who, json={"enabled": False, "warehouse_id": None, "version": 2}), 403)
    ok(client.put(f"{P}/settings/stock-in", headers=manager, json={"enabled": True, "warehouse_id": wh["id"], "version": 2}))
    # another workspace never sees it
    assert ok(client.get(f"{P}/settings", headers=other_workspace(client, "third@example.com")))["stock_in"]["version"] == 0
    with db_session() as s:
        actions = [e.action for e in s.scalars(select(Event).where(Event.entity_type == "setting"))]
        assert actions == ["update"] * 3 and s.scalar(select(func.count()).select_from(ProductionSetting)) == 1


def test_a_disabled_or_removed_warehouse_blocks_the_approval_instead_of_losing_stock(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    sa, sb = two_sources(client, auth, world)
    batch, submitted = h.prepare_batch(client, auth, [h.qc_line(sa["id"], [("accept", 150, [])])])
    ok(client.put(f"{M}/warehouses/{wh['id']}", headers=auth, json={"code": "KHO1", "name": "Kho thành phẩm", "status": "inactive"}))
    r = h.approve_batch(client, auth, batch["id"], submitted["version"], expect=409)
    assert "kho" in r["detail"]["message"].lower()
    assert movements(db_session) == [] and ok(client.get(f"{P}/qc-batches/{batch['id']}", headers=auth))["state"] == "submitted"
    ok(client.put(f"{M}/warehouses/{wh['id']}", headers=auth, json={"code": "KHO1", "name": "Kho thành phẩm", "status": "active"}))
    assert h.approve_batch(client, auth, batch["id"], submitted["version"])["stock"]["movements"] == 1


# ================================================================ Task 1: posting

def test_approve_with_the_setting_off_posts_nothing(client, auth, world, db_session):
    sa, _ = two_sources(client, auth, world)
    res = h.inspect(client, auth, [h.qc_line(sa["id"], [("accept", 150, [])])])
    assert res["stock"] == {"posted": False, "qty": 0, "warehouse_id": None, "warehouse_name": "", "movements": 0, "reason": "disabled"}
    assert movements(db_session) == []
    stored = ok(client.get(f"{P}/qc-batches/{res['id']}", headers=auth))
    assert stored["result"]["stock"] == res["stock"]
    with db_session() as s:
        approve = s.scalar(select(Event).where(Event.entity_type == "qc", Event.action == "approve"))
        assert approve.data["stock"] == res["stock"]


def test_approve_with_the_setting_on_posts_the_accepted_units_per_source(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    sa, sb = two_sources(client, auth, world)
    res = h.inspect(client, auth, [h.qc_line(sa["id"], [("accept", 150, [])]),
                                   h.qc_line(sb["id"], [("accept", 100, []), ("rework", 60, ["LOI-MAY"]), ("reject", 40, ["BAN-HONG"])])])
    assert (res["accept"], res["rework"], res["reject"]) == (250, 60, 40)
    assert res["stock"] == {"posted": True, "qty": 250, "warehouse_id": wh["id"], "warehouse_name": "Kho thành phẩm", "movements": 2, "reason": ""}
    rows = movements(db_session)
    assert [(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows] == [
        (CODE, f"{COLOR} / M", wh["id"], 150, "production_in", "production_qc", res["id"]),
        (CODE, f"{COLOR} / M", wh["id"], 100, "production_in", "production_qc", res["id"])]
    assert [r[7] for r in rows] == [f"prd-qc:{res['id']}:{sa['id']}", f"prd-qc:{res['id']}:{sb['id']}"]
    assert all(r[8].startswith(f"QC {res['code']} · nguồn ") for r in rows)
    assert level(db_session, auth) == 250 and level(db_session, auth, wh["id"]) == 250  # rework and reject never reach stock
    assert ok(client.get(f"{P}/qc-batches/{res['id']}", headers=auth))["result"]["stock"] == res["stock"]


def test_only_rework_and_reject_means_nothing_to_post(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    sa, _ = two_sources(client, auth, world)
    res = h.inspect(client, auth, [h.qc_line(sa["id"], [("rework", 100, ["LOI-MAY"]), ("reject", 50, ["BAN-HONG"])])])
    assert res["stock"] == {"posted": False, "qty": 0, "warehouse_id": wh["id"], "warehouse_name": "Kho thành phẩm", "movements": 0, "reason": ""}
    assert movements(db_session) == [] and level(db_session, auth) == 0


def test_re_qc_units_are_posted_once_on_their_own_approval(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    first = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 90, []), ("rework", 10, ["LOI-MAY"])])])
    assert (first["stock"]["qty"], level(db_session, auth)) == (90, 90)
    cid = first["cases"][0]["id"]
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="sửa đường may")
    h.case_action(client, auth, cid, "send_repair", qty=10, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=3)).isoformat())
    h.case_action(client, auth, cid, "rework_return", qty=10, document_ref="PS-1")
    assert level(db_session, auth) == 90  # coming back from repair is not stock yet
    again = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 7, []), ("rework", 3, ["LOI-MAY"])])], round="re_qc", case_id=cid)
    assert again["stock"] == {"posted": True, "qty": 7, "warehouse_id": wh["id"], "warehouse_name": "Kho thành phẩm", "movements": 1, "reason": ""}
    assert level(db_session, auth) == 97
    assert len(movements(db_session)) == 2 and {r[6] for r in movements(db_session)} == {first["id"], again["id"]}


def test_replaying_the_approval_never_posts_twice(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    sa, _ = two_sources(client, auth, world)
    batch, submitted = h.prepare_batch(client, auth, [h.qc_line(sa["id"], [("accept", 120, []), ("rework", 30, ["LOI-MAY"])])])
    first = h.approve_batch(client, auth, batch["id"], submitted["version"], k="stock-replay-key")
    replay = h.approve_batch(client, auth, batch["id"], submitted["version"], k="stock-replay-key")
    assert replay == {**first, "replayed": True} and first["replayed"] is False
    h.approve_batch(client, auth, batch["id"], submitted["version"], expect=409)  # a new key on an approved lot is refused
    assert len(movements(db_session)) == 1 and level(db_session, auth) == 120
    # the ledger key itself is idempotent too
    with db_session() as s:
        ws = uuid.UUID(auth["X-Workspace-Id"])
        before = s.scalar(select(func.count()).select_from(StockMovement))
        inventory.add_movement(s, ws, CODE, 120, "production_in", ref_key=f"prd-qc:{batch['id']}:{sa['id']}")
        s.flush()
        assert s.scalar(select(func.count()).select_from(StockMovement)) == before


def test_approved_results_stay_immutable_and_a_receipt_with_qc_cannot_be_voided(client, auth, world, db_session):
    wh = warehouse(client, auth)
    stock_in(client, auth, True, wh["id"])
    sa, _ = two_sources(client, auth, world)
    res = h.inspect(client, auth, [h.qc_line(sa["id"], [("accept", 150, [])])])
    r = ok(client.post(f"{P}/receipts/{sa['receipt_id']}/void", headers=auth, json={"reason": "nhập nhầm phiếu"}), 409)
    assert "kết quả QC" in r["detail"]["message"]
    batch = ok(client.get(f"{P}/qc-batches/{res['id']}", headers=auth))
    ok(client.put(f"{P}/qc-batches/{res['id']}", headers=auth, json={"version": batch["version"], "content": {}}), 409)
    ok(client.post(f"{P}/qc-batches/{res['id']}/discard", headers=auth, json={"version": batch["version"], "reason": "bỏ lô"}), 409)
    for statement in ("UPDATE prd_qc_batches SET result = '{}' WHERE state='approved'", "DELETE FROM prd_acceptances"):
        with db_session() as s, pytest.raises(DBAPIError):
            s.execute(text(statement))
    assert level(db_session, auth) == 150 and len(movements(db_session)) == 1


def test_two_warehouses_and_two_workspaces_stay_apart(client, auth, world, db_session):
    one, two = warehouse(client, auth, "KHO1", "Kho một"), warehouse(client, auth, "KHO2", "Kho hai")
    stranger = other_workspace(client)
    stock_in(client, auth, True, one["id"])
    sa, sb = two_sources(client, auth, world)
    h.inspect(client, auth, [h.qc_line(sa["id"], [("accept", 150, [])])])
    stock_in(client, auth, True, two["id"])  # switching the warehouse only affects later approvals
    res = h.inspect(client, auth, [h.qc_line(sb["id"], [("accept", 200, [])])])
    assert res["stock"]["warehouse_id"] == two["id"] and res["stock"]["warehouse_name"] == "Kho hai"
    assert (level(db_session, auth, one["id"]), level(db_session, auth, two["id"]), level(db_session, auth)) == (150, 200, 350)
    # the other workspace has its own (default, switched off) setting and no stock
    assert ok(client.get(f"{P}/settings", headers=stranger))["stock_in"]["enabled"] is False
    with db_session() as s:
        assert inventory.stock_levels(s, uuid.UUID(stranger["X-Workspace-Id"])) == {}


# ================================================================ Task 2: executors

def case_with_repair_plan(client, auth, world, qty=100, rework=10):
    world.standard()
    o = world.order(qty)
    world.receive(o, qty)
    [source] = h.sources_of(client, auth, o["id"])
    res = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", qty - rework, []), ("rework", rework, ["LOI-MAY"])])])
    cid = res["cases"][0]["id"]
    h.case_action(client, auth, cid, "approve_plan", plan="REPAIR", reason="sửa đường may")
    return cid


def test_executor_is_recorded_on_send_repair_and_listed_in_the_case(client, auth, world, db_session):
    cid = case_with_repair_plan(client, auth, world)
    xb = partner(client, auth, "XB", "Xưởng B sửa")
    partner(client, auth, "XOLD", "Xưởng cũ", status="inactive")
    koc = partner(client, auth, "KOC1", "Một KOC", type="koc")
    foreign = partner(client, other_workspace(client), "XF", "Xưởng nơi khác")
    due = (eng.vn_today() + timedelta(days=3)).isoformat()
    go = lambda expect, **kw: h.case_action(client, auth, cid, "send_repair", expect, qty=4, location="Xưởng B", due_date=due, **kw)  # noqa: E731
    for bad_id in (str(uuid.uuid4()), koc["id"], foreign["id"], partner(client, auth, "XO2", "Xưởng nghỉ", status="inactive")["id"]):
        assert go(422, executor_id=bad_id)["detail"]["message"]
    for action_kwargs in ({"action": "approve_plan", "plan": "REPAIR", "reason": "đổi ý"}, {"action": "assign", "assignee": "Lan"}):
        h.case_action(client, auth, cid, expect=422, executor_id=xb["id"], **action_kwargs)
    assert counts(db_session, ActionExecutor) == [0]
    go(200, executor_id=xb["id"])
    go(200)  # optional: nothing breaks when omitted
    detail = h.case(client, auth, cid)
    sent = [a for a in detail["actions"] if a["action"] == "send_repair"]
    assert [a["executor"] for a in sent] == [{"id": xb["id"], "name": "Xưởng B sửa"}, None]
    assert all(a["executor"] is None for a in detail["actions"] if a["action"] != "send_repair")
    names = [e["name"] for e in detail["executors"]]
    assert names == sorted(names) and "Xưởng B sửa" in names and "Xưởng A" in names  # active suppliers only, by name
    assert not {"Xưởng cũ", "Một KOC", "Xưởng nơi khác", "Xưởng nghỉ"} & set(names)
    assert set(detail["executors"][0]) == {"id", "name"}
    with db_session() as s:
        assert s.scalar(select(ActionExecutor.partner_name)) == "Xưởng B sửa"
        event = s.scalars(select(Event).where(Event.entity_type == "case", Event.action == "send_repair").order_by(Event.id)).first()
        assert event.data["executor"] == {"id": xb["id"], "name": "Xưởng B sửa"}
    ok(client.put(f"{M}/partners/{xb['id']}", headers=auth, json={"code": "XB", "name": "Tên mới", "type": "supplier"}))
    renamed = h.case(client, auth, cid)
    assert [a["executor"] for a in renamed["actions"] if a["action"] == "send_repair"][0]["name"] == "Xưởng B sửa"  # a snapshot
    assert "Tên mới" in [e["name"] for e in renamed["executors"]]


def test_executor_on_return_goods_and_scrap(client, auth, world):
    world.standard()
    o = world.order(100)
    world.receive(o, 100)
    [source] = h.sources_of(client, auth, o["id"])
    res = h.inspect(client, auth, [h.qc_line(source["id"], [("accept", 80, []), ("reject", 12, ["BAN-HONG"]), ("reject", 8, ["LOI-IN"])])])
    back, scrap = (c["id"] for c in res["cases"])
    xb = partner(client, auth, "XB", "Xưởng B")
    h.case_action(client, auth, back, "approve_plan", plan="RETURN", reason="trả xưởng")
    h.case_action(client, auth, back, "return_goods", qty=12, document_ref="BB-1", executor_id=xb["id"])
    h.case_action(client, auth, scrap, "approve_plan", plan="SCRAP", reason="không dùng được")
    evidence = h.case_file(client, auth, scrap)
    h.case_action(client, auth, scrap, "scrap", qty=8, reason="hỏng vải", file_ids=[evidence], executor_id=xb["id"])
    assert h.case(client, auth, back)["actions"][-1]["executor"] == {"id": xb["id"], "name": "Xưởng B"}
    assert h.case(client, auth, scrap)["actions"][-1]["executor"] == {"id": xb["id"], "name": "Xưởng B"}


# ================================================================ Task 3: hand-over record

def cases_of_two_workshops(client, auth, world):
    world.standard()
    oa, ob = world.order(100, "2026-11-01", "Xưởng A"), world.order(50, "2026-11-02", "Xưởng B")
    world.receive(oa, 100)
    world.receive(ob, 50)
    sa, sb = h.sources_of(client, auth, oa["id"])[0], h.sources_of(client, auth, ob["id"])[0]
    ra = h.inspect(client, auth, [h.qc_line(sa["id"], [("accept", 85, []), ("rework", 10, ["LOI-MAY"]), ("reject", 5, ["BAN-HONG", "LOI-IN"])])])
    rb = h.inspect(client, auth, [h.qc_line(sb["id"], [("accept", 45, []), ("rework", 5, ["LOI-MAY"])])])
    rework, reject = ra["cases"]
    return {"rework": rework["id"], "reject": reject["id"], "other": rb["cases"][0]["id"], "oa": oa, "sa": sa}


def handover(client, headers, supplier, lines, expect=201, **over):
    body = {"supplier": supplier, "handed_date": today(), "handed_by": "Thủ kho Lan", "received_by": "Anh Hùng", "note": "Giao hàng lỗi",
            "lines": [{"case_id": c, "qty": q} for c, q in lines], **over}
    return ok(client.post(f"{P}/defect-handovers", headers=headers, json=body), expect)


def test_handover_candidates_list_only_open_cases_of_that_supplier_with_units_here(client, auth, world):
    c = cases_of_two_workshops(client, auth, world)
    items = ok(client.get(f"{P}/defect-cases/handover-candidates", headers=auth, params={"supplier": "Xưởng A"}))["items"]
    assert [(x["case_id"], x["available"], x["sku"], x["color"], x["size"], x["status"]) for x in items] == sorted(
        [(c["rework"], 10, CODE, COLOR, "M", "OPEN"), (c["reject"], 5, CODE, COLOR, "M", "OPEN")], key=lambda t: next(i["case_code"] for i in items if i["case_id"] == t[0]))
    by = {x["case_id"]: x for x in items}
    assert by[c["reject"]]["reasons"] == "Bẩn / hỏng, Lỗi in" and by[c["reject"]]["severity"] == by[c["rework"]]["severity"]
    assert set(items[0]) == {"case_id", "case_code", "sku", "color", "size", "available", "reasons", "severity", "order_code",
                             "receipt_number", "status"} and items[0]["order_code"] == c["oa"]["code"] and items[0]["receipt_number"]
    assert [x["case_id"] for x in ok(client.get(f"{P}/defect-cases/handover-candidates", headers=auth, params={"supplier": "Xưởng B"}))["items"]] == [c["other"]]
    assert ok(client.get(f"{P}/defect-cases/handover-candidates", headers=auth, params={"supplier": "Không có"}))["items"] == []
    # units sent to the workshop or already returned are no longer "here"
    h.case_action(client, auth, c["rework"], "approve_plan", plan="REPAIR", reason="sửa tại xưởng")
    h.case_action(client, auth, c["rework"], "send_repair", qty=10, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=2)).isoformat())
    h.case_action(client, auth, c["reject"], "approve_plan", plan="RETURN", reason="trả xưởng")
    h.case_action(client, auth, c["reject"], "return_goods", qty=5, document_ref="PT-1")
    assert ok(client.get(f"{P}/defect-cases/handover-candidates", headers=auth, params={"supplier": "Xưởng A"}))["items"] == []


def test_create_handover_validation(client, auth, world, db_session):
    c = cases_of_two_workshops(client, auth, world)
    wrong = lambda detail, *a, **kw: any(detail in e for e in handover(client, auth, *a, expect=422, **kw)["detail"]["errors"])  # noqa: E731
    assert wrong("thuộc xưởng", "Xưởng A", [(c["other"], 1)])  # a case of another workshop
    assert wrong("thuộc xưởng", "Xưởng B", [(c["rework"], 1)])
    assert wrong("chỉ còn 10", "Xưởng A", [(c["rework"], 11)])  # more than is still with us
    assert wrong("từ 1 trở lên", "Xưởng A", [(c["rework"], 0)])
    assert wrong("không tìm thấy case", "Xưởng A", [(str(uuid.uuid4()), 1)])
    assert wrong("một lần", "Xưởng A", [(c["rework"], 1), (c["rework"], 2)])
    assert wrong("tương lai", "Xưởng A", [(c["rework"], 1)], handed_date=(eng.vn_today() + timedelta(days=1)).isoformat())
    assert wrong("1 đến", "Xưởng A", [])
    assert wrong("xưởng nhận", "", [(c["rework"], 1)])
    assert wrong("tối đa 1.000", "Xưởng A", [(c["rework"], 1)], note="x" * 1001)
    ok(client.post(f"{P}/defect-handovers", headers=auth, json={"supplier": "Xưởng A", "handed_date": "không phải ngày", "lines": []}), 422)
    # a case of another workspace is "not found" (the case of workspace 1 cannot be listed from workspace 2)
    stranger = other_workspace(client)
    assert any("không tìm thấy case" in e for e in handover(client, stranger, "Xưởng A", [(c["rework"], 1)], expect=422)["detail"]["errors"])
    assert counts(db_session, DefectHandover) == [0]
    assert ok(client.get(f"{P}/defect-handovers", headers=auth)) == {"items": []}


def test_create_read_and_list_a_handover_record(client, auth, world, db_session, monkeypatch):
    c = cases_of_two_workshops(client, auth, world)
    made = handover(client, auth, "Xưởng A", [(c["rework"], 4), (c["reject"], 5)])
    assert made["code"] == f"BB-{eng.vn_today():%Y%m%d}-01" and made["total_qty"] == 9
    assert (made["supplier"], made["handed_date"], made["handed_by"], made["received_by"], made["note"]) == (
        "Xưởng A", today(), "Thủ kho Lan", "Anh Hùng", "Giao hàng lỗi")
    assert made["created_by_name"] == "Owner" and made["created_at"]
    assert [(x["qty"], x["sku"], x["color"], x["size"], x["reasons"], x["order_code"]) for x in made["lines"]] == [
        (4, CODE, COLOR, "M", "Lỗi may", c["oa"]["code"]), (5, CODE, COLOR, "M", "Bẩn / hỏng, Lỗi in", c["oa"]["code"])]
    assert all(x["receipt_number"] and x["standard"] and x["case_code"].startswith("DEF-") for x in made["lines"])
    assert set(made["lines"][0]) == {"case_id", "case_code", "sku", "color", "size", "qty", "reasons", "severity", "order_code",
                                     "receipt_number", "standard"}
    assert ok(client.get(f"{P}/defect-handovers/{made['id']}", headers=auth)) == made
    # it documents only: no case quantity moved and the same units can still be returned afterwards
    assert h.case(client, auth, c["rework"])["held"] == 10 and h.case(client, auth, c["reject"])["rejected_pending"] == 5
    second = handover(client, auth, "Xưởng B", [(c["other"], 5)], received_by="")
    assert second["code"].endswith("-02")
    later = datetime.now(eng.VN_TZ) + timedelta(days=1)
    monkeypatch.setattr(eng, "vn_now", lambda: later)  # the next Vietnam day starts a new sequence
    third = handover(client, auth, "Xưởng A", [(c["rework"], 1)], handed_date=later.date().isoformat())
    assert third["code"] == f"BB-{later:%Y%m%d}-01"
    monkeypatch.undo()
    # the snapshot does not follow later changes of the case
    h.case_action(client, auth, c["rework"], "approve_plan", plan="REPAIR", reason="sửa tại xưởng")
    h.case_action(client, auth, c["rework"], "send_repair", qty=10, location="Xưởng A", due_date=(eng.vn_today() + timedelta(days=2)).isoformat())
    assert ok(client.get(f"{P}/defect-handovers/{made['id']}", headers=auth)) == made
    # list: newest first, counts, filters
    listing = ok(client.get(f"{P}/defect-handovers", headers=auth))["items"]
    assert [x["code"] for x in listing] == [third["code"], second["code"], made["code"]]
    row = listing[2]
    assert row == {"id": made["id"], "code": made["code"], "supplier": "Xưởng A", "handed_date": today(), "handed_by": "Thủ kho Lan",
                   "received_by": "Anh Hùng", "lines": 2, "qty": 9, "created_at": made["created_at"], "created_by_name": "Owner"}
    find = lambda **q: [x["code"] for x in ok(client.get(f"{P}/defect-handovers", headers=auth, params=q))["items"]]  # noqa: E731
    assert find(supplier="Xưởng B") == [second["code"]] and find(supplier="xưởng a") == [third["code"], made["code"]]
    assert find(date_from=later.date().isoformat()) == [third["code"]] and find(date_to=today()) == [second["code"], made["code"]]
    assert find(q="bb-") == [third["code"], second["code"], made["code"]] and find(q=made["code"]) == [made["code"]]
    assert find(q="xuong b") == [second["code"]] and find(q=made["lines"][0]["case_code"]) == [third["code"], made["code"]]
    assert find(q="khong co") == []
    ok(client.get(f"{P}/defect-handovers", headers=auth, params={"date_from": "2026-12-31", "date_to": "2026-01-01"}), 422)
    ok(client.get(f"{P}/defect-handovers/{uuid.uuid4()}", headers=auth), 404)
    with db_session() as s:
        assert [e.action for e in s.scalars(select(Event).where(Event.entity_type == "handover"))] == ["create"] * 3
        for statement in ("UPDATE prd_defect_handovers SET received_by = 'x'", "UPDATE prd_defect_handover_lines SET qty = 99",
                          "DELETE FROM prd_defect_handover_lines"):
            with pytest.raises(DBAPIError):
                with s.begin_nested():
                    s.execute(text(statement))


def test_handover_is_private_to_the_workspace_and_needs_the_defect_handle_capability(client, auth, make_user, world):
    c = cases_of_two_workshops(client, auth, world)
    made = handover(client, auth, "Xưởng A", [(c["rework"], 3)])
    stranger, viewer = other_workspace(client), make_user("v@x.vn", "viewer")
    accountant, keeper = make_user("a@x.vn", "accountant"), make_user("w@x.vn", "warehouse")
    ok(client.get(f"{P}/defect-handovers/{made['id']}", headers=stranger), 404)
    assert ok(client.get(f"{P}/defect-handovers", headers=stranger)) == {"items": []}
    assert ok(client.get(f"{P}/defect-cases/handover-candidates", headers=stranger, params={"supplier": "Xưởng A"})) == {"items": []}
    body = {"supplier": "Xưởng A", "handed_date": today(), "lines": [{"case_id": c["rework"], "qty": 1}]}
    for who in (viewer, accountant):
        ok(client.post(f"{P}/defect-handovers", headers=who, json=body), 403)
    ok(client.get(f"{P}/defect-handovers", headers=viewer), 403)
    assert [x["code"] for x in ok(client.get(f"{P}/defect-handovers", headers=accountant))["items"]] == [made["code"]]  # may read, not write
    assert handover(client, keeper, "Xưởng A", [(c["rework"], 1)])["created_by_name"] == "w@x.vn"  # warehouse handles defects
    me = next(x for x in ok(client.get(f"{P}/permissions", headers=auth))["members"] if x["email"] == "a@x.vn")
    ok(client.put(f"{P}/permissions/{me['user_id']}", headers=auth, json={"version": 0, "capabilities": ["defect_handle"], "reason": "kiêm kho"}))
    handover(client, accountant, "Xưởng A", [(c["rework"], 1)])


# ================================================================ Task 4: header of the incoming slip

HEADER = {"slip_no": "12", "inspectors": ["Ngọc", "Oanh"], "checked_at": "2026-11-30T08:30"}


def slip_form(world, qty=40, **over):
    return world.form([world.row(qty)], **over)


def test_header_fields_are_optional_and_validated(client, auth, world):
    world.standard()
    world.order(100)
    d = world.draft()
    assert {k: d["form"][k] for k in HEADER} == {"slip_no": "", "inspectors": [], "checked_at": None}  # defaults on a new slip
    old = ok(client.put(f"{P}/incoming/{d['id']}", headers=auth, json={"version": d["version"], "form": slip_form(world)}))  # old client
    assert old["version"] == 2

    def put(**fields):
        version = ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["version"]
        return client.put(f"{P}/incoming/{d['id']}", headers=auth, json={"version": version, "form": slip_form(world, **fields)})

    for bad_fields in ({"slip_no": "x" * 61}, {"inspectors": [""]}, {"inspectors": ["  "]}, {"inspectors": ["Ngọc", "ngọc"]},
                       {"inspectors": ["a"] * 11}, {"inspectors": ["a" * 81]}, {"checked_at": "hôm qua"}, {"checked_at": "2026-11-30"},
                       {"checked_at": "30/11/2026 08:30"}, {"checked_at": "2999-01-01T08:30"},
                       {"checked_at": (datetime.now(eng.VN_TZ) + timedelta(hours=2)).isoformat()}):
        assert put(**bad_fields).status_code == 422, bad_fields
    ok(client.put(f"{P}/incoming/{d['id']}", headers=auth, json={"version": 2, "form": {**slip_form(world), "surprise": 1}}), 422)  # strict
    assert put(checked_at=None, inspectors=[" Ngọc ", "Oanh"], slip_no="  12 ").status_code == 200
    got = ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["form"]
    assert (got["slip_no"], got["inspectors"], got["checked_at"]) == ("12", ["Ngọc", "Oanh"], None)
    # a plain local time is read as Vietnam time; an offset is converted to it; the answer is always in Vietnam time
    saved = {}
    for value in ("2026-11-30T08:30", "2026-11-30T01:30:00Z", "2026-11-30T08:30:00+07:00"):
        assert put(checked_at=value).status_code == 200
        saved[value] = ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["form"]["checked_at"]
    assert set(saved.values()) == {"2026-11-30T08:30:00+07:00"}


def test_header_is_copied_to_the_receipt_notes_on_confirm(client, auth, world, db_session):
    world.standard()
    world.order(30, "2026-11-01"), world.order(120, "2026-11-02")
    d = world.draft()
    f = slip_form(world, 50, note="Hàng về buổi sáng", **HEADER)
    plan = world.allocate(d, f)
    res = world.confirm(d, f, plan)
    line = "Phiếu giấy số 12 · Người kiểm: Ngọc, Oanh · Kiểm lúc 30/11/2026 08:30"
    notes = {r["number"]: r["note"] for r in ok(client.get(f"{P}/receipts", headers=auth))}
    assert len(notes) == 2 and set(notes) == {x["number"] for x in res["receipts"]}
    for note in notes.values():
        assert note == f"Phiếu hàng về {d['id'][:8]}. Hàng về buổi sáng\n{line}"
    assert ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["form"]["inspectors"] == ["Ngọc", "Oanh"]
    # only the parts that were given; no note: just the line after the slip reference
    d2 = world.draft()
    f2 = slip_form(world, 5, inspectors=["Lan"])
    world.confirm(d2, f2, world.allocate(d2, f2))
    [r2] = [r for r in ok(client.get(f"{P}/receipts", headers=auth)) if r["draft_id"] == d2["id"]]
    assert r2["note"] == f"Phiếu hàng về {d2['id'][:8]}.\nNgười kiểm: Lan"
    # an old payload without any header keeps the old note exactly
    d3 = world.draft()
    f3 = slip_form(world, 5)
    plan3 = world.allocate(d3, f3)
    world.confirm(d3, f3, plan3)
    [r3] = [r for r in ok(client.get(f"{P}/receipts", headers=auth)) if r["draft_id"] == d3["id"]]
    assert r3["note"] == f"Phiếu hàng về {d3['id'][:8]}. "
    # the user's note keeps its place first, even when it is long: the header line is never cut off
    d4 = world.draft()
    f4 = slip_form(world, 1, note="n" * 990, **HEADER)
    world.confirm(d4, f4, world.allocate(d4, f4))
    [r4] = [r for r in ok(client.get(f"{P}/receipts", headers=auth)) if r["draft_id"] == d4["id"]]
    assert len(r4["note"]) <= 1000 and r4["note"].endswith(line) and r4["note"].startswith("Phiếu hàng về")


def test_changing_only_the_header_after_a_preview_does_not_need_a_new_preview(client, auth, world):
    world.standard()
    world.order(100)
    d = world.draft()
    f = slip_form(world, 40)
    plan = world.allocate(d, f)
    changed = {**f, **HEADER}
    assert world.confirm(d, changed, plan)["received"] == 40  # the header does not affect the FIFO allocation
    # ... while changing anything that does (or the note, as before) still demands a new preview
    d2 = world.draft()
    plan2 = world.allocate(d2, f)
    world.confirm(d2, {**f, "note": "đổi ghi chú"}, plan2, status=409)
    world.confirm(d2, slip_form(world, 41), plan2, status=409)
    # saving the draft after the preview bumps its version, which (as before) invalidates the preview
    ok(client.put(f"{P}/incoming/{d2['id']}", headers=auth, json={"version": d2["version"], "form": {**f, **HEADER}}))
    world.confirm({**d2, "version": d2["version"] + 1}, {**f, **HEADER}, plan2, status=409)


def test_json_slips_get_default_header_fields(client, auth, world):
    world.standard()
    d = world.draft()
    form = slip_form(world)
    assert "slip_no" not in form
    ok(client.put(f"{P}/incoming/{d['id']}", headers=auth, json={"version": d["version"], "form": form}))
    saved = ok(client.get(f"{P}/incoming/{d['id']}", headers=auth))["form"]
    assert (saved["slip_no"], saved["inspectors"], saved["checked_at"]) == ("", [], None)


# ---------------------------------------------------------------- test data for the QC screen

def test_qc_demo_adds_goods_with_and_without_a_standard(client, auth):
    first = ok(client.post(f"{P}/qc-demo", headers=auth), 201)
    again = ok(client.post(f"{P}/qc-demo", headers=auth), 201)
    assert first["with_standard"]["product"] != first["without_standard"]["product"]
    items = ok(client.get(f"{P}/sources", headers=auth, params={"state": "all"}))["items"]
    mine = {s["sku"]: s for s in items if s["sku"] in (first["with_standard"]["product"], first["without_standard"]["product"])}
    ready, parked = mine[first["with_standard"]["product"]], mine[first["without_standard"]["product"]]
    assert ready["state"] == "pending" and ready["standard"]
    assert parked["state"] == "blocked" and not parked["standard"]
    assert again["with_standard"]["product"]


def test_qc_demo_needs_the_settings_capability(client, auth, make_user):
    other = make_user("viewer-qcdemo@example.com", "viewer")
    ok(client.post(f"{P}/qc-demo", headers=other), 403)
