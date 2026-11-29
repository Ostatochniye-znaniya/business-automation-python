from datetime import UTC, datetime

import pytest

from app.core.enums import UserRole
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import AuditEvent, User
from app.modules.users.schemas import UserRead


@pytest.fixture
async def audit_context(db_session, application):
    admin = User(id=1, full_name="Администратор", role=UserRole.ADMIN)
    teacher = User(id=2, full_name="Преподаватель", role=UserRole.TEACHER)
    db_session.add_all([admin, teacher])
    await db_session.flush()
    db_session.add_all(
        [
            AuditEvent(
                id=1,
                actor_id=1,
                action="order.save",
                entity_id=10,
                details={},
                created_at=datetime(2026, 11, 1, 10, 0),
            ),
            AuditEvent(
                id=2,
                actor_id=1,
                action="period.delete",
                entity_id=20,
                details={},
                created_at=datetime(2026, 11, 2, 10, 0),
            ),
            AuditEvent(
                id=3,
                actor_id=2,
                action="user.save",
                entity_id=30,
                details={},
                created_at=datetime(2026, 11, 3, 10, 0),
            ),
        ]
    )
    await db_session.commit()

    context = {"actor": UserRead.model_validate(admin), "teacher": teacher}
    application.dependency_overrides[get_current_user] = lambda: context["actor"]
    yield context
    application.dependency_overrides.pop(get_current_user, None)


async def test_audit_returns_events_newest_first(client, audit_context):
    response = await client.get("/api/administration/audit")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3, 2, 1]


async def test_audit_filters_by_action(client, audit_context):
    response = await client.get("/api/administration/audit?action=period.delete")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [2]


async def test_audit_filters_by_actor(client, audit_context):
    response = await client.get("/api/administration/audit?actor_id=2")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_audit_filters_by_date_range(client, audit_context):
    response = await client.get("/api/administration/audit?date_from=2026-11-02&date_to=2026-11-03")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3, 2]


async def test_audit_filters_until_one_day(client, audit_context):
    response = await client.get("/api/administration/audit?date_to=2026-11-01")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_audit_rejects_reversed_date_range(client, audit_context):
    response = await client.get("/api/administration/audit?date_from=2026-11-03&date_to=2026-11-01")

    assert response.status_code == 422


async def test_audit_combines_filters(client, audit_context):
    response = await client.get(
        "/api/administration/audit?action=order.save&actor_id=1&date_from=2026-11-01"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_teacher_cannot_read_audit(client, audit_context):
    audit_context["actor"] = UserRead.model_validate(audit_context["teacher"])

    response = await client.get("/api/administration/audit")

    assert response.status_code == 403


async def test_role_history_records_manual_changes_only(client, audit_context):
    url = "/api/administration/users/2"
    data = UserRead.model_validate(audit_context["teacher"]).model_dump(exclude={"id"}, mode="json")
    assert (await client.get(f"{url}/role-history")).json() == []

    for role in ("CHAIR_HEAD", "TEACHER"):
        data["role"] = role
        response = await client.put(url, json=data)
        assert response.status_code == 200, response.text
    response = await client.put(url, json={**data, "full_name": "Новое имя"})
    assert response.status_code == 200, response.text

    history = (await client.get(f"{url}/role-history")).json()
    assert [(row["previous_role"], row["new_role"]) for row in history] == [
        ("CHAIR_HEAD", "TEACHER"),
        ("TEACHER", "CHAIR_HEAD"),
    ]
    assert all(row["actor_id"] == 1 and row["actor_name"] == "Администратор" for row in history)
    assert datetime.fromisoformat(history[0]["created_at"]).tzinfo == UTC
    page = await client.get(f"{url}/role-history", params={"offset": 1, "limit": 1})
    assert page.json() == history[1:]
    assert (await client.get("/api/administration/users/1/role-history")).json() == []


async def test_role_history_tracks_approved_access_request(client, audit_context):
    admin = audit_context["actor"]
    history_url = "/api/administration/users/2/role-history"
    for approved in (False, True):
        audit_context["actor"] = UserRead.model_validate(audit_context["teacher"])
        result = await client.post(
            "/api/administration/access-requests",
            json={"requested_role": "CHAIR_HEAD", "reason": "Назначение заведующим"},
        )
        assert result.status_code == 201, result.text
        audit_context["actor"] = admin
        decision_url = f"/api/administration/access-requests/{result.json()['id']}"
        result = await client.put(decision_url, json={"approved": approved})
        assert result.status_code == 200, result.text
        assert (await client.put(decision_url, json={"approved": approved})).status_code == 409

        history = (await client.get(history_url)).json()
        assert len(history) == int(approved)
    assert history[0]["previous_role"] == "TEACHER"
    assert history[0]["new_role"] == "CHAIR_HEAD"
    assert history[0]["actor_id"] == admin.id


async def test_role_history_checks_permissions_and_employee(client, audit_context):
    assert (await client.get("/api/administration/users/99/role-history")).status_code == 404
    audit_context["actor"] = UserRead.model_validate(audit_context["teacher"])
    assert (await client.get("/api/administration/users/2/role-history")).status_code == 403
