from datetime import date, datetime

import pytest

from app.core.enums import UserRole
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import StudyGroup
from app.modules.periods.models import TestingPeriod as Period
from app.modules.testing.models import KnowledgeTest
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.users.schemas import UserRead


@pytest.fixture
async def sort_context(db_session, application):
    admin = User(id=1, full_name="Администратор", role=UserRole.ADMIN)
    db_session.add_all(
        [
            admin,
            Discipline(id=1, name="Информатика"),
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
    db_session.add_all(
        [
            KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1),
            KnowledgeTest(
                id=2,
                period_id=1,
                group_id=1,
                discipline_id=1,
                scheduled_at=datetime(2026, 12, 15, 10, 0),
            ),
            KnowledgeTest(
                id=3,
                period_id=1,
                group_id=1,
                discipline_id=1,
                scheduled_at=datetime(2026, 12, 10, 10, 0),
            ),
            KnowledgeTest(
                id=4,
                period_id=1,
                group_id=1,
                discipline_id=1,
                scheduled_at=datetime(2026, 12, 10, 10, 0),
            ),
        ]
    )
    await db_session.commit()

    application.dependency_overrides[get_current_user] = lambda: UserRead.model_validate(admin)
    yield admin
    application.dependency_overrides.pop(get_current_user, None)


async def test_checks_are_sorted_by_scheduled_date_and_id(client, sort_context):
    response = await client.get("/api/administration/checks")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [1, 3, 4, 2]
