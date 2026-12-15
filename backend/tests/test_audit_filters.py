from datetime import datetime

from app.db.queries import execute


async def test_audit_filters(client, workflow, db_session):
    url = "/api/administration/audit"
    for day, role in [(1, "admin"), (2, "teacher"), (3, "admin")]:
        await execute(
            db_session,
            """INSERT INTO audit_logs
            (created_at, actor_user_id, actor_name, action, entity_type, entity_id)
            VALUES (:day,:uid,'Проверка','fixture.save','order',:entity)""",
            day=datetime(2026, 11, day, 10),
            uid=workflow[role].id,
            entity=str(day),
        )
    await db_session.commit()
    params = {"action": "fixture.save"}
    for query, expected in [
        ({}, ["3", "2", "1"]),
        ({"actor_id": workflow["teacher"].id}, ["2"]),
        ({"date_from": "2026-11-02", "date_to": "2026-11-03"}, ["3", "2"]),
        ({"date_to": "2026-11-01"}, ["1"]),
    ]:
        response = await client.get(url, params=params | query)
        assert [row["entity_id"] for row in response.json()["items"]] == expected
    assert (await client.get(url + "?date_from=2026-11-03&date_to=2026-11-01")).status_code == 422
    workflow["actor"] = workflow["teacher"]
    assert (await client.get(url)).status_code == 403


async def test_role_history_records_manual_changes_only(client, workflow):
    url = f"/api/administration/users/{workflow['teacher'].id}"
    data = (await client.get("/api/administration/users?role=TEACHER")).json()["items"][0]
    assert (await client.get(f"{url}/role-history")).json()["items"] == []

    for role in ("CHAIR_HEAD", "TEACHER"):
        data["role"] = role
        response = await client.put(url, json=data)
        assert response.status_code == 200, response.text
    response = await client.put(url, json={**data, "full_name": "Новое имя"})
    assert response.status_code == 200, response.text

    history = (await client.get(f"{url}/role-history")).json()["items"]
    assert [(row["previous_role"], row["new_role"]) for row in history] == [
        ("CHAIR_HEAD", "TEACHER"),
        ("TEACHER", "CHAIR_HEAD"),
    ]
    assert all(row["actor_id"] == workflow["admin"].id for row in history)
    assert (
        await client.get("/api/administration/users/2147483647/role-history")
    ).status_code == 404
    workflow["actor"] = workflow["teacher"]
    assert (await client.get(f"{url}/role-history")).status_code == 403


async def test_role_history_tracks_approved_access_request(client, workflow):
    url = "/api/administration/access-requests"
    for approved in (False, True):
        workflow["actor"] = workflow["guest"]
        request = await client.post(url, json=dict(requested_role="TEACHER", reason="Занятия"))
        workflow["actor"] = workflow["admin"]
        result = await client.put(f"{url}/{request.json()['id']}", json=dict(approved=approved))
        assert result.status_code == 200
        history = await client.get(f"/api/administration/users/{workflow['guest'].id}/role-history")
        assert history.json()["total"] == int(approved)
    assert history.json()["items"][0]["new_role"] == "TEACHER"
