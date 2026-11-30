from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_db_session
from app.modules.dashboard.schemas import DashboardRead
from app.modules.dashboard.service import DashboardService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def get_service(session: Annotated[AsyncSession, Depends(get_db_session)]) -> DashboardService:
    return DashboardService(session)


@router.get("", response_model=DashboardRead)
async def dashboard(
    period_id: Annotated[int, Query(gt=0)],
    service: Annotated[DashboardService, Depends(get_service)],
) -> DashboardRead:
    return await service.get_dashboard(period_id)
