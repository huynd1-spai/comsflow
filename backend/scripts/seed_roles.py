"""Create one test login per role in the demo workspace (idempotent). Test data only.

    uv run python scripts/seed_roles.py [--api http://127.0.0.1:8000] [--password role-pass-123]
Accounts: manager@/accountant@/warehouse@/viewer@example.com
"""
import argparse

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://127.0.0.1:8000")
ap.add_argument("--password", default="role-pass-123")
a = ap.parse_args()
c = httpx.Client(base_url=a.api + "/api", timeout=30)
owner = c.post("/auth/login", json={"email": "demo@example.com", "password": "demo-pass-123"}).json()
h = {"Authorization": f"Bearer {owner['token']}", "X-Workspace-Id": owner["me"]["workspaces"][0]["id"]}
for role in ("manager", "accountant", "warehouse", "viewer"):
    email = f"{role}@example.com"
    r = c.post("/auth/register", json={"email": email, "password": a.password, "full_name": role.capitalize(), "workspace_name": f"{role} (cá nhân)"})
    if r.status_code not in (201, 409):
        raise SystemExit(f"register {email}: {r.status_code} {r.text}")
    m = c.post(f"/auth/workspaces/{h['X-Workspace-Id']}/members", headers=h, json={"email": email, "role": role})
    print(email, "->", role, m.status_code)
