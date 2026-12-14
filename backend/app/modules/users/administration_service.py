from datetime import UTC, date, datetime, time

from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import UserRole
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.paginated import PaginatedResponse, paginate
from app.core.permissions import MANAGERS, audit, require_role
from app.modules.departments.models import Department
from app.modules.users.models import AccessRequest, AuditEvent, ImportLog, User
from app.modules.users.schemas import (
    AccessDecision,
    AccessRequestCreate,
    RoleChangeRead,
    UserCreate,
    UserRead,
)

ROLE_CHANGE_ACTION = "user.role_change"


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int
    action: str
    entity_id: int | None
    details: dict
    created_at: datetime


class ImportLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    records_processed: int
    errors: list


async def current_user(actor: UserRead):
    return actor


async def users(
    session: AsyncSession,
    actor: UserRead,
    offset: int = 0,
    limit: int = 100,
    *,
    search: str | None = None,
    role: UserRole | None = None,
    department_id: int | None = None,
    is_active: bool | None = None,
) -> PaginatedResponse:
    require_role(actor, MANAGERS)
    query = select(User)
    if search and (term := search.strip()):
        query = query.where(or_(User.full_name.ilike(f"%{term}%"), User.email.ilike(f"%{term}%")))
    if role is not None:
        query = query.where(User.role == role)
    if department_id is not None:
        query = query.where(User.department_id == department_id)
    if is_active is not None:
        query = query.where(User.is_active.is_(is_active))
    return await paginate(
        session,
        query.order_by(User.full_name, User.id),
        offset=offset,
        limit=limit,
    )


