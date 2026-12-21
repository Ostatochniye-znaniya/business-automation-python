from datetime import date, timedelta

import pytest

from app.db.queries import current_semester, execute, one, rows

API = "/api/workflow"


@pytest.fixture
async def plan(db_session, workflow):
    """Demo checks plus two clean groups and one check of another department."""

    async def insert(sql, **params):
        return (await execute(db_session, sql, **params)).lastrowid

    sid = (await current_semester(db_session))["id"]
    tests = await rows(
        db_session,
        """SELECT t.id,t.group_id,g.group_number name,g.study_program_id program,d.name discipline
        FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN disciplines d ON d.id=t.discipline_id
        WHERE g.group_number LIKE '%-101' OR g.group_number LIKE '%-102' ORDER BY t.id""",
    )
    faculty = await insert("INSERT INTO faculties(faculty_name) VALUES('Чужой институт')")
    chair = await insert(
        "INSERT INTO departments(name,faculty_id) VALUES('Чужая кафедра',:f)", f=faculty
    )
    program = await insert(
        "INSERT INTO study_programs(name,department_id) VALUES('Чужая программа',:d)", d=chair
    )
    groups = [
        await insert(
            """INSERT INTO study_groups(group_number,study_program_id,is_active,education_level)
            VALUES(:n,:p,1,'bachelor')""",
            n=name,
            p=owner,
        )
        for name, owner in (
            ("Пакет-1", tests[0]["program"]),
            ("Пакет-2", tests[0]["program"]),
            ("Чужая-1", program),
        )
    ]
    disciplines = [
        r["id"] for r in await rows(db_session, "SELECT id FROM disciplines ORDER BY id LIMIT 3")
    ]
    foreign_test = await insert(
        "INSERT INTO testing(group_id,semester_id,discipline_id,status) VALUES(:g,:s,:d,'Planned')",
        g=groups[2],
        s=sid,
        d=disciplines[0],
    )
    await db_session.commit()
    workflow["actor"] = workflow["hod"]
    today = date.today()
    return dict(
        tests=tests,
        groups=groups[:2],
        foreign_group=groups[2],
        foreign_test=foreign_test,
        participation=dict(period_id=sid, participates=True, discipline_ids=disciplines[:2]),
        assignment=dict(
            teacher_ids=[workflow["teacher"].id],
            start_date=today.isoformat(),
            end_date=(today + timedelta(days=3)).isoformat(),
            room="Б-303",
        ),
        disciplines=disciplines,
    )


async def state(db):
    return [
        await rows(db, f"SELECT * FROM {table} ORDER BY id")
        for table in (
            "testing",
            "group_participation_decisions",
            "workflow_notifications",
            "audit_logs",
        )
    ] + [await rows(db, "SELECT * FROM testing_teacher_approval ORDER BY testing_id,teacher_id")]


async def rejected(client, db, path, body, status, detail):
    before = await state(db)
    response = await client.put(f"{API}/{path}/batch", json=body)
    assert (response.status_code, response.json()) == (status, {"detail": detail})
    assert await state(db) == before


async def count(db, sql, **params):
    return (await one(db, f"SELECT COUNT(*) n FROM {sql}", **params))["n"]


async def test_participation_batch(client, db_session, plan):
    ids = plan["groups"][::-1]
    response = await client.put(
        f"{API}/participation/batch", json=dict(plan["participation"], group_ids=ids)
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"] == [
        dict(plan["participation"], group_id=gid, reason=None) for gid in ids
    ]
    for gid in ids:
        assert await count(db_session, "testing WHERE group_id=:g", g=gid) == 2
        assert (
            await count(
                db_session,
                "audit_logs WHERE action='group.participation' AND entity_id=:g",
                g=str(gid),
            )
            == 1
        )


async def test_assignments_batch(client, db_session, plan):
    ids = [plan["tests"][2]["id"], plan["tests"][0]["id"]]
    before = await count(db_session, "workflow_notifications WHERE type='testing_period_updated'")
    response = await client.put(
        f"{API}/testing/assignments/batch", json=dict(plan["assignment"], testing_ids=ids)
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["id"] for item in items] == ids
    saved = {t["id"]: t for t in (await client.get(f"{API}/testing")).json()["items"]}
    assert items == [saved[tid] for tid in ids]
    assert all(item["room"] == "Б-303" and item["agreement_status"] == "PROPOSED" for item in items)
    after = await count(db_session, "workflow_notifications WHERE type='testing_period_updated'")
    assert after == before + 2


