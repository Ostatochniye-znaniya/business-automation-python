from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.queries import protect_report
from app.modules.reports.schedules import DEAN_ROLES, file_version
from app.modules.users.dependencies import (
    MANAGER_ROLES,
    Actor,
    CurrentUser,
    Session,
)

router = APIRouter(prefix="/reports", tags=["reports"])
ReportId = Annotated[int, Path(gt=0)]
ELECTRONIC = "report.review.electronic"
PAPER = "report.review.paper"


class ReportReview(BaseModel):
    kind: Literal["electronic", "paper"]
    approved: bool
    version: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    comment: str | None = Field(default=None, max_length=1000)


class ReportState(BaseModel):
    status: Literal["signed", "rejected"]
    statusLabel: str
    reviewComment: str | None
    reviewedAt: datetime | None
    doneInElectronicForm: bool
    doneInPaperForm: bool | None
    allDone: bool | None
    paperStatus: Literal["pending", "submitted", "not_required"]
    paperStatusLabel: str


class ReviewEvent(BaseModel):
    id: int
    action: str
    actor_name: str
    created_at: datetime
    new_state: str
    reason: str | None


async def available_report(
    session: AsyncSession, report_id: int, actor: CurrentUser, *, write=False
):
    report = (
        (
            await session.execute(
                text(
                    """
                SELECT r.id, r.discipline_id, r.teacher_id, r.file_path, r.status, r.reviewed_at,
                       r.review_comment, r.done_in_electronic_form, r.done_in_paper_form, r.all_done,
                       dep.faculty_id
                FROM reports r
                LEFT JOIN disciplines d ON d.id = r.discipline_id
                LEFT JOIN departments dep ON dep.id = d.department_id
                WHERE r.id = :id
                """
                    + (" FOR UPDATE OF r" if write else "")
                ),
                {"id": report_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    if actor.has_role(MANAGER_ROLES) or (
        actor.has_role(DEAN_ROLES)
        and actor.faculty_id is not None
        and actor.faculty_id == report["faculty_id"]
    ):
        return report
    if not write and actor.has_role({"teacher", "преподаватель"}):
        owns_report = report["teacher_id"] == actor.id or await session.scalar(
            text("""
                SELECT 1 FROM discipline_teacher
                WHERE discipline_id = :discipline AND responsible_teacher_id = :actor LIMIT 1
            """),
            {"discipline": report["discipline_id"], "actor": actor.id},
        )
        if owns_report:
            return report
    raise HTTPException(status_code=404, detail="Отчёт не найден")


@router.get("/{report_id}/history", response_model=list[ReviewEvent])
async def history(
    report_id: ReportId,
    session: Session,
    actor: Actor,
    before: Annotated[int | None, Query(gt=0)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[ReviewEvent]:
    await available_report(session, report_id, actor)
    result = await session.execute(
        text("""
            SELECT id, action, actor_name, created_at, new_state, reason
            FROM audit_logs
            WHERE entity_type = 'report' AND entity_id = :entity
              AND action IN (:electronic, :paper)
              AND (:before IS NULL OR id < :before)
            ORDER BY id DESC LIMIT :limit
        """),
        {
            "entity": str(report_id),
            "electronic": ELECTRONIC,
            "paper": PAPER,
            "before": before,
            "limit": limit,
        },
    )
    events = []
    for row in result.mappings():
        event = ReviewEvent.model_validate(row)
        event.created_at = event.created_at.replace(tzinfo=UTC)
        events.append(event)
    return events


@router.put("/{report_id}/review", response_model=ReportState)
async def review(
    report_id: ReportId, data: ReportReview, session: Session, actor: Actor
) -> ReportState:
    comment = (data.comment or "").strip() or None
    now = datetime.now(UTC)
    async with session.begin():
        await protect_report(session, report_id)
        report = await available_report(session, report_id, actor, write=True)
        if not report["file_path"]:
            raise HTTPException(status_code=409, detail="Электронный отчёт ещё не загружен")
        status = report["status"] or "Pending"
        paper = report["done_in_paper_form"]
        policy = await session.scalar(
            text("""SELECT o.requires_paper_reports FROM orders o
            JOIN testing t ON t.semester_id=o.semester_id WHERE t.report_id=:rid AND o.status='issued'
            ORDER BY o.id DESC LIMIT 1"""),
            {"rid": report_id},
        )
        required = policy is None or bool(policy)
        if not required and data.kind == "paper":
            raise HTTPException(409, "Бумажный отчёт не требуется")
        if data.kind == "electronic":
            if not data.approved and comment is None:
                raise HTTPException(status_code=422, detail="Укажите замечание к отчёту")
            if not data.version or not compare_digest(
                file_version(report["file_path"]), data.version.lower()
            ):
                raise HTTPException(
                    status_code=409, detail="Файл отчёта изменился. Обновите список"
                )
            if status != "Pending":
                raise HTTPException(status_code=409, detail="Отчёт уже рассмотрен")
            next_status = "Signed" if data.approved else "Rejected"
            all_done = data.approved and (not required or bool(paper))
            await session.execute(
                text("""
                    UPDATE reports
                    SET status = :status, review_comment = :comment, reviewed_at = :now,
                        reviewed_by_user_id = :actor, done_in_electronic_form = :signed,
                        all_done = :all_done
                    WHERE id = :id
                """),
                {
                    "status": next_status,
                    "comment": comment,
                    "now": now.replace(tzinfo=None),
                    "actor": actor.id,
                    "signed": data.approved,
                    "all_done": all_done,
                    "id": report_id,
                },
            )
            previous, following = status, next_status
            status, reviewed_at, electronic_comment = next_status, now, comment
        else:
            if status != "Signed":
                raise HTTPException(status_code=409, detail="Сначала примите электронный отчёт")
            previous = "Submitted" if paper else "Pending"
            following = "Submitted" if data.approved else "Pending"
            paper = data.approved
            reviewed_at, electronic_comment = report["reviewed_at"], report["review_comment"]
            all_done = report["done_in_electronic_form"] if paper else False
            if previous != following:
                await session.execute(
                    text("""
                        UPDATE reports SET done_in_paper_form = :paper, all_done = :all_done
                        WHERE id = :id
                    """),
                    {"paper": paper, "all_done": all_done, "id": report_id},
                )
        if previous != following:
            await session.execute(
                text("""
                    INSERT INTO audit_logs
                        (created_at, actor_user_id, actor_name, actor_role, action,
                         entity_type, entity_id, previous_state, new_state, reason)
                    VALUES (:now, :actor, :name, :role, :action,
                            'report', :entity, :previous, :next, :reason)
                """),
                {
                    "now": now.replace(tzinfo=None),
                    "actor": actor.id,
                    "name": actor.full_name or str(actor.id),
                    "role": actor.role or actor.roleSlug,
                    "action": ELECTRONIC if data.kind == "electronic" else PAPER,
                    "entity": str(report_id),
                    "previous": previous,
                    "next": following,
                    "reason": comment,
                },
            )
    signed = status == "Signed"
    track_paper = signed and required
    return ReportState(
        status="signed" if signed else "rejected",
        statusLabel="Принят" if signed else "На доработке",
        reviewComment=electronic_comment,
        reviewedAt=reviewed_at.replace(tzinfo=UTC) if reviewed_at else None,
        doneInElectronicForm=signed,
        doneInPaperForm=paper,
        allDone=all_done,
        paperStatus="submitted"
        if paper and track_paper
        else "pending"
        if track_paper
        else "not_required",
        paperStatusLabel="Сдан"
        if paper and track_paper
        else "Ожидает сдачи"
        if track_paper
        else "Не требуется",
    )
