"""Seed demo data for the Returns module (Hàng hoàn) through the public API.

    uv run python scripts/seed_returns.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Needs `seed_demo.py` to have run (products, costs, warehouse and the month's orders give the return rate something to divide by).
Idempotent: the file import never duplicates cases, and every demo case is only moved forward to its target stage.
All numbers are fictional.
"""
import argparse
import io
import sys
from datetime import date, timedelta

import httpx
from openpyxl import Workbook

HEAD = ["Mã vận đơn", "Mã đơn hàng", "Kênh", "Lý do hoàn", "SKU", "Phân loại", "Số lượng", "Ngày hoàn", "Đơn vị vận chuyển"]
# tracking, order, channel, reason, sku, variation, qty, days ago, carrier, target stage
PLAN = [
    ("DEMO-R001", "SP-D001", "Shopee", "Khách đổi ý", "MIU88", "Đen", 2, 20, "SPX Express", "closed"),
    ("DEMO-R002", "TT-D002", "TikTok Shop", "Sai size", "MIU86", "Trắng L", 1, 18, "GHN", "resolved"),
    ("DEMO-R003", "SP-D003", "Shopee", "Lỗi sản xuất", "MIU99", "Xám XL", 3, 14, "SPX Express", "repair"),
    ("DEMO-R004", "SP-D004", "Shopee", "Hư hỏng khi vận chuyển", "MIU88", "Đen M", 1, 12, "SPX Express", "claim"),
    ("DEMO-R005", "TT-D005", "TikTok Shop", "Khách không nhận", "MIU25-SET", "Set bộ", 1, 6, "J&T Express", "inspecting"),
    ("DEMO-R006", "SP-D006", "Shopee", "Giao thất bại", "MIU88", "Trắng", 2, 9, "SPX Express", "received"),
    ("DEMO-R007", "TT-D007", "TikTok Shop", "Khách đổi ý", "MIU68-COC", "Cộc tay", 1, 3, "GHN", "received"),
    ("DEMO-R008", "SP-D008", "Shopee", "Sai size", "MIU86", "Đen M", 1, 15, "SPX Express", "expected"),   # overdue
    ("DEMO-R009", "TT-D009", "TikTok Shop", "Giao thất bại", "MIU99", "Đen L", 2, 11, "J&T Express", "expected"),   # overdue
    ("DEMO-R010", "SP-D010", "Shopee", "Khách đổi ý", "MIU88", "Xám", 1, 2, "SPX Express", "expected"),
    ("DEMO-R011", "SP-D011", "Shopee", "Lỗi sản xuất", "MIU25-AO", "Áo lẻ", 2, 8, "SPX Express", "short"),
]
ORDER = ["expected", "received", "inspecting", "inspected", "resolved", "closed"]


def xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--email", default="demo@example.com")
    ap.add_argument("--password", default="demo-pass-123")
    a = ap.parse_args()
    c = httpx.Client(base_url=a.api + "/api", timeout=60)
    r = c.post("/auth/register", json={"email": a.email, "password": a.password, "full_name": "Demo Owner", "workspace_name": "ComsFlow Demo"})
    if r.status_code == 409:
        r = c.post("/auth/login", json={"email": a.email, "password": a.password})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    ok = lambda resp: (resp.raise_for_status(), resp)[1]  # noqa: E731
    cfg = ok(c.get("/returns/config", headers=h)).json()
    cond = {x["code"]: x["id"] for x in cfg["conditions"]}
    today = date.today()

    # 1) expected returns from a file (idempotent)
    rows = [HEAD] + [[t, o, ch, rs, sku, var, q, (today - timedelta(days=ago)).isoformat(), car] for t, o, ch, rs, sku, var, q, ago, car, _ in PLAN]
    data = xlsx(rows)
    prev = ok(c.post("/returns/import/file/preview", headers=h, files={"file": ("hoan-demo.xlsx", data)})).json()
    print("file preview:", prev["summary"])
    res = ok(c.post("/returns/import/file/commit", headers=h, files={"file": ("hoan-demo.xlsx", data)})).json()
    print("file import:", {k: v for k, v in res.items() if k != "case_ids"})

    # 2) expected returns derived from the Orders module (usually nothing: demo marketplace rows carry no refunds)
    q = {"date_from": today.replace(day=1).isoformat(), "date_to": today.isoformat()}
    if ok(c.get("/returns/import/orders/preview", headers=h, params=q)).json()["total_orders"]:
        print("orders import:", ok(c.post("/returns/import/orders/commit", headers=h, json=q)).json()["created"], "cases created")
    else:
        print("orders import: no returned orders this month")

    # 3) move demo cases through the workflow
    wh = next((w for w in ok(c.get("/master/warehouses", headers=h)).json() if w["code"] == "HN"), None)
    cases = {x["tracking_code"]: x for x in ok(c.get("/returns/cases", headers=h, params={"q": "DEMO-", "limit": 200})).json()["items"]}

    def reload(cid):
        return ok(c.get(f"/returns/cases/{cid}", headers=h)).json()

    def inspect(cs, good, damaged, missing, cond_code):
        it = cs["items"][0]
        body = {"version": cs["version"], "items": [{"id": it["id"], "qty_received": good + damaged + missing, "qty_good": good, "qty_damaged": damaged,
                                                    "qty_missing": missing, "condition_id": cond[cond_code]}]}
        return ok(c.post(f"/returns/cases/{cs['id']}/inspection/complete", headers=h, json=body)).json()

    for t, _o, _ch, _rs, _sku, _v, qty, _ago, _car, target in PLAN:
        cs = cases.get(t)
        if not cs:
            continue
        if target == "expected":
            continue
        if cs["status"] == "expected":
            ok(c.post("/returns/receiving/scan", headers=h, json={"code": t, **({"warehouse_id": wh["id"]} if wh else {})}))
            cs = reload(cs["id"])
        if target == "received":
            continue
        if target == "inspecting" and cs["status"] == "received":
            it = cs["items"][0]
            ok(c.put(f"/returns/cases/{cs['id']}/inspection", headers=h, json={"version": cs["version"], "items": [
                {"id": it["id"], "qty_received": qty, "qty_good": qty, "qty_damaged": 0, "qty_missing": 0, "condition_id": cond["nguyen_ven"]}]}))
            continue
        if cs["status"] in ("received", "inspecting") and target in ("closed", "resolved", "repair", "claim", "short"):
            spec = {"closed": (qty, 0, 0, "nguyen_ven"), "resolved": (qty, 0, 0, "nguyen_ven"), "repair": (0, qty, 0, "loi_nhe"),
                    "claim": (0, qty, 0, "hu_hong"), "short": (qty - 1, 0, 1, "thieu_hang")}[target]
            cs = inspect(cs, *spec)
        if cs["status"] == "inspected":
            for it in cs["items"]:
                if it["disposition"] == "restock" and it["restock_remaining"] > 0:
                    ok(c.post(f"/returns/cases/{cs['id']}/items/{it['id']}/restock", headers=h, json={}))
            cs = reload(cs["id"])
            if target == "claim" and cs["claim_status"] == "none":
                cs = ok(c.post(f"/returns/cases/{cs['id']}/claim", headers=h, json={"version": cs["version"], "amount": 129000,
                                                                                   "note": "Hộp móp, hàng rách khi giao", "evidence": "Ảnh IMG_0412, biên bản SPX"})).json()
            if target in ("closed", "resolved", "claim"):
                try:
                    cs = ok(c.post(f"/returns/cases/{cs['id']}/resolve", headers=h, json={"version": cs["version"]})).json()
                except httpx.HTTPStatusError as e:
                    print("resolve skipped:", e.response.json())
        if target == "closed" and cs["status"] == "resolved":
            ok(c.post(f"/returns/cases/{cs['id']}/close", headers=h, json={"version": cs["version"]}))

    # 4) a parcel nobody expected
    if not ok(c.get("/returns/cases", headers=h, params={"q": "DEMO-STRAY"})).json()["total"]:
        print("stray:", ok(c.post("/returns/receiving/scan", headers=h, json={"code": "DEMO-STRAY-1"})).json()["result"])

    ov = ok(c.get("/returns/reports/overview", headers=h, params={"date_from": (today - timedelta(days=30)).isoformat(), "date_to": today.isoformat()})).json()
    print("return rate:", ov["totals"]["return_rate"], "| cases:", ov["totals"]["cases"], "| restocked:", ov["totals"]["restocked_units"])
    print(f"\nReturns demo ready. Login: {a.email} / {a.password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
