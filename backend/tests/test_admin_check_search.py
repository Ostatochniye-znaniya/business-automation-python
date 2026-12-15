import pytest


@pytest.mark.parametrize("field", ["department_name", "teacher_name", "group_name"])
async def test_checks_search(client, workflow, field):
    url = "/api/administration/checks"
    checks = (await client.get(url)).json()["items"]
    term = next(row[field] for row in checks if row[field])
    response = await client.get(url, params={"search": term.swapcase()})
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["items"]} == {
        row["id"] for row in checks if row[field] == term
    }
    assert (await client.get(url, params={"search": "нет-такого"})).json()["items"] == []


async def test_teacher_cannot_search_checks(client, workflow):
    workflow["actor"] = workflow["teacher"]
    assert (await client.get("/api/administration/checks?search=Ivanov")).status_code == 403
