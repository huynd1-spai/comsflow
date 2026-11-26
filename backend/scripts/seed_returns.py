"""Seed demo data for the Returns module (Hàng hoàn) through the public API.

    uv run python scripts/seed_returns.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Works on its own; with `seed_demo.py` first, the month's orders give the return rate something to divide by. Imports a
fictional marketplace return file (one request per case), receives some parcels, inspects them, restocks good units, opens a
claim and leaves one unexpected parcel waiting for its source. Idempotent: re-importing creates nothing and every case is
only moved forward when it has not been touched yet. All numbers are fictional.
"""
import argparse
import io
import sys
from datetime import date, datetime, timedelta

import httpx
from openpyxl import Workbook

HEAD = ["Return Order ID", "Order ID", "SKU ID", "Seller SKU", "Product Name", "SKU Name", "Return Quantity",
        "Original Logistics Tracking ID", "Return Logistics Tracking ID", "Return Logistics Provider", "Time Requested",
        "Return Status", "Return Sub Status", "Return Type", "Order Amount", "Return unit price", "Return Reason"]
# n, seller sku, variation, qty, days ago, carrier, reason, target
PLAN = [
    (1, "MIU88", "Đen", 2, 20, "SPX Express", "Change of mind", "done"),
    (2, "MIU86", "Trắng, L", 1, 18, "Giao Hàng Nhanh", "Does not fit", "restocked"),
    (3, "MIU99", "Xám, XL", 3, 14, "SPX Express", "Defective item", "damaged"),
    (4, "MIU88", "Đen, M", 1, 12, "SPX Express", "Damaged", "claim"),
    (5, "MIU25-SET", "Set bộ", 1, 6, "J&T Express", "Change of mind", "received"),
    (6, "MIU88", "Trắng", 2, 9, "SPX Express", "Wrong item", "short"),
    (7, "MIU68-COC", "Cộc tay", 1, 3, "Giao Hàng Nhanh", "Not as described", "received"),
    (8, "MIU86", "Đen, M", 1, 15, "SPX Express", "Wrong size", "overdue"),
    (9, "MIU99", "Đen, L", 2, 11, "J&T Express", "Item too big or too small", "waiting"),
    (10, "MIU88", "Xám", 1, 2, "SPX Express", "Change of mind", "waiting"),
]


# each carrier gets its own demo prefix, so a code never contradicts the carrier written in the file
PREFIX = {"SPX Express": "SPXRDEMO", "Giao Hàng Nhanh": "GHNRDEMO", "J&T Express": "JTRDEMO"}


