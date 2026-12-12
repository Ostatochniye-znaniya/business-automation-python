from fastapi import FastAPI


def test_application_created(application):
    assert isinstance(application, FastAPI)


async def test_health(client, monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    monkeypatch.setattr("app.main.engine", MagicMock())
    check = AsyncMock()
    monkeypatch.setattr("app.main.verify_migration", check)
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    check.assert_awaited_once()


async def test_swagger_and_openapi(client):
    assert (await client.get("/docs")).status_code == 200
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    paths = set(response.json()["paths"])
    assert {
        "/health",
        "/api/dashboard",
        "/api/departments",
        "/api/disciplines",
        "/api/groups",
        "/api/semesters",
        "/api/semesters/{semester_id}/close",
        "/api/reports",
        "/api/results/{testing_id}/statement",
        "/api/students",
        "/api/students/{id}",
        "/api/testing",
        "/api/users",
    } <= paths
    assert "/api/teacher/testing" in paths
    assert "/api/reports/analytical/import" in paths
    assert all(not path.startswith("/api/knowledge") for path in paths)
