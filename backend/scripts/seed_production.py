"""Seed demo data for the Production module through the public API.

    uv run python scripts/seed_production.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Meant to run after `scripts/seed_demo.py` (same demo workspace). Idempotent: SKUs, sales, stock and orders are only
created when the workspace has none of them yet. All numbers, workshops and order ids are fictional.
"""
import argparse
import io
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
from openpyxl import Workbook

VN = timezone(timedelta(hours=7))
CATALOGUE = {  # code: (name, colours, sizes, goods type)
    "MIU88": ("Áo thun MIU88", ["Đen", "Trắng"], ["S", "M", "L", "XL"], "Trơn"),
    "MIU66": ("Áo phối MIU66", ["Trắng (phối tay đen)", "Xám (phối tay xanh than)"], ["S", "M", "L"], "In"),
    "MIU37": ("Áo MIU37", ["Đen (phối hồng)", "Ghi tây (phối nâu)"], ["M", "L", "XL"], "In"),
}
SALES_HEAD = ["Order ID", "Order Status", "Cancelation/Return Type", "SKU ID", "Seller SKU", "Product Name", "Variation", "Quantity",
              "Sku Quantity of return", "Created Time"]
SELLING = [  # (code, variation as TikTok writes it, units per day)
    ("MIU88", "Đen, M", 9), ("MIU88", "Đen, L", 6), ("MIU88", "Trắng, M", 4), ("MIU66", "Trắng phối đen, S", 3),
    ("MIU66", "Trắng phối đen, M", 7), ("MIU66", "Xám đậm phối xanh than, L", 2), ("MIU37", "Đen, M", 5), ("MIU37", "Ghi tây, L", 2),
]


