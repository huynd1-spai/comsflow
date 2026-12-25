"""Seed demo data for the Production module through the public API: sample -> locked version -> order -> receiving ->
QC -> defect case with repair, re-inspection and a replacement approval.

    uv run python scripts/seed_production.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Meant to run after `scripts/seed_demo.py` (same demo workspace). Idempotent: SKUs, sales and stock are only created when
there is no SKU, samples when there is no sample, and the order flow when the code LSX-MAU-01 does not exist yet.
All numbers, workshops, pictures and order ids are fictional.
"""
import argparse
import io
import struct
import sys
import uuid
import zlib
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
    codes = {o["code"] for o in call("GET", "/orders")} | {o["code"] for o in call("GET", "/orders", params={"deleted": True})}
    if "LSX-MAU-01" in codes:
        print("production seed done (flow data already present)")
        return 0

    # ---------------- 01 samples: an idea, one in acceptance, three locked standards and a new draft version
    def png(rgb: tuple[int, int, int], size: int = 96) -> bytes:
        """A small solid-colour picture with a lighter stripe: synthetic stand-in for a photo."""
        row = lambda y: b"\x00" + bytes(min(255, c + 60) if size // 3 <= y < size // 2 else c for _ in range(size) for c in rgb)  # noqa: E731
        chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"".join(row(y) for y in range(size)))) + chunk(b"IEND", b""))

    def sample_detail(sid):
        return call("GET", f"/samples/{sid}")

    def draft_version(sid):
        return next(v for v in reversed(sample_detail(sid)["versions"]) if v["state"] == "draft")

    def add_file(sid, kind, rgb, color=""):
        v = draft_version(sid)
        call("POST", f"/sample-versions/{v['id']}/files", data={"version": str(v["version"]), "kind": kind, "color": color},
             files=[("files", (f"{kind}.png", png(rgb), "image/png"))])

    def fill(sid, color, sizes):
        add_file(sid, "reference", (40, 40, 48), color)
        add_file(sid, "actual", (70, 70, 80), color)
        add_file(sid, "measure_guide", (180, 120, 60))
        v = draft_version(sid)
        guide = next(f["id"] for f in v["files"] if f["kind"] == "measure_guide")
        table = {"A": ("Dài áo", "Trải phẳng, từ đỉnh vai đến gấu", [62, 64, 66, 68]),
                 "B": ("Ngang ngực", "Đo phẳng dưới nách", [48, 50, 52, 54]),
                 "C": ("Dài tay", "Theo ảnh hướng dẫn", [20, 21, 22, 23])}
        measurements = [{"code": code, "name": name, "method": method, "unit": "cm", "mode": "phẳng", "guide_file_id": guide,
                         "sizes": {s: {"nominal": str(values[["S", "M", "L", "XL"].index(s)]), "minus": "0.5", "plus": "0.5"} for s in sizes}}
                        for code, (name, method, values) in table.items()]
        checklist = [{"code": "NQ1", "text": "Đường may thẳng, không bỏ mũi"}, {"code": "NQ2", "text": "Màu / hình in đúng ảnh chuẩn"}]
        call("PUT", f"/sample-versions/{v['id']}", json={"version": v["version"], "content": {
            "material": "Cotton 100% (số liệu giả lập)", "weight": "220 gsm", "colors": [color], "sizes": sizes,
            "measurements": measurements, "checklist": checklist,
            "sample_check": [{"code": c["code"], "result": "ok"} for c in checklist]}})

    def move(sid, status, reason=""):
        call("POST", f"/samples/{sid}/status", json={"version": sample_detail(sid)["version"], "status": status, "reason": reason})

    def lock_sample(sid, note="Đạt nghiệm thu (demo)"):
        v = draft_version(sid)
        call("POST", f"/sample-versions/{v['id']}/approve", json={"version": v["version"], "note": note},
             extra_headers={"Idempotency-Key": uuid.uuid4().hex})

    def sample(name, code, color, sizes, stage, **header):
        s = call("POST", "/samples", json={"name": name, "product_code": code, "goods_type": CATALOGUE[code][3] if code else None, **header})
        if stage == "idea":
            return s["id"]
        move(s["id"], "Đang làm mẫu")
        fill(s["id"], color, sizes)
        move(s["id"], "Nghiệm thu mẫu")
        if stage == "locked":
            lock_sample(s["id"])
        return s["id"]

    if call("GET", "/samples")["total"] == 0:
        black = sample("Áo thun MIU88 Đen", "MIU88", "Đen", ["S", "M", "L", "XL"], "locked", season="Hè 2027", workshop="Xưởng may Phú Thọ (demo)")
        sample("Áo thun MIU88 Trắng", "MIU88", "Trắng", ["S", "M", "L", "XL"], "locked", season="Hè 2027")
        sample("Áo phối MIU66 Trắng tay đen", "MIU66", "Trắng (phối tay đen)", ["S", "M", "L"], "locked")
        sample("Áo MIU37 Ghi tây", "MIU37", "Ghi tây (phối nâu)", ["M", "L", "XL"], "review")
        sample("Ý tưởng áo khoác nhẹ (demo)", "", "", [], "idea", temp_code="TAM-AK-01", category="Áo khoác")
        call("POST", f"/samples/{black}/market-notes", json={
            "source": "Quan sát tay trên sàn (số liệu giả lập)", "observed_on": (today - timedelta(days=3)).isoformat(),
            "confidence": "thấp", "competitor": "Shop tham khảo A", "price": 159000, "observed_sold": 1200,
            "comment": "Ước tính, không tính vào nhịp bán"})
        call("POST", f"/samples/{black}/versions", json={"version": sample_detail(black)["version"], "reason": "Chỉnh dài tay theo góp ý khách (demo)"})
        print("samples ready")

    # ---------------- 02 orders: drafts, the confirmation gate and delivery batches
    def get_order(oid):
        return call("GET", f"/orders/{oid}")

    def make(code, supplier, days_ago, due_in, lines, confirm=True, batches=None):
        o = call("POST", "/orders", json={
            "code": code, "supplier": supplier, "requested_by": "Chị Lan (demo)", "status": "Nháp",
            "ordered_at": (now - timedelta(days=days_ago)).isoformat(), "delivery": (today + timedelta(days=due_in)).isoformat(),
            "notes": "Dữ liệu demo", "lines": [{"variant_id": skus[k]["id"], "qty": q, "priority": p} for k, q, p in lines]})
        if batches:
            line = o["lines"][0]["id"]
            o = call("PUT", f"/orders/{o['id']}/schedule", json={"version": o["version"], "reason": "Lịch xưởng cam kết (demo)", "lines": [
                {"line_id": line, "batches": [{"qty": q, "due": (today + timedelta(days=d)).isoformat()} for q, d in batches]}]})
        if confirm:
            o = call("POST", f"/orders/{o['id']}/confirm", json={"version": o["version"], "reason": "Duyệt sản xuất (demo)", "status": "Đang sản xuất"})
        return o

    def receive(order, quantities, day_back=0, note=""):
        order = get_order(order["id"])
        by = {(x["sku"], x["color"], x["size"]): x["id"] for x in order["lines"]}
        call("POST", f"/orders/{order['id']}/receipts", extra_headers={"Idempotency-Key": uuid.uuid4().hex},
             json={"version": order["version"], "date": (today - timedelta(days=day_back)).isoformat(), "note": note,
                   "lines": [{"line_id": by[k], "qty": q} for k, q in quantities]})
        return get_order(order["id"])

    black_m, black_l = ("MIU88", "Đen", "M"), ("MIU88", "Đen", "L")
    white_s, white_m = ("MIU66", "Trắng (phối tay đen)", "S"), ("MIU66", "Trắng (phối tay đen)", "M")
    a1 = make("LSX-MAU-01", "Xưởng may Phú Thọ (demo)", 12, -1, [(black_m, 100, "CẤP BÁCH")], batches=[(100, -1)])
    receive(a1, [(black_m, 60)], 1, "Giao đợt 1, đúng hẹn")
    receive(a1, [(black_m, 40)], 0, "Giao nốt, trễ 1 ngày")
    a2 = make("LSX-MAU-02", "Xưởng may Bình Dương (demo)", 9, 3, [(white_s, 20, "ƯU TIÊN"), (white_m, 30, "ƯU TIÊN")])
    receive(a2, [(white_s, 23), (white_m, 12)], 0, "Cắt tròn cây vải nên dư size S")
    a3 = make("LSX-MAU-03", "Xưởng may Phú Thọ (demo)", 3, 7, [(black_m, 50, "THƯỜNG")], batches=[(25, 3), (25, 7)])
    make("LSX-MAU-04", "Xưởng may Bình Dương (demo)", 1, 14, [(("MIU37", "Đen (phối hồng)", "M"), 60, "THƯỜNG")], confirm=False)
    old = make("LSX-MAU-05", "Xưởng may Phú Thọ (demo)", 15, 1, [(black_l, 15, "THƯỜNG")], confirm=False)
    call("POST", f"/orders/{old['id']}/delete", json={"version": old["version"], "reason": "Demo: lập trùng lệnh"})

    # ---------------- 03 receiving: part goes to an open order, part is kept as "not matched to an order". The order is
    # chosen by hand: a database that also holds older orders (without a standard) rightly refuses to guess.
    draft = call("POST", "/incoming")

    def cell(key, qty, mode="manual", order_id=None):
        return {"id": uuid.uuid4().hex, "sku": key[0], "color": key[1], "size": key[2], "qty": qty, "bag": "", "variant_id": skus[key]["id"],
                "order_id": order_id, "remember": False, "mode": mode, "excess_order_id": None}

    form = {"date": today.isoformat(), "note": "Phiếu demo", "supplier": "Xưởng may Phú Thọ (demo)", "include_drafts": False,
            "include_paused": False, "rows": [cell(black_m, 20, order_id=a3["id"]), cell(("MIU88", "Trắng", "M"), 6, "unmatched")]}
    plan = call("POST", f"/incoming/{draft['id']}/allocate", json={"version": draft["version"], "form": form})
    call("POST", f"/incoming/{draft['id']}/confirm", json={"version": draft["version"], "form": form, "checked": True,
                                                            "accept_unmatched": True, "preview_id": plan["id"], "orders": plan["orders"]})

    # ---------------- 03 QC and 04 defects: the 100 / 90 / 10 example, then 10 sent, 6 back, 5 accepted, 1 again
    def sources_of(order):
        return [s for s in call("GET", "/sources", params={"state": "all"})["items"] if s["order_id"] == order["id"] and s["id"]]

    def inspect(source_ids, totals=None, lines=None, **extra):
        batch = call("POST", "/qc-batches", json={"source_ids": source_ids, **extra})
        if lines is None:
            preview = call("POST", "/qc-batches/allocate-preview", json={"source_ids": source_ids, "totals": totals})
            lines = [{k: x[k] for k in ("source_id", "checked_qty", "dispositions")} for x in preview["lines"]]
        if any(d["disposition"] != "accept" for x in lines for d in x["dispositions"]):
            batch = call("POST", f"/qc-batches/{batch['id']}/files", data={"version": str(batch["version"]), "kind": "defect_photo"},
                         files=[("files", ("anh-loi.png", png((150, 40, 40)), "image/png"))])
        size = batch["size"]
        standard = batch["standard"]["snapshot"]
        batch = call("PUT", f"/qc-batches/{batch['id']}", json={"version": batch["version"], "content": {
            "lines": lines,
            "measurements": [{"sample_no": 1, "code": m["code"], "size": size, "value": m["sizes"][size]["nominal"], "unit": m["unit"]}
                             for m in standard["measurements"]],
            "checklist": [{"code": c["code"], "result": "ok"} for c in standard["checklist"]]}})
        sent = call("POST", f"/qc-batches/{batch['id']}/submit", json={"version": batch["version"]},
                    extra_headers={"Idempotency-Key": uuid.uuid4().hex})
        return call("POST", f"/qc-batches/{batch['id']}/approve", json={"version": sent["version"], "note": "Duyệt (demo)"},
                    extra_headers={"Idempotency-Key": uuid.uuid4().hex})

    def act(case_id, action, **body):
        version = call("GET", f"/defect-cases/{case_id}")["version"]
        call("POST", f"/defect-cases/{case_id}/actions", json={"action": action, "version": version, **body},
             extra_headers={"Idempotency-Key": uuid.uuid4().hex})

    arrived = [s for s in sources_of(a1)]
    result = inspect([s["id"] for s in arrived], totals=[{"disposition": "accept", "qty": 90},
                                                         {"disposition": "rework", "qty": 10, "defect_codes": ["LOI-MAY"]}])
    case = result["cases"][0]["id"]
    source_id = call("GET", f"/defect-cases/{case}")["source"]["id"]
    act(case, "approve_plan", plan="REPAIR", reason="Sửa lại đường may (demo)")
    act(case, "send_repair", qty=10, location="Xưởng may Phú Thọ (demo)", due_date=(today + timedelta(days=4)).isoformat(),
        document_ref="PG-DEMO-01")
    act(case, "rework_return", qty=6, document_ref="PN-DEMO-02")
    inspect([source_id], round="re_qc", case_id=case, lines=[{"source_id": source_id, "checked_qty": 6, "dispositions": [
        {"disposition": "accept", "qty": 5, "defect_codes": []}, {"disposition": "rework", "qty": 1, "defect_codes": ["LOI-MAY"]}]}])

    small = next(s for s in sources_of(a2) if s["size"] == "S")
    rejected = inspect([small["id"]], lines=[{"source_id": small["id"], "checked_qty": 23, "dispositions": [
        {"disposition": "accept", "qty": 21, "defect_codes": []},
        {"disposition": "reject", "qty": 2, "defect_codes": ["BAN-HONG", "LECH-MAU"], "severity": "Nặng"}]}])["cases"][0]["id"]
    act(rejected, "approve_replacement", qty=2, due_date=(today + timedelta(days=6)).isoformat(), reason="Xưởng giao bù 2 sản phẩm (demo)")
    print("orders, receiving, QC and defect cases ready")
    print("production seed done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