async def role_history(
    user_id: int, session: AsyncSession, actor: UserRead, offset: int, limit: int
) -> list[RoleChangeRead]:
    require_role(actor, MANAGERS)
    if await session.get(User, user_id) is None:
        raise NotFoundError("Сотрудник не найден")
    rows = await session.execute(
        select(AuditEvent, User.full_name)
        .join(User, User.id == AuditEvent.actor_id)
        .where(AuditEvent.action == ROLE_CHANGE_ACTION, AuditEvent.entity_id == user_id)
        .order_by(AuditEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [
        RoleChangeRead(
            id=event.id,
            actor_id=event.actor_id,
            actor_name=actor_name,
            previous_role=event.details["previous_role"],
            new_role=event.details["new_role"],
            created_at=event.created_at.replace(tzinfo=UTC),
        )
        for event, actor_name in rows
    ]


def _record_role_change(
    session: AsyncSession, actor: UserRead, user: User, previous_role: UserRole
):
    if previous_role != user.role:
        audit(
            session,
            actor,
            ROLE_CHANGE_ACTION,
            user.id,
            details={"previous_role": previous_role.value, "new_role": user.role.value},
        )


async def save_user(session: AsyncSession, actor: UserRead, data: UserCreate, user_id=None):
    require_role(actor, MANAGERS)
    if actor.role != UserRole.ADMIN and data.role == UserRole.ADMIN:
        raise ValidationError("Назначать администратора может только администратор")
    user = (
        await session.get(User, user_id, with_for_update=True, populate_existing=True)
        if user_id
        else User()
    )
    if user is None:
        raise NotFoundError("Сотрудник не найден")
    if user_id == actor.id and (not data.is_active or data.role != actor.role):
        raise ConflictError("Нельзя отключить собственный доступ")
    if user_id and user.role == UserRole.ADMIN and (actor.role != UserRole.ADMIN):
        raise ValidationError("Изменять администратора может только администратор")
    if data.department_id and await session.get(Department, data.department_id) is None:
        raise NotFoundError("Подразделение не найдено")
    if data.external_id and await session.scalar(
        select(User.id).where(User.external_id == data.external_id, User.id != (user_id or 0))
    ):
        raise ConflictError("Табельный номер уже используется")
    previous_role = user.role
    for key, value in data.model_dump().items():
        setattr(user, key, value)
    session.add(user)
    await session.flush()
    audit(session, actor, "user.save", user.id)
    if user_id:
        _record_role_change(session, actor, user, previous_role)
    await session.commit()
    return user


async def create_user(data: UserCreate, session: AsyncSession, actor: UserRead):
    return await save_user(session, actor, data)


async def update_user(user_id: int, data: UserCreate, session: AsyncSession, actor: UserRead):
    return await save_user(session, actor, data, user_id)


async def deactivate_user(user_id: int, session: AsyncSession, actor: UserRead):
    require_role(actor, MANAGERS)
    user = await session.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise NotFoundError("Сотрудник не найден")
    data = UserCreate.model_validate(UserRead.model_validate(user).model_dump(exclude={"id"}))
    data.is_active = False
    await save_user(session, actor, data, user_id)


async def request_access(data: AccessRequestCreate, session: AsyncSession, actor: UserRead):
    if data.requested_role == UserRole.GUEST:
        raise ValidationError("Выберите рабочую роль")
    if await session.scalar(
        select(AccessRequest.id).where(
            AccessRequest.user_id == actor.id, AccessRequest.status == "PENDING"
        )
    ):
        raise ConflictError("Запрос уже ожидает рассмотрения")
    request = AccessRequest(
        user_id=actor.id,
        requested_role=data.requested_role,
        reason=data.reason,
        requested_at=datetime.now(UTC).replace(tzinfo=None),
    )
    session.add(request)
    audit(session, actor, "access.request")
    await session.commit()
    return request


async def access_requests(
    session: AsyncSession, actor: UserRead, offset: int = 0, limit: int = 100
) -> PaginatedResponse:
    require_role(actor, MANAGERS)
    return await paginate(
        session,
        select(AccessRequest).order_by(AccessRequest.id.desc()),
        offset=offset,
        limit=limit,
    )


async def decide_access(
    request_id: int, data: AccessDecision, session: AsyncSession, actor: UserRead
):
    require_role(actor, MANAGERS)
    request = await session.get(AccessRequest, request_id, with_for_update=True)
    if request is None:
        raise NotFoundError("Запрос не найден")
    if request.status != "PENDING":
        raise ConflictError("Запрос уже рассмотрен")
    user = await session.get(User, request.user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise NotFoundError("Сотрудник не найден")
    if user.role == UserRole.ADMIN and actor.role != UserRole.ADMIN:
        raise ValidationError("Изменять администратора может только администратор")
    if data.approved and user.id == actor.id and request.requested_role != actor.role:
        raise ConflictError("Нельзя менять собственную роль через заявку")
    if data.approved:
        if request.requested_role == UserRole.ADMIN and actor.role != UserRole.ADMIN:
            raise ValidationError("Назначать администратора может только администратор")
        previous_role = user.role
        user.role = UserRole(request.requested_role)
        _record_role_change(session, actor, user, previous_role)
    request.status = "APPROVED" if data.approved else "REJECTED"
    request.processed_by_id = actor.id
    request.processed_at = datetime.now(UTC).replace(tzinfo=None)
    audit(session, actor, "access.decide", request.id)
    await session.commit()
    return request


async def audit_events(
    session: AsyncSession,
    actor: UserRead,
    offset: int = 0,
    limit: int = 100,
    action: str | None = None,
    actor_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> PaginatedResponse:
    require_role(actor, MANAGERS)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ValidationError("Начало диапазона не может быть позже окончания")

    query = select(AuditEvent)
    if action and action.strip():
        query = query.where(AuditEvent.action == action.strip())
    if actor_id is not None:
        query = query.where(AuditEvent.actor_id == actor_id)
    if date_from is not None:
        query = query.where(AuditEvent.created_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        query = query.where(AuditEvent.created_at <= datetime.combine(date_to, time.max))

    page = await paginate(
        session,
        query.order_by(AuditEvent.id.desc()),
        offset=offset,
        limit=limit,
    )
    return PaginatedResponse(
        items=[AuditEventRead.model_validate(e) for e in page.items],
        total=page.total,
        offset=page.offset,
        limit=page.limit,
    )


async def import_logs(session: AsyncSession, actor: UserRead) -> PaginatedResponse:
    require_role(actor, MANAGERS)
    page = await paginate(
        session,
        select(ImportLog).order_by(ImportLog.id.desc()),
        limit=100,
    )
    return PaginatedResponse(
        items=[ImportLogRead.model_validate(e) for e in page.items],
        total=page.total,
        offset=page.offset,
        limit=page.limit,
    )
