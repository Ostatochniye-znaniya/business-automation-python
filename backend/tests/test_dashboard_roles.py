import pytest
from sqlalchemy import insert

from app.db.queries import current_semester, one
from app.db.tables import metadata
from app.modules.departments.units import department_key
from app.modules.users.identity import DEMO_PREFIX, find_user


@pytest.fixture
async def dashboard_data(workflow, db_session):
    async def add(table, **values):
        result = await db_session.execute(insert(metadata.tables[table]).values(**values))
        return result.inserted_primary_key[0]

    dean = await find_user(db_session, external_id=DEMO_PREFIX + "rod")
    faculty = dean.faculty_id
    department = workflow["hod"].department_id
    other_department = await add("departments", name="Кафедра аудита", faculty_id=faculty)
    other_faculty = await add("faculties", faculty_name="Факультет аудита")
    foreign_department = await add("departments", name="Чужая кафедра", faculty_id=other_faculty)

    current = (await current_semester(db_session))["id"]
    # Use an empty semester so that demo checks cannot affect the expected totals.
    semester = (await one(
        db_session, "SELECT id FROM semesters WHERE id<>:current ORDER BY id DESC LIMIT 1",
        current=current,
    ))["id"]

    async def add_group(chair, number):
        program = await add("study_programs", name=f"Программа {number}", department_id=chair)
        return await add("study_groups", group_number=number, study_program_id=program)

    async def add_check(group, chair, subject, *, status="Completed", period=semester):
        discipline = await add("disciplines", name=subject, department_id=chair)
        await add(
            "testing", group_id=group, discipline_id=discipline, semester_id=period, status=status
        )

    main_group = await add_group(department, "AUDIT-101")
    await add_check(main_group, department, "Базы данных")
    await add_check(main_group, department, "Алгоритмы")

    cancelled_group = await add_group(department, "AUDIT-102")
    await add_check(cancelled_group, department, "Отмена", status="Cancelled")
    await add_check(cancelled_group, department, "Другой семестр", period=current)

    same_faculty_group = await add_group(other_department, "AUDIT-201")
    await add_check(same_faculty_group, other_department, "Экономика")

    foreign_group = await add_group(foreign_department, "AUDIT-301")
    await add_check(foreign_group, foreign_department, "Геометрия")
    await db_session.commit()

    return {
        "semester": semester,
        "actors": {**workflow, "rod": dean},
        "faculty": faculty,
        "other_faculty": other_faculty,
        "department": department_key(department),
    }


@pytest.mark.parametrize("role", ["admin", "lpr", "rod", "hod", "teacher"])
async def test_dashboard_scopes_and_aggregates_checks_by_role(client, workflow, dashboard_data, role):
    workflow["actor"] = dashboard_data["actors"][role]
    response = await client.get("/api/dashboard", params={"period_id": dashboard_data["semester"]})
    assert response.status_code == 200, response.text

    if role in {"admin", "lpr"}:
        expected = {dashboard_data["faculty"]: (2, 3), dashboard_data["other_faculty"]: (1, 1)}
    elif role == "rod":
        expected = {dashboard_data["faculty"]: (2, 3)}
    else:
        expected = {dashboard_data["department"]: (1, 2)}

    units = response.json()["departments"]
    assert len(units) == len(expected)
    assert {
        unit["id"]: (unit["groups"]["actual"], unit["disciplines"]["actual"])
        for unit in units
    } == expected
    for unit in units:
        groups, _ = expected[unit["id"]]
        assert unit["groups"]["required"] == groups
        assert unit["disciplines"]["required"] == 2 * groups


async def test_guest_cannot_read_dashboard(client, workflow, dashboard_data):
    workflow["actor"] = workflow["guest"]
    response = await client.get("/api/dashboard", params={"period_id": dashboard_data["semester"]})
    assert response.status_code == 403
