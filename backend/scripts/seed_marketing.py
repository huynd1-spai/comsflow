"""Seed demo Marketing / KOC data through the public API (same rules as real use). Idempotent: campaigns / partners that already exist are skipped.

    uv run python scripts/seed_marketing.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Needs only that the API runs (seed_demo.py is optional; it provides product costs so sample orders get a cost). All names / numbers are fictional.
Reference flow: KOC profiles (with manual 30-day channel numbers), agency details, a Creator List affiliate report (synthetic file),
booking terms, sample shipments, content tasks and one SKU family. Optional extras: campaigns, per-video metrics and payments.
Each part is skipped when it already exists, so the script can be re-run on a workspace seeded by the previous version.
"""
import argparse
import io
import sys
from datetime import date, timedelta

import httpx
from openpyxl import Workbook

HEAD = ["Tài khoản", "ID video", "Ngày đăng", "Lượt xem", "Thích", "Bình luận", "Chia sẻ", "Đơn hàng", "GMV"]
KOCS = [("KOC-LINH", "Linh Beauty", "linh.beauty", 182_000, "Thời trang nữ", 8), ("KOC-MAI", "Mai Review", "mai.review", 96_000, "Review sản phẩm", 10),
        ("KOC-HUNG", "Hùng Mom&Baby", "hung.mombaby", 54_000, "Mẹ và bé", 12), ("KOC-TRANG", "Trang Live", "trang.live", 240_000, "Livestream", 5),
        ("KOC-NAM", "Nam Daily", "nam.daily", 31_000, "Lifestyle", 10), ("KOC-BICH", "Bích Fashion", "bich.fashion", 12_500, "Thời trang", 15)]


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def creator_list(rows):
    """Synthetic TikTok Shop Creator List: the 22 headers, one description row, then [(username, gmv, orders)]."""
    heads = ["Tên nhà sáng tạo", "GMV nhờ nhà sáng tạo", "GMV nhờ buổi LIVE của nhà sáng tạo", "GMV đến từ video liên kết", "Hoàn tiền",
             "Đơn hàng đã ghi nhận", "Số món bán ra nhờ nhà sáng tạo", "Số món đã hoàn tiền", "AOV", "GMV nhờ thẻ sản phẩm liên kết", "CTOR",
             "Buổi LIVE", "Video", "Tổng nội dung có hàng mẫu", "Hàng mẫu đã vận chuyển", "Sản phẩm đã thêm vào trang trưng bày", "CTR",
             "Lượt hiển thị sản phẩm", "Lượt xem video", "Khách hàng", "Sản phẩm bán ra", "Hoa hồng ước tính"]
    out = [heads, ["Chú thích"] + ["Mô tả chỉ số (dữ liệu demo)"] * 21]
    for name, gmv, orders in rows:
        live, video = gmv * 4 // 10, gmv * 5 // 10
        out.append([name, gmv, live, video, 0, orders, orders, 0, gmv // max(orders, 1), gmv - live - video, "3.2%", 2, 5, 3, 1, 4, "2.1%",
                    orders * 90, orders * 400, orders, 3, gmv // 10])
    return xlsx(out)


def seed_reference(call, kid, ag, today, ms) -> None:
    """The reference flow. Every step checks what exists first."""
    M = "/marketing"
    as_of = (today - timedelta(days=1)).isoformat()
    cities = ["Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Bắc Ninh", "Cần Thơ"]
    plan = {"KOC-LINH": ("AGENCY", "sao", "Hoàng Linh", "Đang hợp tác"), "KOC-MAI": ("SHOP", None, "Lan Anh", "Đang hợp tác"),
            "KOC-HUNG": ("AGENCY", "viral", "Hoàng Linh", "Đang hợp tác"), "KOC-TRANG": ("AGENCY", "sao", "Mai Trang", "Đang liên hệ"),
            "KOC-NAM": ("SHOP", None, "Lan Anh", "Tạm dừng"), "KOC-BICH": ("ORGANIC", None, "", "Mới")}
    for n, (code, name, handle, followers, _cat, _pct) in enumerate(KOCS):
        cur = call("GET", M + f"/koc-profiles/{kid[code]}")
        if cur["has_profile"]:
            continue
        source, agency, owner, status = plan[code]
        body = {"name": name, "username": cur["username"] or handle, "source_type": source, "agency_partner_id": ag.get(agency), "owner_name": owner,
                "crm_status": status, "followers": followers, "city": cities[n % len(cities)], "version": 0}
        if n < 3:  # manual 30-day whole-channel numbers (not the shop's affiliate GMV)
            body.update(channel_gmv_30d=200_000_000 + n * 55_000_000, channel_orders_30d=900 + n * 120, channel_metrics_as_of=as_of)
        call("PUT", M + f"/koc-profiles/{kid[code]}", json=body)
    for row in call("GET", M + "/agencies")["items"]:
        if not row["profile_version"]:
            call("PUT", M + f"/agencies/{row['id']}/profile", json={"contact_name": "Người liên hệ demo", "owner_name": "Hoàng Linh", "version": 0,
                                                                     "coop_status": "Đang hợp tác", "reference_fee": 2_000_000})

    month_end = (ms.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    bookings = call("GET", M + "/bookings")
    if not any(b["status"] != "cancelled" for b in bookings):   # a workspace without the campaign extras
        call("POST", M + "/bookings", json={"koc_partner_id": kid["KOC-MAI"], "fixed_fee": 1_500_000, "status": "in_progress", "campaign_label": "Mẫu mới",
                                            "owner_name": "Lan Anh", "start_date": ms.isoformat(), "end_date": month_end.isoformat()})
        bookings = call("GET", M + "/bookings")

    families = call("GET", M + "/products", params={"q": "MIUDEMO"})["items"]
    if not families:
        matrix = call("POST", M + "/products/matrix", json={"product_code": "MIUDEMO", "colors": "Đen:DEN, Trắng:TRANG", "sizes": "S, M, L"})["variants"]
        call("POST", M + "/products/bulk-upsert", json={"product_code": "MIUDEMO", "name": "Áo demo gửi mẫu KOC",
                                                        "variants": [{**v, "unit_cost": 49_000, "lifecycle": "Mở bán", "version": 0} for v in matrix]})

    if not call("GET", M + "/samples")["items"]:
        created = (today - timedelta(days=6)).isoformat()
        live = {b["koc_partner_id"]: b for b in bookings if b["status"] not in ("cancelled", "settled")}
        for code, status, sku, qty, order, tracking in (("KOC-LINH", "Đã giao thành công", "MIUDEMO-DEN-M", 2, True, "SPXDEMO001"),
                                                        ("KOC-MAI", "Đang vận chuyển", "MIUDEMO-TRANG-S", 1, True, "SPXDEMO002"),
                                                        ("KOC-HUNG", "Chờ duyệt", "MIUDEMO-DEN-L", 1, False, ""),
                                                        ("KOC-BICH", "Hoàn hàng", "MIUDEMO-TRANG-M", 1, False, "SPXDEMO004")):
            booking = live.get(kid[code])
            call("POST", M + "/samples", json={"koc_partner_id": kid[code], "booking_id": booking["id"] if booking else None, "status": status,
                                               "created_date": created, "ship_date": created if tracking else None, "carrier": "SPX" if tracking else "",
                                               "tracking": tracking, "ship_cost": 24_000 if tracking else 0, "packing_cost": 3_000, "create_order": order,
                                               "items": [{"sku_code": sku, "qty": qty}]})

    shop = "ComsMiu TikTok Shop (demo)"
    if not any(b["shop_name"] == shop for b in call("GET", M + "/affiliate/batches")):
        data = creator_list([("linh.beauty", 38_520_000, 372), ("mai.review", 29_920_000, 279), ("hung.mombaby", 9_800_000, 99),
                             ("trang.live", 24_040_000, 205), ("nam.daily", 1_100_000, 10), ("bich.fashion", 720_000, 9),
                             ("demo.creator.la", 5_000_000, 56), ("demo.affiliate.khac", 800_000, 12)])
        end = (today - timedelta(days=1))
        start = max(ms, end - timedelta(days=13)) if end >= ms else end - timedelta(days=13)
        call("POST", M + "/affiliate/commit", data={"shop_name": shop, "start_date": start.isoformat(), "end_date": end.isoformat()},
             files={"file": (f"Creator_List_demo_{start:%Y%m%d}-{end:%Y%m%d}.xlsx", data)})

    if not call("GET", M + "/tasks")["items"]:
        for code, kind, title, offset, status, owner in (("KOC-LINH", "video", "Video phối đồ mẫu mới", 3, "Đang thực hiện", "Hoàng Linh"),
                                                         ("KOC-MAI", "live", "LIVE thử đồ", -2, "Chưa thực hiện", "Lan Anh"),
                                                         ("KOC-HUNG", "followup", "Hỏi lịch quay và nhắc deadline", 1, "Chưa thực hiện", "Hoàng Linh")):
            call("POST", M + "/tasks", json={"koc_partner_id": kid[code], "type": kind, "title": title, "owner_name": owner, "status": status,
                                             "deadline": (today + timedelta(days=offset)).isoformat()})
    print("Reference flow ready: KOC profiles, agency details, SKU family, samples, affiliate report, content tasks (existing ones kept).")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--email", default="demo@example.com")
    ap.add_argument("--password", default="demo-pass-123")
    a = ap.parse_args()
    c = httpx.Client(base_url=a.api + "/api", timeout=120)
    r = c.post("/auth/register", json={"email": a.email, "password": a.password, "full_name": "Demo Owner", "workspace_name": "ComsFlow Demo"})
    if r.status_code == 409:
        r = c.post("/auth/login", json={"email": a.email, "password": a.password})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}
    M = "/marketing"

    def call(method, path, expect=(200, 201, 204), **kw):
        resp = c.request(method, path, headers=h, **kw)
        if resp.status_code not in expect:
            print(f"!! {method} {path} -> {resp.status_code} {resp.text[:300]}")
            raise SystemExit(1)
        return resp.json() if resp.content else None

    today = date.today()
    ms = today.replace(day=1)
    day = lambda n: min(ms + timedelta(days=n), today).isoformat()  # noqa: E731  (never in the future)
    month_end = (ms.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    tag = f"{ms:%y%m}"

    # --- partners (Master Data) -------------------------------------------------------------------------------------------------------------
    existing = {p["code"]: p for p in call("GET", "/master/partners")}
    def partner(typ, code, name, **extra):
        if code in existing:
            return existing[code]["id"]
        p = call("POST", "/master/partners", json={"type": typ, "code": code, "name": name, **extra})
        existing[code] = p
        return p["id"]

    ag = {"sao": partner("agency", "AG-SAO", "Sao Media (agency)", phone="0901000111"), "viral": partner("agency", "AG-VIRAL", "Viral Vibes (agency)")}
    kid, aid = {}, {}
    for code, name, handle, followers, cat, pct in KOCS:
        kid[code] = partner("koc", code, name, extra={"tiktok_handle": handle, "commission_percent": pct})
        resp = c.post(M + f"/kocs/{kid[code]}/accounts", headers=h, json={"handle": handle, "followers": followers, "category": cat})
        if resp.status_code == 201:
            aid[code] = resp.json()["id"]
        else:
            aid[code] = next(x["id"] for x in call("GET", M + "/accounts", params={"partner_id": kid[code]}))

    camps = {x["code"]: x for x in call("GET", M + "/campaigns")}
    launch_code, sale_code = f"LAUNCH-{tag}", f"SALE-{tag}"
    if launch_code in camps:
        print(f"Campaign extras for {tag} already exist.")
        seed_reference(call, kid, ag, today, ms)
        return 0

    def campaign(code, name, budget, goal, products, start, end):
        cp = call("POST", M + "/campaigns", json={"code": code, "name": name, "start_date": start, "end_date": end, "budget": budget, "goal": goal, "product_codes": products})
        return call("POST", M + f"/campaigns/{cp['id']}/status", json={"status": "active", "version": cp["version"]})

    def booking(camp, koc, fee, pct, v, l, agency=None, due=None, state="confirmed", note=""):
        b = call("POST", M + "/bookings", json={"campaign_id": camp["id"], "koc_partner_id": kid[koc], "account_id": aid[koc], "agency_partner_id": ag.get(agency),
                                                "agency_fee": fee // 10 if agency else 0, "owner_name": "Lan Anh" if not agency else "Hoàng Linh",
                                                "start_date": camp["start_date"], "end_date": camp["end_date"], "fixed_fee": fee, "commission_percent": pct, "deliverables": {"videos": v, "lives": l, "followups": 0},
                                                "booked_at": ms.isoformat(), "due_date": due or month_end.isoformat(), "note": note})
        for to in {"draft": [], "confirmed": ["confirmed"], "in_progress": ["confirmed", "in_progress"], "cancelled": ["cancelled"]}[state]:
            b = call("POST", M + f"/bookings/{b['id']}/status", json={"status": to, "version": b["version"]})
        return b

    def to_status(b, *steps):
        for s in steps:
            b = call("POST", M + f"/bookings/{b['id']}/status", json={"status": s, "version": b["version"]})
        return b

    def pay(b, amount, kind="fee", paid=None, due=None, ref=""):
        return call("POST", M + "/payments", json={"booking_id": b["id"], "amount": amount, "kind": kind, "due_date": due, "paid_date": paid,
                                                    "method": "Chuyển khoản" if paid else "", "reference": ref})

    launch = campaign(launch_code, f"Ra mắt bộ sưu tập tháng {ms:%m/%Y}", 30_000_000, "Tăng doanh thu MIU88 và MIU25 qua video review và LIVE", ["MIU88", "MIU25"], ms.isoformat(), month_end.isoformat())
    sale = campaign(sale_code, f"Siêu sale giữa tháng {ms:%m/%Y}", 8_000_000, "Đẩy đơn trong 3 ngày sale", ["MIU88"], ms.isoformat(), month_end.isoformat())

    b_linh = booking(launch, "KOC-LINH", 3_000_000, 8, 2, 1, "sao", note="Ưu tiên video review có demo size")
    b_mai = booking(launch, "KOC-MAI", 2_000_000, 10, 2, 0)
    b_hung = booking(launch, "KOC-HUNG", 1_500_000, 12, 1, 0, "viral", due=(today - timedelta(days=1)).isoformat() if today > ms else None)
    b_trang = booking(launch, "KOC-TRANG", 4_000_000, 5, 0, 2, "sao")
    booking(launch, "KOC-NAM", 800_000, 10, 1, 0, state="draft", note="Chờ KOC xác nhận lịch")
    b_bich = booking(launch, "KOC-BICH", 500_000, 15, 1, 0, state="cancelled")
    b_s_linh = booking(sale, "KOC-LINH", 5_000_000, 5, 1, 1, "sao")
    b_s_hung = booking(sale, "KOC-HUNG", 4_000_000, 6, 0, 1, "viral")      # 9M committed on an 8M budget -> over-budget warning

    # --- content: one exported file (like Data Center) + a few hand-typed items ------------------------------------------------------------
    rows = [HEAD,
            ["@linh.beauty", f"73{tag}0001", day(2), 128_400, 9_800, 640, 410, 96, 5_450_000],
            ["linh.beauty", f"73{tag}0002", day(5), 86_200, 5_100, 310, 220, 58, 3_020_000],
            ["mai.review", f"73{tag}0003", day(3), 45_900, 2_300, 180, 95, 31, 1_890_000],
            ["mai.review", f"73{tag}0004", day(7), 61_300, 3_050, 205, 130, 44, 2_360_000],
            ["hung.mombaby", f"73{tag}0005", day(4), 22_100, 900, 60, 25, 9, 710_000],
            ["trang.live", f"73{tag}0006", day(6), 310_000, 14_800, 2_950, 1_140, 210, 9_900_000],
            ["trang.live", f"73{tag}0007", day(9), 187_000, 8_200, 1_400, 600, 122, 6_180_000],
            ["unknown.creator", f"73{tag}0008", day(5), 5_000, 100, 5, 1, 1, 190_000]]  # unknown handle: reported, never imported
    resp = c.post(M + "/import/commit", headers=h, data={"campaign_id": launch["id"]}, files={"file": (f"tiktok-data-{tag}.xlsx", xlsx(rows))})
    resp.raise_for_status()
    print("import:", {k: resp.json()[k] for k in ("created", "updated", "skipped")}, "unknown:", resp.json()["unknown_handles"])
    items = call("GET", M + "/content", params={"limit": 200})["items"]
    ids = {i["external_id"]: i for i in items}

    def verify(ext):
        i = ids[ext]
        call("POST", M + f"/content/{i['id']}/status", json={"status": "verified", "version": i["version"]})

    for n in (1, 2, 3, 6):
        verify(f"73{tag}000{n}")          # verified -> commission is counted; the others stay "posted" (waiting for review)
    call("POST", M + "/content", json={"booking_id": b_mai["id"], "type": "followup", "post_date": day(8), "title": "Follow-up trả lời bình luận", "views": 8_900, "likes": 320,
                                       "comments": 45, "shares": 12, "orders": 4, "gmv": 760_000, "status": "posted", "note": "Nhập tay từ báo cáo KOC gửi"})
    call("POST", M + "/content", json={"booking_id": b_linh["id"], "type": "live", "title": "LIVE sale cuối tuần", "status": "planned", "note": "Dự kiến cuối tuần"})
    call("POST", M + "/content", json={"booking_id": b_s_linh["id"], "type": "video", "title": "Video unbox sale", "status": "planned"})

    # --- payments --------------------------------------------------------------------------------------------------------------------------
    pay(b_linh, 1_500_000, paid=day(3), ref="Cọc 50% - FT0001")
    pay(b_linh, 1_500_000, due=day(max(1, (today - ms).days + 5)))
    pay(b_mai, 2_000_000, paid=day(4), ref="FT0002")
    pay(b_mai, 600_000, "commission", due=(today - timedelta(days=2)).isoformat() if (today - ms).days > 2 else day(1))   # overdue commission
    pay(b_trang, 4_000_000, due=(today - timedelta(days=1)).isoformat() if (today - ms).days > 1 else day(1))             # overdue fee
    pay(b_hung, 700_000, paid=day(4), ref="FT0003 (cọc)")
    pay(b_s_linh, 2_500_000, paid=day(6), ref="FT0004")

    # --- a finished campaign: delivered and settled, then closed (previous month) ------------------------------------------------------------
    prev_end = ms - timedelta(days=1)
    prev_start = prev_end.replace(day=1)
    old = campaign(f"BACK2SCHOOL-{prev_start:%y%m}", f"Back to school {prev_start:%m/%Y}", 6_000_000, "Chiến dịch tháng trước, đã tất toán", ["MIU25"], prev_start.isoformat(), prev_end.isoformat())
    ob = call("POST", M + "/bookings", json={"campaign_id": old["id"], "koc_partner_id": kid["KOC-NAM"], "account_id": aid["KOC-NAM"], "fixed_fee": 1_200_000, "commission_percent": 10,
                                           "deliverables": {"videos": 1}, "booked_at": prev_start.isoformat(), "due_date": prev_end.isoformat()})
    ob = to_status(ob, "confirmed", "in_progress")
    oc = call("POST", M + "/content", json={"booking_id": ob["id"], "type": "video", "external_id": f"73{prev_start:%y%m}9001", "post_date": (prev_start + timedelta(days=10)).isoformat(),
                                            "views": 52_000, "likes": 2_600, "comments": 140, "shares": 80, "orders": 27, "gmv": 4_300_000, "status": "posted"})
    call("POST", M + f"/content/{oc['id']}/status", json={"status": "verified", "version": oc["version"]})
    ob = to_status(call("GET", M + f"/bookings/{ob['id']}")["booking"], "delivered")
    pay(ob, 1_200_000, paid=(prev_start + timedelta(days=12)).isoformat(), ref="FT-OLD-1")
    pay(ob, 430_000, "commission", paid=(prev_start + timedelta(days=20)).isoformat(), ref="FT-OLD-2")
    ob = to_status(call("GET", M + f"/bookings/{ob['id']}")["booking"], "settled")
    old = call("GET", M + f"/campaigns/{old['id']}")
    call("POST", M + f"/campaigns/{old['id']}/status", json={"status": "closed", "version": old["version"]})
    print(f"Seeded campaign extras: 2 agencies, {len(KOCS)} KOCs, 3 campaigns, 9 bookings, video content, payments.")
    seed_reference(call, kid, ag, today, ms)
    return 0


if __name__ == "__main__":
    sys.exit(main())
