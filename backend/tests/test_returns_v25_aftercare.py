"""Xử lý hậu mãi (phiếu hoàn tiền): V25 rules through the real API on PostgreSQL. People, phones and bank values are fictional."""
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.models_returns import ReturnCase
from app.models_returns_v25 import AftersalesConfig, AftersalesHistory, AftersalesTicket
from app.services import returns_v25_aftercare as svc

A = "/api/returns/v25/aftercare"
VN = timezone(timedelta(hours=7))


@pytest.fixture()
def world(client, auth):
    """Two categories and two reasons made through the API (a manager's job)."""
    ids = {}
    for kind, name in (("category", "Yêu cầu hoàn tiền"), ("category", "Hoàn tiền do đánh giá 1 sao"), ("reason", "Lỗi sản phẩm"), ("reason", "Thiếu hàng")):
        r = client.post(f"{A}/config/items", headers=auth, json={"kind": kind, "name": name})
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
    return ids


def body(world, **kw):
    base = {"request_key": str(uuid.uuid4()), "order_id": "000123456789012345678", "customer_name": "Khách thử", "customer_phone": "0900000000",
            "product_code": "SKU-001", "product_name": "Áo thử", "quantity": 1, "refund_amount": 50000, "category_id": world["Yêu cầu hoàn tiền"],
            "reason_id": world["Lỗi sản phẩm"], "status": "Mới tiếp nhận", "bank_name": "Ngân hàng thử", "bank_account": "001234567890",
            "account_holder": "KHACH THU", "assigned_to_name": "CSKH", "notes": "Ghi chú"}
    return {**base, **kw}


def create(client, h, world, **kw):
    r = client.post(f"{A}/tickets", headers=h, json=body(world, **kw))
    assert r.status_code == 201, r.text
    return r.json()["ticket"]


def put(client, h, t, world, **kw):
    payload = {k: v for k, v in body(world).items() if k != "request_key"}
    payload.update({"revision": t["revision"], **kw})
    return client.put(f"{A}/tickets/{t['id']}", headers=h, json=payload)


def when(iso):
    return datetime.fromisoformat(iso)  # same instant may print as +00:00 (fresh) or +07:00 (reloaded)


def message(r):
    return r.json()["detail"]["message"]


# ============================================================ create

def test_create_sets_code_actor_time_history_and_keeps_text_ids(client, auth, db_session, world):
    t = create(client, auth, world)
    assert re.fullmatch(r"HM-\d{8}-[0-9A-F]{16}", t["ticket_id"])
    assert t["ticket_id"][3:11] == datetime.now(VN).strftime("%Y%m%d")
    assert t["revision"] == 1 and t["status"] == "Mới tiếp nhận" and t["created_by_name"] == "Owner"
    assert t["order_id"] == "000123456789012345678" and t["bank_account"] == "001234567890"  # full account in the opened ticket
    assert t["category_name"] == "Yêu cầu hoàn tiền" and t["reason_name"] == "Lỗi sản phẩm" and t["completed_at"] is None
    with db_session() as s:
        events = s.scalars(select(AftersalesHistory)).all()
        assert [(e.action, e.state, e.performed_by_name, e.before) for e in events] == [("created", "completed", "Owner", {})]
        assert events[0].after["Bank_Account"] == "001234567890" and events[0].after["Refund_Amount"] == 50000


def test_create_is_idempotent_by_request_key(client, auth, db_session, world):
    first = create(client, auth, world, request_key="11111111-1111-4111-8111-111111111111")
    r = client.post(f"{A}/tickets", headers=auth, json=body(world, request_key="11111111-1111-4111-8111-111111111111", refund_amount=90000))
    assert r.status_code == 200 and r.json()["already_created"] is True
    assert r.json()["ticket"]["id"] == first["id"] and r.json()["ticket"]["refund_amount"] == 50000
    with db_session() as s:
        assert s.scalar(select(func.count()).select_from(AftersalesTicket)) == 1
        assert s.scalar(select(func.count()).select_from(AftersalesHistory)) == 1


