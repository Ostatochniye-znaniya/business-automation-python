from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import insert

from app.db.queries import current_semester, one
from app.db.tables import metadata
from app.modules.departments.units import department_key

CHECKS_URL = "/api/administration/checks"


@pytest.fixture
async def scheduled_checks(workflow, db_session):
    async def add(table, **values):
        result = await db_session.execute(
            insert(metadata.tables[table]).values(**values)
        )
        return result.inserted_primary_key[0]

    admin = workflow["admin"]
    semester = await current_semester(db_session)
    another_period = (
        await one(
            db_session,
            "SELECT id FROM semesters WHERE id<>:current ORDER BY id DESC LIMIT 1",
            current=semester["id"],
        )
    )["id"]
    month = 3 if semester["semester_part"] == 1 else 10
    start = date(semester["semester_year"], month, 10)
    end = start + timedelta(days=1)

    other_department = await add(
        "departments", name="Кафедра вне фильтра", faculty_id=admin.faculty_id
    )
    other_faculty = await add("faculties", faculty_name="Факультет вне фильтра")
    foreign_department = await add(
        "departments", name="Чужая кафедра", faculty_id=other_faculty
    )

    async def catalog(chair, number):
        program = await add("study_programs", name=number, department_id=chair)
        group = await add("study_groups", group_number=number, study_program_id=program)
        discipline = await add(
            "disciplines", name=f"Дисциплина {number}", department_id=chair
        )
        return group, discipline

    selected = await catalog(admin.department_id, "FILTER-A")
    same_faculty = await catalog(other_department, "FILTER-B")
    foreign = await catalog(foreign_department, "FILTER-C")

    async def add_check(group, discipline, day, at=None, period=None):
        return await add(
            "testing",
            group_id=group,
            discipline_id=discipline,
            semester_id=period if period is not None else semester["id"],
            status="InProgress",
            scheduled_date=datetime.combine(day, time.min if day == start else at)
            if day is not None
            else None,
            scheduled_time=at,
        )

    # This row passes every condition except the text search.
    unmatched = await catalog(admin.department_id, "UNRELATED")
    await add_check(*unmatched, start, time(10))
    last = await add_check(*selected, end, time(23, 59, 59))
    tie_a = await add_check(*selected, start, time(12))
    tie_b = await add_check(*selected, start, time(12))
    first = await add_check(*selected, start, time.min)
    unscheduled = await add_check(*selected, None)
    previous = await add_check(*selected, start - timedelta(days=1), time(23, 59, 59))
    following = await add_check(*selected, end + timedelta(days=1), time.min)
    await add_check(*selected, start, time(9), period=another_period)
    await add_check(*same_faculty, start, time(9))
    await add_check(*foreign, start, time(9))
    await db_session.commit()

    return {
        "params": {
            "period_id": semester["id"],
            "faculty_id": admin.faculty_id,
            "department_id": department_key(admin.department_id),
            "search": "fIlTeR",
        },
        "raw_department": admin.department_id,
        "other_faculty": other_faculty,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "in_range": [first, tie_a, tie_b, last],
        "ordered": [unscheduled, previous, first, tie_a, tie_b, last, following],
    }


async def test_admin_checks_combines_filters_before_pagination(
    client, scheduled_checks
):
    params = {
        **scheduled_checks["params"],
        "date_from": scheduled_checks["date_from"],
        "date_to": scheduled_checks["date_to"],
    }
    expected = scheduled_checks["in_range"]
    for offset in (0, 2, 4):
        response = await client.get(
            CHECKS_URL, params={**params, "offset": offset, "limit": 2}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["total"] == len(expected)
        assert [row["id"] for row in result["items"]] == expected[offset : offset + 2]

    mismatch = await client.get(
        CHECKS_URL, params={**params, "faculty_id": scheduled_checks["other_faculty"]}
    )
    assert mismatch.status_code == 200, mismatch.text
    assert mismatch.json()["total"] == 0
    assert mismatch.json()["items"] == []


async def test_admin_checks_sort_unscheduled_first_and_keep_equal_times_stable(
    client, scheduled_checks
):
    params = scheduled_checks["params"]
    expected = scheduled_checks["ordered"]
    # The chosen limit puts the equal-time checks on different pages.
    for offset in (0, 2, 4, 6):
        response = await client.get(
            CHECKS_URL, params={**params, "offset": offset, "limit": 2}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["total"] == len(expected)
        assert [row["id"] for row in result["items"]] == expected[offset : offset + 2]


async def test_admin_checks_rejects_reversed_date_range(client, scheduled_checks):
    response = await client.get(
        CHECKS_URL,
        params={
            **scheduled_checks["params"],
            "date_from": scheduled_checks["date_to"],
            "date_to": scheduled_checks["date_from"],
        },
    )
    assert response.status_code == 422
    assert (
        response.json()["detail"]
        == "Дата начала периода не может быть позже даты окончания"
    )


@pytest.mark.parametrize("bound", ["date_from", "date_to"])
async def test_admin_checks_single_date_bound(client, scheduled_checks, bound):
    params = {**scheduled_checks["params"], bound: scheduled_checks[bound]}
    ordered = scheduled_checks["ordered"]
    expected = ordered[2:] if bound == "date_from" else ordered[1:-1]
    response = await client.get(CHECKS_URL, params=params)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == len(expected)
    assert [row["id"] for row in result["items"]] == expected


async def test_admin_checks_rejects_raw_department_id(client, scheduled_checks):
    params = {
        **scheduled_checks["params"],
        "department_id": scheduled_checks["raw_department"],
    }
    response = await client.get(CHECKS_URL, params=params)
    assert response.status_code == 422
    assert response.json()["detail"] == "Выберите кафедру из справочника"
