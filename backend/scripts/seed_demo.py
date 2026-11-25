"""Seed a demo workspace through the public API (so it exercises the same rules as real use).

    uv run python scripts/seed_demo.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

All numbers are fictional test data. Re-running with the same email logs in and only adds what is missing.
"""
import argparse
import io
import random
import sys
from datetime import date, timedelta

import httpx
from openpyxl import Workbook

MIU25 = {"variants": [
    {"key": "AO", "name": "Áo", "unit": "áo", "aliases": ["áo lẻ", "lẻ áo"], "amount": 49000, "shirts": 1},
    {"key": "QUAN", "name": "Quần", "unit": "quần", "aliases": ["quần lẻ", "lẻ quần"], "amount": 66000, "pants": 1},
    {"key": "SET", "name": "Set bộ", "unit": "bộ", "aliases": ["set bộ", "bộ"], "price_mode": "components",
     "components": [{"key": "AO", "qty": 1}, {"key": "QUAN", "qty": 1}]}]}
MIU68 = {"variants": [
    {"key": "COC", "name": "Cộc tay", "aliases": ["cộc tay"], "amount": 34000, "shirts": 1, "quantity_mode": "sku-shirts"},
    {"key": "DAI", "name": "Dài tay", "aliases": ["dài tay"], "amount": 40000, "shirts": 1, "quantity_mode": "sku-shirts"}],
    "legacy_policy": {"enabled": True, "price_per_shirt": 34000, "variant_key": "COC"}}

TIKTOK_HEAD = ["Loại giao dịch", "Ngày tạo giao dịch", "ID đơn hàng/điều chỉnh", "Số tiền quyết toán ước tính", "Số lượng", "Tên sản phẩm",
               "Tên SKU", "Tổng doanh thu", "Tổng phụ sau giảm giá của người bán", "Tổng phụ của khoản hoàn tiền sau giảm giá của người bán",
               "Phí giao dịch ước tính", "Phí hoa hồng của TikTok Shop", "Phí xử lý đơn hàng"]
SHOPEE_HEAD = ["Mã đơn hàng", "Ngày đặt hàng", "Trạng Thái Đơn Hàng", "Tên sản phẩm", "Tên phân loại hàng", "SKU phân loại hàng", "Số lượng",
               "Tổng số tiền Người mua thanh toán", "Phí cố định", "Phí Dịch Vụ", "Phí xử lý giao dịch"]


