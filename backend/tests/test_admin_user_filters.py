import pytest

from app.core.enums import DepartmentType, UserRole
from app.modules.departments.models import Department
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.users.schemas import UserRead


@pytest.fixture
async def users_context(db_session, application):
    db_session.add_all(
        [
            Department(id=1, name="ФИТ", type=DepartmentType.FACULTY),
            Department(id=2, name="ФЭУ", type=DepartmentType.FACULTY),
        ]
    )
    await db_session.flush()
    admin = User(id=1, full_name="Администратор", role=UserRole.ADMIN)
    teacher_one = User(
        id=2,
        full_name="Иванов Иван",
        email="ivanov@example.test",
        role=UserRole.TEACHER,
        department_id=1,
    )
    teacher_two = User(
        id=3,
        full_name="Петров Пётр",
        email="petrov@example.test",
        role=UserRole.TEACHER,
        department_id=2,
        is_active=False,
    )
    lpr = User(id=4, full_name="ЛПР", role=UserRole.LPR)
    db_session.add_all([admin, teacher_one, teacher_two, lpr])
    await db_session.commit()

    context = {"actor": UserRead.model_validate(admin), "teacher": teacher_one}
    application.dependency_overrides[get_current_user] = lambda: context["actor"]
    yield context
    application.dependency_overrides.pop(get_current_user, None)


async def test_users_filters_by_search_name(client, users_context):
    response = await client.get("/api/administration/users?search=Иванов")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [2]


async def test_users_filters_by_search_email(client, users_context):
    response = await client.get("/api/administration/users?search=petrov@")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_users_filters_by_role(client, users_context):
    response = await client.get("/api/administration/users?role=TEACHER")

    assert response.status_code == 200
    assert {item["id"] for item in response.json()["items"]} == {2, 3}


async def test_users_filters_by_department(client, users_context):
    response = await client.get("/api/administration/users?department_id=2")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_users_filters_by_active_status(client, users_context):
    response = await client.get("/api/administration/users?is_active=false")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_users_combines_filters(client, users_context):
    response = await client.get(
        "/api/administration/users?search=Петров&role=TEACHER&department_id=2&is_active=false"
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [3]


async def test_teacher_cannot_list_users(client, users_context):
    users_context["actor"] = UserRead.model_validate(users_context["teacher"])

    response = await client.get("/api/administration/users")

    assert response.status_code == 403
