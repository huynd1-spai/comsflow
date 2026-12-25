"""Read-only reports (pure functions): share of products on order, quantities still pending, goods received.

Orders are dicts as produced by ``services.production_orders.order_rows``: {id, code, date (VN), supplier, delivery, status,
cancelled, deleted, items: [{sku, color, size, qty, received}]}.
"""
from __future__ import annotations

from typing import Any

from .production import SIZES, code_of, color_key, normalize_label, searchable

SLICES = 8


def _sums(lines: list[dict]) -> dict[str, int]:
    return {k: sum(x[k] for x in lines) for k in ("placed", "received", "pending")}


def production_report(orders: list[dict], f: dict[str, Any], today: str) -> dict[str, Any]:
    """``f``: date_from, date_to (order date), sku, order_id, supplier, scope pending|all, basis pending|placed,
    include_drafts, include_paused. Shares are by quantity."""
    basis = f.get("basis") or "pending"
    lines: list[dict] = []
    for o in orders:
        if o["deleted"] or o["cancelled"] or (f.get("order_id") and str(o["id"]) != str(f["order_id"])):
            continue
        if (o["status"] == "Nháp" and not f.get("include_drafts")) or (o["status"] == "Tạm dừng" and not f.get("include_paused")):
            continue
        if ((f.get("date_from") and o["date"] < f["date_from"]) or (f.get("date_to") and o["date"] > f["date_to"])
                or (f.get("supplier") and o["supplier"] != f["supplier"])):
            continue
        order_placed = sum(i["qty"] for i in o["items"])
        for i in o["items"]:
            if i["size"] not in SIZES:
                continue
            sku = code_of(i["sku"])
            if f.get("sku") and sku != code_of(f["sku"]):
                continue
            if (f.get("scope") or "pending") == "pending" and not any(
                    code_of(j["sku"]) == sku and j["qty"] > j["received"] for j in o["items"]):
                continue
            pending = max(0, i["qty"] - i["received"])
            lines.append({"order_id": str(o["id"]), "code": o["code"], "date": o["date"], "supplier": o["supplier"],
                          "delivery": o["delivery"], "status": o["status"], "sku": sku, "color": i["color"], "size": i["size"],
                          "placed": i["qty"], "received": i["received"], "pending": pending, "order_placed": order_placed,
                          "overdue": bool(o["delivery"] and o["delivery"] < today and pending > 0)})
    total = _sums(lines)
    denominator = total[basis]
    products = []
    for sku in dict.fromkeys(x["sku"] for x in lines):
        mine = [x for x in lines if x["sku"] == sku]
        sums = _sums(mine)
        colors = []
        for key in dict.fromkeys(color_key(x["color"]) for x in mine):
            vs = [x for x in mine if color_key(x["color"]) == key]
            colors.append({"color": vs[0]["color"], "quantities": {s: sum(x[basis] for x in vs if x["size"] == s) for s in SIZES},
                           "total": sum(x[basis] for x in vs)})
        sources = []
        for oid in dict.fromkeys(x["order_id"] for x in mine):
            sub = [x for x in mine if x["order_id"] == oid]
            head, s = sub[0], _sums(sub)
            sources.append({"id": oid, "code": head["code"], "date": head["date"], "supplier": head["supplier"],
                            "delivery": head["delivery"], "status": head["status"], **s,
                            # the denominator is the whole original order, even when the filter shows a single product
                            "share_in_order": s["placed"] / head["order_placed"] * 100 if head["order_placed"] else 0.0,
                            "overdue": any(x["overdue"] for x in sub)})
        sources.sort(key=lambda s: s["code"])
        sources.sort(key=lambda s: s["date"], reverse=True)
        sources.sort(key=lambda s: not s["overdue"])
        products.append({"sku": sku, **sums, "share": sums[basis] / denominator * 100 if denominator else 0.0,
                         "order_count": len(sources), "supplier_count": len({x["supplier"] for x in mine}),
                         "colors": sorted(colors, key=lambda c: (-c["total"], searchable(c["color"]))), "sources": sources,
                         "overdue_orders": sum(1 for s in sources if s["overdue"])})
    products.sort(key=lambda p: (-p[basis], p["sku"]))
    return {"basis": basis, "today": today,
            "totals": {**total, "products": len(products), "orders": len({x["order_id"] for x in lines}),
                       "overdue_orders": len({x["order_id"] for x in lines if x["overdue"]})},
            "products": products, "lines": lines}


