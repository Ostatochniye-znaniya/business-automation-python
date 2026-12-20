import json
from collections import defaultdict

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.api.common import manager
from app.core.enums import ParticipationStatus
from app.db.queries import rows
from app.modules.periods.service import calendar
from app.modules.reports.analysis_data import (
    Analysis,
    ReportCheck,
    ReportOrder,
    ReportPeriod,
    StudentOutcome,
)
from app.modules.reports.analytical_pdf import analytical_pdf
from app.modules.results.assessment import assessment_type

COMPLETED = "t.semester_id = :period AND t.status = 'Completed'"


async def export_analytical_report(db, actor, period_id: int) -> bytes:
    manager(actor)
    period = (await calendar(db)).get(period_id)
    if period is None:
        raise HTTPException(404, "Семестр не найден")
    tests = await rows(
        db,
        f"""SELECT t.id, t.group_id, g.group_number, t.discipline_id,
                   subject.name discipline_name, r.assessment_type,
                   f.id faculty_id, f.faculty_name, d.name department_name, p.id program_id,
                   p.name program_name, p.cypher_of_the_direction program_code, g.education_level
        FROM testing t JOIN study_groups g ON g.id=t.group_id
        LEFT JOIN disciplines subject ON subject.id=t.discipline_id
        LEFT JOIN study_programs p ON p.id=g.study_program_id
        LEFT JOIN departments d ON d.id=p.department_id
        LEFT JOIN faculties f ON f.id=d.faculty_id
        LEFT JOIN reports r ON r.id=t.report_id
        WHERE {COMPLETED} AND t.discipline_id IS NOT NULL ORDER BY t.id""",
        period=period_id,
    )
    if not tests:
        raise HTTPException(422, "В выбранном семестре нет завершённых ведомостей")
    # Keep multiple teachers out of the statement join so each check is counted once.
    teachers = defaultdict(list)
    for row in await rows(
        db,
        f"""SELECT t.id, u.name
        FROM testing t
        LEFT JOIN testing_teacher_approval a ON a.testing_id=t.id
        LEFT JOIN reports r ON r.id=t.report_id
        JOIN users u ON u.id=COALESCE(a.teacher_id, r.teacher_id)
        WHERE {COMPLETED} AND (a.testing_id IS NULL OR a.status='approved')
        ORDER BY t.id, u.name, u.id""",
        period=period_id,
    ):
        if row["name"]:
            teachers[row["id"]].append(row["name"])
    grade_rows = await rows(
        db,
        f"""SELECT t.id, s.student_number, s.result_value grade, 'testing' source
        FROM testing t JOIN testing_student_results s ON s.testing_id=t.id
        WHERE {COMPLETED}
        UNION ALL
        SELECT t.id, a.student_number, a.assessment_value grade, 'interim' source
        FROM testing t JOIN report_assessment_results a ON a.report_id=t.report_id
        WHERE {COMPLETED}""",
        period=period_id,
    )
    grades = defaultdict(dict)
    for row in grade_rows:
        grades[row["id"]].setdefault(row["student_number"], {})[row["source"]] = row["grade"]

    attendance_rows = await rows(
        db,
        f"""WITH latest AS (
            SELECT t.id, a.new_state,
                ROW_NUMBER() OVER (PARTITION BY t.id ORDER BY a.id DESC) AS position
            FROM testing t JOIN audit_logs a ON a.entity_id=CAST(t.id AS CHAR)
            WHERE {COMPLETED} AND a.entity_type='testing' AND a.action='testing.statement.save'
        )
        SELECT l.id, a.new_state FROM latest l
        LEFT JOIN audit_logs a ON a.entity_id=CONCAT(l.id, ':', l.new_state)
          AND a.entity_type='testing_statement' AND a.action='testing.statement.participation'
        WHERE l.position=1""",
        period=period_id,
    )
    attendance = defaultdict(dict)
    for row in attendance_rows:
        statuses = attendance[row["id"]]
        if row["new_state"] is not None:
            event = json.loads(row["new_state"])
            statuses[event["student_number"]] = ParticipationStatus(event["status"])

    roster_counts = {
        row["group_id"]: row["total"]
        for row in await rows(
            db,
            f"""SELECT s.group_id, COUNT(*) total FROM students s WHERE s.group_id IN (
                SELECT t.group_id FROM testing t WHERE {COMPLETED}
            ) GROUP BY s.group_id""",
            period=period_id,
        )
    }

    report = Analysis()
    for test in tests:
        test_grades = grades[test["id"]]
        statuses = attendance.get(test["id"])
        numbers = set(test_grades)
        if statuses is None:
            # Imported records can predate statement snapshots.
            numbers.update(range(1, roster_counts.get(test["group_id"], 0) + 1))
            statuses = {}
        numbers.update(statuses)
        outcomes = []
        for number in numbers:
            marks = test_grades.get(number, {})
            result = marks.get("testing")
            status = statuses.get(number)
            if status is None and result is not None and result.strip():
                status = ParticipationStatus.PASSED
            outcomes.append(StudentOutcome(number, status, marks.get("interim"), result))
        report.add(
            ReportCheck(
                testing_id=test["id"],
                group_id=test["group_id"],
                group_number=test["group_number"],
                discipline_id=test["discipline_id"],
                discipline_name=test["discipline_name"],
                teachers=tuple(teachers[test["id"]]),
                faculty_id=test["faculty_id"],
                faculty_name=test["faculty_name"],
                program_id=test["program_id"],
                program_name=test["program_name"] or "",
                program_code=test["program_code"],
                department_name=test["department_name"],
                kind=assessment_type(test["assessment_type"]),
                education_level=test["education_level"],
            ),
            outcomes,
        )
    orders = await rows(
        db,
        """SELECT number, order_date date, COALESCE(testing_stage_start_date, testing_start_date) testing_start,
                  COALESCE(testing_stage_end_date, testing_end_date) testing_end FROM orders
        WHERE semester_id=:period AND status='issued' ORDER BY order_date DESC, id DESC LIMIT 1""",
        period=period_id,
    )
    dates = ReportPeriod(**{field: period[field] for field in ReportPeriod.__dataclass_fields__})
    order = ReportOrder(**orders[0]) if orders else None
    return await run_in_threadpool(analytical_pdf, dates, order, report)
