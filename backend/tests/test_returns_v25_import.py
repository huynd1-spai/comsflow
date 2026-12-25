"""Import of the V25 returns app (Lark Base ``.base``): parsing, dry run, apply, idempotency, overlaps, access rules, API.

The .base file is built here in the same container format as the real export (base64 of gzip of a JSON list of tables) with a
handful of rows that cover every case the importer has a rule for. All people, phones and bank values are fictional."""
import base64
import gzip
import io
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app import models as m
from app.core.deps import Ctx
from app.models_returns import ReturnCase, ReturnEvent, ReturnImport, ReturnInspection, ReturnItem, ReturnParcel, ReturnReceipt
from app.models_returns_v25 import (AftersalesHistory, AftersalesTicket, ReturnCaseExtras, ReturnDeliveryContact, V25Audit, V25Batch,
                                    V25Config, V25Staff)
from app.services import returns_v25_access as access
from app.services import returns_v25_import as imp

B = "/api/returns/v25-import"
RET, FAIL = "Trả hàng / Hoàn tiền", "Bom hàng / Giao thất bại"
NUMBER = {"Quantity", "Expected_Units", "Actual_Units", "Missing_Units", "Extra_Units", "Expected_Return_Quantity", "Order_Amount",
          "Delivery_Revision", "Refund_Revision", "Inspection_Revision", "Revision", "Sort_Order", "Total_Rows", "New_Inserted",
          "Updated_Rows", "Refund_Amount", "Total_Orders"}
DATETIME = {"Created_At", "Received_Date", "Inspected_At", "Return_Requested_At", "Cancelled_At", "Order_Created_At", "Delivery_Updated_At",
            "Delivery_Followup_At", "Redelivery_Confirmed_At", "Redelivery_Delivered_At", "Refund_Updated_At", "Platform_Return_Reported_At",
            "Performed_At", "Updated_At", "Upload_Time", "Closed_At", "Last_Login_At"}
CHECKBOX = {"Receipt_Confirmed", "Redelivery_Confirmed", "Platform_Return_Reported", "Active", "Is_Received_Counted"}
SELECT = {"Category_Type", "Warehouse_Status", "Config_Type"}
ATTACH = {"Inspection_Photos"}
MS = lambda y, mo, d, h=9, mi=0: int(datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)  # noqa: E731

LONG_RETURN = "4043057298533287671"  # 19 digits: a float would turn it into ...7424
LONG_ORDER = "587088372410451703"


# ----------------------------------------------------------------------------- building a .base

def _cell(name: str, value):
    if value is None:
        return None
    if name in ATTACH:
        return {"value": value}
    if name in NUMBER or name in DATETIME or name in CHECKBOX:
        return {"value": value}
    if name in SELECT:
        return {"value": value}
    return {"value": [{"type": "text", "text": value}]}


def make_base(tables: dict[str, list[dict]], wrap: bool = True) -> bytes:
    """tables: name -> rows (dicts of V25 field name -> value). Field types follow the sets above."""
    table_map = {f"tbl{i:03d}": {"id": f"tbl{i:03d}", "name": name} for i, name in enumerate(tables)}
    snapshot = []
    for tid, name in zip(table_map, tables):
        rows = tables[name]
        names = sorted({k for r in rows for k in r} | {"Import_Key"} if name.startswith("Returns_And") else {k for r in rows for k in r})
        fmap, options = {}, {}
        for i, n in enumerate(names):
            ftype = 17 if n in ATTACH else 2 if n in NUMBER else 5 if n in DATETIME else 7 if n in CHECKBOX else 3 if n in SELECT else 1
            f = {"id": f"fld{i:03d}", "name": n, "type": ftype}
            if ftype == 3:
                vals = sorted({r[n] for r in rows if r.get(n) is not None})
                opts = {v: f"opt{j:03d}" for j, v in enumerate(vals)}
                f["property"] = {"options": [{"id": oid, "name": v} for v, oid in opts.items()]}
                options[n] = opts
            fmap[f["id"]] = f
        records = {}
        for j, r in enumerate(rows):
            cells = {}
            for fid, f in fmap.items():
                v = r.get(f["name"])
                if f["type"] == 3 and v is not None:
                    v = options[f["name"]][v]
                c = _cell(f["name"], v) if f["type"] != 3 or v is None else {"value": v}
                if c is not None:
                    cells[fid] = c
            records[f"rec{tid}{j:04d}"] = cells
        snapshot.append({"schema": {"base": {}, "owner": {}, "tableMap": table_map, "structVersion": 1,
                                    "data": {"table": {"meta": {"id": tid, "name": ""}, "fieldMap": fmap}, "recordMap": records,
                                             "recordMeta": {}}}})
    raw = json.dumps(snapshot).encode()
    if not wrap:
        return raw
    return json.dumps({"gzipSnapshot": base64.b64encode(gzip.compress(raw, mtime=0)).decode()}).encode()


def line(order, ret, sku="MIU88", variation="Đen, M", **kw):
    """One V25 SKU line of a return (TikTok unless Sales_Channel says otherwise)."""
    key = [RET, order, ret, sku, variation] if kw.get("Sales_Channel") != "Shopee" else ["Shopee", RET, order, ret, sku, variation, ""]
    base = {"Category_Type": RET, "Order_ID": order, "Return_Order_ID": ret, "SKU_ID": sku, "Seller_SKU": sku, "Variation": variation,
            "Product_Name": f"Áo {sku}", "Quantity": 1, "Expected_Return_Quantity": 1, "Expected_Units": 1, "Order_Amount": 250000,
            "Import_Key": json.dumps(key, ensure_ascii=False), "Created_At": MS(2026, 11, 20), "Return_Requested_At": MS(2026, 11, 20),
            "Platform_Status": "To Process", "Platform_Order_Status": "Shipped", "Return_Sub_Type": "Return and refund",
            "Return_Reason": "Ordered wrong size", "Reporting_Date_Source": "Time Requested", "Shipping_Provider": "J&T Express",
            "Warehouse_Status": "Chờ hàng hoàn về", "Processing_Stage": "Chờ nhận kiện", "Tracking_ID": None}
    base.update(kw)
    return base


