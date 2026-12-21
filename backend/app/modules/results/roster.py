import json
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import AssessmentType
from app.core.time import moscow_today
from app.db.queries import one, rows
from app.modules.periods.service import calendar
from app.modules.results.assessment import assessment_type
from app.modules.users.identity import CHAIR_ROLES, CurrentUser, require_role


async def source_roster(
    session: AsyncSession, group_id: int | None, *, lock=False
) -> dict[int, str]:
    result = await session.execute(
        text(
            """
            SELECT u.name
            FROM students s LEFT JOIN users u ON u.id = s.user_id
            WHERE s.group_id = :group_id ORDER BY s.id
            """
            + (" FOR SHARE OF s, u" if lock else "")
        ),
        {"group_id": group_id},
    )
    names = result.scalars().all()
    if any(not name or not name.strip() for name in names):
        raise HTTPException(status_code=409, detail="В составе группы есть студенты без профиля")
    return {number: name.strip() for number, name in enumerate(names, 1)}


def roster_version(roster: dict[int, str]) -> str:
    return sha256(json.dumps(sorted(roster.items()), ensure_ascii=False).encode()).hexdigest()


async def selection(session: AsyncSession, testing_id: int, actor: CurrentUser, *, lock=False):
    if not actor.has_role({"teacher", "преподаватель"}):
        raise HTTPException(status_code=403, detail="Ведомость доступна преподавателю")
    result = await session.execute(
        text(
            """
            SELECT t.group_id, t.semester_id, t.discipline_id, t.report_id, t.status,
                   r.status AS report_status, r.file_path, r.assessment_type, a.status AS approval,
                   EXISTS (SELECT 1 FROM testing other
                           WHERE other.report_id = t.report_id AND other.id <> t.id) AS shared_report
            FROM testing t
            JOIN testing_teacher_approval a ON a.testing_id = t.id
            LEFT JOIN reports r ON r.id = t.report_id
            WHERE t.id = :id AND a.teacher_id = :actor
            """
            + (" FOR UPDATE OF t, r FOR SHARE OF a" if lock else "")
        ),
        {"id": testing_id, "actor": actor.id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Тестирование не найдено")
    return row


def is_editable(testing) -> bool:
    return (
        testing["approval"] == "approved"
        and (testing["status"] or "").casefold() not in {"cancelled", "canceled"}
        and testing["report_id"] is not None
        and not testing["shared_report"]
        and not (testing["file_path"] and testing["report_status"] in {None, "Pending", "Signed"})
    )


async def stored_grades(session: AsyncSession, testing_id: int, report_id: int | None):
    results = await session.execute(
        text("""
            SELECT student_number, student_name, result_value, source_system
            FROM testing_student_results WHERE testing_id = :id
        """),
        {"id": testing_id},
    )
    assessments = await session.execute(
        text("""
            SELECT student_number, student_name, assessment_value
            FROM report_assessment_results WHERE report_id = :id
        """),
        {"id": report_id},
    )
    return (
        {row["student_number"]: row for row in results.mappings()},
        {row["student_number"]: row for row in assessments.mappings()},
    )


def verify_numbering(roster, results, assessments) -> None:
    def comparable(name: str) -> str:
        return " ".join(name.casefold().split())

    for records in (results, assessments):
        for number, row in records.items():
            if comparable(roster.get(number, "")) != comparable(row["student_name"]):
                raise HTTPException(
                    status_code=409,
                    detail="Нумерация сохранённых оценок отличается от списка группы",
                )


async def participation_statuses(session, testing_id):
    revision = await session.scalar(
        text("""
            SELECT new_state FROM audit_logs
            WHERE action = 'testing.statement.save' AND entity_type = 'testing' AND entity_id = :id
            ORDER BY id DESC LIMIT 1
        """),
        {"id": str(testing_id)},
    )
    participation = {}
    if revision:
        snapshots = await session.scalars(
            text("""
                SELECT new_state FROM audit_logs
                WHERE action = 'testing.statement.participation'
                  AND entity_type = 'testing_statement' AND entity_id = :id
            """),
            {"id": f"{testing_id}:{revision}"},
        )
        for snapshot in snapshots:
            student = json.loads(snapshot)
            participation[student["student_number"]] = student["status"]
    return participation


async def resolve_roster(db, group_id, request, actor):
    from app.integrations.student_directory import fetch_roster

    local = await source_roster(db, group_id)
    if local or not get_settings().SHARED_STUDENT_DIRECTORY_URL:
        return local
    group = await one(db, "SELECT group_number FROM study_groups WHERE id=:i", i=group_id)
    return await fetch_roster(request, actor.id, group["group_number"])


async def verify_locked_roster(db, group_id, roster):
    local = await source_roster(db, group_id, lock=True)
    if local != roster and (local or not get_settings().SHARED_STUDENT_DIRECTORY_URL):
        raise HTTPException(409, "Список группы изменился")


def import_department(actor: CurrentUser) -> int:
    require_role(actor, CHAIR_ROLES)
    if not actor.department_id:
        raise HTTPException(403, "Для импорта оценок администратор должен назначить вам кафедру")
    return actor.department_id


# The group's study program determines chair ownership, including for a visiting discipline.
IMPORT_TARGETS = """
    SELECT t.id, t.group_id, t.semester_id, t.discipline_id, t.report_id,
           g.group_number, d.name AS discipline, r.status AS report_status,
           r.assessment_type, r.file_path,
           EXISTS (SELECT 1 FROM testing other
                   WHERE other.report_id=t.report_id AND other.id<>t.id) AS shared_report
    FROM testing t
    JOIN study_groups g ON g.id=t.group_id
    JOIN study_programs p ON p.id=g.study_program_id
    JOIN disciplines d ON d.id=t.discipline_id
    LEFT JOIN reports r ON r.id=t.report_id
    WHERE p.department_id=:department AND COALESCE(t.status, '') NOT IN ('Cancelled','Canceled')
"""


def import_block_reason(target) -> str | None:
    if not target["report_id"]:
        return "Преподаватель ещё не создал карточку отчёта"
    if target["shared_report"]:
        return "Общий отчёт нескольких проверок"
    if target["report_status"] not in (None, "Draft", "Rejected", "Returned") or (
        target["report_status"] is None and target["file_path"]
    ):
        return "Отчёт отправлен на проверку или принят"
    if assessment_type(target["assessment_type"]) == AssessmentType.CREDIT:
        return "Зачёт без оценки"
    return None


async def import_options(db, department: int):
    today = moscow_today()
    periods = {
        sid: period["name"]
        for sid, period in (await calendar(db)).items()
        if period["status"] == "OPEN" and period["start_date"] <= today <= period["end_date"]
    }
    if not periods:
        return []
    targets = await rows(
        db,
        IMPORT_TARGETS + " ORDER BY t.semester_id DESC, g.group_number, d.name, t.id",
        department=department,
    )
    return [
        dict(
            id=t["id"],
            period=periods[t["semester_id"]],
            group=t["group_number"],
            discipline=t["discipline"],
            unavailable=import_block_reason(t),
        )
        for t in targets
        if t["semester_id"] in periods
    ]


async def import_target(db, testing_id, department, *, lock=False):
    target = await one(
        db,
        IMPORT_TARGETS
        + " AND t.id=:tid"
        + (" FOR UPDATE OF t, r FOR SHARE OF g, p, d" if lock else ""),
        tid=testing_id,
        department=department,
    )
    if reason := import_block_reason(target):
        raise HTTPException(409, reason)
    return target
