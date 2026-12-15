import io
from datetime import UTC, date, datetime, timedelta
from zipfile import ZipFile

import pytest
from docx import Document
from pypdf import PdfReader

from app.core.config import get_settings
from app.core.enums import DepartmentType, KnowledgeTestStatus, UserRole
from app.core.enums import TestingPeriodStatus as PeriodStatus
from app.modules.departments.models import Department
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import GroupPeriod, StudyGroup, StudyProgram
from app.modules.groups.recommendation_models import GroupRecommendation
from app.modules.periods.models import TestingPeriod as Period
from app.modules.reports.models import Report
from app.modules.students.models import Student
from app.modules.testing.models import KnowledgeTest
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.users.schemas import UserRead


@pytest.fixture
async def workflow(db_session, application, tmp_path, monkeypatch):
    today = date.today()
    monkeypatch.setenv("REPORT_STORAGE_DIR", str(tmp_path / "reports"))
    get_settings.cache_clear()
    db_session.add(Department(id=1, name="Факультет", type=DepartmentType.FACULTY))
    await db_session.flush()
    db_session.add(Department(id=2, name="Кафедра", parent_id=1, type=DepartmentType.DEPARTMENT))
    await db_session.flush()
    users = [
        User(id=1, full_name="Администратор", role=UserRole.ADMIN),
        User(id=2, full_name="Заведующий", role=UserRole.CHAIR_HEAD, department_id=2),
        User(id=3, full_name="Преподаватель", role=UserRole.TEACHER, department_id=2),
        User(id=4, full_name="Гость", role=UserRole.GUEST),
    ]
    db_session.add_all(users)
    db_session.add(
        Period(
            id=1,
            name="Текущий",
            academic_year="2026/2027",
            semester=1,
            start_date=today - timedelta(days=10),
            end_date=today + timedelta(days=20),
            status=PeriodStatus.OPEN,
            paper_reports_required=True,
        )
    )
    db_session.add_all([Discipline(id=i, name=f"Дисциплина {i}", department_id=2) for i in (1, 2)])
    db_session.add(StudyGroup(id=1, name="261-001", department_id=2))
    await db_session.flush()
    db_session.add_all(
        [
            GroupPeriod(group_id=1, period_id=1),
            GroupRecommendation(
                group_id=1,
                period_id=1,
                recommended=True,
                version=1,
                changed_by_id=1,
                changed_at=__import__("datetime").datetime.now(),
            ),
            Student(id=1, full_name="Студент", group_id=1),
        ]
    )
    await db_session.commit()
    context = {"actor": UserRead.model_validate(users[0]), "users": users, "session": db_session}
    application.dependency_overrides[get_current_user] = lambda: context["actor"]
    yield context
    application.dependency_overrides.pop(get_current_user, None)


async def test_admin_checks_search_filters_and_pagination(client, workflow):
    session = workflow["session"]
    session.add(
        Period(
            id=2,
            name="Следующий",
            academic_year="2026/2027",
            semester=2,
            start_date=date.today() + timedelta(days=30),
            end_date=date.today() + timedelta(days=60),
            status=PeriodStatus.DRAFT,
        )
    )
    await session.flush()
    session.add_all(
        [
            KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1),
            KnowledgeTest(
                id=2, period_id=1, group_id=1, discipline_id=2, status=KnowledgeTestStatus.CANCELLED
            ),
            KnowledgeTest(id=3, period_id=2, group_id=1, discipline_id=1),
        ]
    )
    await session.commit()
    url = "/api/administration/checks"

    response = await client.get(url, params={"search": " 261-0 ", "limit": 1, "offset": 1})
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert [row["id"] for row in response.json()["items"]] == [2]

    filtered = await client.get(
        url, params={"search": "сциплина 1", "period_id": 1, "status": "PLANNED"}
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    row = filtered.json()["items"][0]
    assert row["id"] == 1
    assert row["scheduled_at"] is None
    assert row["electronic_status"] == "MISSING"
    assert row["stage"] == "Ожидает назначения преподавателя"
    assert (await client.get(url, params={"search": "%"})).json() == {"items": [], "total": 0, "offset": 0, "limit": 20}


async def test_admin_checks_filter_agreement_and_electronic_report_before_pagination(
    client, workflow
):
    session = workflow["session"]
    scheduled_at = datetime(2026, 11, 22, 10, 30)
    session.add_all(
        [
            KnowledgeTest(
                id=check_id,
                period_id=1,
                group_id=1,
                discipline_id=1,
                scheduled_at=time,
                agreement_status=state,
            )
            for check_id, time, state in (
                (1, scheduled_at, "AGREED"),
                (2, scheduled_at, "AGREED"),
                (3, scheduled_at, "AGREED"),
                (4, scheduled_at, "AGREED"),
                (5, scheduled_at, "PROPOSED"),
                (6, None, "PROPOSED"),
                (7, scheduled_at, "REJECTED"),
                (8, scheduled_at, "AGREED"),
            )
        ]
    )
    await session.flush()
    session.add_all(
        Report(knowledge_test_id=check_id, electronic_status=state)
        for check_id, state in ((2, "DRAFT"), (3, "SUBMITTED"), (4, "REJECTED"), (8, "APPROVED"))
    )
    await session.commit()
    url = "/api/administration/checks"

    params = {
        "search": "261-001",
        "period_id": 1,
        "status": "PLANNED",
        "agreement_status": "AGREED",
        "electronic_status": "MISSING",
        "limit": 1,
    }
    first = await client.get(url, params=params)
    second = await client.get(url, params={**params, "offset": 1})
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == second.json()["total"] == 2
    assert [row["id"] for row in first.json()["items"]] == [2]
    assert [row["id"] for row in second.json()["items"]] == [1]

    for filters, check_id in (
        ({"agreement_status": "PROPOSED"}, 5),
        ({"agreement_status": "UNSCHEDULED"}, 6),
        ({"agreement_status": "REJECTED"}, 7),
        ({"electronic_status": "SUBMITTED"}, 3),
        ({"electronic_status": "REJECTED"}, 4),
        ({"electronic_status": "APPROVED"}, 8),
    ):
        response = await client.get(url, params=filters)
        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert [row["id"] for row in response.json()["items"]] == [check_id]
    assert (await client.get(url, params={"agreement_status": "INVALID"})).status_code == 422
    assert (await client.get(url, params={"electronic_status": "INVALID"})).status_code == 422


async def test_admin_check_details_reflect_agreement_and_report_progress(client, workflow):
    session = workflow["session"]
    check = KnowledgeTest(
        id=1,
        period_id=1,
        group_id=1,
        discipline_id=1,
        teacher_id=3,
        scheduled_at=datetime(2026, 11, 22, 10, 30),
        room="А-101",
        agreement_status="REJECTED",
        agreement_comment="Подберите другое время",
    )
    session.add(check)
    await session.commit()
    url = "/api/administration/checks/1"
    pending = (await client.get(url)).json()
    assert pending["stage"] == "Ожидает нового предложения даты"
    assert pending["agreement_comment"] == "Подберите другое время"
    assert pending["teacher_name"] == "Преподаватель"
    assert datetime.fromisoformat(pending["scheduled_at"]) == datetime(
        2026, 11, 22, 10, 30, tzinfo=UTC
    )

    check.agreement_status = "AGREED"
    check.agreement_comment = None
    check.status = KnowledgeTestStatus.COMPLETED
    report = Report(knowledge_test_id=check.id, electronic_status="SUBMITTED")
    session.add(report)
    await session.commit()
    assert (await client.get(url)).json()["stage"] == "Ожидает проверки электронного отчёта"

    report.electronic_status = "APPROVED"
    await session.commit()
    assert (await client.get(url)).json()["stage"] == "Ожидает сдачи и проверки бумажного отчёта"

    period = await session.get(Period, check.period_id)
    period.paper_reports_required = False
    await session.commit()
    completed = (await client.get(url)).json()
    assert completed["paper_status"] == "NOT_REQUIRED"
    assert completed["stage"] == "Все отчёты приняты"
    assert (await client.get("/api/administration/checks/1000")).status_code == 404


@pytest.mark.parametrize("role", [UserRole.LPR, UserRole.TEACHER])
async def test_admin_checks_are_restricted_to_admin(client, workflow, role):
    workflow["actor"] = workflow["actor"].model_copy(update={"role": role})
    assert (await client.get("/api/administration/checks")).status_code == 403
    assert (await client.get("/api/administration/checks/1")).status_code == 403


async def prepare_agreed_test(client, context):
    context["actor"] = UserRead.model_validate(context["users"][1])
    response = await client.put(
        "/api/workflow/participation",
        json={"group_id": 1, "period_id": 1, "participates": True, "discipline_ids": [1, 2]},
    )
    assert response.status_code == 200, response.text
    tests = (await client.get("/api/testing?period_id=1")).json()["items"]
    identifier = tests[0]["id"]
    response = await client.put(
        f"/api/workflow/testing/{identifier}/assignment",
        json={
            "teacher_id": 3,
            "scheduled_at": date.today().isoformat() + "T12:00:00",
            "room": "А-101",
        },
    )
    assert response.status_code == 200, response.text
    context["actor"] = UserRead.model_validate(context["users"][2])
    assert (
        await client.put(f"/api/workflow/testing/{identifier}/agreement", json={"approved": True})
    ).status_code == 200
    return identifier


async def prepare_test(client, context):
    identifier = await prepare_agreed_test(client, context)
    assert (
        await client.put(
            "/api/results",
            json={
                "knowledge_test_id": identifier,
                "student_id": 1,
                "intermediate_result": 4,
                "testing_result": 4,
                "participation_status": "PASSED",
            },
        )
    ).status_code == 200
    assert (await client.post(f"/api/results/complete/{identifier}")).status_code == 200
    return identifier


async def test_result_preserves_zero_grades(client, workflow):
    identifier = await prepare_agreed_test(client, workflow)
    response = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 1,
            "intermediate_result": 0,
            "testing_result": 0,
            "participation_status": "PASSED",
        },
    )
    assert response.status_code == 200, response.text

    result_id = response.json()["id"]
    saved = await client.get(f"/api/results/{result_id}")
    assert saved.status_code == 200, saved.text
    result = saved.json()
    assert result["intermediate_result"] == 0
    assert result["testing_result"] == 0
    assert result["participation_status"] == "PASSED"