def received(row, at=MS(2026, 11, 22, 3), by="Quốc (ou_aaa)"):
    return {**row, "Received_Date": at, "Receipt_Confirmed": True, "Processed_By": by, "Delivery_Status": "Đã nhận tại kho",
            "Warehouse_Status": "Đã nhận kiện - Chưa kiểm", "Processing_Stage": "Đã nhận chưa kiểm", "Receipt_Batch_ID": "batch-recv-1"}


def inspected(row, actual, quality, klass, result, **kw):
    expected = row["Expected_Units"]
    return {**received(row), "Actual_Units": actual, "Missing_Units": max(0, expected - actual), "Extra_Units": max(0, actual - expected),
            "Quality_Status": quality, "Condition_Class": klass, "Inspection_Result": result, "Inspected_At": MS(2026, 11, 22, 5),
            "Inspected_By": "Tran Hieu (ou_bbb)", "Inspection_Revision": 1, "Processing_Stage": "Đã kiểm",
            "Warehouse_Status": "Kiểm xong - Cần tái xử lý", "Warehouse_Note": "áo rách chỉ", **kw}


def fixture_tables() -> dict[str, list[dict]]:
    r_normal = line(LONG_ORDER, LONG_RETURN, "MIU88", "Đen, M", Tracking_ID="854170332548", Customer_Name="Nguyễn Văn Thử",
                    Buyer_Username="khach_thu_1", Delivery_Status="Đang giao hoàn", Delivery_Carrier="J&T", Delivery_Courier_Name="Anh Giao",
                    Delivery_Courier_Phone="0900000001", Delivery_Branch_Name="J&T Cầu Giấy", Delivery_Branch_Phone="0900000002",
                    Delivery_Contact_ID="c-1", Delivery_Followup_At=MS(2026, 12, 5), Delivery_Revision=2, Delivery_Updated_At=MS(2026, 11, 25),
                    Delivery_Updated_By="Quốc (ou_aaa)", Platform_Return_Reported=True, Import_Origin_Batch="batch-file-1")
    r_waiting = line("587000000000000002", "4043000000000000002", "MIU86", "Trắng, L", Tracking_ID="862000000111")
    r_received = received(line("587000000000000003", "4043000000000000003", "MIU88", "Xám, S", Tracking_ID="862000000222"))
    r_refund_only = line("587000000000000004", "4043000000000000004", "MIU99", "Đen, XL", Return_Sub_Type="Refund only",
                         Warehouse_Status="Hoàn tiền không trả hàng (Refund Only)", Refund_Check_Status="sample", Refund_Manual_Group="sample",
                         Refund_Manual_Reason="Đủ điều kiện hàng mẫu", Refund_Operation_ID="op-1", Refund_Revision=1,
                         Refund_Updated_By="Quốc (ou_aaa)", Refund_Updated_At=MS(2026, 12, 1))
    # an inspected case with two lines: one full, one missing (0 of 1)
    l1 = line("587000000000000005", "4043000000000000005", "MIU88", "Đen, M", Tracking_ID="862000000333")
    l2 = line("587000000000000005", "4043000000000000005", "MIU86", "Đen, L", Tracking_ID="862000000333")
    r_insp1 = inspected(l1, 1, "Vẹn nguyên 100%", "intact", "Đủ số lượng", Warehouse_Status="Đã nhận hoàn - Hàng nguyên vẹn", Inspection_Photos=[{"name": "a.jpg", "size": 10}, {"name": "b.jpg", "size": 11}])
    r_insp2 = inspected(l2, 0, None, None, "Thiếu hàng", Warehouse_Status="Kiểm xong - Thiếu hàng")
    # an inspected case with EXTRA units (3 of 2) and rework quality
    l3 = line("587000000000000006", "4043000000000000006", "MIU77", "(2 ÁO) Đen, L", Quantity=1, Expected_Return_Quantity=1, Expected_Units=2,
              Tracking_ID="862000000444")
    r_extra = inspected(l3, 3, "Có thể tái sử dụng", "rework", "Cần tái xử lý")
    # failed delivery (no return request id), received, then a second one still on its way
    f1 = {"Category_Type": FAIL, "Order_ID": "587000000000000007", "SKU_ID": "MIU88", "Seller_SKU": "MIU88", "Variation": "Đen, M",
          "Product_Name": "Áo MIU88", "Quantity": 1, "Expected_Return_Quantity": 1, "Expected_Units": 1, "Order_Amount": 199000,
          "Import_Key": json.dumps([FAIL, "587000000000000007", "", "MIU88", "Đen, M"]), "Created_At": MS(2026, 11, 21),
          "Cancelled_At": MS(2026, 11, 21), "Platform_Status": "Đã hủy", "Platform_Order_Status": "Đã hủy", "Cancel_Reason": "Giao gói hàng thất bại",
          "Return_Sub_Type": "Giao gói hàng thất bại", "Reporting_Date_Source": "Cancelled Time", "Tracking_ID": "862000000555",
          "Warehouse_Status": "Chờ hàng hoàn về", "Processing_Stage": "Chờ nhận kiện", "Shipping_Provider": "J&T Express"}
    f_recv = received(f1)
    # two return requests of ONE order sharing one tracking code, both received: ERP needs a manager to choose
    s1 = received(line("587000000000000009", "4043000000000000091", "MIU88", "Đen, M", Tracking_ID="854172663442"))
    s2 = received(line("587000000000000009", "4043000000000000092", "MIU86", "Đen, M", Tracking_ID="854172663442"))
    # Shopee return received without any tracking code (order level receipt)
    sh = received(line("2611112SRG4YEY", "2611150C03MNR5Q", "MIU77", "Kem,M", Sales_Channel="Shopee", Return_Order_ID="2611150C03MNR5Q",
                       Platform_Return_Status="Đã hoàn tiền cho Người mua"))
    sh.pop("Tracking_ID", None)
    first = [r_normal, r_waiting, r_received, r_refund_only, r_insp1, r_insp2, r_extra, f_recv, s1, s2, sh]
    second = [
        line("587000000000000008", "4043000000000000008", "MIU88", "Đen, M", Tracking_ID="862000000666"),
        dict(r_waiting),  # the same Import_Key again, identical: overlap between the two tables
        {**line("587000000000000010", "4043000000000000010", "MIU88", "Đen, M", Tracking_ID="862000000777"), "Import_Key": r_received["Import_Key"],
         "Platform_Status": "Completed"},  # same key as r_received but different content: a conflict
    ]
    first.append({})  # a blank record, as Lark leaves behind
    return {
        "Returns_And_Failed_Orders": first, "Returns_And_Failed_Orders_02": second,
        "Warehouse_Status_Config": [{"Status_Name": "Chờ hàng hoàn về", "Sort_Order": 10, "Is_Received_Counted": False, "Badge_Color": "Amber"},
                                    {"Status_Name": "Hỏng", "Config_Type": "quality", "Sort_Order": 30, "Quality_Class": "damaged"}],
        "Import_Logs": [{"Batch_ID": "batch-file-1", "File_Name": "Đơn trả hàng.xlsx", "Detected_Type": "returns", "Total_Rows": 11, "State": "completed",
                         "Upload_Time": MS(2026, 11, 20), "Data_Date_From": "2026-11-01", "Data_Date_To": "2026-11-19", "Upload_By": "Quốc (ou_aaa)",
                         "Date_Coverage_JSON": '{"version":1}'}],
        "Return_Delivery_Contacts": [{"Contact_ID": "c-1", "Carrier": "J&T", "Branch_Name": "J&T Cầu Giấy", "Branch_Phone": "0900000002",
                                      "Courier_Name": "Anh Giao", "Courier_Phone": "0900000001", "Active": True, "Revision": 3,
                                      "Updated_By": "Quốc (ou_aaa)", "Updated_At": MS(2026, 11, 25)}],
        "Return_Delivery_History": [{"Event_ID": "ev-1", "Event_Type": "delivery_update", "Order_ID": LONG_ORDER, "Return_Order_ID": LONG_RETURN,
                                     "Tracking_ID": "854170332548", "Case_Key": json.dumps([RET, LONG_ORDER, LONG_RETURN, "854170332548"]),
                                     "State": "completed", "Performed_By": "Quốc (ou_aaa)", "Performed_At": MS(2026, 11, 25),
                                     "Before_JSON": '[{"Delivery_Status":"Chưa xác minh","Delivery_Courier_Phone":null}]',
                                     "After_JSON": '[{"Delivery_Status":"Đang giao hoàn","Delivery_Courier_Phone":"0900000001"}]'},
                                    {"Event_ID": "ev-2", "Event_Type": "redelivery_confirmed", "Order_ID": "587000000000000007",
                                     "Case_Key": json.dumps([FAIL, "587000000000000007", "", "862000000555"]), "State": "completed",
                                     "Performed_By": "Quốc (ou_aaa)", "Performed_At": MS(2026, 11, 26), "Before_JSON": "[]", "After_JSON": "[]"}],
        "Refund_Classification_History": [{"Event_ID": "refund-1", "Action": "sample", "Order_ID": "587000000000000004",
                                           "Return_Order_ID": "4043000000000000004", "Sales_Channel": "TikTok", "State": "completed",
                                           "Performed_By": "Quốc (ou_aaa)", "Performed_At": MS(2026, 12, 1), "Before_JSON": "{}", "After_JSON": '{"request":{"action":"sample"}}'}],
        "Reporting_Denominators": [],
        "After_Sales_Tickets": [{"Ticket_ID": "HM-1", "Order_ID": LONG_ORDER, "Customer_Name": "Trần Thị Mẫu", "Customer_Phone": "0911111111",
                                 "Bank_Name": "vcb", "Bank_Account": "1054558903", "Account_Holder": "TRAN THI MAU", "Status": "Chờ hoàn tiền",
                                 "Refund_Amount": 78850, "Quantity": 1, "Category_Name": "Yêu cầu hoàn tiền", "Reason_Name": "Khác",
                                 "Created_By": "CSKH (ou_ccc)", "Created_At": MS(2026, 11, 19), "Revision": 1, "Notes": "ghi chú"}],
        "After_Sales_Config": [{"Config_ID": "cfg-1", "Kind": "reason", "Name": "Thiếu hàng", "Active": True, "Sort_Order": 30, "Revision": 1}],
        "After_Sales_History": [{"Event_ID": "as-1", "Ticket_ID": "HM-1", "Action": "created", "State": "completed", "Performed_By": "CSKH (ou_ccc)",
                                 "Performed_At": MS(2026, 11, 19), "Before_JSON": "{}", "After_JSON": '{"Bank_Account":"1054558903","Status":"Chờ hoàn tiền"}'}],
        "App_Employee_Accounts": [{"Member_Key": "t:ou_aaa", "Open_ID": "ou_aaa", "Display_Name": "Quốc", "Role": "admin", "State": "active",
                                   "Tenant_Key": "t", "Revision": 1, "Department_IDs_JSON": "[]"}],
        "App_Employee_History": [],
    }


