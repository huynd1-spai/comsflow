"""Seed demo data for the Production module through the public API.

    uv run python scripts/seed_production.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Needs `scripts/seed_demo.py` to have run first (products, warehouse HN, supplier NCC-XUONG1). Idempotent: settings are only written when a
product has none, opening stock and orders only when the workspace has none yet. All numbers are fictional.
"""
import argparse
import sys
from datetime import date, timedelta

import httpx

SETTINGS = {  # code: (lead, safety, cover, moq, batch, supplier code, planned cost, auto)
    "MIU88": (12, 30, 30, 100, 50, "NCC-XUONG1", 32400, True),
    "MIU86": (10, 20, 25, 100, 50, "NCC-XUONG1", 28080, True),
    "MIU99": (14, 15, 30, 50, 25, "NCC-XUONG2", 30240, False),
    "MIU25": (21, 10, 30, 30, 10, "NCC-XUONG2", 115000, False),
    "MIU68": (14, 10, 30, 50, 10, "NCC-XUONG1", 34000, True),
}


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
    ok = lambda resp: (resp.raise_for_status(), resp)[1]  # noqa: E731
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731

    # master data this module needs (does nothing when seed_demo.py already created it)
    partners = {p["code"]: p for p in c.get("/master/partners", headers=h).json()}
    for code, name in (("NCC-XUONG1", "Xưởng may Phú Thọ"), ("NCC-XUONG2", "Xưởng may Bình Dương")):
        if code not in partners:
            partners[code] = ok(c.post("/master/partners", headers=h, json={"type": "supplier", "code": code, "name": name})).json()
    wh = {w["code"]: w for w in c.get("/master/warehouses", headers=h).json()}
    if "HN" not in wh:
        wh["HN"] = ok(c.post("/master/warehouses", headers=h, json={"code": "HN", "name": "Kho Hà Nội"})).json()
    have = {p["code"] for p in c.get("/master/products", headers=h).json()}
    for code in SETTINGS:
        if code not in have:
            ok(c.post("/master/products", headers=h, json={"code": code, "name": f"Sản phẩm {code}", "category": "Thời trang"}))

    # product settings
    cur = {x["product_code"]: x for x in c.get(f"/production/settings", headers=h).json()["items"]}
    for code, (lead, safety, cover, moq, batch, sup, cost, auto) in SETTINGS.items():
        if cur.get(code, {}).get("configured"):
            continue
        ok(c.put(f"/production/settings/{code}", headers=h, json={
            "lead_time_days": lead, "safety_stock_units": safety, "target_cover_days": cover, "moq": moq, "batch_size": batch,
            "default_supplier_partner_id": partners[sup]["id"], "planned_unit_cost": cost, "auto_enabled": auto}))
    print("settings ready")

    # opening stock (once) and sales outflow for the last 35 days (idempotent per day)
    mv = c.get("/inventory/movements", headers=h, params={"reason": "adjust", "limit": 1000}).json()
    if not any("Seed sản xuất" in x["note"] for x in mv):
        for code, qty in (("MIU88", 65), ("MIU86", 20), ("MIU99", 50), ("MIU25", 25), ("MIU68", 20)):
            ok(c.post("/inventory/adjust", headers=h, json={"product_code": code, "qty": qty, "warehouse_id": wh["HN"]["id"], "note": "Seed sản xuất: tồn đầu kỳ"}))
    ok(c.post("/inventory/sync-sales", headers=h, json={"date_from": d(-35), "date_to": d(0)}))

    # orders: only when none exist
    if c.get("/production/orders", headers=h).json()["total"] == 0:
        def order(sup, lines, due, start=None):
            return ok(c.post("/production/orders", headers=h, json={
                "supplier_partner_id": partners[sup]["id"], "warehouse_id": wh["HN"]["id"], "planned_start": start or d(-20), "due_date": due,
                "lines": [{"product_code": k, "qty_ordered": q, "unit_cost": cost} for k, q, cost in lines]})).json()

        def st(o, to):
            return ok(c.post(f"/production/orders/{o['id']}/status", headers=h, json={"status": to, "version": o["version"]})).json()

        def recv(o, qtys, days_ago, note=""):
            lines = [{"order_line_id": x["id"], "qty_received": qtys[x["product_code"]], "qty_rejected": 0, "note": note}
                     for x in o["lines"] if x["product_code"] in qtys]
            return ok(c.post("/production/receipts", headers=h, json={"production_order_id": o["id"], "received_at": f"{d(-days_ago)}T09:00:00+07:00",
                                                                      "lines": lines})).json()

        o1 = st(st(order("NCC-XUONG1", [("MIU88", 60, 32000), ("MIU86", 20, 27500)], d(-12), d(-30)), "issued"), "in_production")
        recv(o1, {"MIU88": 60, "MIU86": 20}, 10)                       # delivered 2 days after the due date (d-12) -> a late order
        o2 = st(order("NCC-XUONG2", [("MIU99", 60, 30000)], d(-5), d(-25)), "issued")
        recv(o2, {"MIU99": 60}, 8)                                     # on time
        o3 = st(st(order("NCC-XUONG1", [("MIU68", 150, 34000), ("MIU88", 60, 32400)], d(6), d(-9)), "issued"), "in_production")
        recv(o3, {"MIU68": 80, "MIU88": 20}, 2)                         # partial, still open
        st(order("NCC-XUONG2", [("MIU25", 40, 112000)], d(-4), d(-20)), "issued")   # overdue and nothing received
        order("NCC-XUONG1", [("MIU86", 150, 28080)], d(12), d(0))        # draft
        print("orders ready")

    run = ok(c.post("/production/auto-reorder/run", headers=h, json={})).json()
    print(f"auto reorder run #{run['run']['id']}: {len(run['orders'])} draft(s), {len(run['run']['skipped'])} skipped")
    print("Production demo ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
