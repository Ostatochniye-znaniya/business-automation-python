"""Exports use the saved plan and the full roster, independent of UI pagination."""

from fastapi import APIRouter, Query

from app.db.queries import one, rows
from app.modules.reports.documents import csv_bytes
from app.modules.reports.router import download
from app.modules.users.dependencies import MANAGER_ROLES, Actor, Session, require_role

router = APIRouter(tags=["exports"])


@router.get("/recommendations/export")
async def recommendations(
    db: Session,
    actor: Actor,
    period_id: int = Query(gt=0),
    faculty_id: int | None = None,
    study_program_id: int | None = None,
):
    require_role(actor, MANAGER_ROLES)
    data = await rows(
        db,
        """SELECT f.faculty_name, p.cypher_of_the_direction, p.name, g.group_number, h.author
        FROM recommendation_history h JOIN study_groups g ON g.id=h.study_group_id
        JOIN study_programs p ON p.id=g.study_program_id LEFT JOIN departments d ON d.id=p.department_id
        LEFT JOIN faculties f ON f.id=d.faculty_id WHERE h.semester_id=:sid
        AND (:faculty IS NULL OR f.id=:faculty) AND (:program IS NULL OR p.id=:program)
        ORDER BY f.faculty_name,p.name,g.group_number""",
        sid=period_id,
        faculty=faculty_id,
        program=study_program_id,
    )
    return download(
        csv_bytes(
            ["Факультет", "Код", "Программа", "Группа", "Выбор"],
            [list(item.values()) for item in data],
        ),
        f"recommended-groups-{period_id}.csv",
        "text/csv",
    )


@router.get("/recommendations/history")
async def history(db: Session, actor: Actor, period_id: int = Query(gt=0)):
    require_role(actor, MANAGER_ROLES)
    return await rows(
        db,
        """SELECT a.id,a.created_at,a.actor_name,a.previous_state,a.new_state,
        g.group_number FROM audit_logs a LEFT JOIN study_groups g ON CAST(g.id AS CHAR)=a.entity_id
        WHERE a.action='recommendation.change' AND a.reason=:sid ORDER BY a.id DESC""",
        sid=str(period_id),
    )


@router.get("/exports/summary/{semester_id}.csv")
async def summary(semester_id: int, db: Session, actor: Actor):
    require_role(actor, MANAGER_ROLES)
    await one(db, "SELECT id FROM semesters WHERE id=:sid", sid=semester_id)
    tests = await rows(
        db,
        """
        SELECT t.id, g.group_number, p.name program,d.name discipline,t.status,
        (SELECT GROUP_CONCAT(u.name ORDER BY u.name SEPARATOR ', ') FROM testing_teacher_approval a
         JOIN users u ON u.id=a.teacher_id WHERE a.testing_id=t.id) teachers,
        (SELECT COUNT(*) FROM students s WHERE s.group_id=g.id) total,
        (SELECT COUNT(*) FROM testing_student_results sr WHERE sr.testing_id=t.id) passed,
        r.status electronic, r.done_in_paper_form paper,
        COALESCE((SELECT requires_paper_reports FROM orders WHERE semester_id=:sid AND status='issued'
                  ORDER BY id DESC LIMIT 1),1) requires_paper
        FROM testing t JOIN study_groups g ON g.id=t.group_id JOIN study_programs p ON p.id=g.study_program_id
        JOIN disciplines d ON d.id=t.discipline_id LEFT JOIN reports r ON r.id=t.report_id
        WHERE t.semester_id=:sid AND COALESCE(t.status,'') NOT IN ('cancelled','canceled')
        ORDER BY g.group_number,d.name,t.id""",
        sid=semester_id,
    )
    absences = await rows(
        db,
        """
        SELECT t.id, SUM(JSON_UNQUOTE(JSON_EXTRACT(a.new_state,'$.status'))='ABSENT') absent,
        SUM(JSON_UNQUOTE(JSON_EXTRACT(a.new_state,'$.status'))='NOT_ADMITTED') excluded
        FROM testing t JOIN audit_logs revision ON revision.id=(
            SELECT MAX(id) FROM audit_logs WHERE entity_type='testing' AND entity_id=CAST(t.id AS CHAR)
            AND action='testing.statement.save')
        JOIN audit_logs a ON a.entity_type='testing_statement'
            AND a.entity_id=CONCAT(t.id,':',revision.new_state) AND a.action='testing.statement.participation'
        WHERE t.semester_id=:sid GROUP BY t.id""",
        sid=semester_id,
    )
    counts = {a["id"]: (int(a["absent"]), int(a["excluded"])) for a in absences}
    data = []
    for test in tests:
        absent, excluded = counts.get(test["id"], (0, 0))
        total, passed = test["total"], test["passed"]
        paper = "SUBMITTED" if test["paper"] else "PENDING"
        data.append(
            [
                test["group_number"],
                test["program"],
                test["discipline"],
                test["teachers"],
                test["status"],
                passed + absent + excluded,
                passed,
                absent,
                excluded,
                test["electronic"] or "MISSING",
                paper if test["requires_paper"] else "NOT_REQUIRED",
                total,
                round(100 * passed / total, 2) if total else 0,
                total > 0 and passed * 2 >= total,
            ]
        )
    headers = [
        "Группа",
        "Профиль",
        "Дисциплина",
        "Преподаватель",
        "Статус",
        "Записей результатов",
        "Прошли тестирование",
        "Не явились",
        "Не допущены",
        "Электронный отчёт",
        "Бумажный отчёт",
        "Всего студентов в группе",
        "Участие, %",
        "Участвовали не менее 50%",
    ]
    return download(csv_bytes(headers, data), f"summary-{semester_id}.csv", "text/csv")