async def test_agreement_batch(client, db_session, workflow, plan):
    ids = [plan["tests"][2]["id"], plan["tests"][0]["id"]]
    workflow["actor"] = workflow["teacher"]
    for approved, comment, status in ((False, "Болезнь", "REJECTED"), (True, None, "AGREED")):
        response = await client.put(
            f"{API}/testing/agreement/batch",
            json=dict(testing_ids=ids, approved=approved, comment=comment),
        )
        assert response.status_code == 200, response.text
        items = response.json()["items"]
        assert [item["id"] for item in items] == ids
        assert all(item["agreement_status"] == status and item["scheduled_at"] for item in items)
    await rejected(
        client,
        db_session,
        "testing/agreement",
        dict(testing_ids=ids, approved=False),
        422,
        "Укажите причину отказа",
    )


async def test_error_in_last_record_rolls_back_batch(client, db_session, workflow, plan):
    first, *_, last = plan["tests"]
    ids = [last["id"], first["id"]]
    name = f"Проверка {last['name']} — {last['discipline']}"
    group = plan["groups"][1]
    await execute(
        db_session,
        """INSERT INTO testing(group_id,semester_id,discipline_id,status)
        VALUES(:g,:s,:d,'InProgress')""",
        g=group,
        s=plan["participation"]["period_id"],
        d=plan["disciplines"][2],
    )
    await execute(db_session, "UPDATE testing SET status='Completed' WHERE id=:i", i=last["id"])
    await db_session.commit()
    await rejected(
        client,
        db_session,
        "participation",
        dict(plan["participation"], group_ids=plan["groups"][::-1]),
        409,
        "Группа Пакет-2: Нельзя заменить проверку с назначениями или отчётом",
    )
    await rejected(
        client,
        db_session,
        "testing/assignments",
        dict(plan["assignment"], testing_ids=ids),
        409,
        f"{name}: Изменение проверки недоступно",
    )
    await rejected(
        client,
        db_session,
        "testing/assignments",
        dict(plan["assignment"], testing_ids=ids, teacher_ids=[workflow["guest"].id]),
        422,
        "Проверьте преподавателей",
    )
    await execute(
        db_session,
        """UPDATE testing SET status='Planned',scheduled_date=NULL,scheduled_time=NULL
        WHERE id=:i""",
        i=last["id"],
    )
    await db_session.commit()
    workflow["actor"] = workflow["teacher"]
    await rejected(
        client,
        db_session,
        "testing/agreement",
        dict(testing_ids=ids, approved=True),
        422,
        f"{name}: Выберите время в назначенном интервале",
    )


async def test_foreign_record_rejects_batch(client, db_session, workflow, plan):
    own, foreign = plan["tests"][0]["id"], plan["foreign_test"]
    await rejected(
        client,
        db_session,
        "participation",
        dict(plan["participation"], group_ids=[plan["groups"][0], plan["foreign_group"]]),
        403,
        f"Группа №{plan['foreign_group']}: Другое подразделение",
    )
    hidden = f"Проверка №{foreign}: Запись не найдена"
    await rejected(
        client,
        db_session,
        "testing/assignments",
        dict(plan["assignment"], testing_ids=[own, foreign]),
        404,
        hidden,
    )
    workflow["actor"] = workflow["teacher"]
    await rejected(
        client,
        db_session,
        "testing/agreement",
        dict(testing_ids=[own, foreign], approved=True),
        404,
        hidden,
    )


async def test_batch_validation(client, workflow, plan):
    decision = dict(approved=True)
    for path, key, body in (
        ("participation", "group_ids", plan["participation"]),
        ("testing/assignments", "testing_ids", plan["assignment"]),
        ("testing/agreement", "testing_ids", decision),
    ):
        for ids in ([], [1, 1], [0], list(range(1, 102))):
            response = await client.put(f"{API}/{path}/batch", json={**body, key: ids})
            assert response.status_code == 422, (path, ids, response.text)
    workflow["actor"] = workflow["teacher"]
    response = await client.put(
        f"{API}/testing/agreement/batch",
        json=dict(decision, testing_ids=[1], scheduled_at="2026-12-21T10:00:00+03:00"),
    )
    assert response.status_code == 422
