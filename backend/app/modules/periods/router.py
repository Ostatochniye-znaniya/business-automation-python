from typing import Annotated

from fastapi import APIRouter, HTTPException, Path
from sqlalchemy import text

from app.db.queries import audit, closed, ensure_open, lock_plan
from app.modules.periods.schemas import ClosureReason, ClosureSummary, PeriodClosureCheck
from app.modules.users.dependencies import (
    MANAGER_ROLES,
    Actor,
    Session,
)

router = APIRouter(prefix="/semesters", tags=["semesters"])


class SemesterSummary(ClosureSummary):
    closed: bool


@router.get("/{semester_id}/closure-summary", response_model=SemesterSummary)
async def closure_summary(
    semester_id: Annotated[int, Path(gt=0)], session: Session, actor: Actor
) -> SemesterSummary:
    if not actor.has_role(MANAGER_ROLES):
        raise HTTPException(status_code=403, detail="Сводка доступна администратору и ЛПР")
    parameters = {"semester": semester_id}
    semester = await session.scalar(
        text("SELECT id FROM semesters WHERE id = :semester"), parameters
    )
    if semester is None:
        raise HTTPException(status_code=404, detail="Семестр не найден")
    required = await session.scalar(
        text("""
            SELECT requires_paper_reports FROM orders
            WHERE semester_id = :semester AND status = 'issued'
            ORDER BY id DESC LIMIT 1
        """),
        parameters,
    )
    paper_required = True if required is None else bool(required)
    result = await session.execute(
        text("""
            SELECT t.id, t.status, COALESCE(g.group_number, '') AS group_name,
                   COALESCE(d.name, '') AS discipline_name, r.status AS electronic_status,
                   r.done_in_paper_form AS paper_submitted
            FROM testing t
            LEFT JOIN study_groups g ON g.id = t.group_id
            LEFT JOIN disciplines d ON d.id = t.discipline_id
            LEFT JOIN reports r ON r.id = t.report_id
            WHERE t.semester_id = :semester
              AND COALESCE(LOWER(t.status), '') NOT IN ('cancelled', 'canceled')
            ORDER BY g.group_number, d.name, t.id
        """),
        parameters,
    )
    rows = result.mappings().all()
    pending = []
    for row in rows:
        reasons: list[ClosureReason] = []
        if (row["status"] or "").casefold() != "completed":
            reasons.append("RESULTS_INCOMPLETE")
        if row["electronic_status"] != "Signed":
            reasons.append("ELECTRONIC_NOT_APPROVED")
        if paper_required and not row["paper_submitted"]:
            reasons.append("PAPER_NOT_APPROVED")
        if reasons:
            pending.append(
                PeriodClosureCheck(
                    knowledge_test_id=row["id"],
                    group_name=row["group_name"],
                    discipline_name=row["discipline_name"],
                    reasons=reasons,
                )
            )
    return SemesterSummary(
        closed=await closed(session, semester_id),
        period_id=semester_id,
        paper_reports_required=paper_required,
        total_checks=len(rows),
        complete_checks=len(rows) - len(pending),
        results_pending=sum("RESULTS_INCOMPLETE" in check.reasons for check in pending),
        electronic_pending=sum("ELECTRONIC_NOT_APPROVED" in check.reasons for check in pending),
        paper_pending=sum("PAPER_NOT_APPROVED" in check.reasons for check in pending),
        pending_checks=pending,
    )


@router.post("/{semester_id}/close")
async def close(semester_id: Annotated[int, Path(gt=0)], session: Session, actor: Actor):
    if not actor.has_role(MANAGER_ROLES):
        raise HTTPException(403, "Недостаточно прав")
    async with session.begin():
        await lock_plan(session)
        await ensure_open(session, semester_id)
        summary = await closure_summary(semester_id, session, actor)
        if not summary.total_checks or summary.pending_checks:
            raise HTTPException(409, "Завершите все проверки перед закрытием семестра")
        await audit(session, actor, "semester.close", "semester", semester_id, following="Closed")
        return summary.model_copy(update={"closed": True})
