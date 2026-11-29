"""Shared helpers of the production tests: lock a sample standard and confirm orders through the public API only."""
import itertools
import uuid

from app.engines.production import vn_today

P = "/api/production"
SIZES = ["S", "M", "L", "XL"]
_n = itertools.count(1)


def ok(r, status=200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json() if r.content else None


def png(tag: str = "") -> bytes:
    return b"\x89PNG\r\n\x1a\n" + f"synthetic-{tag}-{next(_n)}".encode()


def key() -> str:
    return uuid.uuid4().hex


def keyed(headers: dict, k: str | None = None) -> dict:
    return {**headers, "Idempotency-Key": k or key()}


# the measurement table of slide 14 (illustrative numbers)
SLIDE14 = [("A", "Dài áo", "Trải phẳng, từ đỉnh vai đến gấu", [62, 64, 66, 68]),
           ("B", "Ngang ngực", "Đo phẳng dưới nách", [48, 50, 52, 54]),
           ("C", "Dài tay", "Theo ảnh chuẩn", [20, 21, 22, 23])]


def sample_detail(client, h, sample_id):
    return ok(client.get(f"{P}/samples/{sample_id}", headers=h))


def draft_of(detail: dict) -> dict:
    return next(v for v in reversed(detail["versions"]) if v["state"] == "draft")


def upload(client, h, version, kind, color="", status=201, data=None, name=None):
    r = client.post(f"{P}/sample-versions/{version['id']}/files", headers=h, data={"version": str(version["version"]), "kind": kind, "color": color},
                    files=[("files", (name or f"{kind}.png", data or png(kind), "image/png"))])
    res = ok(r, status)
    return res if status != 201 else next(v for v in res["versions"] if v["id"] == version["id"])


def content_for(colors, guide_id, sizes=SIZES, nominal_shift=0, measurements=True):
    table = []
    if measurements:
        for code, name, method, values in SLIDE14:
            table.append({"code": code, "name": name, "method": method, "unit": "cm", "mode": "phẳng", "guide_file_id": guide_id,
                          "sizes": {s: {"nominal": str(values[SIZES.index(s)] + nominal_shift), "minus": "0.5", "plus": "0.5"} for s in sizes}})
    return {"material": "Cotton 100% (dữ liệu test)", "colors": list(colors), "sizes": list(sizes), "measurements": table,
            "checklist": [{"code": "NQ1", "text": "Đường may thẳng, không bỏ mũi"}, {"code": "NQ2", "text": "Màu và hình in đúng ảnh chuẩn"}],
            "sample_check": [{"code": "NQ1", "result": "ok"}, {"code": "NQ2", "result": "ok"}]}


def fill_draft(client, h, sample_id, colors, sizes=SIZES, nominal_shift=0):
    """Upload the three kinds of photos and fill in a complete specification on the current draft."""
    v = draft_of(sample_detail(client, h, sample_id))
    for color in colors:
        v = upload(client, h, v, "reference", color)
    v = upload(client, h, v, "actual")
    v = upload(client, h, v, "measure_guide")
    guide = next(f["id"] for f in reversed(v["files"]) if f["kind"] == "measure_guide")
    res = ok(client.put(f"{P}/sample-versions/{v['id']}", headers=h,
                        json={"version": v["version"], "content": content_for(colors, guide, sizes, nominal_shift)}))
    return draft_of(res)


def to_review(client, h, sample_id):
    d = sample_detail(client, h, sample_id)
    if d["status"] == "Ý tưởng":
        d = ok(client.post(f"{P}/samples/{sample_id}/status", headers=h, json={"version": d["version"], "status": "Đang làm mẫu"}))
    return ok(client.post(f"{P}/samples/{sample_id}/status", headers=h, json={"version": d["version"], "status": "Nghiệm thu mẫu"}))


def approve_draft(client, h, sample_id, status=200):
    v = draft_of(sample_detail(client, h, sample_id))
    return ok(client.post(f"{P}/sample-versions/{v['id']}/approve", headers=keyed(h), json={"version": v["version"], "note": "Đạt"}), status)


def approve_standard(client, h, product_code, colors, sizes=SIZES, nominal_shift=0, name=None) -> dict:
    """A new sample taken all the way to a locked version. Returns {sample_id, version_id, seq, hash}."""
    s = ok(client.post(f"{P}/samples", headers=h, json={"name": name or f"Mẫu {product_code}", "product_code": product_code,
                                                          "goods_type": "In"}), 201)
    fill_draft(client, h, s["id"], colors, sizes, nominal_shift)
    to_review(client, h, s["id"])
    return approve_draft(client, h, s["id"])


def next_version(client, h, sample_id, colors, sizes=SIZES, nominal_shift=0, reason="Chỉnh form theo góp ý") -> dict:
    d = sample_detail(client, h, sample_id)
    ok(client.post(f"{P}/samples/{sample_id}/versions", headers=h, json={"version": d["version"], "reason": reason}), 201)
    fill_draft(client, h, sample_id, colors, sizes, nominal_shift)
    to_review(client, h, sample_id)
    return approve_draft(client, h, sample_id)


def ensure_standards(client, h, order_id):
    """Lock a standard for every line of the order that has none yet: one sample per product code and colour, scoped to
    the sizes already in the catalogue (so no extra SKU is created)."""
    info = ok(client.get(f"{P}/orders/{order_id}/standards", headers=h))
    wanted = sorted({(x["sku"], x["color"]) for x in info["lines"] if x["problem"] and not x["options"]})
    if not wanted:
        return
    catalogue = ok(client.get(f"{P}/forecast", headers=h))["items"]
    for sku, color in wanted:
        have = {v["size"] for v in catalogue if v["product_code"] == sku and v["color"].lower() == color.lower()}
        approve_standard(client, h, sku, [color], [s for s in SIZES if s in have])


def confirm_order(client, h, order, status="Đã xác nhận", expect=200):
    return ok(client.post(f"{P}/orders/{order['id']}/confirm", headers=h,
                          json={"version": order["version"], "reason": "Duyệt sản xuất", "status": status}), expect)


def into_production(client, h, order, status="Đang sản xuất"):
    """Take a saved draft through the gate and then to ``status`` (an internal status)."""
    if status == "Nháp":
        return order
    ensure_standards(client, h, order["id"])
    paused = status == "Tạm dừng"
    out = confirm_order(client, h, ok(client.get(f"{P}/orders/{order['id']}", headers=h)), "Đã xác nhận" if paused else status)
    if paused:
        ok(client.post(f"{P}/orders/bulk-status", headers=h, json={"orders": [{"id": out["id"], "version": out["version"]}],
                                                                    "status": "Tạm dừng", "reason": "Tạm dừng để chờ vải"}))
        out = ok(client.get(f"{P}/orders/{order['id']}", headers=h))
    return out


def create_order(client, h, lines, supplier="Xưởng A", status="Đang sản xuất", owner=None, **over):
    """Save a draft with ``h`` and, unless it stays a draft, confirm it with ``owner`` (default ``h``)."""
    body = {"supplier": supplier, "requested_by": "Lan", "status": "Nháp", "lines": lines, **over}
    o = ok(client.post(f"{P}/orders", headers=h, json=body), 201)
    return into_production(client, owner or h, o, status)


def get_order(client, h, order_id):
    return ok(client.get(f"{P}/orders/{order_id}", headers=h))


def receive(client, h, order, quantities, day=None, expect=201, k=None, **extra):
    """``quantities`` [(line id, qty)]."""
    r = client.post(f"{P}/orders/{order['id']}/receipts", headers=keyed(h, k),
                    json={"version": order["version"], "date": day or vn_today().isoformat(), "note": "",
                          "lines": [{"line_id": i, "qty": q} for i, q in quantities], **extra})
    return ok(r, expect)


# ---------------------------------------------------------------- QC through the API

def sources(client, h, state="all", **params):
    return ok(client.get(f"{P}/sources", headers=h, params={"state": state, **params}))["items"]


def sources_of(client, h, order_id):
    """QC sources of one order, in arrival order."""
    return [s for s in sources(client, h) if s["order_id"] == order_id and s["id"]]


def new_batch(client, h, source_ids, expect=201, **over):
    return ok(client.post(f"{P}/qc-batches", headers=h, json={"source_ids": source_ids, **over}), expect)


def passing_values(batch):
    """One piece measured exactly at the nominal value on every point of the locked standard, and a fully passed checklist."""
    size, standard = batch["size"], batch["standard"]["snapshot"]
    measurements = [{"sample_no": 1, "code": m["code"], "size": size, "value": m["sizes"][size]["nominal"], "unit": m["unit"]}
                    for m in standard.get("measurements", [])]
    return measurements, [{"code": c["code"], "result": "ok"} for c in standard.get("checklist", [])]


def qc_line(source_id, parts, checked=None):
    """``parts`` [(disposition, qty, [defect codes])]."""
    return {"source_id": source_id, "checked_qty": sum(p[1] for p in parts) if checked is None else checked,
            "dispositions": [{"disposition": d, "qty": q, "defect_codes": list(codes)} for d, q, codes in parts]}


def qc_files(client, h, batch, kind="defect_photo", status=201):
    r = client.post(f"{P}/qc-batches/{batch['id']}/files", headers=h, data={"version": str(batch["version"]), "kind": kind},
                    files=[("files", (f"{kind}.png", png(kind), "image/png"))])
    return ok(r, status)


def save_batch(client, h, batch, content, expect=200, **over):
    return ok(client.put(f"{P}/qc-batches/{batch['id']}", headers=h,
                         json={"version": batch["version"], "content": content, **over}), expect)


def submit_batch(client, h, batch, expect=200, k=None):
    return ok(client.post(f"{P}/qc-batches/{batch['id']}/submit", headers=keyed(h, k), json={"version": batch["version"]}), expect)


def approve_batch(client, h, batch_id, version, expect=200, k=None):
    return ok(client.post(f"{P}/qc-batches/{batch_id}/approve", headers=keyed(h, k), json={"version": version, "note": "Duyệt"}), expect)


def prepare_batch(client, h, lines, **new):
    """Create, attach a defect photo when needed, save and submit a lot. ``lines`` [qc_line(...)]. Returns (batch, submitted)."""
    batch = new_batch(client, h, [x["source_id"] for x in lines], **new)
    if any(d["disposition"] != "accept" for x in lines for d in x["dispositions"]):
        batch = qc_files(client, h, batch)
    measurements, checklist = passing_values(batch)
    batch = save_batch(client, h, batch, {"lines": lines, "measurements": measurements, "checklist": checklist})
    return batch, submit_batch(client, h, batch)


def inspect(client, h, lines, **new):
    """A whole inspection: returns the approval result (with the opened defect cases)."""
    batch, submitted = prepare_batch(client, h, lines, **new)
    return approve_batch(client, h, batch["id"], submitted["version"])


# ---------------------------------------------------------------- defect cases through the API

def case(client, h, case_id):
    return ok(client.get(f"{P}/defect-cases/{case_id}", headers=h))


def case_action(client, h, case_id, action, expect=200, k=None, version=None, **body):
    version = case(client, h, case_id)["version"] if version is None else version
    return ok(client.post(f"{P}/defect-cases/{case_id}/actions", headers=keyed(h, k),
                          json={"action": action, "version": version, **body}), expect)


def case_file(client, h, case_id, kind="approval_record"):
    r = client.post(f"{P}/defect-cases/{case_id}/files", headers=h, data={"kind": kind},
                    files=[("files", (f"{kind}.png", png(kind), "image/png"))])
    return ok(r, 201)["files"][-1]["id"]


def dashboard(client, h, **params):
    d = ok(client.get(f"{P}/dashboard", headers=h, params=params))
    return {m["key"]: m for m in d["metrics"]}, d