def pending_production(orders: list[dict], f: dict[str, Any], today: str) -> dict[str, Any]:
    """Ordered minus received per code + colour x size. ``f``: query, sku, color, size, supplier, status, date_from,
    date_to, include_drafts, include_paused."""
    base = production_report(orders, {k: f.get(k) for k in ("date_from", "date_to", "supplier", "include_drafts", "include_paused")}, today)
    words = searchable(f.get("query") or "").split()
    lines = [x for x in base["lines"] if x["pending"] > 0
             and (not f.get("sku") or x["sku"] == code_of(f["sku"]))
             and (not f.get("color") or color_key(x["color"]) == color_key(f["color"]))
             and (not f.get("size") or x["size"] == f["size"]) and (not f.get("status") or x["status"] == f["status"])
             and all(w in searchable(" ".join([x["sku"], x["color"], x["size"], x["code"], x["supplier"]])) for w in words)]
    rows = []
    groups: dict[tuple[str, str], list[dict]] = {}
    for x in lines:
        groups.setdefault((x["sku"], color_key(x["color"])), []).append(x)
    for (sku, _), items in groups.items():
        sources = []
        for oid in dict.fromkeys(x["order_id"] for x in items):
            sub = [x for x in items if x["order_id"] == oid]
            sources.append({"id": oid, "code": sub[0]["code"], "supplier": sub[0]["supplier"], "status": sub[0]["status"],
                            "delivery": sub[0]["delivery"], "overdue": any(x["overdue"] for x in sub),
                            "quantities": {s: sum(x["pending"] for x in sub if x["size"] == s) for s in SIZES},
                            "pending": sum(x["pending"] for x in sub)})
        due = sorted(s["delivery"] for s in sources if s["delivery"])
        rows.append({"sku": sku, "color": items[0]["color"],
                     "quantities": {s: sum(x["pending"] for x in items if x["size"] == s) for s in SIZES},
                     "pending": sum(x["pending"] for x in items), "sources": sources, "due": due[0] if due else None,
                     "overdue": any(s["overdue"] for s in sources)})
    rows.sort(key=lambda r: (r["sku"], -r["pending"], searchable(r["color"])))
    total = sum(x["pending"] for x in lines)
    products = [{"sku": s, "pending": sum(x["pending"] for x in lines if x["sku"] == s)} for s in dict.fromkeys(x["sku"] for x in lines)]
    products.sort(key=lambda p: (-p["pending"], p["sku"]))
    for p in products:
        p["share"] = p["pending"] / total * 100 if total else 0.0
    slices = [{**p, "other": False} for p in products[:SLICES]]
    if len(products) > SLICES:
        rest = sum(p["pending"] for p in products[SLICES:])
        slices.append({"sku": f"Khác ({len(products) - SLICES} mã)", "pending": rest, "share": rest / total * 100 if total else 0.0,
                       "other": True})
    return {"rows": rows, "products": products, "slices": slices, "total": total,
            "order_count": len({x["order_id"] for x in lines}),
            "overdue_orders": len({x["order_id"] for x in lines if x["overdue"]}),
            "size_totals": {s: sum(x["pending"] for x in lines if x["size"] == s) for s in SIZES}}