def test_request_key_must_look_like_a_uuid(client, auth, world):
    for key in (None, "", "abc", "x" * 36):
        r = client.post(f"{A}/tickets", headers=auth, json=body(world, request_key=key))
        assert r.status_code == 422 and "Phiên tạo phiếu" in message(r)


# ============================================================ validation

@pytest.mark.parametrize("field,value", [("refund_amount", 0), ("refund_amount", -1), ("refund_amount", 1.5), ("refund_amount", "50000"),
                                         ("refund_amount", 10 ** 13), ("refund_amount", None), ("refund_amount", True),
                                         ("quantity", 0), ("quantity", 10001), ("quantity", 1.5), ("quantity", "2")])
def test_amount_and_quantity_must_be_whole_numbers_in_range(client, auth, world, field, value):
    r = client.post(f"{A}/tickets", headers=auth, json=body(world, **{field: value}))
    assert r.status_code == 422, (field, value)


def test_required_fields_and_text_identifiers(client, auth, world):
    def bad(msg, **kw):
        r = client.post(f"{A}/tickets", headers=auth, json=body(world, **kw))
        assert r.status_code == 422 and msg in message(r), r.text

    bad("Nhập tên hoặc tài khoản khách hàng", customer_name="  ")
    bad("Nhập mã hoặc tên sản phẩm", product_code="", product_name="")
    bad("Chọn phân loại", category_id="")
    bad("Chọn lý do", reason_id=None)
    bad("đã ngừng dùng hoặc bị xóa", category_id=str(uuid.uuid4()))
    bad("Trạng thái hậu mãi không hợp lệ", status="Xong")
    bad("dạng chữ", bank_account=1234567890)                 # a number would lose the leading zero
    bad("không đổi thành số", order_id=123456789012345678)
    bad("không đổi thành số", product_code=5)
    bad("ký tự không hợp lệ", notes="a\x01b")
    bad("vượt 100 ký tự", order_id="1" * 101)
    bad("4–34 chữ số", bank_account="1.2345E+12")
    bad("4–34 chữ số", bank_account="123")


def test_bank_account_is_normalised_and_iban_is_accepted(client, auth, world):
    assert create(client, auth, world, bank_account="00 1234 567890")["bank_account"] == "001234567890"
    assert create(client, auth, world, bank_account="de89 3704 0044 0532 0130 00")["bank_account"] == "DE89370400440532013000"
    assert create(client, auth, world, bank_account="", bank_name="", account_holder="")["bank_account"] in ("", None)  # bank details may come later


# ============================================================ status rules

def test_paid_needs_bank_details_and_completed_at_keeps_the_first_completion(client, auth, db_session, world):
    for missing in ("bank_name", "bank_account", "account_holder"):
        r = client.post(f"{A}/tickets", headers=auth, json=body(world, status="Đã hoàn tiền", **{missing: ""}))
        assert r.status_code == 422 and "Điền ngân hàng" in message(r)
    t = create(client, auth, world, status="Đã hoàn tiền")
    assert t["completed_at"]
    again = put(client, auth, t, world, status="Đã hoàn tiền", notes="Sửa ghi chú").json()["ticket"]
    assert when(again["completed_at"]) == when(t["completed_at"]) and again["revision"] == 2 and again["notes"] == "Sửa ghi chú"
    cancelled = put(client, auth, again, world, status="Đã hủy").json()["ticket"]
    assert cancelled["completed_at"] is None                                       # leaving "paid" clears it ...
    repaid = put(client, auth, cancelled, world, status="Đã hoàn tiền").json()["ticket"]
    assert repaid["completed_at"] and when(repaid["completed_at"]) > when(t["completed_at"])  # ... and a new completion gets its own time
    with db_session() as s:
        hist = s.scalars(select(AftersalesHistory).order_by(AftersalesHistory.id)).all()
        assert [e.action for e in hist] == ["created", "updated", "updated", "updated"]
        assert hist[1].before["Notes"] == "Ghi chú" and hist[1].after["Notes"] == "Sửa ghi chú"


