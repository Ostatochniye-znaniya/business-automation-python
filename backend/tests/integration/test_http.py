from unittest.mock import AsyncMock, MagicMock

import pytest


async def test_health_refuses_incompatible_schema(client, monkeypatch):
    monkeypatch.setattr("app.main.engine", MagicMock())
    monkeypatch.setattr("app.main.verify_migration", AsyncMock(side_effect=RuntimeError("schema")))
    monkeypatch.setattr("app.main.record_failure", AsyncMock(return_value="trace"))
    response = await client.get("/health")
    assert response.status_code == 503
    assert response.headers["X-Trace-Id"] == "trace"


@pytest.mark.parametrize("path", ["/api/users/me", "/api/users", "/api/planning", "/api/groups"])
async def test_headers_do_not_grant_access(client, path):
    response = await client.get(path, headers={"X-User-Id": "1", "X-Role": "admin"})
    assert response.status_code == 401


async def test_demo_requires_opt_in(client):
    assert (await client.get("/api/auth/dev-users")).json()["enabled"] is False
    assert (await client.post("/api/auth/dev-login?role=admin")).status_code == 404
