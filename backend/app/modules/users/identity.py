"""Session validation, current user and role checks."""

import hmac
from secrets import token_bytes
from time import time
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import cast, select
from sqlalchemy.dialects.mysql import BINARY
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.dependencies import get_db_session
from app.integrations.identity_provider import fetch_identity
from app.modules.departments.models import Faculty
from app.modules.users.mock_auth import (
    MockProfile,
    default_mock_profile,
    ensure_mock_profile,
    extract_mock_role_candidate,
    mock_auth_enabled,
    resolve_mock_profile,
)
from app.modules.users.models import Role, Status, User, UserRole

Session = Annotated[AsyncSession, Depends(get_db_session)]
COOKIE = "py_session"
MOCK_ROLE_COOKIE = "mock_role"
SESSION_SECONDS = 8 * 60 * 60
MOCK_COOKIE_SECONDS = 7 * 24 * 60 * 60
DEV_SECRET = token_bytes(32)
DEMO_PREFIX = "py-demo-"
ROLE_NAMES = {
    "admin": "Администратор",
    "lpr": "Лицо, принимающее решения (ЛПР)",
    "rod": "Руководитель факультета / института",
    "hod": "Заведующий кафедрой",
    "department_responsible": "Ответственный за подразделение",
    "teacher": "Преподаватель",
    "student": "Студент",
    "guest": "Гость",
}
ROLE_CODES = {name.casefold(): role for role, name in ROLE_NAMES.items()} | {
    "лпр": "lpr",
    "лицо, принимающее решения": "lpr",
    "декан": "rod",
    "руководитель факультета": "rod",
    "заведующий": "hod",
    "руководитель подразделения (заведующий кафедрой)": "hod",
    "ответственный": "department_responsible",
}
MANAGER_ROLES = {"admin", "lpr"}
ADMIN_ROLES = {"admin"}
DEAN_ROLES = {"rod"}


def role_code(role: str) -> str:
    value = role.casefold().strip().replace("ё", "е")
    return ROLE_CODES.get(value, value)


class CurrentUser(BaseModel):
    id: int
    external_id: str | None
    full_name: str
    email: str | None
    faculty_id: int | None
    faculty: str | None
    department_id: int | None
    status_id: int | None
    status: str | None
    role: str
    roleSlug: str
    roleSlugs: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)

    def has_role(self, allowed: set[str]) -> bool:
        return any(role_code(role) in allowed for role in self.roles)


def signature(message: str) -> str:
    configured = get_settings().SHARED_SESSION_SECRET
    key = configured.get_secret_value().encode() if configured else DEV_SECRET
    return hmac.digest(key, message.encode(), "sha256").hex()


def create_session(response: Response, user_id: int) -> None:
    message = f"{user_id}.{int(time()) + SESSION_SECONDS}"
    response.set_cookie(
        COOKIE,
        f"{message}.{signature(message)}",
        httponly=True,
        samesite="lax",
        secure=get_settings().APP_ENV == "production" and not get_settings().MOCK_AUTH_ENABLED,
        max_age=SESSION_SECONDS,
        path="/py",
    )


def set_mock_role_cookie(response: Response, role_slug: str) -> None:
    response.set_cookie(
        MOCK_ROLE_COOKIE,
        role_slug,
        httponly=False,
        samesite="lax",
        secure=False,
        max_age=MOCK_COOKIE_SECONDS,
        path="/",
    )


def session_user_id(cookie: str | None) -> int | None:
    if not cookie:
        return None
    try:
        user, expires, supplied = cookie.split(".")
        if not (user.isascii() and user.isdecimal() and expires.isascii() and expires.isdecimal()):
            return None
        if int(expires) < time() or not hmac.compare_digest(
            supplied, signature(f"{user}.{expires}")
        ):
            return None
        return int(user)
    except (ValueError, TypeError):
        return None


async def find_user(
    session: AsyncSession, *, user_id: int | None = None, external_id=None
) -> CurrentUser:
    if user_id is not None:
        match = User.id == user_id
    elif external_id is not None:
        match = cast(User.external_id, BINARY) == str(external_id).encode("utf-8")
    else:
        raise HTTPException(401, "Пользователь не найден")
    query = (
        select(
            User.id,
            User.external_id,
            User.name.label("full_name"),
            User.email,
            User.faculty_id,
            Faculty.faculty_name.label("faculty"),
            User.department_id,
            User.status_id,
            Status.status_name.label("status"),
            Role.role_name,
        )
        .select_from(User)
        .outerjoin(Status, Status.id == User.status_id)
        .outerjoin(Faculty, Faculty.id == User.faculty_id)
        .outerjoin(UserRole, UserRole.user_id == User.id)
        .outerjoin(Role, Role.id == UserRole.role_id)
        .where(match)
        .order_by(UserRole.id)
    )
    rows = (await session.execute(query)).mappings().all()
    if not rows or len({row["id"] for row in rows}) != 1:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    data = dict(rows[0])
    status = (data["status"] or "").casefold().strip()
    if status.strip() not in {"", "активен", "active", "ожидает подтверждения", "pending"}:
        raise HTTPException(status_code=403, detail="Доступ пользователя отключён")
    roles = list(dict.fromkeys(row["role_name"] for row in rows if row["role_name"])) or ["Гость"]
    if len(roles) > 1:
        roles.sort(key=lambda role: role_code(role) == "guest")
    if status in {"ожидает подтверждения", "pending"}:
        roles = ["Гость"]
    data.update(
        full_name=data["full_name"] or data["email"] or str(data["id"]),
        roles=roles,
        roleSlugs=list(dict.fromkeys(role_code(role) for role in roles)),
        role=roles[0],
        roleSlug=role_code(roles[0]),
    )
    return CurrentUser.model_validate(data)


async def resolve_mock_actor(session: AsyncSession, profile: MockProfile) -> CurrentUser:
    try:
        return await find_user(session, external_id=profile.external_id)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
    if session.in_transaction():
        await session.rollback()
    async with session.begin():
        uid = await ensure_mock_profile(session, profile)
    return await find_user(session, user_id=uid)


async def get_current_user(request: Request, session: Session) -> CurrentUser:
    if mock_auth_enabled():
        candidate = extract_mock_role_candidate(request)
        if candidate:
            profile = resolve_mock_profile(candidate) or default_mock_profile()
            actor = await resolve_mock_actor(session, profile)
        else:
            user_id = session_user_id(request.cookies.get(COOKIE))
            if user_id is not None:
                try:
                    actor = await find_user(session, user_id=user_id)
                except HTTPException as exc:
                    if exc.status_code != 401:
                        raise
                    actor = await resolve_mock_actor(session, default_mock_profile())
            else:
                actor = await resolve_mock_actor(session, default_mock_profile())
        await session.rollback()
        return actor

    authorization = request.headers.get("authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="Требуется Bearer-токен")
        identity = await fetch_identity(token)
        actor = await find_user(session, external_id=identity.id)
    else:
        user_id = session_user_id(request.cookies.get(COOKIE))
        if user_id is None:
            raise HTTPException(status_code=401, detail="Требуется вход в систему")
        actor = await find_user(session, user_id=user_id)
    await session.rollback()
    return actor


Actor = Annotated[CurrentUser, Depends(get_current_user)]


def require_role(actor: CurrentUser, roles: set[str]) -> None:
    if not actor.has_role(roles):
        raise HTTPException(status_code=403, detail="Недостаточно прав")