def test_every_status_can_be_set_and_the_list_filters_by_it(client, auth, world):
    for s in svc.STATUSES:
        create(client, auth, world, status=s)
    r = client.get(f"{A}/data", headers=auth).json()
    assert r["total"] == 5
    assert r["kpis"] == {"total": 5, "open": 3, "paid": 1, "cancelled": 1, "open_amount": 150000, "paid_amount": 50000}
    assert client.get(f"{A}/data", headers=auth, params={"status": "__open"}).json()["total"] == 3
    assert client.get(f"{A}/data", headers=auth, params={"status": "Đã hủy"}).json()["total"] == 1
    assert client.get(f"{A}/data", headers=auth, params={"status": "bậy"}).status_code == 422


# ============================================================ concurrency

def test_stale_revision_is_rejected_without_writing_anything(client, auth, db_session, world):
    t = create(client, auth, world)
    ok = put(client, auth, t, world, refund_amount=60000)
    assert ok.status_code == 200 and ok.json()["ticket"]["revision"] == 2
    stale = put(client, auth, t, world, refund_amount=70000)              # still carries revision 1
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT"
    assert client.put(f"{A}/tickets/{t['id']}", headers=auth, json={**body(world), "revision": None}).status_code == 409
    with db_session() as s:
        row = s.scalar(select(AftersalesTicket))
        assert row.refund_amount == 60000 and row.revision == 2
        assert s.scalar(select(func.count()).select_from(AftersalesHistory)) == 2
    assert client.put(f"{A}/tickets/{uuid.uuid4()}", headers=auth, json={**body(world), "revision": 1}).status_code == 404


# ============================================================ configuration

def test_config_names_are_unique_per_kind_and_validated(client, auth, world):
    post = lambda **kw: client.post(f"{A}/config/items", headers=auth, json=kw)  # noqa: E731
    assert post(kind="category", name="  YÊU CẦU  hoàn tiền ").status_code == 409
    assert post(kind="reason", name="Yêu cầu hoàn tiền").status_code == 201       # another kind may reuse the name
    assert post(kind="status", name="X").status_code == 422
    assert post(kind="reason", name="").status_code == 422
    assert post(kind="reason", name="X", sort_order=-1).status_code == 422
    items = client.get(f"{A}/config", headers=auth).json()["items"]
    assert [i["sort_order"] for i in items if i["kind"] == "category"] == [10, 20]


def test_used_option_is_retired_not_deleted_and_old_tickets_keep_working(client, auth, db_session, world):
    t = create(client, auth, world)
    rid = world["Lỗi sản phẩm"]
    items = {i["id"]: i for i in client.get(f"{A}/config", headers=auth).json()["items"]}
    assert items[rid]["used"] == 1 and items[world["Thiếu hàng"]]["used"] == 0
    r = client.delete(f"{A}/config/items/{rid}", headers=auth, params={"revision": items[rid]["revision"]})
    assert r.status_code == 200 and r.json()["archived"] is True and r.json()["item"]["active"] is False
    # new tickets cannot pick it ...
    new = client.post(f"{A}/tickets", headers=auth, json=body(world))
    assert new.status_code == 422 and "ngừng dùng" in message(new)
    # ... the old one still edits, still filters, still shows its label
    assert put(client, auth, t, world, notes="Vẫn sửa được").status_code == 200
    assert client.get(f"{A}/data", headers=auth, params={"reason": rid}).json()["total"] == 1
    filt = client.get(f"{A}/data", headers=auth).json()["filters"]
    assert {"id": rid, "name": "Lỗi sản phẩm", "active": False} in filt["reasons"]
    # restore re-enables it
    cur = client.get(f"{A}/config", headers=auth).json()["items"]
    row = next(i for i in cur if i["id"] == rid)
    r = client.put(f"{A}/config/items/{rid}", headers=auth, json={"revision": row["revision"], "restore": True})
    assert r.status_code == 200 and r.json()["active"] is True and r.json()["revision"] == row["revision"] + 1
    assert client.post(f"{A}/tickets", headers=auth, json=body(world)).status_code == 201


