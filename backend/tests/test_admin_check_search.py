from datetime import date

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
async def checks_context(db_session, application):
    admin = User(id=1, full_name="Администратор", role=UserRole.ADMIN)
    teacher = User(id=2, full_name="Ivanov Ivan", role=UserRole.TEACHER, department_id=1)
    db_session.add_all(
        [
            Department(
                id=1,
                name="Кафедра информационных технологий",
                type=DepartmentType.DEPARTMENT,
            ),
            admin,
            teacher,
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            Discipline(id=1, name="Информатика", department_id=1),
            StudyGroup(id=1, name="261-001"),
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
    db_session.add(KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1, teacher_id=2))
    await db_session.commit()

    context = {"actor": UserRead.model_validate(admin), "teacher": teacher}
    application.dependency_overrides[get_current_user] = lambda: context["actor"]
    yield context
    application.dependency_overrides.pop(get_current_user, None)


async def test_checks_search_by_department(client, checks_context):
    response = await client.get("/api/administration/checks?search=информационных")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_checks_search_by_teacher(client, checks_context):
    response = await client.get("/api/administration/checks?search=Ivanov")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_checks_search_by_group(client, checks_context):
    response = await client.get("/api/administration/checks?search=261-001")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1]


async def test_checks_search_returns_empty_for_unknown_term(client, checks_context):
    response = await client.get("/api/administration/checks?search=нет-такого")

    assert response.status_code == 200
    assert response.json()["items"] == []


async def test_teacher_cannot_search_checks(client, checks_context):
    checks_context["actor"] = UserRead.model_validate(checks_context["teacher"])

    response = await client.get("/api/administration/checks?search=Ivanov")

    assert response.status_code == 403
