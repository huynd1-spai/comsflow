"""One click of "Tạo dữ liệu mẫu để thử QC": adds a small, clearly labelled scenario to the workspace of the person asking.

It only drives the module's own public API (as that same person, with their own token and rights), so every rule, audit
entry and permission applies exactly as if they had typed it. Each run uses fresh codes, so it can be repeated.

  * product A has a locked sample, so its goods wait in "Chờ QC" with a standard to measure against;
  * product B has no sample at all, so its goods land in "Chưa có mẫu chuẩn" (the parked case).
All names, pictures and numbers are fictional and carry "(thử)" so they are easy to find and ignore.
"""
from __future__ import annotations

import struct
import uuid
import zlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

VN = timezone(timedelta(hours=7))
Call = Callable[..., Any]


def _png(rgb: tuple[int, int, int], size: int = 96) -> bytes:
    row = lambda y: b"\x00" + bytes(min(255, c + 60) if size // 3 <= y < size // 2 else c for _ in range(size) for c in rgb)  # noqa: E731
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(row(y) for y in range(size)))) + chunk(b"IEND", b""))


def run(call: Call) -> dict:
    sfx = uuid.uuid4().hex[:5].upper()
    code_a, code_b = f"QCA{sfx}", f"QCB{sfx}"
    colour, sizes = "Đen", ["S", "M", "L"]
    now = datetime.now(VN)
    today: date = now.date()
    for code, label in ((code_a, "có mẫu chuẩn"), (code_b, "chưa có mẫu")):
        call("POST", "/catalogue", json={"mode": "new", "product_code": code, "name": f"Áo thử QC {label} (thử)", "colors": [colour],
                                         "sizes": sizes, "goods_type": "Trơn"})
    variants = {(v["product_code"], v["size"]): v for v in call("GET", "/forecast")["items"] if v["product_code"] in (code_a, code_b)}

    # ---- product A: a locked sample (the standard)
    s = call("POST", "/samples", json={"name": f"Áo thử QC {code_a} (thử)", "product_code": code_a, "goods_type": "Trơn"})
    sid = s["id"]
    detail = lambda: call("GET", f"/samples/{sid}")  # noqa: E731
    draft = lambda: next(v for v in reversed(detail()["versions"]) if v["state"] == "draft")  # noqa: E731
    call("POST", f"/samples/{sid}/status", json={"version": detail()["version"], "status": "Đang làm mẫu", "reason": ""})
    for kind, rgb, colour_of in (("reference", (40, 40, 48), colour), ("actual", (70, 70, 80), colour), ("measure_guide", (180, 120, 60), "")):
        v = draft()
        call("POST", f"/sample-versions/{v['id']}/files", data={"version": str(v["version"]), "kind": kind, "color": colour_of},
             files=[("files", (f"{kind}.png", _png(rgb), "image/png"))])
    v = draft()
    guide = next(f["id"] for f in v["files"] if f["kind"] == "measure_guide")
    table = {"A": ("Dài áo", "Trải phẳng, từ đỉnh vai đến gấu", [62, 64, 66]), "B": ("Rộng ngực", "Đo phẳng, dưới nách 2,5 cm", [48, 50, 52]),
             "C": ("Dài tay", "Từ đỉnh vai đến hết cửa tay", [20, 21, 22]), "D": ("Rộng vai", "Đo phẳng giữa hai điểm nối vai", [42, 44, 46])}
    measurements = [{"code": c, "name": n, "method": m, "unit": "cm", "mode": "phẳng", "guide_file_id": guide, "required": True,
                     "sizes": {sz: {"nominal": str(vals[i]), "minus": "0.5", "plus": "0.5"} for i, sz in enumerate(sizes)}}
                    for c, (n, m, vals) in table.items()]
    checklist = [{"code": "NQ1", "text": "Đường may thẳng, không bỏ mũi"}, {"code": "NQ2", "text": "Màu đúng ảnh chuẩn"}]
    call("PUT", f"/sample-versions/{v['id']}", json={"version": v["version"], "content": {
        "material": "Cotton 100% (thử)", "weight": "220 gsm", "colors": [colour], "sizes": sizes, "measurements": measurements,
        "checklist": checklist, "sample_check": [{"code": c["code"], "result": "ok"} for c in checklist]}})
    call("POST", f"/samples/{sid}/status", json={"version": detail()["version"], "status": "Nghiệm thu mẫu", "reason": ""})
    v = draft()
    call("POST", f"/sample-versions/{v['id']}/approve", json={"version": v["version"], "note": "Chốt mẫu thử QC"},
         extra_headers={"Idempotency-Key": uuid.uuid4().hex})

    # ---- one order per product, goods received in full
    out = []
    for code, supplier in ((code_a, "Xưởng thử A (thử)"), (code_b, "Xưởng thử B (thử)")):
        qty = {"S": 20, "M": 30, "L": 10}
        o = call("POST", "/orders", json={
            "code": f"LSX-THU-{sfx}-{code[2]}", "supplier": supplier, "requested_by": "Dữ liệu thử", "status": "Nháp",
            "ordered_at": (now - timedelta(days=2)).isoformat(), "delivery": (today + timedelta(days=5)).isoformat(), "notes": "Dữ liệu thử QC",
            "lines": [{"variant_id": variants[(code, sz)]["id"], "qty": n, "priority": "THƯỜNG"} for sz, n in qty.items()]})
        try:
            o = call("POST", f"/orders/{o['id']}/confirm", json={"version": o["version"], "reason": "Duyệt để thử QC", "status": "Đang sản xuất"})
        except RuntimeError:
            pass  # a gate may refuse a line without a standard; the goods can still be received against the draft below
        o = call("GET", f"/orders/{o['id']}")
        by = {x["size"]: x["id"] for x in o["lines"]}
        call("POST", f"/orders/{o['id']}/receipts", extra_headers={"Idempotency-Key": uuid.uuid4().hex},
             json={"version": o["version"], "date": today.isoformat(), "note": "Hàng về thử QC", "lines": [{"line_id": by[sz], "qty": n} for sz, n in qty.items()]})
        out.append({"product": code, "order": o["code"], "units": sum(qty.values())})
    return {"suffix": sfx, "with_standard": out[0], "without_standard": out[1]}