# ----------------------------------------------------------------------------- fixtures

@pytest.fixture()
def ws(client, auth, db_session):
    """(workspace id, warehouse id, session factory) of the owner registered by ``auth``."""
    wid = uuid.UUID(auth["X-Workspace-Id"])
    r = client.post("/api/master/warehouses", headers=auth, json={"code": "HN", "name": "Kho HN"})
    assert r.status_code == 201, r.text
    return wid, r.json()["id"], db_session


def owner_ctx(db, wid, role="owner"):
    user = db.scalar(select(m.User).where(m.User.email == "owner@example.com"))
    return Ctx(user=user, workspace_id=wid, role=role)


def counts(db, wid):
    tables = (ReturnCase, ReturnItem, ReturnParcel, ReturnReceipt, ReturnInspection, ReturnEvent, ReturnImport, ReturnCaseExtras,
              ReturnDeliveryContact, V25Audit, AftersalesTicket, AftersalesHistory, V25Staff, V25Batch, V25Config)
    return {t.__tablename__: db.scalar(select(func.count()).select_from(t).where(t.workspace_id == wid)) for t in tables}


def case_by_ext(db, wid, ext):
    return db.scalar(select(ReturnCase).where(ReturnCase.workspace_id == wid, ReturnCase.external_id == ext))


