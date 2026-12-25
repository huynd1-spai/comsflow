"""Seed demo data for the WMS module through the public API (idempotent).

    uv run python scripts/seed_wms.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Creates: a warehouse, carriers with tracking prefixes, staff + shifts + this week's schedule, a shift for the demo owner today,
wholesale orders, a parcel list due today (some linked to those orders), outbound scans (incl. a duplicate), one scan made
BEFORE its parcel was imported (matched automatically), one still waiting for its source, one blocked parcel, and handovers
(one confirmed with a carrier count one short, one confirmed without a count, one open). All data is fictional.
Re-running only adds what is missing (parcels are keyed by DEMO codes).
"""
import argparse
import io
import sys
from datetime import date, timedelta

import httpx
from openpyxl import Workbook

CARRIERS = [("SPX", "SPX Express", ["SPX"]), ("GHN", "Giao Hàng Nhanh", ["GHN"]), ("VTP", "Viettel Post", ["VTP"]), ("JNT", "J&T Express", ["JT"])]
STAFF = [("NV01", "Nguyễn Văn An"), ("NV02", "Trần Thị Bích"), ("NV03", "Lê Hoàng Cường")]
SHIFTS = [("Ca sáng", "07:00", "15:00"), ("Ca chiều", "15:00", "23:00")]
HEAD = ["Mã vận đơn", "Mã đơn hàng", "Đơn vị vận chuyển", "Ngày cần xuất"]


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
    me_id = r.json()["me"]["id"]

    def ok(resp, allow=(409,)):
        if resp.status_code >= 400 and resp.status_code not in allow:
            print(resp.request.method, resp.request.url, resp.status_code, resp.text[:500], file=sys.stderr)
            resp.raise_for_status()
        return resp

    # --- master data used by WMS
    wh = next((w for w in c.get("/master/warehouses", headers=h).json() if w["code"] == "KHO-HN"), None)
    if not wh:
        wh = ok(c.post("/master/warehouses", headers=h, json={"code": "KHO-HN", "name": "Kho Hà Nội", "address": "Hà Nội"})).json()
    existing = {p["code"]: p for p in c.get("/master/partners", headers=h, params={"type": "carrier"}).json()}
    carriers = {}
    for code, name, prefixes in CARRIERS:
        p = existing.get(code) or ok(c.post("/master/partners", headers=h, json={"type": "carrier", "code": code, "name": name})).json()
        carriers[code] = p
        if p.get("id") and not (p.get("extra") or {}).get("tracking_prefixes"):
            ok(c.put(f"/wms/carriers/{p['id']}/prefixes", headers=h, json={"tracking_prefixes": prefixes}))

    # --- staff, shifts, this week's schedule, and a running shift for the demo owner
    staff = {s["code"]: s for s in c.get("/wms/staff", headers=h).json()}
    linked = any(s.get("user_id") == me_id for s in staff.values())
    for i, (code, name) in enumerate(STAFF):
        if code not in staff:
            body = {"code": code, "name": name, "phone": f"090000{i:04d}"}
            if i == 0 and not linked:
                body["user_id"] = me_id  # the demo owner scans as NV01
            staff[code] = ok(c.post("/wms/staff", headers=h, json=body)).json()
    shifts = {s["name"]: s for s in c.get("/wms/shifts", headers=h).json()}
    for name, start, end in SHIFTS:
        if name not in shifts:
            shifts[name] = ok(c.post("/wms/shifts", headers=h, json={"name": name, "start_time": start, "end_time": end})).json()
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    for i in range(6):
        day = (monday + timedelta(days=i)).isoformat()
        for j, code in enumerate(("NV02", "NV03")):
            if "id" not in staff[code]:
                continue
            shift = shifts["Ca sáng" if (i + j) % 2 == 0 else "Ca chiều"]
            ok(c.post("/wms/schedule", headers=h, json={"date": day, "staff_id": staff[code]["id"], "shift_id": shift["id"], "warehouse_id": wh["id"]}))
    ok(c.post("/wms/shifts/start-self", headers=h, json={"warehouse_id": wh["id"]}), allow=())

    # --- parcels (only once)
    if c.get("/wms/shipments", headers=h, params={"q": "DEMO", "limit": 1}).json()["total"] > 0:
        print("WMS demo shipments already exist; skipping the shipment part.")
        return 0
    cust = ok(c.post("/master/partners", headers=h, json={"type": "customer", "code": "KH-WMS1", "name": "Cửa hàng Minh Anh"})).json()
    if "id" not in cust:
        cust = next(p for p in c.get("/master/partners", headers=h, params={"type": "customer"}).json() if p["code"] == "KH-WMS1")
    orders = []
    for i in range(6):
        d = (today - timedelta(days=i % 4)).isoformat()
        o = ok(c.post("/orders/sales", headers=h, json={"order_type": "wholesale", "date": d, "partner_id": cust["id"], "warehouse_id": wh["id"],
                                                        "lines": [{"product_code": "MIU88", "quantity": 5 + i, "unit_price": 95000}]}), allow=()).json()
        o = ok(c.post(f"/orders/sales/{o['id']}/status", headers=h, json={"status": "confirmed", "version": o["version"]}), allow=()).json()
        orders.append(o)

    def scan(code):
        return ok(c.post("/wms/scan", headers=h, json={"code": code, "warehouse_id": wh["id"]}), allow=()).json()

    early, waiting = "SPXDEMOEARLY01", "SPXDEMOWAIT001"
    assert scan(early)["result"] == "pending"      # scanned before the file arrives
    rows = [HEAD]
    codes = []
    for i in range(1, 25):
        pref = ["SPX", "GHN", "VTP", "SPX"][i % 4]
        code = f"{pref}DEMO{i:04d}"
        codes.append(code)
        order_no = orders[i - 1]["number"] if i <= 5 else (f"2600{i:05d}" if i % 3 else "")
        rows.append([code, order_no, "", today.isoformat()])
    rows.append([early, "", "", today.isoformat()])
    res = ok(c.post("/wms/shipments/import", headers=h, data={"dry_run": "false", "warehouse_id": str(wh["id"])},
                    files={"file": ("demo.xlsx", xlsx(rows))}), allow=()).json()

    # --- outbound scans: most parcels, one duplicate, one still waiting for its source, one blocked
    held = ok(c.get("/wms/shipments", headers=h, params={"q": codes[-1]}), allow=()).json()["items"][0]
    ok(c.post(f"/wms/shipments/{held['id']}/adjust", headers=h, json={"version": held["version"], "target": "blocked",
                                                                      "reason": "Khách đang yêu cầu đổi địa chỉ"}), allow=())
    for code in codes[:18]:
        scan(code)
    scan(codes[0])
    scan(codes[-1])
    scan(waiting)

    # --- handovers: carrier counted 1 less; no carrier count; still open
    def handover(carrier: str, picks: list[str], count_delta: int | None, confirm: bool = True):
        ho = ok(c.post("/wms/handovers", headers=h, json={"carrier_id": carriers[carrier]["id"], "warehouse_id": wh["id"], "note": "Chuyến demo"}), allow=()).json()
        for code in picks:
            ok(c.post(f"/wms/handovers/{ho['id']}/scan", headers=h, json={"code": code}), allow=())
        cur = ok(c.get(f"/wms/handovers/{ho['id']}", headers=h), allow=()).json()
        if confirm and cur["expected_count"] > 0:
            ok(c.post(f"/wms/handovers/{ho['id']}/confirm", headers=h, json={
                "version": cur["version"], "carrier_count": None if count_delta is None else cur["expected_count"] + count_delta,
                "note": "Shipper chỉ nhận thiếu 1 kiện, hẹn bổ sung" if count_delta else ""}), allow=())

    handover("SPX", [x for x in codes[:18] if x.startswith("SPX")], -1)
    handover("GHN", [x for x in codes[:18] if x.startswith("GHN")][:2], None)
    handover("VTP", [x for x in codes[:18] if x.startswith("VTP")][:1], None, confirm=False)
    print(f"WMS demo data ready: {len(codes) + 1} parcels ({res['reconciled_scans']} matched from an early scan, 1 scan still waiting), "
          f"{len(orders)} wholesale orders, staff/shifts/schedule and 3 handovers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
