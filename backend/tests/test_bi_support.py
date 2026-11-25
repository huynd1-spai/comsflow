"""Shared fixtures/helpers for the BI tests (imported by test_bi_*.py; contains no tests)."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.services import bi_apikeys, kpi_registry

TODAY = date.today()
D_FROM = (TODAY - timedelta(days=9)).isoformat()
D_TO = TODAY.isoformat()
MONTH = TODAY.strftime("%Y-%m")


def kpi(key, value, *, label=None, department="Kinh doanh", unit="count", good="up", prev=None, requires=None, module="fake"):
    row = {"key": key, "label": label or key, "value": value, "unit": unit, "department": department, "module": module,
           "good_direction": good, "prev": prev}
    if requires:
        row["requires"] = requires
    return row


def alert(code, message, severity="warning", module="fake", requires=None):
    row = {"severity": severity, "module": module, "code": code, "message": message}
    if requires:
        row["requires"] = requires
    return row


class FakeRegistry:
    """Replaces the KPI registry: only the providers added here exist (plus the real finance_orders when asked)."""

    def __init__(self, monkeypatch):
        self.providers: dict[str, SimpleNamespace] = {}
        self.order: list[str] = []
        self.real = kpi_registry._provider
        self.use_real = False
        monkeypatch.setattr(kpi_registry, "MODULES", self.order)
        monkeypatch.setattr(kpi_registry, "_provider", self._provider)

    def _provider(self, mod):
        if mod in self.providers:
            return self.providers[mod]
        return self.real(mod) if mod == "finance_orders" and self.use_real else None

    def add(self, name, kpis=None, alerts=None, kpis_error=None, alerts_error=None):
        def k(db, ws, a, b):
            if kpis_error:
                raise kpis_error
            return kpis(a, b) if callable(kpis) else (kpis or [])

        def al(db, ws, a, b):
            if alerts_error:
                raise alerts_error
            return alerts(a, b) if callable(alerts) else (alerts or [])
        self.providers[name] = SimpleNamespace(kpis=k, alerts=al)
        self.order.append(name)
        return self

    def real_finance(self):
        self.use_real = True
        self.order.insert(0, "finance_orders")
        return self


@pytest.fixture()
def reg(monkeypatch):
    return FakeRegistry(monkeypatch)


@pytest.fixture(autouse=True)
def _reset_api_state():
    bi_apikeys.reset_state()
    yield
    bi_apikeys.reset_state()


@pytest.fixture()
def accountant(make_user):
    return make_user("acct@example.com", "accountant")


@pytest.fixture()
def manager(make_user):
    return make_user("mgr@example.com", "manager")


@pytest.fixture()
def viewer(make_user):
    return make_user("viewer@example.com", "viewer")


@pytest.fixture()
def other_ws(client):
    """A second, unrelated owner with his own workspace."""
    r = client.post("/api/auth/register", json={"email": "other@example.com", "password": "correct-horse-2", "full_name": "Other"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": r.json()["me"]["workspaces"][0]["id"]}


def rng():
    return {"date_from": D_FROM, "date_to": D_TO}
