import pytest


@pytest.mark.parametrize("search", ["ПРЕПОДАВАТЕЛЬ", "teacher@example.invalid"])
async def test_users_filters(client, workflow, search):
    url = "/api/administration/users"
    teacher = workflow["teacher"]
    units = (await client.get("/api/departments")).json()["items"]
    chair = next(unit for unit in units if unit["type"] == "DEPARTMENT")
    params = dict(search=search, role="TEACHER", department_id=chair["id"], is_active=True)
    response = await client.get(url, params=params)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [teacher.id]
    for key, value in (
        ("role", "ADMIN"),
        ("department_id", chair["parent_id"]),
        ("is_active", False),
    ):
        assert (await client.get(url, params={**params, key: value})).json()["items"] == []


async def test_teacher_cannot_list_users(client, workflow):
    workflow["actor"] = workflow["teacher"]
    assert (await client.get("/api/administration/users")).status_code == 403