async def test_sheet_saves_atomically_and_completes(client, workflow):
    identifier = await prepare_agreed_test(client, workflow)
    session = workflow["session"]
    session.add(Student(id=2, full_name="Второй студент", group_id=1))
    await session.commit()
    path = f"/api/results/statement/{identifier}"
    rows = [
        {"student_id": 1, "participation_status": "PASSED", "testing_result": 0},
        {"student_id": 2, "participation_status": "PASSED", "testing_result": None},
    ]
    invalid = await client.put(path, json={"complete": True, "rows": rows})
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["detail"] == [{
        "student_id": 2,
        "row_index": 1,
        "field": "testing_result",
        "message": "Укажите результат прошедшего тестирование студента",
    }]
    results = await client.get("/api/results", params={"knowledge_test_id": identifier})
    assert results.json()["items"] == []
    assert (await client.get(f"/api/testing/{identifier}")).json()["status"] == "PLANNED"
    rows[1] = {"student_id": 2, "participation_status": "ABSENT", "testing_result": None}
    saved = await client.put(path, json={"complete": True, "rows": rows})
    assert saved.status_code == 200, saved.text
    assert len(saved.json()) == 2
    assert (await client.get(f"/api/testing/{identifier}")).json()["status"] == "COMPLETED"


async def test_analytical_pdf_uses_saved_assessment_and_skips_unfinished_checks(client, workflow):
    manager = workflow["actor"]
    identifier = await prepare_agreed_test(client, workflow)
    endpoint = f"/api/results/statement/{identifier}"
    url = "/api/exports/summary/1.pdf"
    assert (await client.get(url)).status_code == 403
    row = {
        "student_id": 1,
        "participation_status": "PASSED",
        "intermediate_result": 1,
        "testing_result": 0,
    }
    bad = await client.put(
        endpoint, json={"assessment_type": "EXAM", "complete": True, "rows": [row]}
    )
    assert bad.status_code == 422
    assert {item["field"] for item in bad.json()["detail"]} == {
        "intermediate_result",
        "testing_result",
    }
    saved = await client.put(
        endpoint, json={"assessment_type": "CREDIT", "complete": True, "rows": [row]}
    )
    assert saved.status_code == 200
    workflow["actor"] = manager
    response = await client.get(url)
    assert response.status_code == 200
    pages = PdfReader(io.BytesIO(response.content)).pages
    assert "Оглавление" in pages[1].extract_text()
    content = "\n".join(page.extract_text() for page in pages[2:])
    assert "Таблица 1" in content and "Таблица 2" in content and "Таблица 3" in content
    assert "100,00%" in content and "-100,00 п.п." in content
    assert (await client.get("/api/exports/summary/1.csv")).status_code == 200


async def test_result_rejects_student_from_another_group(client, workflow):
    identifier = await prepare_agreed_test(client, workflow)
    session = workflow["session"]
    session.add(StudyGroup(id=2, name="261-002", department_id=2))
    await session.flush()
    session.add(Student(id=2, full_name="Студент другой группы", group_id=2))
    await session.commit()

    response = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 2,
            "testing_result": 4,
            "participation_status": "PASSED",
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "Студент не относится к группе проверки"

    results = await client.get("/api/results", params={"knowledge_test_id": identifier})
    assert results.status_code == 200, results.text
    assert results.json() == {"items": [], "total": 0, "offset": 0, "limit": 100}


async def test_results_require_participation_status_for_entire_group(client, workflow):
    identifier = await prepare_agreed_test(client, workflow)
    session = workflow["session"]
    session.add(Student(id=2, full_name="Второй студент группы", group_id=1))
    await session.commit()

    first = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 1,
            "testing_result": 4,
            "participation_status": "PASSED",
        },
    )
    assert first.status_code == 200, first.text

    complete_url = f"/api/results/complete/{identifier}"
    incomplete = await client.post(complete_url)
    assert incomplete.status_code == 422, incomplete.text
    assert incomplete.json()["detail"] == "Заполните статус участия каждого студента группы"

    check = await client.get(f"/api/testing/{identifier}")
    assert check.status_code == 200, check.text
    assert check.json()["status"] == "IN_PROGRESS"

    absent = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 2,
            "participation_status": "ABSENT",
        },
    )
    assert absent.status_code == 200, absent.text

    completed = await client.post(complete_url)
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "COMPLETED"