def test_unused_option_is_deleted_and_rename_keeps_ids_and_snapshots(client, auth, db_session, world):
    t = create(client, auth, world)
    unused = world["Thiếu hàng"]
    row = next(i for i in client.get(f"{A}/config", headers=auth).json()["items"] if i["id"] == unused)
    r = client.delete(f"{A}/config/items/{unused}", headers=auth, params={"revision": row["revision"]})
    assert r.json() == {"deleted": True, "id": unused}
    with db_session() as s:
        assert s.scalar(select(func.count()).select_from(AftersalesConfig).where(AftersalesConfig.config_id == unused)) == 0
    rid = world["Lỗi sản phẩm"]
    used = next(i for i in client.get(f"{A}/config", headers=auth).json()["items"] if i["id"] == rid)
    ren = client.put(f"{A}/config/items/{rid}", headers=auth, json={"revision": used["revision"], "name": "Lỗi đường may"})
    assert ren.status_code == 200 and ren.json()["id"] == rid
    assert client.get(f"{A}/tickets/{t['id']}", headers=auth).json()["reason_name"] == "Lỗi đường may"   # label follows the rename
    with db_session() as s:
        assert s.scalar(select(AftersalesTicket)).reason_name == "Lỗi sản phẩm"                         # the stored snapshot does not
    stale = client.put(f"{A}/config/items/{rid}", headers=auth, json={"revision": used["revision"], "name": "Khác"})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT"
    assert client.delete(f"{A}/config/items/{unused}", headers=auth, params={"revision": 1}).status_code == 404


def test_only_managers_edit_the_configuration(client, auth, make_user, world):
    for email, role in (("wh@example.com", "warehouse"), ("acc@example.com", "accountant")):
        h = make_user(email, role)
        assert client.get(f"{A}/config", headers=h).status_code == 200
        assert client.post(f"{A}/config/items", headers=h, json={"kind": "reason", "name": "Mới"}).status_code == 403
        assert client.put(f"{A}/config/items/{world['Thiếu hàng']}", headers=h, json={"revision": 1, "name": "Mới"}).status_code == 403
        assert client.delete(f"{A}/config/items/{world['Thiếu hàng']}", headers=h, params={"revision": 1}).status_code == 403
    mgr = make_user("mgr@example.com", "manager")
    assert client.post(f"{A}/config/items", headers=mgr, json={"kind": "reason", "name": "Mới"}).status_code == 201


# ============================================================ list, filters, KPIs

