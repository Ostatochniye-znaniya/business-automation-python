from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_db_session
from app.modules.results.schemas import (
    ResultSheetSave,
    StatementErrorResponse,
    StatementSave,
    TestResultCreate,
    TestResultRead,
)
from app.modules.results.service import InvalidStatementError, ResultService
from app.modules.users.dependencies import get_current_user
from app.modules.users.schemas import UserRead

router = APIRouter(prefix="/results", tags=["results"])


@router.put("/sheet", response_model=list[TestResultRead])
async def save_sheet(
    data: ResultSheetSave,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[UserRead, Depends(get_current_user)],
):
    return await ResultService(session).save_sheet(data, actor)


@router.put("", response_model=TestResultRead)
async def save_result(
    data: TestResultCreate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[UserRead, Depends(get_current_user)],
):
    return await ResultService(session).save_result(data, actor)


@router.put(
    "/statement/{test_id}",
    response_model=list[TestResultRead],
    responses={422: {"model": StatementErrorResponse}},
)
async def save_statement(
    test_id: Annotated[int, Path(gt=0)],
    data: StatementSave,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[UserRead, Depends(get_current_user)],
):
    try:
        return await ResultService(session).save_statement(test_id, data.rows, actor)
    except InvalidStatementError as exc:
        raise HTTPException(
            status_code=422,
            detail=[error.model_dump() for error in exc.errors],
        ) from exc


@router.post("/complete/{test_id}")
async def complete(
    test_id: int,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[UserRead, Depends(get_current_user)],
):
    return await ResultService(session).complete(test_id, actor)


def get_service(session: Annotated[AsyncSession, Depends(get_db_session)]) -> ResultService:
    return ResultService(session)


@router.get("", response_model=list[TestResultRead])
async def list_entities(
    service: Annotated[ResultService, Depends(get_service)],
    actor: Annotated[UserRead, Depends(get_current_user)],
    knowledge_test_id: Annotated[int, Query(gt=0)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[TestResultRead]:
    from app.modules.testing.workflow import TestingWorkflow

    await TestingWorkflow(service.session).get_test(knowledge_test_id, actor)
    return await service.get_by_test(knowledge_test_id, offset=offset, limit=limit)


@router.get("/{entity_id}", response_model=TestResultRead)
async def get_entity(
    entity_id: int,
    service: Annotated[ResultService, Depends(get_service)],
    actor: Annotated[UserRead, Depends(get_current_user)],
) -> TestResultRead:
    entity = await service.get_by_id(entity_id)
    from app.modules.testing.workflow import TestingWorkflow

    await TestingWorkflow(service.session).get_test(entity.knowledge_test_id, actor)
    return entity
