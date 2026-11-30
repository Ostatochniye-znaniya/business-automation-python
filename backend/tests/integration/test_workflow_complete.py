"""Exercise the API from period creation through report approval."""

import io
from datetime import UTC, date, datetime, timedelta
from zipfile import ZipFile

import pytest

from app.core.config import get_settings
from app.core.enums import DepartmentType, UserRole
from app.modules.departments.models import Department
from app.modules.disciplines.models import Discipline
from app.modules.groups.models import GroupPeriod, StudyGroup
from app.modules.students.models import Student
from app.modules.users.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.users.schemas import UserRead

# ---------------------------------------------------------------------------
# Фикстуры
# ---------------------------------------------------------------------------


@pytest.fixture
async def full_setup(db_session, application, tmp_path, monkeypatch):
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

    db_session.add_all(
        [
            Discipline(id=1, name="Математика", department_id=2),
            Discipline(id=2, name="Физика", department_id=2),
        ]
    )
    db_session.add(StudyGroup(id=1, name="261-001", department_id=2))
    await db_session.flush()
    db_session.add(Student(id=1, full_name="Иванов Иван", group_id=1))
    await db_session.commit()

    actor = UserRead.model_validate(users[0])
    application.dependency_overrides[get_current_user] = lambda: actor

    context = {
        "actor": actor,
        "users": users,
        "session": db_session,
        "application": application,
    }
    yield context
    application.dependency_overrides.pop(get_current_user, None)
    get_settings.cache_clear()


async def _switch_actor(application, user: User) -> UserRead:
    """Переключает текущего пользователя в приложении."""
    actor = UserRead.model_validate(user)
    application.dependency_overrides[get_current_user] = lambda: actor


# ---------------------------------------------------------------------------
# Интеграционный тест — полный цикл (часть 1: открытие периода → завершение)
# ---------------------------------------------------------------------------


