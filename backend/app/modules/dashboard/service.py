from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, NotFoundError
from app.db.queries import rows
from app.modules.dashboard.schemas import (
    CheckStatistics,
    FacultyStatistics,
    GroupStatistics,
    ProgramStatistics,
)
from app.modules.departments.models import Department, Faculty
from app.modules.periods.models import Semester
from app.modules.testing.service import dashboard_scope
from app.modules.users.identity import CurrentUser


async def faculty_statistics(
    db: AsyncSession, actor: CurrentUser, period_id: int, faculty_id: int
) -> FacultyStatistics:
    allowed_faculty, department_id = dashboard_scope(actor)
    if department_id is not None:
        department = await db.get(Department, department_id)
        if not department or department.faculty_id != faculty_id:
            raise ForbiddenError("Нет доступа к этому факультету")
    if allowed_faculty is not None and allowed_faculty != faculty_id:
        raise ForbiddenError("Нет доступа к этому факультету")

    faculty = await db.get(Faculty, faculty_id)
    if faculty is None:
        raise NotFoundError("Факультет не найден")
    if await db.get(Semester, period_id) is None:
        raise NotFoundError("Семестр не найден")

    # Grades record attendance. Only the latest statement records current exceptions.
    records = await rows(
        db,
        """
        WITH scoped AS (
            SELECT t.id, t.discipline_id, d.name discipline_name,
                   g.id group_id, g.group_number, p.id program_id, p.name program_name,
                   p.cypher_of_the_direction program_code
            FROM testing t
            JOIN disciplines d ON d.id=t.discipline_id
            JOIN study_groups g ON g.id=t.group_id
            JOIN study_programs p ON p.id=g.study_program_id
            JOIN departments dep ON dep.id=p.department_id
            WHERE t.semester_id=:period AND dep.faculty_id=:faculty
              AND (:department IS NULL OR dep.id=:department)
              AND COALESCE(t.status, '') NOT IN ('Cancelled', 'Canceled')
        ), roster AS (
            SELECT s.group_id, COUNT(DISTINCT s.user_id) student_count
            FROM students s WHERE s.group_id IN (SELECT group_id FROM scoped)
            GROUP BY s.group_id
        ), latest AS (
            SELECT t.id, MAX(a.id) revision_id
            FROM scoped t JOIN audit_logs a ON a.entity_id=CAST(t.id AS CHAR)
            WHERE a.entity_type='testing' AND a.action='testing.statement.save'
            GROUP BY t.id
        ), exceptions AS (
            SELECT l.id, JSON_UNQUOTE(JSON_EXTRACT(e.new_state, '$.status')) outcome,
                   JSON_EXTRACT(e.new_state, '$.student_number') student_number
            FROM latest l JOIN audit_logs a ON a.id=l.revision_id
            JOIN audit_logs e ON e.entity_id=CONCAT(l.id, ':', a.new_state)
            WHERE e.entity_type='testing_statement' AND e.action='testing.statement.participation'
        ), attendance AS (
            SELECT id,
                   COUNT(DISTINCT IF(outcome='ABSENT', student_number, NULL)) absent,
                   COUNT(DISTINCT IF(outcome='NOT_ADMITTED', student_number, NULL)) not_admitted
            FROM exceptions GROUP BY id
        )
        SELECT t.*, COALESCE(r.student_count, 0) student_count,
               (SELECT COUNT(*) FROM testing_student_results sr
                WHERE sr.testing_id=t.id AND TRIM(sr.result_value)<>'') passed,
               COALESCE(a.absent, 0) absent, COALESCE(a.not_admitted, 0) not_admitted
        FROM scoped t
        LEFT JOIN roster r ON r.group_id=t.group_id
        LEFT JOIN attendance a ON a.id=t.id
        ORDER BY t.program_name, t.program_id, t.group_number, t.group_id, t.discipline_name, t.id
        """,
        period=period_id,
        faculty=faculty_id,
        department=department_id,
    )
    programs: dict[int, ProgramStatistics] = {}
    groups: dict[int, GroupStatistics] = {}
    for row in records:
        pid, gid = row["program_id"], row["group_id"]
        if pid not in programs:
            programs[pid] = ProgramStatistics(
                id=pid, name=row["program_name"], code=row["program_code"]
            )
        if gid not in groups:
            groups[gid] = GroupStatistics(
                id=gid, name=row["group_number"], student_count=row["student_count"]
            )
            programs[pid].groups.append(groups[gid])
        groups[gid].checks.append(CheckStatistics.model_validate(row))

    return FacultyStatistics(
        period_id=period_id,
        faculty_id=faculty_id,
        faculty_name=faculty.faculty_name,
        programs=list(programs.values()),
    )
