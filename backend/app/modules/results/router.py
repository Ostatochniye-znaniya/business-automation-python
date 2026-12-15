import json
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Request, Response
from sqlalchemy import delete, text, update

from app.core.config import get_settings
from app.modules.reports.models import Report, ReportAssessmentResult
from app.modules.results.assessment import assessment_type, grade_value
from app.modules.results.models import TestingStudentResult
from app.modules.results.roster import (
    is_editable,
    participation_statuses,
    resolve_roster,
    roster_version,
    selection,
    source_roster,
    stored_grades,
    verify_numbering,
)
from app.modules.results.schemas import StatementSave
from app.modules.results.service import InvalidStatementError, validate_statement
from app.modules.testing.models import Testing
from app.modules.users.identity import Actor, Session

router = APIRouter(tags=["results"])
TestingId = Annotated[int, Path(gt=0)]
SOURCE = "python_manual"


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
        from app.api.common import editable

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
            rows = validate_statement(data.rows, set(roster), kind)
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
            delete(TestingStudentResult).where(
                TestingStudentResult.testing_id == testing_id,
                TestingStudentResult.source_system == SOURCE,
            )
        )
        await session.execute(
            delete(ReportAssessmentResult).where(ReportAssessmentResult.report_id == report_id)
        )
        for row in rows:
            name = roster[row.student_id]
            if row.testing_result is not None:
                session.add(
                    TestingStudentResult(
                        testing_id=testing_id,
                        student_number=row.student_id,
                        student_name=name,
                        result_value=str(row.testing_result),
                        source_system=SOURCE,
                        retrieved_at=now,
                    )
                )
            if row.intermediate_result is not None:
                session.add(
                    ReportAssessmentResult(
                        report_id=report_id,
                        student_number=row.student_id,
                        student_name=name,
                        assessment_value=str(row.intermediate_result),
                    )
                )
        await session.flush()
        if update_assessment:
            await session.execute(
                update(Report)
                .where(Report.id == report_id)
                .values(assessment_type=kind.value.lower() if kind else None)
            )
        await session.execute(
            update(Testing)
            .where(Testing.id == testing_id)
            .values(status="Completed" if data.complete else "InProgress")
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
    from app.api.common import page

    return page(
        (await get_statement(knowledge_test_id, session, actor, request))["rows"], offset, limit
    )