def xlsx(rows):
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
    random.seed(7)
    c = httpx.Client(base_url=a.api + "/api", timeout=60)

    r = c.post("/auth/register", json={"email": a.email, "password": a.password, "full_name": "Demo Owner", "workspace_name": "ComsFlow Demo"})
    if r.status_code == 409:
        r = c.post("/auth/login", json={"email": a.email, "password": a.password})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    ok = lambda resp: (resp.raise_for_status(), resp)[1]  # noqa: E731

    # master data
    for key, cost in (("MIU88", 32400), ("MIU86", 28080), ("MIU99", 30240)):
        ok(c.put("/costs/unit", headers=h, json={"key": key, "cost": cost}))
    ok(c.put("/costs/structures", headers=h, json={"parent_code": "MIU25", "name": "Bộ MIU25", "structure": MIU25}))
    ok(c.put("/costs/structures", headers=h, json={"parent_code": "MIU68", "name": "Áo MIU68", "structure": MIU68}))

    today = date.today()
    start = today.replace(day=1)
    month_end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    days = [start + timedelta(days=i) for i in range((today - start).days + 1)] or [today]

    # TikTok "Sẽ quyết toán": skip day 3 on purpose so the manual backfill flow has something to show
    rows = [TIKTOK_HEAD]
    n = 100000
    for i, d in enumerate(days):
        if i == 2:
            continue
        for k in range(random.randint(2, 5)):
            n += 1
            qty = random.choice([1, 1, 2])
            sku = random.choice(["Đen M", "Trắng L", "2 Áo Đen", "Xám XL"])
            gmv = random.choice([129000, 159000, 189000]) * qty
            rows.append(["Đơn hàng", f"{d.isoformat()} 1{k}:00", str(n), round(gmv * 0.82), qty, f"Áo thun MIU{random.choice(['88', '86', '99'])}", sku, gmv, gmv, 0,
                         -round(gmv * 0.02), -round(gmv * 0.08), -2000])
    r = ok(c.post("/imports/preview", headers=h, data={"kind": "tiktok_settle"}, files={"file": (f"tiktok-{today:%Y%m}.xlsx", xlsx(rows))}))
    if r.json().get("duplicate_of"):
        print("TikTok file already imported; skipping")
    else:
        res = c.post("/imports/commit", headers=h, json={"stage_id": r.json()["stage_id"], "net_settlement_confirmed": True})
        print("tiktok import:", res.status_code, res.json().get("rows_total"))

    # TikTok VIDEO ads for the whole month
    camp = xlsx([["Tên chiến dịch", "Chi phí", "Doanh thu gộp", "Trạng thái chiến dịch"], ["GMV Max MIU88", 1_500_000, 9_000_000, "Đang chạy"],
                 ["GMV Max MIU86", 800_000, 4_000_000, "Đang chạy"]])
    r = ok(c.post("/imports/preview", headers=h, data={"kind": "tiktok_ads_video", "period_start": start.isoformat(), "period_end": today.isoformat()},
                  files={"file": ("video-ads.xlsx", camp)}))
    res = c.post("/imports/commit", headers=h, json={"stage_id": r.json()["stage_id"], "replace_overlaps": True, "allow_duplicate": True})
    print("video ads:", res.status_code)

    # Shopee Order.all
    srows = [SHOPEE_HEAD]
    for i, d in enumerate(days):
        for k in range(random.randint(1, 3)):
            n += 1
            srows.append([f"SP{n}", d.isoformat(), "Hoàn thành", "Áo MIU88", random.choice(["Đen", "Trắng"]), "", random.choice([1, 2]),
                          random.choice([119000, 149000]), 5000, 3000, 2000])
    r = ok(c.post("/imports/preview", headers=h, data={"kind": "shopee_orders"}, files={"file": (f"shopee-{today:%Y%m}.xlsx", xlsx(srows))}))
    res = c.post("/imports/commit", headers=h, json={"stage_id": r.json()["stage_id"], "allow_duplicate": True})
    print("shopee import:", res.status_code)

    # Retail: the SRS reference order + a draft with missing cost
    d0 = today.isoformat()
    ref = {"date": d0, "status": "completed", "customer_name": "Chị Lan", "phone": "0901234567", "payment_method": "Chuyển khoản",
           "lines": [{"product_code": "MIU25", "variation": "Set bộ", "quantity": 1, "unit_price": 200000, "discount_type": "percent", "discount_value": 10},
                     {"product_code": "MIU68", "variation": "Cộc tay 2 Áo", "quantity": 2, "unit_price": 100000, "discount_type": "amount", "discount_value": 10000}],
           "discount_type": "percent", "discount_value": 5, "shipping_charged": 20000, "shipping_cost": 25000, "other_cost": 5000, "paid_amount": 100000}
    print("retail ref:", c.post("/retail/orders", headers=h, json=ref).status_code)
    draft = {"date": d0, "status": "draft", "customer_name": "Khách chưa có giá vốn", "lines": [{"product_code": "NEW01", "quantity": 1, "unit_price": 90000}]}
    print("retail draft:", c.post("/retail/orders", headers=h, json=draft).status_code)

    # Expenses
    exps = [
        {"kind": "fixed", "name": "Thuê mặt bằng kho", "category": "Vận hành", "period_start": start.isoformat(), "period_end": month_end.isoformat(), "amount": 6_000_000, "status": "approved",
         "allocation_basis": "days", "allocation_shares": {"tiktok": 40, "shopee": 40, "retail": 20}},
        {"kind": "variable", "name": "Phí đóng gói", "category": "Vận hành", "driver": "order", "unit_amount": 1000, "channels": ["tiktok", "shopee", "retail"], "status": "approved"},
        {"kind": "variable", "name": "Hoa hồng cộng tác viên 2%", "category": "Marketing", "driver": "revenue", "rate_percent": 2, "channels": ["retail"], "status": "approved"},
    ]
    names = {e["name"] for e in exps}
    for old in c.get("/expenses", headers=h).json():
        if old["name"] in names:  # re-seed replaces the demo expenses instead of duplicating them
            c.delete(f"/expenses/{old['id']}", headers=h)
    for e in exps:
        print("expense:", c.post("/expenses", headers=h, json=e).status_code)

    # Manual backfill for the skipped TikTok day
    if len(days) > 2:
        m = {"date": days[2].isoformat(), "source_note": "Seller Center - xuất tay ngày bị thiếu", "gmv": 1_200_000, "settle": 980_000,
             "cogs": 310_000, "ads": 0, "shirts": 9, "orders": 8}
        print("manual day:", c.put("/pnl/manual-days", headers=h, json=m).status_code)

    # Master data: products (linked to cost structures), shops, warehouse, partners
    prods = [("MIU25", "Bộ MIU25", [("MIU25-SET", "Set bộ", 200000), ("MIU25-AO", "Áo lẻ", 99000), ("MIU25-QUAN", "Quần lẻ", 129000)]),
             ("MIU68", "Áo MIU68", [("MIU68-COC", "Cộc tay", 100000), ("MIU68-DAI", "Dài tay", 120000)]),
             ("MIU88", "Áo thun MIU88", [("MIU88-DEN-M", "Đen M", 129000)]), ("MIU86", "Áo thun MIU86", []), ("MIU99", "Áo thun MIU99", [])]
    have = {p["code"] for p in c.get("/master/products", headers=h).json()}
    for code, name, skus in prods:
        if code not in have:
            c.post("/master/products", headers=h, json={"code": code, "name": name, "category": "Thời trang",
                   "skus": [{"sku_code": a, "variation": b, "list_price": p} for a, b, p in skus]}).raise_for_status()
    have = {x["code"] for x in c.get("/master/shops", headers=h).json()}
    for ch, code, name in (("tiktok", "TT-COMSMIU", "ComsMiu TikTok Shop"), ("shopee", "SP-COMSMIU", "ComsMiu Shopee Mall"), ("retail", "BL-HN", "Cửa hàng Hà Nội")):
        if code not in have:
            c.post("/master/shops", headers=h, json={"channel": ch, "code": code, "name": name}).raise_for_status()
    wh = {w["code"]: w for w in c.get("/master/warehouses", headers=h).json()}
    if "HN" not in wh:
        wh["HN"] = c.post("/master/warehouses", headers=h, json={"code": "HN", "name": "Kho Hà Nội", "address": "Cầu Giấy, Hà Nội",
                          "locations": [{"code": "A1", "name": "Kệ A1"}, {"code": "A2", "name": "Kệ A2"}, {"code": "RET", "name": "Khu hàng hoàn"}]}).json()
    partners = {p["code"]: p for p in c.get("/master/partners", headers=h).json()}
    for t, code, name, extra in (("customer", "KH-DAILY-AN", "Đại lý An", {}), ("koc", "KOC-LINH", "KOC Linh Beauty", {"tiktok_handle": "@linhbeauty", "commission_percent": 10}),
                                 ("agency", "AG-VIET", "Agency Việt Media", {}), ("supplier", "NCC-XUONG1", "Xưởng may Phú Thọ", {}), ("carrier", "DVVC-GHN", "Giao Hàng Nhanh", {})):
        if code not in partners:
            partners[code] = c.post("/master/partners", headers=h, json={"type": t, "code": code, "name": name, "extra": extra}).json()
    # wholesale + internal orders
    if not c.get("/orders/sales", headers=h).json():
        print("wholesale:", c.post("/orders/sales", headers=h, json={
            "order_type": "wholesale", "date": d0, "partner_id": partners["KH-DAILY-AN"]["id"], "warehouse_id": wh["HN"]["id"],
            "lines": [{"product_code": "MIU25", "variation": "Set bộ", "quantity": 20, "unit_price": 170000, "discount_type": "percent", "discount_value": 3}],
            "shipping_charged": 50000, "paid_amount": 1_000_000}).status_code)
        print("internal:", c.post("/orders/sales", headers=h, json={
            "order_type": "internal", "date": d0, "partner_id": partners["KOC-LINH"]["id"], "purpose": "Gửi mẫu cho KOC",
            "lines": [{"product_code": "MIU68", "variation": "Cộc tay 2 Áo", "quantity": 2, "unit_price": 0}]}).status_code)

    print(f"\nDemo ready. Login: {a.email} / {a.password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