def receiving_report(entries: list[dict], orders: list[dict], f: dict[str, Any], today: str) -> dict[str, Any]:
    """Goods received, split into matched (booked on an order) and unmatched. The date range applies to the received date;
    the "still owed" table is the current state and unmatched goods never reduce it."""
    needle = normalize_label(f.get("search") or "")

    def identity(r: dict) -> bool:
        return ((not f.get("sku") or code_of(r["sku"]) == code_of(f["sku"])) and (not f.get("color") or r["color"] == f["color"])
                and (not f.get("size") or r["size"] == f["size"]) and (not f.get("supplier") or r["supplier"] == f["supplier"]))

    rows = [r for r in entries if r["size"] in SIZES and identity(r)
            and (not f.get("date_from") or r["date"] >= f["date_from"]) and (not f.get("date_to") or r["date"] <= f["date_to"])
            and (f.get("classification") in (None, "", "all") or f["classification"] == r["classification"])
            and needle in normalize_label(" ".join(str(r.get(k) or "") for k in ("sku", "color", "size", "supplier", "code", "bag", "note", "reason")))]
    rows.sort(key=lambda r: r["sku"])
    rows.sort(key=lambda r: r["date"], reverse=True)
    total = sum(r["qty"] for r in rows)
    matched = sum(r["qty"] for r in rows if r["classification"] == "matched")
    products: dict[str, dict] = {}
    daily: dict[str, dict] = {}
    for r in rows:
        p = products.setdefault(code_of(r["sku"]), {"sku": code_of(r["sku"]), "qty": 0, "matched": 0, "unmatched": 0, "colors": {}})
        c = p["colors"].setdefault(color_key(r["color"]), {"color": r["color"], "sizes": {s: 0 for s in SIZES}, "qty": 0,
                                                           "matched": 0, "unmatched": 0})
        c["sizes"][r["size"]] += r["qty"]
        d = daily.setdefault(r["date"], {"date": r["date"], "matched": 0, "unmatched": 0, "total": 0})
        for bucket in (p, c):
            bucket["qty"] += r["qty"]
            bucket[r["classification"]] += r["qty"]
        d[r["classification"]] += r["qty"]
        d["total"] += r["qty"]
    product_rows = sorted(({**p, "share": p["qty"] / total * 100 if total else 0.0,
                            "colors": sorted(p["colors"].values(), key=lambda c: -c["qty"])} for p in products.values()),
                          key=lambda p: -p["qty"])
    debt = []
    for o in orders:
        if o["deleted"] or o["cancelled"] or (o["status"] == "Nháp" and not f.get("include_drafts")) \
                or (o["status"] == "Tạm dừng" and not f.get("include_paused")):
            continue
        for i in o["items"]:
            if (i["size"] in SIZES and i["qty"] > i["received"] and identity({**i, "supplier": o["supplier"]})
                    and needle in normalize_label(" ".join([o["code"], o["supplier"], i["sku"], i["color"], i["size"]]))):
                debt.append({"order_id": str(o["id"]), "code": o["code"], "supplier": o["supplier"], "delivery": o["delivery"],
                             "status": o["status"], "sku": i["sku"], "color": i["color"], "size": i["size"], "placed": i["qty"],
                             "received": i["received"], "pending": i["qty"] - i["received"],
                             "overdue": bool(o["delivery"] and o["delivery"] < today)})
    debt.sort(key=lambda r: (not r["overdue"], -r["pending"], r["code"]))
    limit = max(50, min(1000, int(f.get("limit") or 100)))
    return {"totals": {"received": total, "matched": matched, "unmatched": total - matched,
                       "unmatched_percent": (total - matched) / total * 100 if total else 0.0, "products": len(products),
                       "matched_receipts": len({r["receipt_id"] for r in rows if r["classification"] == "matched"}),
                       "unmatched_slips": len({r["draft_id"] for r in rows if r["classification"] == "unmatched"}),
                       "pending": sum(r["pending"] for r in debt), "pending_orders": len({r["order_id"] for r in debt}),
                       "overdue_orders": len({r["order_id"] for r in debt if r["overdue"]})},
            "products": product_rows, "daily": sorted(daily.values(), key=lambda d: d["date"]), "entries": rows[:limit],
            "entry_count": len(rows), "debt": debt[:limit], "debt_count": len(debt), "all_entries": rows}
