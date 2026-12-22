import pytest
from sqlalchemy import insert

from app.api.common import record
from app.core.time import moscow_today
from app.db.queries import current_semester, one, rows
from app.db.tables import metadata

PARTICIPATION_URL = "/api/workflow/participation"
CHECKS_URL = "/api/workflow/testing"


@pytest.fixture
async def participation_data(workflow, db_session):
    chair = workflow["hod"]
    program = await one(
        db_session,
        "SELECT id FROM study_programs WHERE department_id=:department ORDER BY id LIMIT 1",
        department=chair.department_id,
    )
    group = await db_session.execute(
        insert(metadata.tables["study_groups"]).values(
            group_number="PARTICIPATION-101", study_program_id=program["id"], is_active=True
        )
    )
    disciplines = await rows(
        db_session,
        "SELECT id FROM disciplines WHERE department_id=:department ORDER BY id LIMIT 2",
        department=chair.department_id,
    )
    period = await current_semester(db_session)
    other_period = await one(
        db_session,
        "SELECT id FROM semesters WHERE id<>:period ORDER BY id DESC LIMIT 1",
        period=period["id"],
    )
    # Make the second semester editable without changing its identity.
    today = moscow_today().isoformat()
    await record(
        db_session,
        workflow["admin"],
        "py.period",
        "semester",
        other_period["id"],
        {"status": "OPEN", "start_date": today, "end_date": today},
    )
    foreign_department = await db_session.execute(
        insert(metadata.tables["departments"]).values(
            name="Другая кафедра ПОЗ", faculty_id=chair.faculty_id
        )
    )
    await db_session.commit()
    workflow["actor"] = chair
    return {
        "group_id": group.inserted_primary_key[0],
        "period_id": period["id"],
        "other_period_id": other_period["id"],
        "discipline_ids": [discipline["id"] for discipline in disciplines],
        "foreign_department_id": foreign_department.inserted_primary_key[0],
    }


async def saved_decisions(db_session, group_id, period_id):
    decisions = await rows(
        db_session,
        """SELECT selected_group_id, reason, decided_by_user_id
        FROM group_participation_decisions
        WHERE recommended_group_id=:group_id AND semester_id=:period_id ORDER BY id""",
        group_id=group_id,
        period_id=period_id,
    )
    await db_session.rollback()
    return decisions


async def group_checks(client, group_id, period_id):
    response = await client.get(CHECKS_URL, params={"period_id": period_id})
    assert response.status_code == 200, response.text
    return [check for check in response.json()["items"] if check["group_id"] == group_id]


async def test_group_participation_decision_states(
    client, workflow, db_session, participation_data
):
    group_id = participation_data["group_id"]
    period_id = participation_data["period_id"]
    discipline_ids = participation_data["discipline_ids"]
    assert await saved_decisions(db_session, group_id, period_id) == []
    assert await group_checks(client, group_id, period_id) == []

    accepted = dict(
        group_id=group_id, period_id=period_id, participates=True, discipline_ids=discipline_ids
    )
    response = await client.put(PARTICIPATION_URL, json=accepted)
    assert response.status_code == 200, response.text
    assert response.json() == {**accepted, "reason": None}
    assert await saved_decisions(db_session, group_id, period_id) == [
        {
            "selected_group_id": group_id,
            "reason": None,
            "decided_by_user_id": workflow["hod"].id,
        }
    ]
    checks = await group_checks(client, group_id, period_id)
    assert sorted(check["discipline_id"] for check in checks) == sorted(discipline_ids)
    assert all(check["status"] == "PLANNED" for check in checks)

    declined = {**accepted, "participates": False, "discipline_ids": [], "reason": "Практика"}
    response = await client.put(PARTICIPATION_URL, json=declined)
    assert response.status_code == 200, response.text
    assert response.json() == declined
    latest = (await saved_decisions(db_session, group_id, period_id))[-1]
    assert latest == {
        "selected_group_id": None,
        "reason": "Практика",
        "decided_by_user_id": workflow["hod"].id,
    }
    assert await group_checks(client, group_id, period_id) == []


async def test_group_participation_is_independent_by_semester(
    client, db_session, participation_data
):
    group_id = participation_data["group_id"]
    period_id = participation_data["period_id"]
    other_period_id = participation_data["other_period_id"]
    discipline_ids = participation_data["discipline_ids"]
    accepted = dict(
        group_id=group_id, period_id=period_id, participates=True, discipline_ids=discipline_ids
    )
    declined = dict(
        group_id=group_id, period_id=other_period_id, participates=False, reason="Практика"
    )
    for payload in (accepted, declined):
        response = await client.put(PARTICIPATION_URL, json=payload)
        assert response.status_code == 200, response.text

    first = await saved_decisions(db_session, group_id, period_id)
    second = await saved_decisions(db_session, group_id, other_period_id)
    assert len(first) == len(second) == 1
    assert first[0]["selected_group_id"] == group_id
    assert first[0]["reason"] is None
    assert second[0]["selected_group_id"] is None
    assert second[0]["reason"] == "Практика"
    assert sorted(
        check["discipline_id"] for check in await group_checks(client, group_id, period_id)
    ) == sorted(discipline_ids)
    assert await group_checks(client, group_id, other_period_id) == []


async def test_foreign_chair_cannot_modify_or_read_group_checks(
    client, workflow, db_session, participation_data
):
    group_id = participation_data["group_id"]
    period_id = participation_data["period_id"]
    discipline_ids = participation_data["discipline_ids"]
    accepted = dict(
        group_id=group_id, period_id=period_id, participates=True, discipline_ids=discipline_ids
    )
    response = await client.put(PARTICIPATION_URL, json=accepted)
    assert response.status_code == 200, response.text
    before = await saved_decisions(db_session, group_id, period_id)
    workflow["actor"] = workflow["hod"].model_copy(
        update={"department_id": participation_data["foreign_department_id"]}
    )
    response = await client.put(
        PARTICIPATION_URL,
        json={**accepted, "participates": False, "discipline_ids": [], "reason": "Отказ"},
    )
    assert response.status_code == 403, response.text
    assert await group_checks(client, group_id, period_id) == []
    assert await saved_decisions(db_session, group_id, period_id) == before
    workflow["actor"] = workflow["hod"]
    assert sorted(
        check["discipline_id"] for check in await group_checks(client, group_id, period_id)
    ) == sorted(discipline_ids)
