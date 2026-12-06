from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.paginated import PaginatedResponse
from app.db.dependencies import get_db_session
from app.modules.reports.files import (
    ALLOWED_CONTENT_TYPES,
    existing_file,
    sanitize_filename,
)
from app.modules.reports.schedules import FacultyScheduleService
from app.modules.reports.schemas import (
    FacultyScheduleRead,
    FacultyScheduleReview,
    ReportDecisionRead,
    ReportMetadata,
    ReportRead,
    ReviewSave,
)
from app.modules.reports.service import ReportService
from app.modules.testing.workflow import TestingWorkflow
from app.modules.users.dependencies import get_current_user
from app.modules.users.schemas import UserRead


class ReportUploadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def check_length(request: Request):
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    size = int(content_length)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=400, detail="Invalid Content-Length"
                    ) from exc
                if size < 0:
                    raise HTTPException(status_code=400, detail="Invalid Content-Length")
                max_bytes = get_settings().MAX_REPORT_BYTES
                if size > max_bytes:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Файл превышает допустимый размер ({max_bytes} байт)",
                    )
            return await handle(request)

        return check_length


router = APIRouter(prefix="/report-workflow", tags=["report workflow"])
upload_router = APIRouter(route_class=ReportUploadRoute)
Session = Annotated[AsyncSession, Depends(get_db_session)]
Actor = Annotated[UserRead, Depends(get_current_user)]


@router.put("/{report_id}/metadata", response_model=ReportRead)
async def save_metadata(report_id: int, data: ReportMetadata, session: Session, actor: Actor):
    return await ReportService(session).metadata(report_id, data, actor)


@router.delete("/{report_id}", status_code=204)
async def delete_report(report_id: int, session: Session, actor: Actor):
    await ReportService(session).delete(report_id, actor)


@router.get("", response_model=PaginatedResponse[ReportRead])
async def review_queue(
    session: Session,
    actor: Actor,
    period_id: int | None = None,
    faculty_id: int | None = None,
    group_id: int | None = None,
    discipline_id: int | None = None,
    offset: int = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
):
    return await ReportService(session).list_for_review(
        actor, period_id, faculty_id, group_id, discipline_id, max(0, offset), limit
    )


@router.post("/testing/{test_id}", response_model=ReportRead, status_code=201)
async def create_report(test_id: int, session: Session, actor: Actor):
    return await ReportService(session).create(test_id, actor)


@upload_router.post("/{report_id}/file", response_model=ReportRead)
async def upload(
    report_id: int,
    file: UploadFile,
    session: Session,
    actor: Actor,
):
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Неподдерживаемый тип файла: {file.content_type}. "
            f"Допустимы только PDF и DOCX.",
        )

    safe_filename = sanitize_filename(file.filename or "document.pdf")

    content = await file.read(get_settings().MAX_REPORT_BYTES + 1)

    return await ReportService(session).upload_electronic(
        report_id, safe_filename, content, actor
    )


@router.get("/{report_id}/file")
async def download(report_id: int, session: Session, actor: Actor):
    report = await ReportService(session).get_by_id(report_id)
    await TestingWorkflow(session).get_test(report.knowledge_test_id, actor)
    path = existing_file(report.electronic_file_key)
    return FileResponse(
        path,
        filename=f"report-{report_id}{path.suffix}",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/{report_id}/withdraw", response_model=ReportRead)
async def withdraw(report_id: int, session: Session, actor: Actor):
    return await ReportService(session).withdraw(report_id, actor)


@router.get("/{report_id}/history", response_model=list[ReportDecisionRead])
async def history(
    report_id: int,
    session: Session,
    actor: Actor,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
):
    return await ReportService(session).history(report_id, actor, offset, limit)


@router.put("/{report_id}/review/{version}", response_model=ReportRead)
async def review(
    report_id: int,
    version: Literal["electronic", "paper"],
    data: ReviewSave,
    session: Session,
    actor: Actor,
):
    return await ReportService(session).review(
        report_id, version, data.approved, data.comment, actor
    )


@upload_router.post("/schedules/{faculty_id}/{period_id}/file", response_model=FacultyScheduleRead)
async def upload_schedule(
    faculty_id: int, period_id: int, file: UploadFile, session: Session, actor: Actor
):
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=422, detail="График необходимо загрузить в формате PDF")
    content = await file.read(get_settings().MAX_REPORT_BYTES + 1)
    return await FacultyScheduleService(session).upload(
        faculty_id, period_id, file.filename or "", content, actor
    )


@router.get("/schedules/{faculty_id}/{period_id}", response_model=FacultyScheduleRead)
async def current_schedule(faculty_id: int, period_id: int, session: Session, actor: Actor):
    return await FacultyScheduleService(session).get(faculty_id, period_id, actor)


@router.get("/schedules/{faculty_id}/{period_id}/file")
async def download_schedule(
    faculty_id: int,
    period_id: int,
    session: Session,
    actor: Actor,
    version: Annotated[str | None, Query(pattern=r"^[a-f0-9]{64}$")] = None,
):
    schedule = await FacultyScheduleService(session).get(
        faculty_id, period_id, actor, version=version
    )
    return FileResponse(
        existing_file(schedule.file_key),
        filename=f"schedule-{faculty_id}-{period_id}.pdf",
        media_type="application/pdf",
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.put("/schedules/{faculty_id}/{period_id}/review", response_model=FacultyScheduleRead)
async def review_schedule(
    faculty_id: int, period_id: int, data: FacultyScheduleReview, session: Session, actor: Actor
):
    return await FacultyScheduleService(session).review(faculty_id, period_id, data, actor)


router.include_router(upload_router)
