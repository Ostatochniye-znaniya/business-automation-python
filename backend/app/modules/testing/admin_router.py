from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import KnowledgeTestStatus
from app.core.paginated import PaginatedResponse
from app.db.dependencies import get_db_session
from app.modules.testing.admin_service import AdminCheckService
from app.modules.testing.schemas import (
    AdminCheckRead,
    AgreementFilter,
    ElectronicReportFilter,
)
from app.modules.users.dependencies import get_current_user
from app.modules.users.schemas import UserRead

router = APIRouter(prefix="/administration/checks", tags=["administration"])
Session = Annotated[AsyncSession, Depends(get_db_session)]
Actor = Annotated[UserRead, Depends(get_current_user)]


@router.get("")
async def list_checks(
    session: Session,
    actor: Actor,
    search: Annotated[str | None, Query(max_length=255)] = None,
    period_id: Annotated[int | None, Query(gt=0)] = None,
    faculty_id: Annotated[int | None, Query(gt=0)] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: KnowledgeTestStatus | None = None,
    agreement_status: AgreementFilter | None = None,
    electronic_status: Annotated[
        ElectronicReportFilter | None,
        Query(
            description="MISSING включает проверки без отправленного отчёта, в том числе черновики."
        ),
    ] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[AdminCheckRead]:
    return await AdminCheckService(session).list_checks(
        actor,
        search=search,
        period_id=period_id,
        faculty_id=faculty_id,
        department_id=department_id,
        date_from=date_from,
        date_to=date_to,
        status=status,
        agreement_status=agreement_status,
        electronic_status=electronic_status,
        offset=offset,
        limit=limit,
    )


@router.get("/{check_id}")
async def check_details(
    check_id: Annotated[int, Path(gt=0)], session: Session, actor: Actor
) -> AdminCheckRead:
    return await AdminCheckService(session).get_check(actor, check_id)