def test_filters_combine_and_the_end_day_is_included_in_vietnam_time(client, auth, db_session, world):
    a = create(client, auth, world)
    b = create(client, auth, world, order_id="OTHER", status="Đã hoàn tiền", refund_amount=100000, category_id=world["Hoàn tiền do đánh giá 1 sao"],
               bank_name="Other bank", product_code="SKU-002", assigned_to_name="Khác")
    c = create(client, auth, world, order_id="LATE")
    with db_session() as s:   # 2026-11-16 17:00Z = 17/11 00:00 VN (first instant); 17/11 16:59:59Z = last second of 17/11 VN; 17:00Z = 18/11 VN
        for tid, stamp in ((a["id"], datetime(2026, 11, 16, 17, 0, tzinfo=timezone.utc)), (b["id"], datetime(2026, 11, 17, 16, 59, 59, 999000, tzinfo=timezone.utc)),
                           (c["id"], datetime(2026, 11, 17, 17, 0, tzinfo=timezone.utc))):
            s.get(AftersalesTicket, uuid.UUID(tid)).v25_created_at = stamp
        s.commit()
    q = lambda **p: client.get(f"{A}/data", headers=auth, params=p).json()  # noqa: E731
    assert q(date_from="2026-11-17", date_to="2026-11-17")["total"] == 2
    assert q(date_from="2026-11-18", date_to="2026-11-18")["total"] == 1
    assert q(date_from="2026-11-17")["total"] == 3 and q(date_to="2026-11-16")["total"] == 0
    assert client.get(f"{A}/data", headers=auth, params={"date_from": "2026-11-18", "date_to": "2026-11-17"}).status_code == 422
    assert client.get(f"{A}/data", headers=auth, params={"date_from": "17/11/2026"}).status_code == 422
    r = q(date_from="2026-11-17", date_to="2026-11-17", category=world["Yêu cầu hoàn tiền"], reason=world["Lỗi sản phẩm"], product="SKU-001",
          bank="Ngân hàng thử", assigned="CSKH", status="__open", min_amount=40000, max_amount=60000, search="001234")
    assert [i["id"] for i in r["items"]] == [a["id"]]
    assert client.get(f"{A}/data", headers=auth, params={"min_amount": 100000, "max_amount": 1}).status_code == 422
    # KPI cards ignore the status filter but follow the others; the list follows all of them
    r = q(status="Đã hoàn tiền")
    assert r["total"] == 1 and r["kpis"]["total"] == 3 and r["kpis"]["paid_amount"] == 100000 and r["kpis"]["open_amount"] == 100000
    f = q()["filters"]
    assert f["products"] == ["SKU-001", "SKU-002"] and f["banks"] == ["Ngân hàng thử", "Other bank"] and f["assignees"] == ["CSKH", "Khác"]
    assert [i["id"] for i in q()["items"]] == [c["id"], b["id"], a["id"]]   # newest first


def test_search_matches_code_order_customer_product_bank_account_and_option_names_and_paginates(client, auth, world):
    t = create(client, auth, world, customer_name="Nguyễn Văn An", order_id="ORD-77", product_name="Quần dài")
    for i in range(24):
        create(client, auth, world, order_id=f"BULK-{i}", customer_name="Khách khác")
    s = lambda text: client.get(f"{A}/data", headers=auth, params={"search": text}).json()["total"]  # noqa: E731
    assert s(t["ticket_id"].lower()) == 1 and s("ord-77") == 1 and s("nguyễn văn") == 1 and s("quần dài") == 1 and s("sku-001") == 25
    assert s("1234567890") == 25 and s("Hoàn tiền do đánh giá") == 0 and s("yêu cầu hoàn") == 25 and s("100%") == 0 and s("_") == 0
    page2 = client.get(f"{A}/data", headers=auth, params={"page": 2, "page_size": 20}).json()
    assert page2["total"] == 25 and len(page2["items"]) == 5 and page2["page"] == 2


# ============================================================ masking and permissions

def test_masking_for_roles_without_personal_access_and_for_lists(client, auth, make_user, db_session, world):
    t = create(client, auth, world, order_id="ORD-A")
    listed = client.get(f"{A}/data", headers=auth).json()
    item = listed["items"][0]
    assert listed["personal_masked"] is False and item["customer_name"] == "Khách thử"
    assert item["bank_account"] is None and item["bank_account_masked"] == "••••••••7890"           # the list never has the full number
    opened = client.get(f"{A}/tickets/{t['id']}", headers=auth).json()
    assert opened["bank_account"] == "001234567890" and opened["bank_account_masked"] == "••••••••7890"
    for email, role in (("wh@example.com", "warehouse"), ("acc@example.com", "accountant"), ("viewer@example.com", "viewer")):
        h = make_user(email, role)
        d = client.get(f"{A}/data", headers=h)
        if d.status_code == 403:  # a role with no returns access at all
            continue
        d = d.json()
        assert d["personal_masked"] is True and d["filters"]["banks"] == []
        i = d["items"][0]
        assert i["order_id"] == "ORD-A" and i["refund_amount"] == 50000 and i["status"] == "Mới tiếp nhận"
        for k in ("customer_name", "customer_phone", "bank_name", "bank_account", "bank_account_masked", "account_holder", "notes"):
            assert i[k] is None, (role, k)
        full = client.get(f"{A}/tickets/{t['id']}", headers=h).json()
        assert full["bank_account"] is None and full["customer_name"] is None and full["personal_masked"] is True
        # personal values cannot be searched or filtered by a role that cannot read them
        assert client.get(f"{A}/data", headers=h, params={"search": "001234567890"}).json()["total"] == 0
        assert client.get(f"{A}/data", headers=h, params={"search": "Khách thử"}).json()["total"] == 0
        assert client.get(f"{A}/data", headers=h, params={"bank": "Ngân hàng thử"}).json()["total"] == 1   # the filter is ignored, not an oracle
        assert client.get(f"{A}/data", headers=h, params={"search": "SKU-001"}).json()["total"] == 1
        ev = client.get(f"{A}/tickets/{t['id']}/history", headers=h).json()["events"][0]
        assert ev["after"]["Bank_Account"] is None and ev["after"]["Customer_Name"] is None and ev["after"]["Notes"] is None
        assert ev["after"]["Refund_Amount"] == 50000