def sales_file(today: date) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "OrderSKUList"
    ws.append(SALES_HEAD)
    n = 0
    for back in range(10, 0, -1):
        day = today - timedelta(days=back)
        for code, variation, units in SELLING:
            n += 1
            qty = units + (2 if back <= 2 else 0)
            ws.append([f"DEMO{day:%Y%m%d}{n:04d}", "Đã hoàn tất", "", f"SKU{n:05d}", code, f"Áo {code} demo", variation, str(qty), "0",
                       day.strftime("%d/%m/%Y 10:00:00")])
    ws.append(["DEMO-COMBO", "Đã hoàn tất", "", "SKU-C", "MIU88", "Áo MIU88 demo", "Combo 3 áo, M", "4", "0",
               (today - timedelta(days=2)).strftime("%d/%m/%Y 11:00:00")])
    ws.append(["DEMO-CANCEL", "Đã hủy", "", "SKU-H", "MIU88", "Áo MIU88 demo", "Đen, M", "3", "0",
               (today - timedelta(days=2)).strftime("%d/%m/%Y 11:00:00")])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def stock_file(today: date, skus: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Mã sản phẩm", "Màu", "Ngày kiểm", "S", "M", "L", "XL"])
    groups: dict[tuple, dict] = {}
    for v in skus:
        groups.setdefault((v["product_code"], v["color"]), {})[v["size"]] = v
    for n, ((code, color), sizes) in enumerate(sorted(groups.items())):
        ws.append([code, color, (today - timedelta(days=1)).strftime("%d/%m/%Y"),
                   *[(12 + 7 * ((n + i) % 4)) if s in sizes else "" for i, s in enumerate(["S", "M", "L", "XL"])]])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--email", default="demo@example.com")
    ap.add_argument("--password", default="demo-pass-123")
    a = ap.parse_args()
    c = httpx.Client(base_url=a.api + "/api", timeout=60)
    r = c.post("/auth/login", json={"email": a.email, "password": a.password})
    if r.status_code != 200:
        r = c.post("/auth/register", json={"email": a.email, "password": a.password, "full_name": "Demo Owner", "workspace_name": "ComsFlow Demo"})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}

    def call(method: str, url: str, **kw):
        res = c.request(method, "/production" + url, headers={**h, **kw.pop("extra_headers", {})}, **kw)
        if res.status_code >= 400:
            raise SystemExit(f"{method} {url} -> {res.status_code}: {res.text}")
        return res.json() if res.content else None

    now = datetime.now(VN)
    today = now.date()

    items = call("GET", "/forecast")["items"]
    if not items:
        for code, (name, colors, sizes, goods) in CATALOGUE.items():
            call("POST", "/catalogue", json={"mode": "new", "product_code": code, "name": name, "colors": colors, "sizes": sizes, "goods_type": goods})
        pv = call("POST", "/sales/preview", data={"period_start": (today - timedelta(days=10)).isoformat(), "period_end": (today - timedelta(days=1)).isoformat(),
                                                  "exported_at": f"{today.isoformat()}T00:05:00+07:00", "mode": "replace"},
                  files={"file": ("demo-orders.xlsx", sales_file(today))})
        call("POST", f"/sales/{pv['id']}/confirm")
        call("POST", "/sales/sync", json={"mode": "2"})
        skus = call("GET", "/forecast")["items"]
        st = call("POST", "/stock/preview", data={"blank_as_zero": "true"}, files={"file": ("demo-ton-kho.xlsx", stock_file(today, skus))})
        call("POST", f"/stock/{st['id']}/confirm")
        for code in ("MIU88", "MIU66"):
            call("POST", "/variants/bulk-stage", json={"product_code": code, "health": "Tăng trưởng"})
        for v in call("GET", "/forecast")["items"]:
            if v["product_code"] == "MIU37" and v["size"] == "XL":
                call("PUT", f"/variants/{v['id']}", json={"version": v["version"], "pilot_qty": 20})
        print("catalogue, sales and stock ready")
    skus = {(v["product_code"], v["color"], v["size"]): v for v in call("GET", "/forecast")["items"]}

    if not call("GET", "/orders") and not call("GET", "/orders", params={"deleted": True}):
        def make(code, supplier, status, days_ago, due_in, lines):
            return call("POST", "/orders", json={
                "code": code, "supplier": supplier, "requested_by": "Chị Lan (demo)", "status": status,
                "ordered_at": (now - timedelta(days=days_ago)).isoformat(), "delivery": (today + timedelta(days=due_in)).isoformat(),
                "notes": "Dữ liệu demo", "lines": [{"variant_id": skus[k]["id"], "qty": q, "priority": p} for k, q, p in lines]})

        def receive(order, quantities, day_back=0, note=""):
            by = {(x["sku"], x["color"], x["size"]): x["id"] for x in order["lines"]}
            call("POST", f"/orders/{order['id']}/receipts", extra_headers={"Idempotency-Key": uuid.uuid4().hex},
                 json={"version": order["version"], "date": (today - timedelta(days=day_back)).isoformat(), "note": note,
                       "lines": [{"line_id": by[k], "qty": q} for k, q in quantities]})
            return call("GET", f"/orders/{order['id']}")

        black_m, black_l = ("MIU88", "Đen", "M"), ("MIU88", "Đen", "L")
        white_s, white_m = ("MIU66", "Trắng (phối tay đen)", "S"), ("MIU66", "Trắng (phối tay đen)", "M")
        a1 = make("LSX-DEMO-01", "Xưởng may Phú Thọ (demo)", "Đang sản xuất", 12, -2, [(black_m, 40, "CẤP BÁCH"), (black_l, 30, "THƯỜNG")])
        receive(a1, [(black_m, 25)], 4, "Giao đợt 1, thiếu size L")
        a2 = make("LSX-DEMO-02", "Xưởng may Bình Dương (demo)", "Đã xác nhận", 9, 3, [(white_s, 20, "ƯU TIÊN"), (white_m, 30, "ƯU TIÊN")])
        receive(a2, [(white_s, 23), (white_m, 12)], 1, "Cắt tròn cây vải nên dư size S")
        make("LSX-DEMO-03", "Xưởng may Phú Thọ (demo)", "Đã gửi xưởng", 3, 7, [(black_m, 50, "THƯỜNG")])
        make("LSX-DEMO-04", "Xưởng may Bình Dương (demo)", "Nháp", 1, 14, [(("MIU37", "Đen (phối hồng)", "M"), 60, "THƯỜNG")])
        old = make("LSX-DEMO-05", "Xưởng may Phú Thọ (demo)", "Tạm dừng", 15, 1, [(black_l, 15, "THƯỜNG")])
        call("POST", f"/orders/{old['id']}/delete", json={"version": old["version"], "reason": "Demo: lập trùng lệnh"})

        # one confirmed incoming slip: part fills open orders, part is kept as "not matched to an order"
        draft = call("POST", "/incoming")

        def cell(key, qty, mode="auto"):
            return {"id": uuid.uuid4().hex, "sku": key[0], "color": key[1], "size": key[2], "qty": qty, "bag": "1", "variant_id": skus[key]["id"],
                    "order_id": None, "remember": False, "mode": mode, "excess_order_id": None}

        form = {"date": today.isoformat(), "note": "Phiếu demo", "supplier": "Xưởng may Phú Thọ (demo)", "include_drafts": False,
                "include_paused": False, "rows": [cell(black_m, 30), cell(("MIU88", "Trắng", "M"), 6, "unmatched")]}
        plan = call("POST", f"/incoming/{draft['id']}/allocate", json={"version": draft["version"], "form": form})
        call("POST", f"/incoming/{draft['id']}/confirm", json={"version": draft["version"], "form": form, "checked": True,
                                                                "accept_unmatched": True, "preview_id": plan["id"], "orders": plan["orders"]})
        # reconcile "incoming" from the live orders, as the team does after receiving
        rec = call("POST", "/inbound/preview", json={"ids": [v["id"] for v in skus.values()]})
        call("POST", f"/inbound/{rec['id']}/confirm")
        print("orders, receipts and one incoming slip ready")
    print("production seed done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
