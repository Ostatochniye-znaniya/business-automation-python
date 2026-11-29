"""Generic paginated response and an async helper for SQLAlchemy queries."""

from typing import Generic, TypeVar

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Wrapper for every list endpoint: items, total count and the requested slice."""

    items: list[T]
    total: int
    offset: int
    limit: int


async def paginate(
    session: AsyncSession,
    query,
    offset: int = 0,
    limit: int = 100,
) -> PaginatedResponse:
    """Apply offset/limit to *query* and return a ``PaginatedResponse[Model]``.

    The total row count is fetched inside a subquery so that complex joins,
    column-only selects and simple queries all work correctly.
    """
    total = (
        await session.scalar(
            select(func.count()).select_from(query.order_by(None).subquery())
        )
    ) or 0
    items = list((await session.scalars(query.offset(offset).limit(limit))).all())
    return PaginatedResponse(items=items, total=total, offset=offset, limit=limit)
