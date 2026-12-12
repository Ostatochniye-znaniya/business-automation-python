"""Session validation, current user and role checks."""

import hmac
from secrets import token_bytes
from time import time
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.dependencies import get_db_session
from app.integrations.identity_provider import fetch_identity

Session = Annotated[AsyncSession, Depends(get_db_session)]
COOKIE = "py_session"
SESSION_SECONDS = 8 * 60 * 60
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
        secure=get_settings().APP_ENV == "production",
        max_age=SESSION_SECONDS,
        path="/py",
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
    rows = (
        (
            await session.execute(
                text("""
                SELECT u.id, u.external_id, u.name AS full_name, u.email, u.faculty_id,
                       f.faculty_name AS faculty, u.department_id, u.status_id,
                       st.status_name AS status, r.role_name
                FROM users u
                LEFT JOIN statuses st ON st.id = u.status_id
                LEFT JOIN faculties f ON f.id = u.faculty_id
                LEFT JOIN user_role ur ON ur.user_id = u.id
                LEFT JOIN roles r ON r.id = ur.role_id
                WHERE (:user_id IS NOT NULL AND u.id = :user_id)
                   OR (:external_id IS NOT NULL AND CAST(u.external_id AS BINARY) = CAST(:external_id AS BINARY))
                ORDER BY ur.id
            """),
                {"user_id": user_id, "external_id": external_id},
            )
        )
        .mappings()
        .all()
    )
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


async def get_current_user(request: Request, session: Session) -> CurrentUser:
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
