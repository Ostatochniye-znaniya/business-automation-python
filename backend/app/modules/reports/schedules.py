from datetime import UTC, datetime
from hashlib import sha256
from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.db.queries import ensure_open, lock_plan, one
from app.modules.reports.storage import read_document
from app.modules.users.dependencies import DEAN_ROLES, Actor, CurrentUser, Session

router = APIRouter(prefix="/schedules", tags=["schedules"])
DocumentId = Annotated[int, Path(gt=0)]


class ReviewSchedule(BaseModel):
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved: bool
    comment: str | None = Field(default=None, max_length=1000)


async def require_dean(actor: Actor) -> CurrentUser:
    if actor.faculty_id is None or not actor.has_role(DEAN_ROLES):
        raise HTTPException(status_code=403, detail="Рассмотрение доступно декану")
    return actor


Dean = Annotated[CurrentUser, Depends(require_dean)]


async def schedule_row(
    session: AsyncSession, document_id: int, faculty_id: int | None, *, lock=False
):
    query = """
        SELECT file_key, status FROM schedule_documents
        WHERE id = :id AND faculty_id = :faculty
    """
    result = await session.execute(
        text(query + (" FOR UPDATE" if lock else "")), {"id": document_id, "faculty": faculty_id}
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="График не найден")
    return row


def file_version(key: str) -> str:
    return sha256(key.encode()).hexdigest()


@router.get("/{document_id}/preview")
async def preview_schedule(document_id: DocumentId, session: Session, actor: Dean):
    current = await schedule_row(session, document_id, actor.faculty_id)
    content = await run_in_threadpool(read_document, current["file_key"])
    return Response(
        content,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Document-Version": file_version(current["file_key"]),
        },
    )


@router.put("/{document_id}/review")
async def review_schedule(
    document_id: DocumentId, data: ReviewSchedule, session: Session, actor: Dean
) -> Response:
    comment = None if data.approved else (data.comment or "").strip()
    if not data.approved and not comment:
        raise HTTPException(status_code=422, detail="Укажите замечание при отклонении графика")
    async with session.begin():
        await lock_plan(session)
        semester = await one(
            session,
            "SELECT semester_id FROM schedule_documents WHERE id=:id AND faculty_id=:f",
            id=document_id,
            f=actor.faculty_id,
        )
        await ensure_open(session, semester["semester_id"])
        row = await schedule_row(session, document_id, actor.faculty_id, lock=True)
        if not compare_digest(data.version, file_version(row["file_key"])):
            raise HTTPException(
                status_code=409, detail="График обновился. Откройте актуальную версию"
            )
        if row["status"] != "Pending":
            raise HTTPException(status_code=409, detail="График уже рассмотрен")
        await session.execute(
            text("""
                UPDATE schedule_documents
                SET status = :status, review_comment = :comment, reviewed_at = :now,
                    reviewed_by_user_id = :actor
                WHERE id = :id
            """),
            {
                "status": "Signed" if data.approved else "Rejected",
                "comment": comment,
                "now": datetime.now(UTC).replace(tzinfo=None),
                "actor": actor.id,
                "id": document_id,
            },
        )
    return Response(status_code=204)