# ----------------------------------------------------------------------------- parsing

def test_parse_base_flattens_and_keeps_long_ids_exact():
    snap = imp.parse_base(make_base(fixture_tables()))
    rows = snap["tables"]["Returns_And_Failed_Orders"]["rows"]
    assert snap["counts"]["Returns_And_Failed_Orders"] == len(rows) == 12
    first = rows[0]
    assert first["Return_Order_ID"] == LONG_RETURN and isinstance(first["Return_Order_ID"], str)
    assert float(LONG_RETURN) != int(LONG_RETURN)  # the premise: a float would have damaged it
    assert first["Warehouse_Status"] == "Chờ hàng hoàn về"  # single select -> option name
    assert first["Quantity"] == 1 and isinstance(first["Quantity"], int) and first["Created_At"] == MS(2026, 11, 20)
    assert first["Receipt_Confirmed"] is None and first["_id"].startswith("rec")
    assert snap["file_hash"] and snap["bytes"] > 100
    photos = next(r for r in rows if r.get("Inspection_Photos"))
    assert [p["name"] for p in photos["Inspection_Photos"]] == ["a.jpg", "b.jpg"]  # names only, no urls / tokens


def test_parse_base_never_turns_a_numeric_id_cell_into_a_float():
    # an id that arrived as a JSON NUMBER in a text cell (what an Excel-style export does) must come out as exact digits
    raw = make_base({"Returns_And_Failed_Orders": [line("1", "1")]}, wrap=False)
    doc = json.loads(raw)
    cells = next(iter(doc[0]["schema"]["data"]["recordMap"].values()))
    fid = next(f for f, d in doc[0]["schema"]["data"]["table"]["fieldMap"].items() if d["name"] == "Return_Order_ID")
    cells[fid] = {"value": "@@N@@"}
    text = json.dumps(doc).replace('"@@N@@"', LONG_RETURN).replace("\"@@N@@\"", LONG_RETURN)
    assert f'"value": {LONG_RETURN}' in text
    snap = imp.parse_base(text.encode())
    assert snap["tables"]["Returns_And_Failed_Orders"]["rows"][0]["Return_Order_ID"] == LONG_RETURN
    text = text.replace(f'"value": {LONG_RETURN}', f'"value": {LONG_RETURN}.0')
    assert imp.parse_base(text.encode())["tables"]["Returns_And_Failed_Orders"]["rows"][0]["Return_Order_ID"] == LONG_RETURN


@pytest.mark.parametrize("data", [b"", b"not json", json.dumps({"x": 1}).encode(), json.dumps({"gzipSnapshot": "!!!"}).encode(),
                                  json.dumps({"gzipSnapshot": base64.b64encode(b"junk").decode()}).encode(), b"[]",
                                  make_base({"Other_Table": [{"A": "b"}]})])
def test_parse_base_rejects_what_is_not_a_v25_export(data):
    with pytest.raises(imp.V25ImportError):
        imp.parse_base(data)


def test_condition_mapping_rules():
    f = imp.line_condition
    assert f("Vẹn nguyên 100%", "intact", 1, 1) == "full"
    assert f("Vẹn nguyên 100%", "intact", 0, 1) == "short"  # fewer than expected is never "full"
    assert f("Vẹn nguyên 100%", "intact", 3, 2) == "other"  # extra units: ERP has no "extra", so "other"
    assert f("Có thể tái sử dụng", "rework", 1, 1) == "other"
    assert f("Hỏng", "damaged", 1, 1) == "damaged"
    assert f("Bị tráo hàng", "damaged", 1, 1) == "swapped"
    assert f("", "", 0, 2) == "short"
    assert imp.case_condition(["full", "short", "other"]) == "short" and imp.case_condition(["full", "damaged", "short"]) == "damaged"
    assert imp.expected_units({"Quantity": 1, "Variation": "2 ÁO (Trắng + Đen), XL"}) == 2
    assert imp.expected_units({"Quantity": 1, "Variation": "(SET) Xám"}) is None


# ----------------------------------------------------------------------------- dry run

