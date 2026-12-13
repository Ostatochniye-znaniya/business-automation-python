import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.ef.identity import Actor, CurrentUser, Session
from app.modules.results.assessment import assessment_type, grade_value
from app.modules.results.schemas import StatementSave
from app.modules.results.service import InvalidStatementError, ResultService

router = APIRouter(tags=["results"])
TestingId = Annotated[int, Path(gt=0)]
SOURCE = "python_manual"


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
    from app.core.config import get_settings
    from app.db.queries import one
    from app.integrations.student_directory import fetch_roster

    local = await source_roster(db, group_id)
    if local or not get_settings().SHARED_STUDENT_DIRECTORY_URL:
        return local
    group = await one(db, "SELECT group_number FROM study_groups WHERE id=:i", i=group_id)
    return await fetch_roster(request, actor.id, group["group_number"])


@router.get("/results/statement/{testing_id}")
async def get_statement(testing_id: TestingId, session: Session, actor: Actor, request: Request):
    testing = await selection(session, testing_id, actor)
    roster = await resolve_roster(session, testing["group_id"], request, actor)
    results, assessments = await stored_grades(session, testing_id, testing["report_id"])
    verify_numbering(roster, results, assessments)
    participation = await participation_statuses(session, testing_id)
    kind = assessment_type(testing["assessment_type"])

    def display_grade(value: str) -> str:
        normalized = grade_value(value, kind) if kind else None
        return str(normalized) if normalized is not None else value

    return {
        "roster_version": roster_version(roster),
        "assessment_type": kind,
        "editable": is_editable(testing)
        and all(row["source_system"] == SOURCE for row in results.values()),
        "rows": [
            {
                "student_id": number,
                "full_name": name,
                "participation_status": participation.get(number, "PASSED"),
                "intermediate_result": display_grade(assessments[number]["assessment_value"])
                if number in assessments
                else "",
                "testing_result": display_grade(results[number]["result_value"])
                if number in results
                else "",
            }
            for number, name in roster.items()
        ],
    }


@router.put("/results/statement/{testing_id}", status_code=204)
async def save_statement(
    testing_id: TestingId,
    data: StatementSave,
    request: Request,
    session: Session,
    actor: Actor,
) -> Response:
    testing = await selection(session, testing_id, actor)
    if not is_editable(testing):
        raise HTTPException(status_code=409, detail="Редактирование ведомости сейчас недоступно")
    roster = await resolve_roster(session, testing["group_id"], request, actor)
    await session.rollback()
    if not roster or (data.roster_version and data.roster_version != roster_version(roster)):
        raise HTTPException(
            status_code=409, detail="Список группы изменился. Откройте ведомость заново"
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    revision = uuid4().hex

    async with session.begin():
        from app.ef.common import editable

        await editable(session, testing["semester_id"])
        current = await selection(session, testing_id, actor, lock=True)
        if not is_editable(current) or any(
            current[key] != testing[key]
            for key in ("group_id", "semester_id", "discipline_id", "report_id")
        ):
            raise HTTPException(
                status_code=409, detail="Проверка изменилась. Откройте ведомость заново"
            )
        locked_roster = await source_roster(session, current["group_id"], lock=True)
        if locked_roster != roster and (
            locked_roster or not get_settings().SHARED_STUDENT_DIRECTORY_URL
        ):
            raise HTTPException(status_code=409, detail="Список группы изменился")
        report_id = current["report_id"]
        update_assessment = "assessment_type" in data.model_fields_set
        kind = (
            data.assessment_type
            if update_assessment
            else assessment_type(current["assessment_type"])
        )
        try:
            rows = ResultService.validate_statement(data.rows, set(roster), kind)
        except InvalidStatementError as exc:
            raise HTTPException(
                status_code=422, detail=[row.model_dump() for row in exc.errors]
            ) from exc
        results, assessments = await stored_grades(session, testing_id, report_id)
        verify_numbering(roster, results, assessments)
        if any(row["source_system"] != SOURCE for row in results.values()):
            raise HTTPException(
                status_code=409, detail="В проверке есть результаты внешнего источника"
            )

        await session.execute(
            text(
                "DELETE FROM testing_student_results WHERE testing_id = :id AND source_system = :source"
            ),
            {"id": testing_id, "source": SOURCE},
        )
        await session.execute(
            text("DELETE FROM report_assessment_results WHERE report_id = :id"),
            {"id": report_id},
        )
        scores = [
            {
                "test": testing_id,
                "student": row.student_id,
                "name": roster[row.student_id],
                "score": str(row.testing_result),
                "source": SOURCE,
                "now": now,
            }
            for row in rows
            if row.testing_result is not None
        ]
        if scores:
            await session.execute(
                text("""
                    INSERT INTO testing_student_results
                        (testing_id, student_number, student_name, result_value, source_system, retrieved_at)
                    VALUES (:test, :student, :name, :score, :source, :now)
                """),
                scores,
            )
        interim = [
            {
                "report": report_id,
                "student": row.student_id,
                "name": roster[row.student_id],
                "score": str(row.intermediate_result),
            }
            for row in rows
            if row.intermediate_result is not None
        ]
        if interim:
            await session.execute(
                text("""
                    INSERT INTO report_assessment_results
                        (report_id, student_number, student_name, assessment_value)
                    VALUES (:report, :student, :name, :score)
                """),
                interim,
            )
        if update_assessment:
            await session.execute(
                text("UPDATE reports SET assessment_type = :kind WHERE id = :id"),
                {"kind": kind.value.lower() if kind else None, "id": report_id},
            )
        await session.execute(
            text("UPDATE testing SET status = :status WHERE id = :id"),
            {"status": "Completed" if data.complete else "InProgress", "id": testing_id},
        )
        audit_context = {"now": now, "actor": actor.id, "name": actor.full_name or str(actor.id)}
        events = [
            {
                **audit_context,
                "type": "testing",
                "id": str(testing_id),
                "state": revision,
                "action": "testing.statement.save",
                "reason": "Completed" if data.complete else None,
            },
            *(
                {
                    **audit_context,
                    "type": "testing_statement",
                    "id": f"{testing_id}:{revision}",
                    "state": json.dumps(
                        {"student_number": row.student_id, "status": row.participation_status}
                    ),
                    "action": "testing.statement.participation",
                    "reason": None,
                }
                for row in rows
                if row.participation_status != "PASSED"
            ),
        ]
        await session.execute(
            text("""
                INSERT INTO audit_logs
                    (created_at, actor_user_id, actor_name, action, entity_type, entity_id, new_state, reason)
                VALUES (:now, :actor, :name, :action, :type, :id, :state, :reason)
            """),
            events,
        )

    return Response(status_code=204)


@router.get("/workflow/testing/{testing_id}/roster")
async def roster(request: Request, testing_id: TestingId, session: Session, actor: Actor):
    statement = await get_statement(testing_id, session, actor, request)
    return [
        dict(id=r["student_id"], full_name=r["full_name"], version=statement["roster_version"])
        for r in statement["rows"]
    ]


@router.get("/results")
async def grades(
    request: Request,
    knowledge_test_id: int,
    session: Session,
    actor: Actor,
    offset: int = 0,
    limit: int = 100,
):
    from app.ef.common import page

    return page(
        (await get_statement(knowledge_test_id, session, actor, request))["rows"], offset, limit
    )
