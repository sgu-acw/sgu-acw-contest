"""Test fixtures for the independent contest proctoring server."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import db as db_module
from app.config import get_settings
from app.main import create_app


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SGU_CONTEST_DATABASE_URL", f"sqlite:///{tmp_path / 'contest.db'}")
    monkeypatch.setenv("SGU_CONTEST_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("SGU_CONTEST_BOOTSTRAP_PROCTOR_PASSWORD", "test-proctor-pass")
    monkeypatch.setenv("SGU_CONTEST_OAUTH_CLIENT_ID", "contest-dashboard")
    monkeypatch.setenv("SGU_CONTEST_OAUTH_CLIENT_SECRET", "contest-secret")
    monkeypatch.setenv("SGU_CONTEST_ALLOW_DEV_CLIENT_BIND", "true")

    get_settings.cache_clear()
    db_module.reset_engine()
    db_module.init_db()
    yield tmp_path
    db_module.reset_engine()
    get_settings.cache_clear()


@pytest.fixture()
def client(env):
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture()
def proctor_headers(client):
    resp = client.post(
        "/api/auth/dev-login",
        json={"password": "test-proctor-pass", "display_name": "主考官"},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
