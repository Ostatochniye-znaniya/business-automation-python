from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.modules.results.assessment_import import match_grades, read_assessments
from app.modules.users.identity import DEMO_PREFIX, find_user


def report(*rows, group="251-353", subject="Архитектура"):
    book = Workbook()
    sheet = book.active
    sheet.append(["ФИО", "Вид контроля", "Оценка (успеваемость)", "Дисциплина", "Учебная группа"])
    for name, control, mark in rows:
        sheet.append([name, control, mark, subject, group])
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_filters_before_matching_and_preserves_roster_numbers():
    content = report(
        ("Петров П.", "Курсовой   проект", "Отлично"),
        ("Петров П.", "Экзамен", "Не явился"),
        ("Петров П.", "Экзамен", "Неудовлетворительно"),
        ("Петров П.", "Экзамен", " Удовлетворительно "),
        ("Другой", "Экзамен", 2),
        ("Другой", "Экзамен", 4.5),
        ("Иванов И.", "Экзамен", "хорошо"),
        ("Ёлкина  А.", "Экзамен", "ОТЛИЧНО"),
        ("Ёлкина А.", "Экзамен", 5),
        ("Тёзка", "Экзамен", "3"),
        ("Вне группы", "Экзамен", 4),
    )
    data = read_assessments(content, "251-353", "архитектура")
    additions, summary = match_grades(
        data,
        {1: "Иванов И.", 2: "Елкина А.", 3: "Петров П.", 4: "Тёзка", 5: "Тёзка"},
        {1: {"assessment_value": "3"}},
    )
    assert additions == {2: 5, 3: 3}
    assert summary == {
        "added": 2,
        "existing": 1,
        "unmatched_rows": [11, 12],
        "projects": 1,
        "other_grades": 4,
        "other_checks": 0,
        "duplicates": 1,
    }


@pytest.mark.parametrize(
    "content",
    [
        b"invalid",
        report(("А", "Экзамен", 3), ("А", "Экзамен", 4)),
        report(("А", "Экзамен", 5), group="251-354"),
        report(("А", "Экзамен", 5), subject="Физика"),
        report(("А", "Курсовой проект", 5)),
    ],
    ids=["corrupt", "conflict", "wrong-group", "wrong-subject", "project-only"],
)
def test_rejects_invalid_or_unrelated_files(content):
    with pytest.raises(HTTPException) as error:
        read_assessments(content, "251-353", "Архитектура")
    assert error.value.status_code == 422


async def test_chair_import_permissions_and_repeat_upload(client, workflow, db_session):
    responsible = await find_user(db_session, external_id=DEMO_PREFIX + "chair_responsible")
    faculty = await find_user(db_session, external_id=DEMO_PREFIX + "department_responsible")
    await db_session.rollback()
    options = "/api/results/assessment-imports"
    workflow["actor"] = responsible
    check = next(t for t in (await client.get(options)).json()["items"] if not t["unavailable"])
    path = f"/api/results/statement/{check['id']}"
    content = report(
        ("Смирнова Софья", "Курсовой проект", 5),
        ("Смирнова Софья", "Экзамен", "Хорошо"),
        ("Петров Павел", "Экзамен", 3),
        group=check["group"],
        subject=check["discipline"],
    )
    files = {"file": ("grades.xlsx", content)}
    for actor in (
        workflow["admin"],
        workflow["lpr"],
        workflow["teacher"],
        workflow["guest"],
        faculty,
    ):
        workflow["actor"] = actor
        assert (await client.get(options)).status_code == 403
        assert (await client.post(path + "/import", files=files)).status_code == 403
    for actor in (responsible, workflow["hod"]):
        workflow["actor"] = actor.model_copy(update={"department_id": None})
        assert (await client.post(path + "/import", files=files)).status_code == 403
        workflow["actor"] = actor.model_copy(update={"department_id": 999999})
        assert (await client.get(options)).json()["items"] == []
        assert (await client.post(path + "/import", files=files)).status_code == 404
    workflow["actor"] = responsible
    first = await client.post(path + "/import", files=files)
    assert first.status_code == 200, first.text
    assert first.json()["added"] == 2
    workflow["actor"] = workflow["hod"]
    second = await client.post(path + "/import", files=files)
    assert second.json()["added"] == 0
    assert second.json()["existing"] == 2
    workflow["actor"] = workflow["teacher"]
    statement = (await client.get(path)).json()
    assert statement["assessment_type"] == "EXAM"
    assert [r["intermediate_result"] for r in statement["rows"]] == ["", "3.0", "4.0"]
    assert all(not r["testing_result"] for r in statement["rows"])
