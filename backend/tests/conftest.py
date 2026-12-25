import os
import shutil
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.db import Base, get_db, get_engine
from app.main import create_app, init_db


def _test_url() -> str:
    url = get_settings().test_database_url or os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured")
    if "test" not in (make_url(url).database or ""):  # every test empties all tables
        pytest.exit("TEST_DATABASE_URL phải trỏ tới database có chữ 'test' trong tên: test sẽ XÓA SẠCH mọi bảng.", returncode=2)
    return url


@pytest.fixture(scope="session")
def engine():
    eng = get_engine(_test_url())
    init_db(eng)
    return eng


@pytest.fixture()
def db_session(engine):
    Session = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    with engine.begin() as c:
        names = ",".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    return Session


@pytest.fixture()
def client(db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    app = create_app()

    def _db():
        s = db_session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    get_settings.cache_clear()


@pytest.fixture()
def auth(client):
    """Registers an owner and returns headers incl. workspace id."""
    r = client.post("/api/auth/register", json={"email": "owner@example.com", "password": "correct-horse-1", "full_name": "Owner"})
    assert r.status_code == 201, r.text
    me = r.json()["me"]
    return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": me["workspaces"][0]["id"]}


@pytest.fixture()
def make_user(client, auth):
    """make_user(email, role) -> headers of a new member with that role in the owner's workspace."""
    def _make(email: str, role: str) -> dict:
        r = client.post("/api/auth/register", json={"email": email, "password": "another-pass-1"})
        assert r.status_code == 201, r.text
        assert client.post(f"/api/auth/workspaces/{auth['X-Workspace-Id']}/members", headers=auth, json={"email": email, "role": role}).status_code == 201
        return {"Authorization": f"Bearer {r.json()['token']}", "X-Workspace-Id": auth["X-Workspace-Id"]}
    return _make