def test_roles_write_access_and_masked_role_cannot_overwrite_personal_fields(client, auth, make_user, db_session, world):
    assert client.post(f"{A}/tickets", headers=make_user("acc@example.com", "accountant"), json=body(world)).status_code == 403
    wh = make_user("wh@example.com", "warehouse")
    t = create(client, wh, world, customer_name="Khách kho", notes="Từ kho")                       # warehouse may create ...
    assert t["customer_name"] is None and t["bank_account"] is None                                 # ... but never reads the personal part back
    r = put(client, wh, t, world, status="Đang xác minh", customer_name="GHI ĐÈ", bank_account="999999", bank_name="X", notes="X", refund_amount=70000)
    assert r.status_code == 200 and r.json()["ticket"]["status"] == "Đang xác minh" and r.json()["ticket"]["refund_amount"] == 70000
    with db_session() as s:
        row = s.scalar(select(AftersalesTicket))
        assert (row.customer_name, row.bank_account, row.bank_name, row.notes) == ("Khách kho", "001234567890", "Ngân hàng thử", "Từ kho")
    # a masked role can mark it paid because the stored bank details are complete
    assert put(client, wh, r.json()["ticket"], world, status="Đã hoàn tiền").status_code == 200
    mgr = client.get(f"{A}/tickets/{t['id']}", headers=auth).json()
    assert mgr["customer_name"] == "Khách kho" and mgr["status"] == "Đã hoàn tiền"


def test_partial_update_keeps_the_fields_that_were_not_sent(client, auth, world):
    t = create(client, auth, world)
    r = client.put(f"{A}/tickets/{t['id']}", headers=auth, json={"revision": 1, "status": "Chờ hoàn tiền"})
    assert r.status_code == 200
    n = r.json()["ticket"]
    assert n["status"] == "Chờ hoàn tiền" and n["refund_amount"] == 50000 and n["bank_account"] == "001234567890" and n["customer_name"] == "Khách thử"


# ============================================================ history

def test_history_lists_changed_fields_newest_first(client, auth, world):
    t = create(client, auth, world)
    put(client, auth, t, world, refund_amount=65000, notes="Đổi")
    ev = client.get(f"{A}/tickets/{t['id']}/history", headers=auth).json()["events"]
    assert [e["action"] for e in ev] == ["updated", "created"] and ev[0]["state"] == "completed"
    assert set(ev[0]["changed"]) == {"Refund_Amount", "Notes"} and ev[1]["changed"] == []
    assert ev[0]["summary"]["refund_amount"] == 65000 and ev[0]["before"]["Refund_Amount"] == 50000 and ev[0]["performed_by_name"] == "Owner"
    assert client.get(f"{A}/tickets/{uuid.uuid4()}/history", headers=auth).status_code == 404