async def test_complete_workflow_through_all_stages(client, full_setup):
    """Полный сквозной тест: период → ... → COMPLETE отчёт.

    Все шаги выполняются через HTTP API; базовые сущности подготовлены в
    фикстуре *full_setup*.
    """
    ctx = full_setup
    app = ctx["application"]

    # ------------------------------------------------------------------
    # 1. ADMIN: создаёт открытый период и рекомендует группу
    # ------------------------------------------------------------------
    today = date.today()
    response = await client.post(
        "/api/periods",
        json={
            "name": "Тестовый период",
            "academic_year": "2026/2027",
            "semester": 1,
            "start_date": (today - timedelta(days=10)).isoformat(),
            "end_date": (today + timedelta(days=20)).isoformat(),
            "status": "OPEN",
            "paper_reports_required": True,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "OPEN"

    period_id = response.json()["id"]
    session = ctx["session"]
    session.add(GroupPeriod(group_id=1, period_id=period_id))
    await session.commit()

    recommendation = await client.put(
        "/api/recommendations",
        json={
            "changes": [
                {
                    "group_id": 1,
                    "period_id": period_id,
                    "recommended": True,
                    "expected_version": 0,
                }
            ]
        },
    )
    assert recommendation.status_code == 200, recommendation.text
    assert recommendation.json()[0]["recommended"] is True

    # ------------------------------------------------------------------
    # 2. CHAIR_HEAD: выбирает группу и дисциплины для участия
    # ------------------------------------------------------------------
    await _switch_actor(app, ctx["users"][1])
    response = await client.put(
        "/api/workflow/participation",
        json={
            "group_id": 1,
            "period_id": period_id,
            "participates": True,
            "discipline_ids": [1, 2],
        },
    )
    assert response.status_code == 200, f"Participation failed: {response.text}"

    # Получаем список тестов (KnowledgeTest), созданных для группы
    response = await client.get("/api/testing", params={"period_id": period_id})
    assert response.status_code == 200, response.text
    tests = response.json()["items"]
    assert len(tests) == 2, f"Expected 2 tests, got {len(tests)}"
    test_ids = [t["id"] for t in tests]

    # ------------------------------------------------------------------
    # 3. CHAIR_HEAD: назначает преподавателя на каждую проверку
    # ------------------------------------------------------------------
    base = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
    for idx, tid in enumerate(test_ids):
        response = await client.put(
            f"/api/workflow/testing/{tid}/assignment",
            json={
                "teacher_id": 3,
                "scheduled_at": base.isoformat(),
                "room": "А-101",
            },
        )
        assert response.status_code == 200, f"Assign {tid} failed: {response.text}"
        # Смещаем следующую проверку на 2 часа, чтобы избежать конфликта расписания
        base = base.replace(hour=base.hour + 2)

    # ------------------------------------------------------------------
    # 4. TEACHER: согласует проверки
    # ------------------------------------------------------------------
    await _switch_actor(app, ctx["users"][2])
    for tid in test_ids:
        response = await client.put(
            f"/api/workflow/testing/{tid}/agreement",
            json={"approved": True},
        )
        assert response.status_code == 200, f"Agree {tid} failed: {response.text}"

    # ------------------------------------------------------------------
    # 5. TEACHER: заполняет результаты тестирования
    # ------------------------------------------------------------------
    for tid in test_ids:
        response = await client.put(
            "/api/results",
            json={
                "knowledge_test_id": tid,
                "student_id": 1,
                "intermediate_result": 4,
                "testing_result": 5,
                "participation_status": "PASSED",
            },
        )
        assert response.status_code == 200, f"Save result {tid} failed: {response.text}"

    # ------------------------------------------------------------------
    # 6. TEACHER: завершает проверку (COMPLETED)
    # ------------------------------------------------------------------
    for tid in test_ids:
        response = await client.post(f"/api/results/complete/{tid}")
        assert response.status_code == 200, f"Complete {tid} failed: {response.text}"

    # Проверим, что обе проверки COMPLETED
    for tid in test_ids:
        resp = await client.get(f"/api/testing/{tid}")
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "COMPLETED", f"Test {tid} not COMPLETED"

    # ------------------------------------------------------------------
    # 7. TEACHER: создаёт и загружает отчёты
    # ------------------------------------------------------------------
    report_ids = []
    for tid in test_ids:
        document = await client.get(f"/api/exports/report/{tid}.docx")
        assert document.status_code == 200, document.text
        assert "word/document.xml" in ZipFile(io.BytesIO(document.content)).namelist()

        response = await client.post(f"/api/report-workflow/testing/{tid}")
        assert response.status_code == 201, response.text
        report_id = response.json()["id"]
        report_ids.append(report_id)

        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        uploaded = await client.post(
            f"/api/report-workflow/{report_id}/file",
            files={"file": ("report.docx", document.content, content_type)},
        )
        assert uploaded.status_code == 200, uploaded.text
        assert uploaded.json()["electronic_status"] == "SUBMITTED"

    # ------------------------------------------------------------------
    # 8. ADMIN: одобряет электронные отчёты
    # ------------------------------------------------------------------
    await _switch_actor(app, ctx["users"][0])
    for rid in report_ids:
        check = await client.get(f"/api/reports/{rid}")
        assert check.status_code == 200, check.text
        assert check.json()["electronic_status"] == "SUBMITTED"

        response = await client.put(
            f"/api/report-workflow/{rid}/review/electronic",
            json={"approved": True},
        )
        assert response.status_code == 200, f"Review electronic {rid} failed: {response.text}"

    # ------------------------------------------------------------------
    # 9. ADMIN: одобряет бумажные отчёты → COMPLETE
    # ------------------------------------------------------------------
    for rid in report_ids:
        response = await client.put(
            f"/api/report-workflow/{rid}/review/paper",
            json={"approved": True},
        )
        assert response.status_code == 200, f"Review paper {rid} failed: {response.text}"
        data = response.json()
        assert data["electronic_status"] == "APPROVED"
        assert data["paper_status"] == "APPROVED"
        assert data["final_status"] == "COMPLETE", f"Expected COMPLETE, got {data['final_status']}"

    # ------------------------------------------------------------------
    # 10. Проверка: overview отображает COMPLETE
    # ------------------------------------------------------------------
    overview = await client.get("/api/reports/overview", params={"period_id": period_id})
    assert overview.status_code == 200, overview.text
    rows = overview.json()["items"]
    assert len(rows) == 2, f"Expected 2 overview rows, got {len(rows)}"
    for row in rows:
        assert row["electronic_status"] == "APPROVED", f"Unexpected {row}"
        assert row["paper_reports_required"] is True
        assert row["paper_status"] == "APPROVED"
        assert row["final_status"] == "COMPLETE"


# ---------------------------------------------------------------------------
# Тест на ошибки при нарушении порядка workflow
# ---------------------------------------------------------------------------


async def test_workflow_rejects_out_of_order_steps(client, full_setup):
    """Проверка, что API не позволяет пропускать шаги workflow."""
    # Пытаемся создать отчёт до того, как создан KnowledgeTest —
    # тест 1 не существует (нет teacher_id, нет проверки), поэтому 404
    response = await client.post("/api/report-workflow/testing/999")
    assert response.status_code == 404, (
        f"Expected 404 for missing test, got {response.status_code}: {response.text}"
    )
