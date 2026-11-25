"""Seed demo data for the BI module through the public API (idempotent).

    uv run python scripts/seed_bi.py [--api http://127.0.0.1:8000] [--email demo@example.com] [--password demo-pass-123]

Creates (only what is missing): KPI targets of the current month for the KPIs the modules report right now (so run seed_demo.py
and the other module seeds first for a richer scorecard), three anomaly rules and one read-only API key. The API secret is
printed ONCE, only when the key is created. Targets are fictional demo goals derived from the current figures.
"""
import argparse
import sys
from datetime import date

import httpx

RULES = [
    {"name": "Doanh thu giảm mạnh so với kỳ trước", "kpi_key": "net_revenue", "mode": "change_pct", "operator": "lt", "warn_threshold": -15, "danger_threshold": -30},
    {"name": "Đơn Nháp tồn đọng", "kpi_key": "draft_orders", "mode": "absolute", "operator": "gt", "warn_threshold": 5, "danger_threshold": 15},
    {"name": "ADS / GMV quá cao", "kpi_key": "ads_ratio", "mode": "absolute", "operator": "gt", "warn_threshold": 30, "danger_threshold": 40},
]
KEY_NAME = "Demo - Looker Studio (chỉ đọc)"
PER_DEPARTMENT = 3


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

    def ok(resp):
        if resp.status_code >= 400:
            print("ERROR", resp.request.method, resp.request.url.path, resp.status_code, resp.text[:300])
            sys.exit(1)
        return resp

    today = date.today()
    month = today.strftime("%Y-%m")
    first = today.replace(day=1)
    dash = ok(c.get("/bi/dashboard", headers=h, params={"date_from": first.isoformat(), "date_to": today.isoformat()})).json()
    have = {(t["department"], t["kpi_key"]) for t in ok(c.get("/bi/kpi/targets", headers=h, params={"month": month})).json()}
    made = 0
    for dep in dash["departments"]:
        picked = sum(1 for d, _ in have if d == dep["department"])  # idempotent: a department that already has targets is left alone
        for k in dep["kpis"]:
            if picked >= PER_DEPARTMENT:
                break
            if k["value"] is None or k["value"] <= 0 or k["unit"] not in ("vnd", "count", "pct", "units", "days") or (dep["department"], k["key"]) in have:
                continue
            up = k.get("good_direction") != "down"
            target = k["value"] * (1.15 if up else 1.25)
            target = round(target, 2) if k["unit"] in ("pct", "days") else int(round(target))
            body = {"department": dep["department"], "kpi_key": k["key"], "month": month, "target": target, "direction": "up" if up else "down",
                    "weight": 2 if picked == 0 else 1, "note": "Mục tiêu demo (seed_bi.py)"}
            ok(c.post("/bi/kpi/targets", headers=h, json=body))
            picked += 1
            made += 1
    print(f"KPI targets created: {made} (month {month})")

    existing = {r["name"] for r in ok(c.get("/bi/alerts/rules", headers=h)).json()}
    new_rules = 0
    for rule in RULES:
        if rule["name"] not in existing:
            ok(c.post("/bi/alerts/rules", headers=h, json=rule))
            new_rules += 1
    print(f"Alert rules created: {new_rules}")

    keys = ok(c.get("/bi/api-keys", headers=h)).json()["keys"]
    if any(k["name"] == KEY_NAME and k["status"] == "active" for k in keys):
        print("API key already exists (the secret was shown when it was created).")
    else:
        k = ok(c.post("/bi/api-keys", headers=h, json={"name": KEY_NAME, "scopes": ["read:orders", "read:products", "read:stock", "read:kpis"],
                                                         "expires_in_days": 365})).json()
        print("API key created. SECRET (shown only now):", k["secret"])
        print(f"  curl -H 'X-API-Key: {k['secret']}' '{a.api}/api/bi/public/v1/products'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