def tracking(n: int) -> str:
    return f"{PREFIX[next(p[5] for p in PLAN if p[0] == n)]}{n:04d}"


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

    def ok(resp):
        if resp.status_code >= 400:
            print(resp.request.method, resp.request.url, resp.status_code, resp.text[:500], file=sys.stderr)
            resp.raise_for_status()
        return resp.json()

    ok(c.get("/returns/config", headers=h))
    today = date.today()
    warehouses = ok(c.get("/master/warehouses", headers=h))
    wh = next((w for w in warehouses if w["code"] in ("HN", "KHO-HN")), None) or \
        ok(c.post("/master/warehouses", headers=h, json={"code": "KHO-HN", "name": "Kho Hà Nội"}))
    ok(c.post("/wms/shifts/start-self", headers=h, json={"warehouse_id": wh["id"]}))

    # 1) the marketplace return file (re-importing the same content changes nothing)
    def when(days: int) -> str:
        return datetime.combine(today - timedelta(days=days), datetime.min.time()).replace(hour=10).strftime("%d/%m/%Y %H:%M:%S")

    rows = [HEAD] + [[f"40000000000000{n:05d}", f"58600000000000{n:05d}", f"17000000000000{n:05d}", sku, f"Sản phẩm {sku}", variation,
                      str(qty), f"8620000{n:05d}", tracking(n), carrier, when(ago), "Request approved", "", "Return and refund",
                      "199.000", "99.000", reason] for n, sku, variation, qty, ago, carrier, reason, _ in PLAN]
    data = xlsx(rows)
    form = {"kind": "customer_return", "channel": "tiktok", "shop": "MIU Demo", "warehouse_id": str(wh["id"])}
    files = lambda: {"file": ("hoan-demo.xlsx", data)}  # noqa: E731
    preview = ok(c.post("/returns/import/preview", headers=h, data=form, files=files()))
    print("file preview:", {k: preview["summary"][k] for k in ("rows", "valid", "errors", "new_requests", "existing_requests")})
    res = ok(c.post("/returns/import/commit", headers=h, data={**form, "fingerprint": preview["fingerprint"]}, files=files()))
    print("file import:", {k: res[k] for k in ("reused", "created", "updated")})

    # 2) move untouched demo cases forward
    def find(n: int):
        found = ok(c.get("/returns/cases", headers=h, params={"q": tracking(n), "limit": 5}))["items"]
        return ok(c.get(f"/returns/cases/{found[0]['id']}", headers=h)) if found else None

    def inspect(case, condition: str, counted: list[int], note: str, good: int | None = None):
        items = [i for i in case["items"] if i["active"]]
        body = {"version": case["version"], "condition": condition, "note": note, "location": "Kệ hoàn A",
                "items": [{"id": i["id"], "quantity": q, **({"qty_good": good} if good is not None else {})} for i, q in zip(items, counted)]}
        return ok(c.post(f"/returns/cases/{case['id']}/inspection", headers=h, json=body))["case"]

    for n, _sku, _v, qty, _ago, _carrier, _reason, target in PLAN:
        case = find(n)
        if case is None or case["has_receipt"] or case["expected_at"]:
            continue
        if target == "waiting":
            continue
        if target == "overdue":
            ok(c.put(f"/returns/cases/{case['id']}", headers=h, json={"version": case["version"], "note": "Hãng hẹn giao hàng hoàn",
                                                                      "expected_at": (today - timedelta(days=5)).isoformat()}))
            continue
        ok(c.post("/returns/receiving/scan", headers=h, json={"code": tracking(n), "warehouse_id": wh["id"]}))
        if target == "received":
            continue
        case = find(n)
        if target in ("done", "restocked"):
            case = inspect(case, "full", [qty], "Nguyên vẹn, còn tag")
            item = case["items"][0]
            case = ok(c.post(f"/returns/cases/{case['id']}/items/{item['id']}/restock", headers=h, json={"version": case["version"]}))["case"]
            if target == "done":
                ok(c.put(f"/returns/cases/{case['id']}", headers=h, json={"version": case["version"], "note": "Đã nhập kho và đóng hồ sơ",
                                                                          "processing_status": "completed"}))
        elif target == "damaged":
            inspect(case, "damaged", [qty], "Lỗi đường may, chuyển sửa", good=0)
        elif target == "short":
            inspect(case, "short", [qty - 1], "Thiếu 1 sản phẩm so với yêu cầu")
        elif target == "claim":
            case = inspect(case, "torn", [qty], "Hộp móp, hàng rách khi giao", good=0)
            ok(c.post(f"/returns/cases/{case['id']}/claims", headers=h, json={
                "version": case["version"], "status": "submitted", "reason": "Hàng rách do vận chuyển, đã gửi ảnh và biên bản",
                "responsible_party": "carrier", "carrier_name": "SPX Express", "requested": 129000}))

    # 3) a parcel nobody has a source for yet
    stray = "SPXSTRAYDEMO01"
    if not ok(c.get("/returns/receipts", headers=h, params={"q": stray}))["total"]:
        print("stray parcel:", ok(c.post("/returns/receiving/scan", headers=h, json={"code": stray, "warehouse_id": wh["id"]}))["outcome"])

    ov = ok(c.get("/returns/reports/overview", headers=h, params={"date_from": (today - timedelta(days=30)).isoformat(), "date_to": today.isoformat()}))
    ops = ok(c.get("/returns/reports/operations", headers=h))
    print("cases:", ops["totals"]["total"], "| received:", ops["totals"]["received"], "| needs check:", ops["totals"]["needs_check"],
          "| restocked units:", ov["totals"]["restocked_units"])
    print(f"\nReturns demo ready. Login: {a.email} / {a.password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
