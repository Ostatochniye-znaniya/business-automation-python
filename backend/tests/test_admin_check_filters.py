from datetime import date, datetime

import pytest

from app.core.enums import DepartmentType, UserRole
from app.modules.departments.models import Department
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import StudyGroup
from app.modules.periods.models import TestingPeriod as Period
from app.modules.testing.models import KnowledgeTest
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.users.schemas import UserRead


@pytest.fixture
async def filters_context(db_session, application):
    admin = User(id=1, full_name="Администратор", role=UserRole.ADMIN)
    db_session.add_all(
        [
            admin,
            Department(id=10, name="ФИТ", type=DepartmentType.FACULTY),
            Department(id=20, name="ФЭУ", type=DepartmentType.FACULTY),
            Department(id=11, name="Кафедра ИТ", type=DepartmentType.DEPARTMENT, parent_id=10),
            Department(
                id=12,
                name="Кафедра ИВТ",
                type=DepartmentType.DEPARTMENT,
                parent_id=10,
            ),
            Department(
                id=21,
                name="Кафедра экономики",
                type=DepartmentType.DEPARTMENT,
                parent_id=20,
            ),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            Discipline(id=1, name="Информатика", department_id=11),
            Discipline(id=2, name="Программирование", department_id=12),
            Discipline(id=3, name="Экономика", department_id=21),
            StudyGroup(id=1, name="261-001"),
            StudyGroup(id=2, name="262-001"),
            StudyGroup(id=3, name="263-001"),
            Period(
                id=1,
                name="2026/2027, осень",
                academic_year="2026/2027",
                semester=1,
                start_date=date(2026, 9, 1),
                end_date=date(2027, 1, 31),
            ),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            KnowledgeTest(
                id=1,
                period_id=1,
                group_id=1,
                discipline_id=1,
                teacher_id=1,
                scheduled_at=datetime(2026, 12, 10, 10, 0),
            ),
            KnowledgeTest(
                id=2,
                period_id=1,
                group_id=2,
                discipline_id=2,
                teacher_id=1,
                scheduled_at=datetime(2026, 12, 12, 10, 0),
            ),
            KnowledgeTest(
                id=3,
                period_id=1,
                group_id=3,
                discipline_id=3,
                teacher_id=1,
                scheduled_at=datetime(2026, 12, 20, 10, 0),
            ),
        ]
    )
    await db_session.commit()

    application.dependency_overrides[get_current_user] = lambda: UserRead.model_validate(admin)
    yield admin
    application.dependency_overrides.pop(get_current_user, None)


async def test_checks_filter_by_faculty(client, filters_context):
    response = await client.get("/api/administration/checks?faculty_id=10")

    assert response.status_code == 200
    assert {item["id"] for item in response.json()["items"]} == {1, 2}


async def test_checks_filter_by_department(client, filters_context):
    response = await client.get("/api/administration/checks?department_id=11")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_checks_filter_by_date_range(client, filters_context):
    response = await client.get(
        "/api/administration/checks?date_from=2026-12-11&date_to=2026-12-15"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [2]


async def test_checks_filter_by_date_from_only(client, filters_context):
    response = await client.get("/api/administration/checks?date_from=2026-12-15")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_checks_filter_by_date_to_only(client, filters_context):
    response = await client.get("/api/administration/checks?date_to=2026-12-11")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_checks_filter_combines(client, filters_context):
    response = await client.get(
        "/api/administration/checks?faculty_id=10&department_id=12&date_from=2026-12-11"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [2]


async def test_checks_filter_rejects_reversed_dates(client, filters_context):
    response = await client.get(
        "/api/administration/checks?date_from=2026-12-20&date_to=2026-12-10"
    )

    assert response.status_code == 422
