from fastapi import FastAPI


def test_application_created(application):
    assert isinstance(application, FastAPI)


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
        "/api/periods",
        "/api/periods/{pid}",
        "/api/reports/overview",
        "/api/results",
        "/api/students",
        "/api/students/{uid}",
        "/api/testing",
        "/api/users",
    } <= paths