def test_plan_writes_nothing_and_reports_everything(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        before = counts(db, wid)
        rep = imp.plan(db, wid, snap, None, "")
        db.rollback()
    with S() as db:
        assert counts(db, wid) == before  # nothing at all was written
        assert db.scalar(select(func.count()).select_from(m.AuditLog).where(m.AuditLog.action == "returns.v25_import")) == 0
    assert rep["mode"] == "dry-run" and rep["warehouse"]["id"] == wh and rep["warehouse"]["how"].startswith("default")
    assert rep["cases"]["created"] == 11 and rep["cases"]["groups"] == 11
    # blank record, identical duplicate and conflicting duplicate are all reported, none dropped silently
    t1, t2 = rep["tables"]["Returns_And_Failed_Orders"], rep["tables"]["Returns_And_Failed_Orders_02"]
    assert t1["skipped_reasons"] == {"blank_row": 1} and t2["skipped"] == 2
    assert sorted(t2["skipped_reasons"]) == ["duplicate_import_key_conflict", "duplicate_import_key_same"]
    codes = {a["code"] for a in rep["anomalies"]}
    assert {"blank_row", "duplicate_key_same_across_tables", "duplicate_key_conflict_across_tables", "shared_tracking_received"} <= codes
    assert rep["cases"]["overlap_between_order_tables"] == {"keys_in_both_tables": 2, "keys_repeated_in_one_table": 0, "duplicates_identical": 1,
                                                            "duplicates_conflicting": 1, "cases_with_lines_in_both_tables": 0}
    assert any(a["code"] == "receipt_without_tracking" and a["count"] == 1 for a in rep["anomalies"])
    # a plan numbers match what apply will do
    assert rep["reconciliation"]["units"]["erp"]["qty_received"] == rep["reconciliation"]["units"]["base"]["actual_units"] == 4
    assert rep["tables"]["After_Sales_Tickets"]["created"] == 1


# ----------------------------------------------------------------------------- apply

@pytest.fixture()
def applied(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        rep = imp.apply(db, owner_ctx(db, wid), snap, None, "")
    return wid, wh, S, snap, rep


def test_apply_builds_cases_through_the_erp_rules(applied):
    wid, wh, S, snap, rep = applied
    with S() as db:
        c = case_by_ext(db, wid, LONG_RETURN)
        assert c.external_id == LONG_RETURN and c.order_number == LONG_ORDER and c.order_channel == "tiktok" and c.shop == ""
        assert c.workflow == "customer_return" and c.warehouse_id == wh and c.source == "import"
        assert c.obligation == "required" and c.primary_state == "needs_check" and not c.has_receipt  # ERP rules, not V25 labels
        assert c.return_date.isoformat() == "2026-11-20" and c.reason_text == "Ordered wrong size" and c.reason_group == "size"
        assert [p.tracking_code for p in c.parcels] == ["854170332548"] and c.parcels[0].carrier_name  # carrier inferred by the ERP
        # refund only: no goods expected back
        ro = case_by_ext(db, wid, "4043000000000000004")
        assert ro.refund_only and ro.obligation == "not_required" and ro.primary_state == "not_required"
        # received, not inspected
        rc = case_by_ext(db, wid, "4043000000000000003")
        assert rc.has_receipt and rc.primary_state == "received" and rc.inspection_status == "pending" and rc.received_parcels == 1
        assert rc.received_at == datetime(2026, 11, 22, 3, tzinfo=timezone.utc) and rc.items[0].qty_received is None
        receipt = db.scalar(select(ReturnReceipt).where(ReturnReceipt.case_id == rc.id))
        assert receipt.tracking_code == "862000000222" and receipt.match_state == "matched" and receipt.employee_source == "Quốc (ou_aaa)"
        assert receipt.recorded_by is None and receipt.parcel_id == rc.parcels[0].id
        # inspected: one full line, one missing line -> short, ERP counts
        c5 = case_by_ext(db, wid, "4043000000000000005")
        by = {i.seller_sku: i for i in c5.items}
        assert (by["MIU88"].condition_code, by["MIU88"].qty_received, by["MIU88"].qty_good) == ("full", 1, 1)
        assert (by["MIU86"].condition_code, by["MIU86"].qty_received, by["MIU86"].qty_missing) == ("short", 0, 1)
        assert c5.inspection_status == "short" and c5.expected_qty == 2 and c5.received_qty == 1 and c5.received_full is False
        assert c5.inspected_at == datetime(2026, 11, 22, 5, tzinfo=timezone.utc) and c5.inspected_by is None
        insp = db.scalars(select(ReturnInspection).where(ReturnInspection.case_id == c5.id)).all()
        assert len(insp) == 1 and insp[0].user_id is None and insp[0].condition == "short" and insp[0].parcel_id is None
        # "2 ÁO" combo counts units; extra units -> "other", reworkable units counted good, repair
        c6 = case_by_ext(db, wid, "4043000000000000006")
        i6 = c6.items[0]
        assert (i6.qty_expected, i6.qty_received, i6.condition_code, i6.disposition, i6.qty_good) == (2, 3, "other", "repair", 3)
        assert "thừa 1" in i6.note
        # no stock movement is ever created
        from app.models_inventory import StockMovement
        assert db.scalar(select(func.count()).select_from(StockMovement).where(StockMovement.workspace_id == wid)) == 0


def test_failed_delivery_and_order_level_receipt(applied):
    wid, wh, S, snap, rep = applied
    with S() as db:
        f = case_by_ext(db, wid, "DF:587000000000000007")
        assert f.workflow == "delivery_failed" and f.obligation == "required" and f.shipping_state == "failed"
        assert f.has_receipt and f.primary_state == "received" and f.reason_text == "Giao gói hàng thất bại"
        sh = case_by_ext(db, wid, "2611150C03MNR5Q")
        assert sh.order_channel == "shopee" and sh.parcel_count == 0 and sh.has_receipt and sh.refund_paid
        r = db.scalar(select(ReturnReceipt).where(ReturnReceipt.case_id == sh.id))
        assert r.tracking_code == "" and r.order_code == "2611112SRG4YEY" and r.match_state == "matched"


def test_shared_tracking_is_one_ambiguous_receipt_and_flags_both_cases(applied):
    wid, wh, S, snap, rep = applied
    with S() as db:
        a, b = case_by_ext(db, wid, "4043000000000000091"), case_by_ext(db, wid, "4043000000000000092")
        assert a.data_conflict and b.data_conflict and not a.has_receipt and not b.has_receipt
        assert a.primary_state == b.primary_state == "verify"
        rows = db.scalars(select(ReturnReceipt).where(ReturnReceipt.tracking_code == "854172663442")).all()
        assert len(rows) == 1 and rows[0].match_state == "ambiguous" and rows[0].case_id is None
    assert any(x["code"] == "received_in_v25_not_in_erp" and x["count"] == 2 for x in rep["anomalies"])


def test_extras_carry_what_the_erp_has_no_column_for(applied):
    wid, wh, S, snap, rep = applied
    with S() as db:
        c = case_by_ext(db, wid, LONG_RETURN)
        e = db.get(ReturnCaseExtras, c.id)
        assert e.v25_import_keys == [json.dumps([RET, LONG_ORDER, LONG_RETURN, "MIU88", "Đen, M"], ensure_ascii=False)]
        assert e.v25_source["tables"]["Returns_And_Failed_Orders"][0].startswith("rec") and e.v25_hash
        assert (e.customer_name, e.buyer_username) == ("Nguyễn Văn Thử", "khach_thu_1")
        assert (e.delivery_status, e.delivery_carrier, e.delivery_courier_name, e.delivery_branch_name) == ("Đang giao hoàn", "J&T", "Anh Giao", "J&T Cầu Giấy")
        assert e.delivery_followup_at == datetime(2026, 12, 5, 9, tzinfo=timezone.utc) and e.delivery_revision == 2 and e.delivery_contact_id == "c-1"
        assert e.delivery_updated_by_name == "Quốc (ou_aaa)" and e.platform_return_reported is True and e.import_origin_batch == "batch-file-1"
        assert e.v25_warehouse_status == "Chờ hàng hoàn về" and e.reporting_date_source == "Time Requested" and not e.reporting_date_fallback
        assert e.v25_event_at == datetime(2026, 11, 20, 9, tzinfo=timezone.utc)
        ro = db.get(ReturnCaseExtras, case_by_ext(db, wid, "4043000000000000004").id)
        assert (ro.refund_check_status, ro.refund_manual_group, ro.refund_operation_id, ro.refund_updated_by_name) == ("sample", "sample", "op-1", "Quốc (ou_aaa)")
        c5 = db.get(ReturnCaseExtras, case_by_ext(db, wid, "4043000000000000005").id)
        assert c5.inspection_photos_count == 2 and c5.missing_units == 1 and c5.inspected_by_name == "Tran Hieu (ou_bbb)"
        assert c5.receipt_batch_id == "batch-recv-1" and len(c5.v25_lines) == 2
        c6 = db.get(ReturnCaseExtras, case_by_ext(db, wid, "4043000000000000006").id)
        assert c6.extra_units == 1 and c6.condition_class == "rework" and c6.quality_status == "Có thể tái sử dụng"
        # the conflicting duplicate is kept inside the winning case, not lost
        dup = db.get(ReturnCaseExtras, case_by_ext(db, wid, "4043000000000000003").id)
        assert dup.v25_extra["duplicates"] and dup.v25_extra["duplicates"][0]["Platform_Status"] == "Completed"
        # personal data never leaks into the verbatim source rows or the JSON blobs of the case
        blob = json.dumps([c5.v25_extra, c5.v25_lines, e.v25_extra, e.v25_lines], ensure_ascii=False)
        assert "Nguyễn Văn Thử" not in blob and "0900000001" not in blob
        sv = db.scalars(select(m.AuditLog)).all()
        assert "Nguyễn Văn Thử" not in json.dumps([x.data for x in sv], ensure_ascii=False)


def test_other_tables_events_and_links(applied):
    wid, wh, S, snap, rep = applied
    with S() as db:
        assert db.scalar(select(ReturnDeliveryContact.courier_name).where(ReturnDeliveryContact.contact_id == "c-1")) == "Anh Giao"
        assert db.scalar(select(func.count()).select_from(V25Staff)) == 1 and db.scalar(select(func.count()).select_from(V25Batch)) == 1
        assert db.scalar(select(func.count()).select_from(V25Config)) == 2
        # audit rows keep before / after and link the case when it can be resolved
        ev1 = db.scalar(select(V25Audit).where(V25Audit.event_id == "ev-1"))
        assert ev1.case_id == case_by_ext(db, wid, LONG_RETURN).id and ev1.after[0]["Delivery_Status"] == "Đang giao hoàn"
        ev2 = db.scalar(select(V25Audit).where(V25Audit.event_id == "ev-2"))
        assert ev2.case_id == case_by_ext(db, wid, "DF:587000000000000007").id and ev2.event_type == "redelivery_confirmed"
        assert db.scalar(select(V25Audit).where(V25Audit.event_id == "refund-1")).case_id == case_by_ext(db, wid, "4043000000000000004").id
        t = db.scalar(select(AftersalesTicket))
        assert t.case_id == case_by_ext(db, wid, LONG_RETURN).id and t.bank_account == "1054558903" and t.refund_amount == 78850
        assert db.scalar(select(func.count()).select_from(AftersalesHistory)) == 1
        # ERP never got a user from V25 accounts
        assert db.scalar(select(func.count()).select_from(m.User)) == 1
        events = db.scalars(select(ReturnEvent).where(ReturnEvent.case_id == case_by_ext(db, wid, "4043000000000000005").id).order_by(ReturnEvent.id)).all()
        assert [e.action for e in events] == ["import", "v25_receipt", "v25_inspect"]
        assert events[1].at == datetime(2026, 11, 22, 3, tzinfo=timezone.utc) and events[1].user_id is None


def test_reconciliation_matches_the_base(applied):
    wid, wh, S, snap, rep = applied
    rec = rep["reconciliation"]
    matrix = rec["state_matrix"]
    assert sum(sum(v.values()) for v in matrix.values()) == rep["cases"]["created"] == 11
    assert matrix["Hoàn tiền không trả hàng (Refund Only)"] == {"not_required": 1}
    assert matrix["Chờ hàng hoàn về"]["needs_check"] >= 2
    u = rec["units"]
    assert u["base"]["lines"] == u["erp"]["items"] == 12  # 15 rows - 1 blank - 2 duplicate keys
    assert u["erp"]["qty_good"] + u["erp"]["qty_damaged"] == u["erp"]["qty_received"]
    assert u["base"]["actual_units"] == u["erp"]["qty_received"] == 4 and u["erp"]["qty_missing"] == 1
    assert rec["conditions"] == {"full": 1, "other": 1, "short": 1}
    assert rec["erp_counts"]["receipts_from_v25"] == 6 and rec["erp_counts"]["inspections_for_v25_cases"] == 2


def test_apply_is_idempotent(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        first = imp.apply(db, owner_ctx(db, wid), snap, None, "")
    with S() as db:
        after_first = counts(db, wid)
    with S() as db:
        again = imp.apply(db, owner_ctx(db, wid), snap, None, "")
    with S() as db:
        assert counts(db, wid) == after_first
    assert again["cases"]["created"] == 0 and again["cases"]["unchanged"] == first["cases"]["created"]
    assert all(t["created"] == 0 and t["updated"] == 0 for t in again["tables"].values())
    assert again["cases"]["import_record_reused"] is True
    # parsing the same bytes twice gives the same hash; a dry run after the apply also reports "nothing to do"
    with S() as db:
        dry = imp.plan(db, wid, snap, None, "")
        db.rollback()
    assert dry["cases"]["created"] == 0 and dry["cases"]["unchanged"] == 11


def test_changed_v25_data_refreshes_extras_only(ws):
    wid, wh, S = ws
    tables = fixture_tables()
    with S() as db:
        imp.apply(db, owner_ctx(db, wid), imp.parse_base(make_base(tables)), None, "")
    with S() as db:
        c = case_by_ext(db, wid, LONG_RETURN)
        version, state = c.version, c.primary_state
    tables["Returns_And_Failed_Orders"][0]["Delivery_Status"] = "Đang đòi đơn"
    tables["Returns_And_Failed_Orders"][0]["Delivery_Revision"] = 3
    with S() as db:
        rep = imp.apply(db, owner_ctx(db, wid), imp.parse_base(make_base(tables)), None, "")
    assert rep["cases"]["updated_extras"] == 1 and rep["cases"]["created"] == 0
    with S() as db:
        c = case_by_ext(db, wid, LONG_RETURN)
        e = db.get(ReturnCaseExtras, c.id)
        assert (e.delivery_status, e.delivery_revision, e.version) == ("Đang đòi đơn", 3, 2)
        assert (c.version, c.primary_state) == (version, state)  # the ERP side is never rewritten by a re-import


def test_existing_erp_case_is_linked_not_changed(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        imp.apply(db, owner_ctx(db, wid), snap, None, "")
    with S() as db:  # pretend the ERP got there first: drop the V25 extras of one case
        c = case_by_ext(db, wid, "4043000000000000002")
        cid, version = c.id, c.version
        db.delete(db.get(ReturnCaseExtras, cid))
        db.commit()
    with S() as db:
        rep = imp.apply(db, owner_ctx(db, wid), snap, None, "")
    assert rep["cases"]["linked_existing"] == 1 and rep["cases"]["created"] == 0
    with S() as db:
        assert db.get(ReturnCaseExtras, cid).linked_existing is True and case_by_ext(db, wid, "4043000000000000002").version == version


def test_another_shop_is_another_case_identity(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        imp.apply(db, owner_ctx(db, wid), snap, wh, "")
    with S() as db:
        rep = imp.apply(db, owner_ctx(db, wid), snap, wh, "Shop A")
    assert rep["cases"]["created"] == 11 and rep["shop"] == "Shop A"
    with S() as db:
        assert db.scalar(select(func.count()).select_from(ReturnCase).where(ReturnCase.workspace_id == wid)) == 22


def test_bad_parameters(ws):
    wid, wh, S = ws
    snap = imp.parse_base(make_base(fixture_tables()))
    with S() as db:
        with pytest.raises(imp.V25ImportError):
            imp.plan(db, wid, snap, 999999, "")
        with pytest.raises(imp.V25ImportError):
            imp.plan(db, wid, snap, None, "x" * 121)


# ----------------------------------------------------------------------------- access rules

def _ctx(role):
    return SimpleNamespace(role=role, user=SimpleNamespace(id=None), workspace_id=None)


def test_personal_data_is_masked_for_everyone_but_managers(applied):
    wid, wh, S, snap, rep = applied
    assert [access.can_see_personal(_ctx(r)) for r in ("owner", "admin", "manager", "accountant", "warehouse", "viewer")] == \
        [True, True, True, False, False, False]
    with S() as db:
        e = db.get(ReturnCaseExtras, case_by_ext(db, wid, LONG_RETURN).id)
        contact = db.scalar(select(ReturnDeliveryContact))
        ticket = db.scalar(select(AftersalesTicket))
        ev = db.scalar(select(V25Audit).where(V25Audit.event_id == "ev-1"))
        hist = db.scalar(select(AftersalesHistory))
        for role in ("owner", "admin", "manager"):
            d = access.extras_dict(e, _ctx(role))
            assert d["customer_name"] == "Nguyễn Văn Thử" and d["buyer_username"] == "khach_thu_1" and d["personal_masked"] is False
            assert d["delivery"]["courier_phone"] == "0900000001"
            assert access.ticket_dict(ticket, _ctx(role))["bank_account"] == "1054558903"
            assert access.contact_dict(contact, _ctx(role))["courier_phone"] == "0900000001"
            assert access.audit_dict(ev, _ctx(role))["after"][0]["Delivery_Courier_Phone"] == "0900000001"
        for role in ("accountant", "warehouse", "viewer"):
            ctx = _ctx(role)
            d = access.extras_dict(e, ctx)
            assert d["customer_name"] is None and d["buyer_username"] is None and d["personal_masked"] is True
            assert d["delivery"]["courier_phone"] is None and d["delivery"]["branch_phone"] is None
            assert d["delivery"]["status"] == "Đang giao hoàn"  # the business facts stay visible
            t = access.ticket_dict(ticket, ctx)
            assert all(t[k] is None for k in access.PERSONAL_TICKET) and t["refund_amount"] == 78850 and t["notes"] is None
            c = access.contact_dict(contact, ctx)
            assert c["courier_phone"] is None and c["branch_phone"] is None and c["courier_name"] is None and c["carrier"] == "J&T"
            for obj in (ev, hist):
                blob = json.dumps(access.audit_dict(obj, ctx), ensure_ascii=False)
                assert "0900000001" not in blob and "1054558903" not in blob
            assert "Nguyễn Văn Thử" not in json.dumps(d, ensure_ascii=False) and "khach_thu_1" not in json.dumps(d, ensure_ascii=False)


# ----------------------------------------------------------------------------- API

def post(client, headers, path, data=None, shop="", warehouse_id=None, extra=None):
    form = {"shop": shop, **({"warehouse_id": str(warehouse_id)} if warehouse_id else {}), **(extra or {})}
    return client.post(f"{B}/{path}", headers=headers, files={"file": ("COMS FLOW.base", data or make_base(fixture_tables()), "application/octet-stream")}, data=form)


def test_api_preview_then_apply_and_existing_endpoints_still_work(client, auth, ws):
    wid, wh, S = ws
    r = post(client, auth, "preview", warehouse_id=wh)
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["mode"] == "dry-run" and prev["cases"]["created"] == 11
    with S() as db:
        assert db.scalar(select(func.count()).select_from(ReturnCase)) == 0
    r = post(client, auth, "apply", warehouse_id=wh, extra={"expected_sha256": prev["file"]["sha256"]})
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["mode"] == "apply" and rep["cases"]["created"] == 11 and rep["reconciliation"]["erp_counts"]["cases_with_extras"] == 11
    # a different file than the one previewed is refused
    assert post(client, auth, "apply", warehouse_id=wh, extra={"expected_sha256": "0" * 64}).status_code == 409
    # the report carries counts and ids, never personal data
    dump = json.dumps(rep, ensure_ascii=False)
    for secret in ("Nguyễn Văn Thử", "khach_thu_1", "0900000001", "1054558903", "TRAN THI MAU", "0911111111"):
        assert secret not in dump
    # the ERP's own screens read the imported cases
    lst = client.get("/api/returns/cases?limit=100", headers=auth)
    assert lst.status_code == 200 and lst.json()["total"] == 11, lst.text
    one = next(x for x in lst.json()["items"] if x["external_id"] == LONG_RETURN)
    detail = client.get(f"/api/returns/cases/{one['id']}", headers=auth)
    assert detail.status_code == 200 and detail.json()["items"][0]["qty_expected"] == 1
    assert client.get("/api/returns/summary", headers=auth).status_code == 200
    # and the history shows the import
    assert any(h["kind"] == "v25_import" for h in client.get("/api/returns/import/history", headers=auth).json())


def test_api_only_owner_admin_manager(client, auth, make_user, ws):
    wid, wh, S = ws
    for role, ok in (("manager", True), ("admin", True), ("accountant", False), ("warehouse", False), ("viewer", False)):
        h = make_user(f"{role}@example.com", role)
        for path in ("preview", "apply"):
            r = post(client, h, path, warehouse_id=wh)
            assert (r.status_code == 200) == ok, (role, path, r.status_code, r.text[:200])
            if not ok:
                assert r.status_code == 403
    assert client.post(f"{B}/preview", files={"file": ("a.base", b"x")}).status_code == 401


def test_api_rejects_bad_and_oversized_files_and_other_workspaces(client, auth, ws):
    wid, wh, S = ws
    r = post(client, auth, "preview", data=b"this is not a base", warehouse_id=wh)
    assert r.status_code == 422 and "message" in r.json()["detail"]
    big = b"0" * (25 * 1024 * 1024 + 1)
    assert post(client, auth, "preview", data=big, warehouse_id=wh).status_code == 413
    assert post(client, auth, "preview", warehouse_id=987654).status_code == 422  # a warehouse of nobody
    other = client.post("/api/auth/register", json={"email": "other@example.com", "password": "correct-horse-1", "full_name": "Other"}).json()
    h2 = {"Authorization": f"Bearer {other['token']}", "X-Workspace-Id": other["me"]["workspaces"][0]["id"]}
    assert post(client, h2, "preview", warehouse_id=wh).status_code == 422  # warehouse belongs to the first workspace
    r = post(client, h2, "preview")  # no warehouse at all in the second workspace
    assert r.status_code == 422 and "kho" in json.dumps(r.json(), ensure_ascii=False).lower()