def test_other_workspaces_never_see_the_ticket(client, auth, world):
    t = create(client, auth, world)
    other = client.post("/api/auth/register", json={"email": "other@example.com", "password": "correct-horse-1", "full_name": "Other"}).json()
    h = {"Authorization": f"Bearer {other['token']}", "X-Workspace-Id": other["me"]["workspaces"][0]["id"]}
    assert client.get(f"{A}/tickets/{t['id']}", headers=h).status_code == 404
    assert client.get(f"{A}/data", headers=h).json()["total"] == 0


# ============================================================ link to the return case

def test_ticket_links_to_the_return_case_only_when_exactly_one_case_has_the_order(client, auth, db_session, world):
    ws = uuid.UUID(auth["X-Workspace-Id"])

    def case(number, order, external):
        return ReturnCase(workspace_id=ws, number=number, order_channel="tiktok", shop="s", external_id=external, order_number=order,
                          return_date=datetime.now(VN).date())

    with db_session() as s:
        one = case("RC-1", "ORDER-ONE", "e1")
        s.add_all([one, case("RC-2", "ORDER-TWO", "e2"), case("RC-3", "ORDER-TWO", "e3")])
        s.commit()
        one_id = str(one.id)
    linked = create(client, auth, world, order_id="ORDER-ONE")
    assert linked["case_id"] == one_id and linked["case_number"] == "RC-1"
    assert create(client, auth, world, order_id="ORDER-TWO")["case_id"] is None       # two cases: ambiguous, no link
    assert create(client, auth, world, order_id="NO-SUCH")["case_id"] is None
    moved = put(client, auth, linked, world, order_id="NO-SUCH").json()["ticket"]       # the order changed: the old link goes
    assert moved["case_id"] is None
    back = put(client, auth, moved, world, order_id="ORDER-ONE").json()["ticket"]
    assert back["case_id"] == one_id


def test_duplicate_order_hint_ignores_cancelled_and_the_ticket_itself(client, auth, world):
    a = create(client, auth, world, order_id="DUP-1")
    create(client, auth, world, order_id="DUP-1", status="Đã hủy")
    b = create(client, auth, world, order_id="DUP-1")
    r = client.get(f"{A}/duplicates", headers=auth, params={"order_id": "DUP-1", "exclude_id": b["id"]}).json()["items"]
    assert [i["id"] for i in r] == [a["id"]]
    assert client.get(f"{A}/duplicates", headers=auth, params={"order_id": ""}).json()["items"] == []


# ============================================================ CSV

def test_csv_is_for_managers_has_full_accounts_and_escapes_formulas(client, auth, make_user, db_session, world):
    create(client, auth, world, customer_name="=DANGER()", order_id="000123456789012345678")
    r = client.get(f"{A}/export.csv", headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿") and "'001234567890" in text and "'=DANGER()" in text and "'000123456789012345678" in text
    assert text.splitlines()[0].lstrip("﻿").startswith('"Mã phiếu","Ngày tạo"') and "'0900000000" in text
    assert client.get(f"{A}/export.csv", headers=auth, params={"search": "không có"}).content.decode().count("\r\n") == 0   # header only
    for email, role in (("mgr@example.com", "manager"), ("adm@example.com", "admin")):
        assert client.get(f"{A}/export.csv", headers=make_user(email, role)).status_code == 200
    for email, role in (("wh@example.com", "warehouse"), ("acc@example.com", "accountant"), ("v@example.com", "viewer")):
        assert client.get(f"{A}/export.csv", headers=make_user(email, role)).status_code == 403
    from app import models as m
    with db_session() as s:
        log = s.scalars(select(m.AuditLog).where(m.AuditLog.action == "returns.aftersales.export")).all()
        assert len(log) == 4 and log[0].data["rows"] == 1   # the owner's two exports and the two managers'


def test_csv_filter_matches_the_list(client, auth, world):
    create(client, auth, world)
    create(client, auth, world, status="Đã hủy", refund_amount=70000)
    text = client.get(f"{A}/export.csv", headers=auth, params={"status": "Đã hủy"}).content.decode("utf-8")
    assert text.count("HM-") == 1 and "70000" in text