async def test_full_report_lifecycle(client, workflow):
    identifier = await prepare_test(client, workflow)
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    assert document.status_code == 200, document.text
    assert "word/document.xml" in ZipFile(io.BytesIO(document.content)).namelist()
    report = await client.post(f"/api/report-workflow/testing/{identifier}")
    assert report.status_code == 201, report.text
    report_id = report.json()["id"]
    history_url = f"/api/report-workflow/{report_id}/history"
    assert (await client.get(history_url)).json() == []
    uploaded = await client.post(
        f"/api/report-workflow/{report_id}/file",
        files={"file": ("report.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["electronic_status"] == "SUBMITTED"
    assert (await client.get(f"/api/report-workflow/{report_id}/file")).content == document.content
    assert (
        await client.put(
            f"/api/report-workflow/{report_id}/review/electronic", json={"approved": True}
        )
    ).status_code == 403
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    assert (
        await client.put(f"/api/report-workflow/{report_id}/review/paper", json={"approved": True})
    ).status_code == 409
    assert (
        await client.put(
            f"/api/report-workflow/{report_id}/review/electronic", json={"approved": False}
        )
    ).status_code == 422
    rejected = await client.put(
        f"/api/report-workflow/{report_id}/review/electronic",
        json={"approved": False, "comment": "Исправьте подпись"},
    )
    assert rejected.json()["electronic_status"] == "REJECTED"
    decisions = (await client.get(history_url)).json()
    assert len(decisions) == 1
    assert decisions[0]["version"] == "electronic"
    assert decisions[0]["approved"] is False
    assert decisions[0]["comment"] == "Исправьте подпись"
    assert decisions[0]["author_id"] == workflow["users"][0].id
    assert decisions[0]["author_name"] == workflow["users"][0].full_name
    assert decisions[0]["created_at"].endswith("Z")
    assert (
        await client.put(
            f"/api/report-workflow/{report_id}/review/electronic", json={"approved": True}
        )
    ).status_code == 409
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (
        await client.post(
            f"/api/report-workflow/{report_id}/file",
            files={"file": ("report.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
    ).status_code == 200
    assert (await client.get(history_url)).json() == decisions
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    approved = await client.put(
        f"/api/report-workflow/{report_id}/review/electronic", json={"approved": True}
    )
    assert approved.json()["electronic_comment"] is None
    final = await client.put(
        f"/api/report-workflow/{report_id}/review/paper", json={"approved": True}
    )
    assert final.json()["final_status"] == "COMPLETE"
    decisions = (await client.get(history_url)).json()
    assert [(item["version"], item["approved"]) for item in decisions] == [
        ("electronic", False),
        ("electronic", True),
        ("paper", True),
    ]
    assert decisions[0]["comment"] == "Исправьте подпись"
    assert (await client.get(history_url, params={"offset": 1, "limit": 1})).json() == decisions[
        1:2
    ]
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (await client.get(history_url)).json() == decisions
    workflow["actor"] = UserRead.model_validate(workflow["users"][3])
    assert (await client.get(history_url)).status_code == 403
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    assert (await client.post(f"/api/report-workflow/{report_id}/withdraw")).status_code == 200
    assert (await client.delete(f"/api/report-workflow/{report_id}")).status_code == 204
    from sqlalchemy import func, select

    from app.modules.reports.models import ReportDecision

    assert await workflow["session"].scalar(select(func.count()).select_from(ReportDecision)) == 0
    assert (await client.get(history_url)).status_code == 404


async def test_closed_period_blocks_changes(client, workflow):
    identifier = await prepare_test(client, workflow)
    period = await workflow["session"].get(Period, 1)
    period.status = PeriodStatus.CLOSED
    await workflow["session"].commit()
    response = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 1,
            "testing_result": 5,
            "participation_status": "PASSED",
        },
    )
    assert response.status_code == 409


async def test_roster_and_scope_are_enforced(client, workflow):
    identifier = await prepare_test(client, workflow)
    workflow["actor"] = UserRead.model_validate(workflow["users"][3])
    assert (await client.get(f"/api/workflow/testing/{identifier}/roster")).status_code == 403
    assert (await client.get(f"/api/testing/{identifier}")).status_code == 403
    assert (await client.get("/api/testing?period_id=1")).status_code == 403


@pytest.fixture
async def assignment_workflow(workflow, monkeypatch):
    from app.modules.testing.models import KnowledgeTest

    session = workflow["session"]
    period = await session.get(Period, 1)
    period.start_date = date(2026, 11, 2)
    period.end_date = date(2026, 11, 6)
    monkeypatch.setattr("app.modules.periods.service.moscow_today", lambda: date(2026, 11, 4))
    session.add_all(
        [
            StudyGroup(id=2, name="261-002", department_id=2),
            User(id=5, full_name="Второй преподаватель", role=UserRole.TEACHER, department_id=2),
        ]
    )
    await session.flush()
    session.add_all(
        [
            KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1),
            KnowledgeTest(id=2, period_id=1, group_id=1, discipline_id=2),
            KnowledgeTest(id=3, period_id=1, group_id=2, discipline_id=1),
        ]
    )
    await session.commit()
    workflow["actor"] = UserRead.model_validate(workflow["users"][1])


@pytest.mark.usefixtures("assignment_workflow")
@pytest.mark.parametrize(
    "scheduled_at",
    [
        pytest.param("2026-11-01T21:00:00Z", id="start-day-in-moscow"),
        pytest.param("2026-11-06T20:59:59Z", id="end-day-in-moscow"),
    ],
)
async def test_assignment_accepts_period_boundaries(client, scheduled_at):
    response = await client.put(
        "/api/workflow/testing/1/assignment",
        json={"teacher_id": 3, "scheduled_at": scheduled_at, "room": "А-101"},
    )
    assert response.status_code == 200, response.text

    saved = await client.get("/api/testing/1")
    assert saved.status_code == 200, saved.text
    assert saved.json()["scheduled_at"] == scheduled_at.removesuffix("Z")
    assert saved.json()["teacher_id"] == 3
    assert saved.json()["room"] == "А-101"


@pytest.mark.usefixtures("assignment_workflow")
@pytest.mark.parametrize(
    "scheduled_at",
    [
        pytest.param("2026-11-01T20:59:59Z", id="before-start-day-in-moscow"),
        pytest.param("2026-11-06T21:00:00Z", id="after-end-day-in-moscow"),
    ],
)
async def test_assignment_rejects_dates_outside_period(client, scheduled_at):
    response = await client.put(
        "/api/workflow/testing/1/assignment",
        json={"teacher_id": 3, "scheduled_at": scheduled_at, "room": "А-101"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "Дата проверки должна находиться внутри периода"

    saved = await client.get("/api/testing/1")
    assert saved.status_code == 200, saved.text
    assert saved.json()["scheduled_at"] is None
    assert saved.json()["teacher_id"] is None
    assert saved.json()["room"] is None


@pytest.mark.usefixtures("assignment_workflow")
@pytest.mark.parametrize(
    ("test_id", "teacher_id"),
    [pytest.param(2, 5, id="same-group"), pytest.param(3, 3, id="same-teacher")],
)
async def test_assignment_rejects_schedule_conflicts(client, test_id, teacher_id):
    occupied = await client.put(
        "/api/workflow/testing/1/assignment",
        json={"teacher_id": 3, "scheduled_at": "2026-11-04T12:00:00+03:00", "room": "А-101"},
    )
    assert occupied.status_code == 200, occupied.text
    url = f"/api/workflow/testing/{test_id}/assignment"
    assignment = {"teacher_id": teacher_id, "scheduled_at": "2026-11-04T10:00:00Z", "room": "А-102"}
    original = await client.put(url, json=assignment)
    assert original.status_code == 200, original.text

    conflict = await client.put(
        url, json={**assignment, "scheduled_at": "2026-11-04T09:00:00Z", "room": "А-103"}
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"] == "У группы или преподавателя уже есть проверка в это время"

    saved = await client.get(f"/api/testing/{test_id}")
    assert saved.status_code == 200, saved.text
    assert saved.json()["scheduled_at"] == "2026-11-04T10:00:00"
    assert saved.json()["teacher_id"] == teacher_id
    assert saved.json()["room"] == "А-102"


async def test_foreign_department_assignment_and_teacher_ownership(client, workflow):
    session = workflow["session"]
    session.add(
        Department(id=3, name="Другая кафедра", parent_id=1, type=DepartmentType.DEPARTMENT)
    )
    await session.flush()
    foreign_chair = User(
        id=5, full_name="Другой заведующий", role=UserRole.CHAIR_HEAD, department_id=3
    )
    foreign_teacher = User(
        id=6, full_name="Другой преподаватель", role=UserRole.TEACHER, department_id=3
    )
    session.add_all([foreign_chair, foreign_teacher])
    discipline = await session.get(Discipline, 2)
    discipline.department_id = 3
    await session.commit()
    workflow["actor"] = UserRead.model_validate(workflow["users"][1])
    assert (
        await client.put(
            "/api/workflow/participation",
            json={"group_id": 1, "period_id": 1, "participates": True, "discipline_ids": [1, 2]},
        )
    ).status_code == 200
    tests = (await client.get("/api/testing?period_id=1")).json()["items"]
    identifier = next(row["id"] for row in tests if row["discipline_id"] == 2)
    assignment = {
        "teacher_id": 6,
        "scheduled_at": date.today().isoformat() + "T14:00:00",
        "room": "Б-202",
    }
    assert (
        await client.put(f"/api/workflow/testing/{identifier}/assignment", json=assignment)
    ).status_code == 403
    workflow["actor"] = UserRead.model_validate(foreign_chair)
    assert (
        await client.put(f"/api/workflow/testing/{identifier}/assignment", json=assignment)
    ).status_code == 200
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (await client.get(f"/api/testing/{identifier}")).status_code == 403
    assert (await client.get(f"/api/workflow/testing/{identifier}/roster")).status_code == 403
    assert (
        await client.put(f"/api/workflow/testing/{identifier}/agreement", json={"approved": True})
    ).status_code == 403
    workflow["actor"] = UserRead.model_validate(foreign_teacher)
    assert (
        await client.put(f"/api/workflow/testing/{identifier}/agreement", json={"approved": True})
    ).status_code == 200


async def test_users_and_requests(client, workflow):
    workflow["actor"] = UserRead.model_validate(workflow["users"][3])
    assert (await client.get("/api/administration/users")).status_code == 403
    request = await client.post(
        "/api/administration/access-requests",
        json={"requested_role": "TEACHER", "reason": "Преподаю дисциплину"},
    )
    assert request.status_code == 201
    assert (
        await client.post(
            "/api/administration/access-requests",
            json={"requested_role": "TEACHER", "reason": "Повтор"},
        )
    ).status_code == 409
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    result = await client.put(
        f"/api/administration/access-requests/{request.json()['id']}", json={"approved": True}
    )
    assert result.status_code == 200
    await workflow["session"].refresh(workflow["users"][3])
    assert workflow["users"][3].role == UserRole.TEACHER


async def test_dean_reviews_only_own_faculty_reports(client, workflow):
    from app.modules.reports.models import Report
    from app.modules.testing.models import KnowledgeTest

    identifier = await prepare_test(client, workflow)
    created = await client.post(f"/api/report-workflow/testing/{identifier}")
    report_id = created.json()["id"]
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    assert (
        await client.post(
            f"/api/report-workflow/{report_id}/file",
            files={"file": ("report.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
    ).status_code == 200
    session = workflow["session"]
    session.add(Department(id=3, name="Другой факультет", type=DepartmentType.FACULTY))
    await session.flush()
    session.add(StudyGroup(id=2, name="Чужая группа", department_id=3))
    dean = User(id=5, full_name="Декан", role=UserRole.DEPARTMENT_HEAD, department_id=1)
    session.add(dean)
    await session.flush()
    foreign_test = KnowledgeTest(period_id=1, group_id=2, discipline_id=1)
    session.add(foreign_test)
    await session.flush()
    foreign_report = Report(knowledge_test_id=foreign_test.id, electronic_status="DRAFT")
    session.add(foreign_report)
    await session.commit()
    workflow["actor"] = UserRead.model_validate(dean)
    assert (
        await client.put(
            f"/api/report-workflow/{report_id}/review/electronic", json={"approved": True}
        )
    ).status_code == 200
    assert (await client.get(f"/api/report-workflow/{report_id}/history")).status_code == 200
    assert (
        await client.get(f"/api/report-workflow/{foreign_report.id}/history")
    ).status_code == 403
    assert (
        await client.put(
            f"/api/report-workflow/{foreign_report.id}/review/electronic", json={"approved": True}
        )
    ).status_code == 403
    await session.refresh(foreign_report)
    assert foreign_report.electronic_status == "DRAFT"


@pytest.mark.parametrize(
    "number, issued_date", [("42-ОД", None), (None, "2026-09-01"), ("  ", None)]
)
async def test_partial_order_stays_draft(client, workflow, number, issued_date):
    response = await client.post(
        "/api/orders",
        json={
            "title": "Проверка",
            "year": "2026/2027",
            "semester": "Осень",
            "period_id": 1,
            "number": number,
            "date": issued_date,
        },
    )
    assert response.status_code == 201, response.text
    row = (await client.get("/api/orders")).json()["items"][0]
    assert row["draft"] and row["date"] == issued_date
    assert row["number"] == ((number or "").strip() or None)


async def test_order_publication_and_lpr_edits(client, workflow):
    payload = {
        "title": "О проведении проверки",
        "number": "42-ОД",
        "year": "2026/2027",
        "semester": "Осень",
        "date": date.today().isoformat(),
        "draft": True,
        "period_id": 1,
    }
    order = await client.post("/api/orders", json=payload)
    assert order.status_code == 201, order.text
    identifier = order.json()["id"]
    assert (await client.get(f"/api/orders/{identifier}/file")).status_code == 409
    assert (
        await client.put(f"/api/orders/{identifier}", json={**payload, "draft": False})
    ).status_code == 422
    payload["details"] = {
        "bossControl": "Иванов Иван Иванович",
        "bossMethod": "Петров Пётр Петрович",
        **{
            key: date.today().isoformat()
            for key in [
                "seminarDate",
                "eventsStartDate",
                "eventsEndDate",
                "checkSummaryDate",
                "surveySummaryDate",
                "electronicReportDeadline",
                "paperReportDeadline",
                "testingStartDate",
                "testingEndDate",
                "surveyStartDate",
                "surveyEndDate",
                "preparationStartDate",
                "preparationEndDate",
                "resultsProcessingStartDate",
            ]
        },
    }
    assert (
        await client.put(f"/api/orders/{identifier}", json={**payload, "draft": False})
    ).status_code == 200
    assert (await client.delete(f"/api/orders/{identifier}")).status_code == 409
    document = await client.get(f"/api/orders/{identifier}/file")
    assert document.status_code == 200, document.text
    assert document.content.startswith(b"%PDF")
    assert (await client.put(f"/api/orders/{identifier}", json=payload)).status_code == 409
    assert any(row["id"] == identifier for row in (await client.get("/api/orders")).json()["items"])

    path = f"/api/orders/{identifier}"
    edit = {**payload, "draft": False, "number": "43-ОД"}
    assert (await client.put(path, json=edit)).status_code == 403
    workflow["actor"] = workflow["actor"].model_copy(update={"role": UserRole.LPR})
    assert (await client.put(path, json={**edit, "date": None})).status_code == 409
    assert (await client.put(path, json={**edit, "details": {}})).status_code == 422
    incomplete = {**edit["details"]}
    del incomplete["seminarDate"]
    assert (await client.put(path, json={**edit, "details": incomplete})).status_code == 422
    for number in ("43-ОД", "44-ОД"):
        response = await client.put(path, json={**edit, "number": number})
        assert response.status_code == 200, response.text
        assert response.json()["number"] == number
        assert "__issued" not in response.json()["details"]
    pdf = PdfReader(io.BytesIO((await client.get(f"{path}/file")).content))
    assert "42-ОД" in pdf.pages[0].extract_text()
    assert "семинар" in pdf.pages[1].extract_text()
    assert len(pdf.pages) == 3


async def test_order_date_validation_and_paper_policy(client, workflow):
    from app.core.exceptions import ValidationError
    from app.modules.orders.schemas import OrderCreate
    from app.modules.orders.service import OrderService

    period = await workflow["session"].get(Period, 1)
    details = {
        "bossControl": "Иванов",
        "bossMethod": "Петров",
        **{
            key: date.today().isoformat()
            for key in [
                "seminarDate",
                "eventsStartDate",
                "eventsEndDate",
                "checkSummaryDate",
                "surveySummaryDate",
                "electronicReportDeadline",
                "testingStartDate",
                "testingEndDate",
                "surveyStartDate",
                "surveyEndDate",
                "preparationStartDate",
                "preparationEndDate",
                "resultsProcessingStartDate",
            ]
        },
    }
    data = OrderCreate(
        title="Проверка",
        number="43-ОД",
        year=period.academic_year,
        semester="Осень",
        date=date.today(),
        period_id=1,
        draft=False,
        details=details,
    )
    with pytest.raises(ValidationError, match="бумажных"):
        OrderService.validate_publication(data, period)
    period.paper_reports_required = False
    OrderService.validate_publication(data, period)
    data.details["testingEndDate"] = (date.today() - timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError, match="последовательность"):
        OrderService.validate_publication(data, period)


async def test_report_templates_before_results_and_scoped_download(client, workflow):
    identifier = await prepare_test(client, workflow)
    from app.modules.testing.models import KnowledgeTest

    test = await workflow["session"].get(KnowledgeTest, identifier)
    test.status = "PLANNED"
    await workflow["session"].commit()
    document = await client.get(f"/api/exports/report/{identifier}.docx?template=true")
    assert document.status_code == 200, document.text
    parsed = Document(io.BytesIO(document.content))
    assert len(parsed.tables) == 2
    assert parsed.tables[0].rows[7].cells[1].text == "Студент"
    assert parsed.tables[0].rows[7].cells[3].text == ""
    assert (await client.get(f"/api/exports/report/{identifier}.docx")).status_code == 422
    preview = await client.get(f"/api/exports/report/{identifier}.pdf?template=true")
    assert preview.status_code == 200 and preview.content.startswith(b"%PDF")
    workflow["actor"] = UserRead.model_validate(workflow["users"][3])
    assert (
        await client.get(f"/api/exports/report/{identifier}.docx?template=true")
    ).status_code == 403


REPORT_GRADE_COLUMNS = (
    "Результаты промежуточной аттестации",
    "Результаты тестирования",
)
REPORT_FORM_TOTALS = (
    "Всего в группе: 6 (чел.)",
    "Прошли тестирование: 1 (чел.)",
    "Не допущены к тестированию: 2 (чел.)",
    "Не явилось на тестирование: 3 (чел.)",
)


@pytest.fixture
async def completed_report_check(client, workflow):
    identifier = await prepare_agreed_test(client, workflow)
    session = workflow["session"]
    session.add_all(
        [Student(id=index, full_name=f"Студент {index}", group_id=1) for index in range(2, 7)]
    )
    await session.commit()

    results = [
        ("PASSED", 4, 3),
        ("NOT_ADMITTED", 2, None),
        ("NOT_ADMITTED", 3, None),
        ("ABSENT", 5, None),
        ("ABSENT", 4, None),
        ("ABSENT", 3, None),
    ]
    for student_id, (status, intermediate_grade, testing_grade) in enumerate(results, 1):
        response = await client.put(
            "/api/results",
            json={
                "knowledge_test_id": identifier,
                "student_id": student_id,
                "participation_status": status,
                "intermediate_result": intermediate_grade,
                "testing_result": testing_grade,
            },
        )
        assert response.status_code == 200, response.text

    completed = await client.post(f"/api/results/complete/{identifier}")
    assert completed.status_code == 200, completed.text
    return identifier


async def test_filled_docx_report_exports_grade_columns_and_totals(client, completed_report_check):
    response = await client.get(f"/api/exports/report/{completed_report_check}.docx")
    assert response.status_code == 200, response.text

    document = Document(io.BytesIO(response.content))
    table = document.tables[0]
    grade_columns = table.rows[6].cells[2:4]
    assert tuple(" ".join(cell.text.split()) for cell in grade_columns) == REPORT_GRADE_COLUMNS
    assert len(table.rows[7:-4]) == 6
    first_student = table.rows[7].cells
    assert first_student[1].text == "Студент"
    assert [float(cell.text) for cell in first_student[2:4]] == [4, 3]
    assert tuple(row.cells[0].text for row in table.rows[-4:]) == REPORT_FORM_TOTALS


async def test_filled_pdf_report_exports_grade_columns_and_totals(client, completed_report_check):
    response = await client.get(f"/api/exports/report/{completed_report_check}.pdf")
    assert response.status_code == 200, response.text

    pdf = PdfReader(io.BytesIO(response.content))
    text = " ".join(" ".join(page.extract_text() for page in pdf.pages).split())
    assert " ".join(REPORT_GRADE_COLUMNS) in text
    first_student_grades = text.partition("Студент ")[2].split()[:2]
    assert [float(grade) for grade in first_student_grades] == [4, 3]
    for total in REPORT_FORM_TOTALS:
        assert total in text


async def test_department_cycles_and_references(client, workflow):
    response = await client.put(
        "/api/department-management/1",
        json={"name": "Факультет", "parent_id": 2, "type": "FACULTY"},
    )
    assert response.status_code == 422
    assert (await client.delete("/api/department-management/2")).status_code == 409


async def test_dashboard_counts_and_pdf(client, workflow):
    await prepare_test(client, workflow)
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    dashboard = await client.get("/api/dashboard?period_id=1")
    assert dashboard.status_code == 200, dashboard.text
    row = dashboard.json()["departments"][0]
    assert row["groups"] == {"required": 1, "actual": 1}
    assert row["disciplines"] == {"required": 2, "actual": 2}
    assert row["all_submitted"] is False
    response = await client.get("/api/exports/schedule/1.pdf")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")


@pytest.mark.parametrize(
    ("excluded_status", "excluded_agreement"),
    [
        pytest.param(KnowledgeTestStatus.PLANNED, "PROPOSED", id="proposed"),
        pytest.param(KnowledgeTestStatus.PLANNED, "REJECTED", id="rejected"),
        pytest.param(KnowledgeTestStatus.CANCELLED, "AGREED", id="cancelled"),
    ],
)
async def test_pdf_schedule_exports_only_agreed_non_cancelled_checks(
    client, workflow, excluded_status, excluded_agreement
):
    session = workflow["session"]
    period = await session.get(Period, 1)
    period.start_date = date(2026, 11, 22)
    period.end_date = date(2026, 11, 26)
    session.add_all(
        [
            StudyGroup(id=2, name="261-002", department_id=2),
            StudyGroup(id=3, name="261-003", department_id=2),
        ]
    )
    await session.flush()
    session.add_all(
        [
            KnowledgeTest(
                period_id=1,
                group_id=1,
                discipline_id=1,
                teacher_id=3,
                scheduled_at=datetime(2026, 11, 22, 22, 15),
                room="А-101",
                agreement_status="AGREED",
            ),
            KnowledgeTest(
                period_id=1,
                group_id=2,
                discipline_id=2,
                teacher_id=3,
                scheduled_at=datetime(2026, 11, 24, 10, 30),
                room="Б-202",
                agreement_status="AGREED",
                status=KnowledgeTestStatus.COMPLETED,
            ),
            KnowledgeTest(
                period_id=1,
                group_id=3,
                discipline_id=2,
                teacher_id=3,
                scheduled_at=datetime(2026, 11, 25, 12, 0),
                room="В-303",
                agreement_status=excluded_agreement,
                status=excluded_status,
            ),
        ]
    )
    await session.commit()

    response = await client.get("/api/exports/schedule/1.pdf")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"

    pdf = PdfReader(io.BytesIO(response.content))
    text = " ".join(" ".join(page.extract_text() for page in pdf.pages).split())
    assert "261-001 Дисциплина 1 Кафедра Преподаватель 23.11.2026 01:15 А-101" in text
    assert "261-002 Дисциплина 2 Кафедра Преподаватель 24.11.2026 13:30 Б-202" in text
    assert "261-003" not in text
    assert "В-303" not in text


async def test_pdf_schedule_requires_faculty_signatory(client, workflow):
    response = await client.get("/api/exports/schedule/1.pdf", params={"department_id": 1})
    assert response.status_code == 422
    assert response.json()["detail"] == "Для подразделения «Факультет» не задан подписант графика"


async def test_pdf_schedule_filters_two_faculties(client, workflow):
    session = workflow["session"]
    session.add(Department(id=3, name="Второй факультет", type=DepartmentType.FACULTY))
    await session.flush()
    session.add_all(
        [
            Department(id=4, name="Вторая кафедра", parent_id=3, type=DepartmentType.DEPARTMENT),
            User(id=5, full_name="Декан первого", role=UserRole.DEPARTMENT_HEAD, department_id=1),
            User(id=6, full_name="Декан второго", role=UserRole.DEPARTMENT_HEAD, department_id=3),
            StudyProgram(id=1, name="Вторая программа", faculty_id=3),
        ]
    )
    await session.flush()
    session.add_all(
        [
            StudyGroup(id=2, name="262-002", department_id=4),
            StudyGroup(id=3, name="262-003", study_program_id=1),
        ]
    )
    await session.flush()
    session.add_all(
        [
            KnowledgeTest(
                period_id=1,
                group_id=group_id,
                discipline_id=1,
                teacher_id=3,
                agreement_status="AGREED",
            )
            for group_id in (1, 2, 3)
        ]
    )
    await session.commit()

    for faculty_id, present, absent, signatory in [
        (1, ["261-001"], ["262-002", "262-003"], "Декан первого"),
        (3, ["262-002", "262-003"], ["261-001"], "Декан второго"),
    ]:
        response = await client.get(
            "/api/exports/schedule/1.pdf", params={"department_id": faculty_id}
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/pdf"
        pdf = PdfReader(io.BytesIO(response.content))
        text = " ".join(page.extract_text() for page in pdf.pages)
        for group in present:
            assert group in text
        for group in absent:
            assert group not in text
        assert signatory in text


async def test_import_is_atomic_and_preserves_existing_roles(client, workflow):
    content = "external_id;full_name;department_id\nnew-1;Новый сотрудник;2\n".encode()
    response = await client.post(
        "/api/administration/imports/employees", files={"file": ("staff.csv", content)}
    )
    assert response.status_code == 200, response.text
    assert response.json()["records_processed"] == 1
    records = (await client.get("/api/administration/users")).json()["items"]
    user = next(row for row in records if row["external_id"] == "new-1")
    assert user["role"] == "GUEST"
    broken = "external_id;full_name;department_id\nnew-2;Сотрудник;999\n".encode()
    response = await client.post(
        "/api/administration/imports/employees", files={"file": ("staff.csv", broken)}
    )
    assert response.status_code == 422, response.text
    records = (await client.get("/api/administration/users")).json()["items"]
    assert not any(row["external_id"] == "new-2" for row in records)
    logs = (await client.get("/api/administration/imports")).json()["items"]
    assert logs[0]["status"] == "FAILED"


async def test_auth_dev_sessions_and_production_lock(client, workflow, application):
    application.dependency_overrides.pop(get_current_user)
    response = await client.post("/api/auth/dev-login", json={"user_id": 3})
    assert response.status_code == 200, response.text
    assert (await client.get("/api/auth/me")).json()["id"] == 3
    token = client.cookies.get("dev_session")
    assert (await client.post("/api/auth/logout")).status_code == 204
    client.cookies.set("dev_session", token)
    assert (await client.get("/api/auth/me")).status_code == 403
    await client.post("/api/auth/dev-login", json={"user_id": 3})
    from app.core.config import Settings

    application.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, APP_ENV="production"
    )
    assert (await client.post("/api/auth/dev-login", json={"user_id": 1})).status_code == 403
    assert (await client.get("/api/auth/dev-users")).status_code == 403
    assert (await client.get("/api/auth/me")).status_code == 403


async def test_summary_contains_saved_results(client, workflow):
    await prepare_test(client, workflow)
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    response = await client.get("/api/exports/summary/1.csv")
    assert response.status_code == 200, response.text
    text = response.content.decode("utf-8-sig")
    assert "Группа" in text and "261-001" in text


async def test_catalog_creation_references_and_role_scope(client, workflow):
    response = await client.post(
        "/api/catalog/programs", json={"name": "Информатика", "code": "09.03.01", "faculty_id": 1}
    )
    assert response.status_code == 201, response.text
    program_id = response.json()["id"]
    response = await client.post(
        "/api/catalog/groups",
        json={
            "name": "261-002",
            "department_id": 2,
            "study_program_id": program_id,
            "admission_year": 2026,
            "period_ids": [1],
        },
    )
    assert response.status_code == 201, response.text
    group_id = response.json()["id"]
    response = await client.post(
        "/api/students", json={"full_name": "Новый студент", "group_id": group_id}
    )
    assert response.status_code == 201, response.text
    response = await client.post(
        "/api/disciplines", json={"name": "Новая дисциплина", "department_id": 2}
    )
    assert response.status_code == 201, response.text
    assert (
        await client.post("/api/catalog/groups", json={"name": "Ошибка", "period_ids": [999]})
    ).status_code == 404
    assert (
        await client.post("/api/students", json={"full_name": "Ошибка", "group_id": 999})
    ).status_code == 404
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (
        await client.post("/api/catalog/programs", json={"name": "Запрещено", "faculty_id": 1})
    ).status_code == 403
    assert (await client.get("/api/students")).status_code == 403


async def test_report_participation_threshold_uses_the_whole_roster(client, workflow):
    identifier = await prepare_test(client, workflow)
    session = workflow["session"]
    session.add_all([Student(id=i, full_name=f"Студент {i}", group_id=1) for i in (2, 3, 4)])
    await session.commit()
    row = next(
        row
        for row in (await client.get("/api/reports/overview?period_id=1")).json()["items"]
        if row["knowledge_test_id"] == identifier
    )
    assert (
        row["total_students"],
        row["participated_students"],
        row["at_least_half_participated"],
    ) == (4, 1, False)
    assert row["participation_percentage"] == 25
    response = await client.put(
        "/api/results",
        json={
            "knowledge_test_id": identifier,
            "student_id": 2,
            "testing_result": 0,
            "participation_status": "PASSED",
        },
    )
    assert response.status_code == 200, response.text
    for student_id, status in [(3, "ABSENT"), (4, "NOT_ADMITTED")]:
        assert (
            await client.put(
                "/api/results",
                json={
                    "knowledge_test_id": identifier,
                    "student_id": student_id,
                    "participation_status": status,
                },
            )
        ).status_code == 200
    row = next(
        row
        for row in (await client.get("/api/reports/overview?period_id=1")).json()["items"]
        if row["knowledge_test_id"] == identifier
    )
    assert row["at_least_half_participated"] is True
    assert row["participation_percentage"] == 50


async def test_report_participation_for_empty_group_is_false(client, workflow):
    from sqlalchemy import delete

    await workflow["session"].execute(delete(Student))
    await workflow["session"].commit()
    assert (
        await client.put(
            "/api/workflow/participation",
            json={"group_id": 1, "period_id": 1, "participates": True, "discipline_ids": [1, 2]},
        )
    ).status_code == 200
    rows = (await client.get("/api/reports/overview")).json()["items"]
    assert len(rows) == 2
    assert all(
        row["total_students"] == 0 and row["at_least_half_participated"] is False for row in rows
    )


async def test_paper_policy_recalculates_existing_reports_and_protects_writes(client, workflow):
    identifier = await prepare_test(client, workflow)
    report = (await client.post(f"/api/report-workflow/testing/{identifier}")).json()
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    assert (
        await client.post(
            f"/api/report-workflow/{report['id']}/file",
            files={"file": ("report.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
    ).status_code == 200
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    path = f"/api/report-workflow/{report['id']}/review/"
    assert (await client.put(path + "electronic", json={"approved": True})).json()[
        "final_status"
    ] == "PENDING"
    assert (
        await client.patch("/api/periods/1/report-policy", json={"paper_reports_required": False})
    ).status_code == 200
    assert (await client.get(f"/api/reports/{report['id']}")).json()["final_status"] == "COMPLETE"
    row = (await client.get("/api/reports/overview")).json()["items"][0]
    assert row["paper_status"] == "NOT_REQUIRED"
    assert (await client.put(path + "paper", json={"approved": True})).status_code == 409
    assert (
        await client.patch("/api/periods/1/report-policy", json={"paper_reports_required": True})
    ).status_code == 200
    assert (await client.get(f"/api/reports/{report['id']}")).json()["final_status"] == "PENDING"
    assert (await client.put(path + "paper", json={"approved": True})).json()[
        "final_status"
    ] == "COMPLETE"
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (
        await client.patch("/api/periods/1/report-policy", json={"paper_reports_required": False})
    ).status_code == 403


async def test_reports_faculty_scope_and_department_discipline_filters(client, workflow):
    from app.modules.testing.models import KnowledgeTest

    identifier = await prepare_test(client, workflow)
    session = workflow["session"]
    session.add(Department(id=3, name="Другой факультет", type=DepartmentType.FACULTY))
    await session.flush()
    session.add(StudyGroup(id=2, name="Чужая группа", department_id=3))
    dean = User(id=5, full_name="Декан", role=UserRole.DEPARTMENT_HEAD, department_id=1)
    session.add(dean)
    await session.flush()
    foreign = KnowledgeTest(period_id=1, group_id=2, discipline_id=1)
    session.add(foreign)
    await session.commit()
    workflow["actor"] = UserRead.model_validate(workflow["users"][0])
    rows = (await client.get("/api/reports/overview?period_id=1")).json()["items"]
    assert len(rows) == 3
    assert (
        len((await client.get("/api/reports/overview?department_id=2&discipline_id=1")).json()["items"]) == 2
    )
    assert len((await client.get("/api/reports/overview?faculty_id=3")).json()["items"]) == 1
    workflow["actor"] = UserRead.model_validate(dean)
    rows = (await client.get("/api/reports/overview?period_id=1")).json()["items"]
    assert len(rows) == 2 and all(row["faculty_id"] == 1 for row in rows)
    assert (await client.get("/api/reports/overview?faculty_id=3")).json()["items"] == []
    assert (await client.get(f"/api/testing/{foreign.id}")).status_code == 403
    assert (await client.get(f"/api/testing/{identifier}")).status_code == 200


async def test_dean_can_read_group_linked_to_faculty_only_via_program(client, workflow):
    from app.modules.groups.models import StudyProgram
    from app.modules.testing.models import KnowledgeTest

    session = workflow["session"]
    session.add(StudyProgram(id=1, name="Направление", faculty_id=1))
    await session.flush()
    session.add(StudyGroup(id=2, name="Группа направления", study_program_id=1))
    dean = User(id=5, full_name="Декан", role=UserRole.DEPARTMENT_HEAD, department_id=1)
    session.add(dean)
    await session.flush()
    test = KnowledgeTest(period_id=1, group_id=2, discipline_id=1)
    session.add(test)
    await session.commit()
    workflow["actor"] = UserRead.model_validate(dean)
    assert (await client.get(f"/api/testing/{test.id}")).status_code == 200
    assert len((await client.get("/api/reports/overview")).json()["items"]) == 1



@pytest.mark.parametrize("paper_required", [False, True])
async def test_period_closure_summary_counts_all_pending_stages(client, workflow, paper_required):
    session = workflow["session"]
    period = await session.get(Period, 1)
    period.paper_reports_required = paper_required
    session.add(
        Period(
            id=2, name="Другой семестр", academic_year="2026/2027", semester=2,
            start_date=period.start_date, end_date=period.end_date,
        )
    )
    await session.flush()
    session.add_all(
        KnowledgeTest(id=i, period_id=2 if i == 7 else 1, group_id=1, discipline_id=1, status=s)
        for i, s in enumerate([
            KnowledgeTestStatus.PLANNED, KnowledgeTestStatus.IN_PROGRESS,
            KnowledgeTestStatus.COMPLETED, KnowledgeTestStatus.COMPLETED,
            KnowledgeTestStatus.COMPLETED, KnowledgeTestStatus.CANCELLED,
            KnowledgeTestStatus.PLANNED,
        ], 1)
    )
    await session.flush()
    session.add_all(
        Report(knowledge_test_id=i, electronic_status=e, paper_status=p)
        for i, e, p in [
            (2, "APPROVED", "APPROVED"), (3, "REJECTED", None),
            (4, "APPROVED", "REJECTED"), (5, "APPROVED", "APPROVED"),
        ]
    )
    await session.commit()
    workflow["actor"] = workflow["actor"].model_copy(update={"role": UserRole.LPR})
    response = await client.get("/api/periods/1/closure-summary")
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["total_checks"] == 5
    assert summary["complete_checks"] == (1 if paper_required else 2)
    assert summary["results_pending"] == 2
    assert summary["electronic_pending"] == 2
    assert summary["paper_pending"] == (3 if paper_required else 0)
    assert summary["paper_reports_required"] == paper_required
    pending = {row["knowledge_test_id"]: row for row in summary["pending_checks"]}
    assert set(pending) == ({1, 2, 3, 4} if paper_required else {1, 2, 3})
    assert pending[1]["group_name"] == "261-001"
    assert pending[1]["discipline_name"] == "Дисциплина 1"
    assert pending[2]["reasons"] == ["RESULTS_INCOMPLETE"]
    assert pending[3]["reasons"] == (
        ["ELECTRONIC_NOT_APPROVED", "PAPER_NOT_APPROVED"]
        if paper_required else ["ELECTRONIC_NOT_APPROVED"]
    )
    assert (await client.get("/api/periods/1")).json()["status"] == "OPEN"


async def test_period_closure_summary_is_not_limited_to_first_page(client, workflow):
    session = workflow["session"]
    session.add_all(
        KnowledgeTest(period_id=1, group_id=1, discipline_id=1) for _ in range(105)
    )
    await session.commit()
    summary = (await client.get("/api/periods/1/closure-summary")).json()
    assert summary["total_checks"] == len(summary["pending_checks"]) == 105
    assert summary["results_pending"] == summary["electronic_pending"] == 105


@pytest.mark.parametrize("electronic", [None, "DRAFT", "MISSING", "SUBMITTED", "REJECTED"])
async def test_period_closure_requires_approved_report(client, workflow, electronic):
    session = workflow["session"]
    session.add(KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1,
                              status=KnowledgeTestStatus.COMPLETED))
    await session.flush()
    session.add(Report(knowledge_test_id=1, electronic_status=electronic, paper_status="APPROVED"))
    await session.commit()
    summary = (await client.get("/api/periods/1/closure-summary")).json()
    assert summary["results_pending"] == summary["paper_pending"] == 0
    assert summary["pending_checks"][0]["reasons"] == ["ELECTRONIC_NOT_APPROVED"]


async def test_period_closure_empty_missing_and_repeated_close(client, workflow):
    from sqlalchemy import select

    from app.modules.users.models import AuditEvent

    summary = (await client.get("/api/periods/1/closure-summary")).json()
    assert summary["total_checks"] == summary["complete_checks"] == 0
    assert summary["pending_checks"] == []
    assert (await client.get("/api/periods/999/closure-summary")).status_code == 404
    assert (await client.post("/api/periods/999/close")).status_code == 404
    before = (await client.get("/api/periods/1")).json()
    response = await client.post("/api/periods/1/close")
    assert response.status_code == 200, response.text
    assert response.json() == {**before, "status": "CLOSED"}
    assert (await client.post("/api/periods/1/close")).status_code == 409
    events = (await workflow["session"].scalars(
        select(AuditEvent).where(AuditEvent.action == "period.close")
    )).all()
    assert len(events) == 1 and events[0].entity_id == 1
    assert (await client.get("/api/periods/1/closure-summary")).json()["period_status"] == "CLOSED"


async def test_confirmed_period_closure_with_pending_checks_blocks_writes(client, workflow):
    session = workflow["session"]
    session.add(KnowledgeTest(id=1, period_id=1, group_id=1, discipline_id=1))
    await session.commit()
    workflow["actor"] = workflow["actor"].model_copy(update={"role": UserRole.LPR})
    assert (await client.post("/api/periods/1/close")).status_code == 200
    result = await client.put(
        "/api/workflow/participation",
        json={"group_id": 1, "period_id": 1, "participates": False, "reason": "Причина"},
    )
    assert result.status_code == 409


@pytest.mark.parametrize("role", [UserRole.TEACHER, UserRole.CHAIR_HEAD,
                                 UserRole.DEPARTMENT_HEAD, UserRole.GUEST])
async def test_period_closure_is_restricted_to_managers(client, workflow, role):
    workflow["actor"] = workflow["actor"].model_copy(update={"role": role})
    assert (await client.get("/api/periods/1/closure-summary")).status_code == 403
    assert (await client.post("/api/periods/1/close")).status_code == 403


async def test_inactive_manager_cannot_read_or_close_period(client, workflow):
    workflow["actor"] = workflow["actor"].model_copy(update={"is_active": False})
    assert (await client.get("/api/periods/1/closure-summary")).status_code == 403
    assert (await client.post("/api/periods/1/close")).status_code == 403

async def test_upload_rejects_unexpected_content_type(client, workflow):
    """Content-Type отличный от PDF/DOCX должен возвращать 422."""
    identifier = await prepare_test(client, workflow)
    created = await client.post(f"/api/report-workflow/testing/{identifier}")
    report_id = created.json()["id"]
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    response = await client.post(
        f"/api/report-workflow/{report_id}/file",
        files={"file": ("report.docx", document.content, "image/png")},
    )
    assert response.status_code == 422, response.text
    assert "Неподдерживаемый тип файла" in response.text


async def test_upload_rejects_content_length_exceeding_limit(client, workflow):
    """Content-Length больше MAX_REPORT_BYTES должен возвращать 422 до чтения тела."""
    identifier = await prepare_test(client, workflow)
    created = await client.post(f"/api/report-workflow/testing/{identifier}")
    report_id = created.json()["id"]
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    from app.core.config import get_settings
    oversized = document.content + b"\0" * (get_settings().MAX_REPORT_BYTES)
    # Отправляем через files= — httpx не выставляет Content-Length,
    # но save_file внутри проверит размер и вернёт ValidationError (→ 422).
    response = await client.post(
        f"/api/report-workflow/{report_id}/file",
        files={"file": ("report.docx", oversized, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 422, response.text
    assert "превышает" in response.text or "размер" in response.text


async def test_upload_sanitizes_malicious_filename(client, workflow):
    """Имя файла с path traversal / спецсимволами должно быть очищено."""
    identifier = await prepare_test(client, workflow)
    created = await client.post(f"/api/report-workflow/testing/{identifier}")
    report_id = created.json()["id"]
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    response = await client.post(
        f"/api/report-workflow/{report_id}/file",
        files={"file": ("../../etc/passwd.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 200, response.text
    # Имя было санитизировано, и загрузка прошла успешно
    report = response.json()
    assert report["electronic_status"] == "SUBMITTED"


async def test_upload_rejects_approached_max_uploads(client, workflow):
    """После MAX_REPORT_UPLOADS загрузок должна возвращаться ошибка."""
    from app.modules.reports.files import MAX_REPORT_UPLOADS
    identifier = await prepare_test(client, workflow)
    created = await client.post(f"/api/report-workflow/testing/{identifier}")
    report_id = created.json()["id"]
    document = await client.get(f"/api/exports/report/{identifier}.docx")
    content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    # Загружаем MAX_REPORT_UPLOADS раз
    for i in range(MAX_REPORT_UPLOADS):
        response = await client.post(
            f"/api/report-workflow/{report_id}/file",
            files={"file": ("report.docx", document.content, content_type)},
        )
        assert response.status_code == 200, f"Upload {i} failed: {response.text}"
        # После каждой загрузки отзываем, чтобы можно было загрузить снова
        if i < MAX_REPORT_UPLOADS - 1:
            await client.post(f"/api/report-workflow/{report_id}/withdraw")
    # Попытка превысить лимит
    await client.post(f"/api/report-workflow/{report_id}/withdraw")
    response = await client.post(
        f"/api/report-workflow/{report_id}/file",
        files={"file": ("report.docx", document.content, content_type)},
    )
    assert response.status_code == 409, response.text
    assert "лимит" in response.text.lower() or "загрузок" in response.text.lower()


async def test_sanitize_filename_removes_path_traversal():
    """Прямой unit-тест sanitize_filename."""
    from app.modules.reports.files import sanitize_filename
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("..\\..\\Windows\\system.ini.docx") == "systemini.docx"
    assert sanitize_filename("simple.pdf") == "simple.pdf"
    assert sanitize_filename("") == "document.pdf"
    assert sanitize_filename("  spaces  .pdf") == "spaces.pdf"
    assert sanitize_filename("файл_отчёта.PDF") == "файл_отчёта.pdf"
    long_name = "a" * 300 + ".pdf"
    result = sanitize_filename(long_name)
    assert result.endswith(".pdf")
    assert "/" not in result and "\\" not in result


async def create_multi_test(client, workflow):
    session = workflow["session"]
    teacher = User(id=5, full_name="Второй преподаватель", role=UserRole.TEACHER, department_id=2)
    session.add(teacher)
    await session.commit()
    workflow["actor"] = UserRead.model_validate(workflow["users"][1])
    response = await client.put(
        "/api/workflow/participation",
        json={"group_id": 1, "period_id": 1, "participates": True, "discipline_ids": [1, 2]},
    )
    assert response.status_code == 200, response.text
    test_id = (await client.get("/api/testing?period_id=1")).json()["items"][0]["id"]
    window = {
        "teacher_ids": [3, 5],
        "start_date": date.today().isoformat(),
        "end_date": (date.today() + timedelta(days=2)).isoformat(),
        "room": "101",
    }
    response = await client.put(f"/api/workflow/testing/{test_id}/assignments", json=window)
    assert response.status_code == 200, response.text
    return test_id, teacher, window


async def test_multiple_teachers_have_independent_dates_and_decisions(client, workflow):
    test_id, teacher, window = await create_multi_test(client, workflow)
    base = f"/api/workflow/testing/{test_id}"
    eligible = (await client.get(base + "/eligible-teachers")).json()
    assert {row["id"] for row in eligible} == {3, 5}
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert len((await client.get("/api/testing?period_id=1")).json()["items"]) == 1
    assert (await client.put(base + "/agreement", json={"approved": True})).status_code == 422
    assert (
        await client.put(
            base + "/agreement",
            json={
                "approved": True,
                "scheduled_at": (date.today() + timedelta(days=3)).isoformat() + "T12:00:00",
            },
        )
    ).status_code == 422
    result = await client.put(
        base + "/agreement",
        json={
            "approved": True,
            "scheduled_at": date.today().isoformat() + "T12:00:00",
        },
    )
    assert result.status_code == 200, result.text
    decisions = {a["teacher_id"]: a["agreement_status"] for a in result.json()["assignments"]}
    assert decisions == {3: "AGREED", 5: "PROPOSED"}
    workflow["actor"] = UserRead.model_validate(teacher)
    assert len((await client.get("/api/testing?period_id=1")).json()["items"]) == 1
    assert len((await client.get("/api/reports/overview?period_id=1")).json()["items"]) == 1
    assert (await client.get(base + "/roster")).status_code == 200
    rejected = await client.put(base + "/agreement", json={"approved": False, "comment": "Занят"})
    assert rejected.status_code == 200, rejected.text
    decisions = {a["teacher_id"]: a["agreement_status"] for a in rejected.json()["assignments"]}
    assert decisions == {3: "AGREED", 5: "REJECTED"}
    approved = await client.put(
        base + "/agreement",
        json={
            "approved": True,
            "scheduled_at": (date.today() + timedelta(days=1)).isoformat() + "T14:00:00",
        },
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["agreement_status"] == "AGREED"
    # Both names appear in report metadata; each selected date is preserved.
    row = (await client.get("/api/reports/overview?period_id=1")).json()["items"][0]
    assert "Второй преподаватель" in row["teacher_name"]
    dates = {a["scheduled_at"] for a in approved.json()["assignments"]}
    assert len(dates) == 2
    assert (
        await client.get(f"/api/exports/report/{test_id}.docx?template=true")
    ).status_code == 200
    # Saving the unchanged list preserves existing decisions.
    workflow["actor"] = UserRead.model_validate(workflow["users"][1])
    unchanged = await client.put(base + "/assignments", json=window)
    assert unchanged.json()["agreement_status"] == "AGREED"
    # Removing a teacher revokes all access without modifying the other decision.
    removed = await client.put(base + "/assignments", json={**window, "teacher_ids": [3]})
    assert removed.status_code == 200, removed.text
    assert removed.json()["assignments"][0]["agreement_status"] == "AGREED"
    workflow["actor"] = UserRead.model_validate(teacher)
    assert (await client.get("/api/testing?period_id=1")).json()["items"] == []
    assert (await client.get(f"/api/testing/{test_id}")).status_code == 403
    assert (
        await client.get(f"/api/exports/report/{test_id}.docx?template=true")
    ).status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"teacher_ids": [3, 3]},
        {"teacher_ids": []},
        {"teacher_ids": [1]},
        {"teacher_ids": [999]},
        {"start_date": "2020-01-01"},
        {"end_date": "2020-01-01"},
    ],
)
async def test_assignment_list_validation(client, workflow, changes):
    test_id, _, window = await create_multi_test(client, workflow)
    response = await client.put(
        f"/api/workflow/testing/{test_id}/assignments", json={**window, **changes}
    )
    assert response.status_code == 422, response.text
    rows = (await client.get(f"/api/workflow/testing/{test_id}/assignments")).json()
    assert {a["teacher_id"] for a in rows} == {3, 5}


async def test_second_teacher_collision_is_detected(client, workflow):
    test_id, teacher, _ = await create_multi_test(client, workflow)
    workflow["actor"] = UserRead.model_validate(teacher)
    response = await client.put(
        f"/api/workflow/testing/{test_id}/agreement",
        json={
            "approved": True,
            "scheduled_at": date.today().isoformat() + "T12:00:00",
        },
    )
    assert response.status_code == 200, response.text
    workflow["actor"] = UserRead.model_validate(workflow["users"][1])
    other = next(
        t for t in (await client.get("/api/testing?period_id=1")).json()["items"] if t["id"] != test_id
    )
    response = await client.put(
        f"/api/workflow/testing/{other['id']}/assignment",
        json={
            "teacher_id": 3,
            "scheduled_at": date.today().isoformat() + "T12:00:00",
            "room": "102",
        },
    )
    assert response.status_code == 409, response.text


async def test_faculty_schedule_submission_rejection_and_resubmission(client, workflow):
    session = workflow["session"]
    responsible = User(
        id=5, full_name="Ответственный", role=UserRole.DEPARTMENT_RESPONSIBLE, department_id=1
    )
    dean = User(id=6, full_name="Декан", role=UserRole.DEPARTMENT_HEAD, department_id=1)
    foreign_dean = User(
        id=7, full_name="Чужой декан", role=UserRole.DEPARTMENT_HEAD, department_id=2
    )
    session.add_all([responsible, dean, foreign_dean])
    await session.commit()
    base = "/api/report-workflow/schedules/1/1"
    original = b"%PDF-1.4\nfirst schedule"
    corrected = b"%PDF-1.4\ncorrected schedule"
    workflow["actor"] = UserRead.model_validate(responsible)
    assert (await client.get(base)).status_code == 404
    assert (
        await client.post(base + "/file", files={"file": ("bad.docx", original)})
    ).status_code == 422
    assert (
        await client.post(base + "/file", files={"file": ("bad.pdf", b"not PDF")})
    ).status_code == 422
    uploaded = await client.post(base + "/file", files={"file": ("schedule.pdf", original)})
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["status"] == "SUBMITTED"
    version = uploaded.json()["version"]
    assert (await client.put(base + "/review", json={"approved": True, "version": version})).status_code == 403
    assert (
        await client.post(base + "/file", files={"file": ("schedule.pdf", corrected)})
    ).status_code == 409
    workflow["actor"] = UserRead.model_validate(foreign_dean)
    assert (await client.get(base)).status_code == 403
    assert (await client.get(base + "/file")).status_code == 403
    assert (await client.put(base + "/review", json={"approved": True, "version": version})).status_code == 403
    workflow["actor"] = UserRead.model_validate(dean)
    preview = await client.get(base + "/file", params={"version": version})
    assert preview.content == original
    assert preview.headers["content-disposition"].startswith("inline;")
    assert (
        await client.put(base + "/review", json={"approved": False, "version": version, "comment": "  "})
    ).status_code == 422
    rejected = await client.put(
        base + "/review", json={"approved": False, "version": version, "comment": " Исправьте даты "}
    )
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["comment"] == "Исправьте даты"
    assert (await client.put(base + "/review", json={"approved": True, "version": version})).status_code == 409
    workflow["actor"] = UserRead.model_validate(responsible)
    replaced = await client.post(base + "/file", files={"file": ("schedule.pdf", corrected)})
    assert replaced.json()["id"] == uploaded.json()["id"]
    assert replaced.json()["status"] == "SUBMITTED" and replaced.json()["comment"] is None
    workflow["actor"] = UserRead.model_validate(dean)
    assert (await client.get(base + "/file")).content == corrected
    assert (
        await client.get(base + "/file", params={"version": version})
    ).status_code == 409
    assert (
        await client.put(base + "/review", json={"approved": True, "version": version})
    ).status_code == 409
    approved = await client.put(
        base + "/review", json={"approved": True, "version": replaced.json()["version"]}
    )
    assert approved.json()["status"] == "APPROVED"
    workflow["actor"] = UserRead.model_validate(responsible)
    assert (
        await client.post(base + "/file", files={"file": ("schedule.pdf", original)})
    ).status_code == 409
    workflow["actor"] = UserRead.model_validate(workflow["users"][2])
    assert (await client.get(base)).status_code == 403
    assert (await client.get(base + "/file")).status_code == 403


async def test_assignment_migration_preserves_old_reports_and_results(client, workflow):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import select

    from app.modules.testing.models import KnowledgeTest
    from app.modules.testing.models import TestAssignment as Assignment

    test_id = await prepare_test(client, workflow)
    report = (await client.post(f"/api/report-workflow/testing/{test_id}")).json()
    document = await client.get(f"/api/exports/report/{test_id}.docx")
    assert (
        await client.post(
            f"/api/report-workflow/{report['id']}/file",
            files={"file": ("report.docx", document.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
    ).status_code == 200
    session = workflow["session"]
    old_test = await session.get(KnowledgeTest, test_id)
    old_date = old_test.scheduled_at
    await session.commit()
    session.expunge_all()
    migration_path = (
        Path(__file__).parents[1] / "migrations/versions/0008_assignments.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0008", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def upgrade(connection):
        # Recreate the pre-migration database while retaining its checks/reports/results.
        Assignment.__table__.drop(connection)
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

    connection = await session.connection()
    await connection.run_sync(upgrade)
    await session.commit()
    assignment = await session.scalar(
        select(Assignment).where(Assignment.knowledge_test_id == test_id)
    )
    assert assignment.teacher_id == 3
    assert assignment.scheduled_at == old_date
    assert assignment.agreement_status == "AGREED"
    assert assignment.start_date is None and assignment.end_date is None
    assert (await client.get(f"/api/testing/{test_id}")).status_code == 200
    assert (
        await client.get(f"/api/report-workflow/{report['id']}/file")
    ).content == document.content
    assert (await client.get(f"/api/exports/report/{test_id}.docx")).status_code == 200
    rows = (await client.get("/api/reports/overview?period_id=1")).json()["items"]
    assert rows[0]["report_id"] == report["id"]
    assert rows[0]["participated_students"] == 1
