"""Sign-in, profile synchronization and session endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ForbiddenError
from app.core.rate_limiter import login_limiter
from app.db.queries import execute, lock_plan, rows
from app.integrations.identity_provider import IdentityProfile, fetch_identity
from app.integrations.student_directory import COOKIE as DIRECTORY_COOKIE
from app.integrations.student_directory import bind_directory_token
from app.modules.users.dependencies import (
    COOKIE,
    DEMO_PREFIX,
    ROLE_NAMES,
    Actor,
    CurrentUser,
    Session,
    create_session,
    find_user,
)

router = APIRouter(tags=["identity"])


def demo_enabled() -> bool:
    return get_settings().DEMO_DATA and get_settings().APP_ENV in {"development", "test"}


async def limit_login(request: Request):
    key = request.client.host if request.client else "unknown"
    await login_limiter.check(key)
    try:
        yield
    except (HTTPException, ForbiddenError):
        await login_limiter.record(key)
        raise
    else:
        await login_limiter.clear_key(key)


@router.get("/auth/dev-users")
async def demo_roles(session: Session):
    if not demo_enabled():
        return {"enabled": False, "available_roles": []}
    users = await session.execute(
        text("""
            SELECT id, name, external_id FROM users
            WHERE external_id LIKE :prefix ORDER BY id
        """),
        {"prefix": DEMO_PREFIX + "%"},
    )
    available = []
    for user in users.mappings():
        role = user["external_id"][len(DEMO_PREFIX) :]
        if role in ROLE_NAMES:
            available.append(
                {
                    "id": user["id"],
                    "name": user["name"],
                    "role": ROLE_NAMES[role],
                    "role_slug": role,
                }
            )
    return {"enabled": True, "available_roles": available}


@router.post("/auth/dev-login", dependencies=[Depends(limit_login)])
async def demo_login(role: str, response: Response, session: Session):
    if not demo_enabled() or role not in ROLE_NAMES:
        raise HTTPException(status_code=404, detail="Демо-пользователь недоступен")
    actor = await find_user(session, external_id=DEMO_PREFIX + role)
    await session.execute(
        text("UPDATE users SET last_login_at=UTC_TIMESTAMP(6) WHERE id=:uid"), {"uid": actor.id}
    )
    await session.commit()
    response.delete_cookie(DIRECTORY_COOKIE, path="/py")
    create_session(response, actor.id)
    return {"user": actor}


class Callback(BaseModel):
    access: str = Field(min_length=1, max_length=16000)


async def sync_identity(session: AsyncSession, identity: IdentityProfile) -> CurrentUser:
    # Only the trusted profile endpoint supplies an email. Match its stable ID first,
    # and never rebind an account already assigned to a different identity.
    if not identity.email:
        return await find_user(session, external_id=identity.id)
    await lock_plan(session)
    matches = await rows(
        session,
        """SELECT id,external_id,email FROM users
           WHERE CAST(external_id AS BINARY)=CAST(:sub AS BINARY) OR email=:email FOR UPDATE""",
        sub=identity.id,
        email=identity.email,
    )
    if len(matches) > 1:
        raise HTTPException(409, "Профиль SSO связан с несколькими учётными записями")
    if matches:
        account = matches[0]
        if account["external_id"] and account["external_id"] != identity.id:
            raise HTTPException(409, "Почта уже привязана к другой учётной записи")
        if not account["external_id"]:
            await execute(
                session,
                "UPDATE users SET external_id=:sub WHERE id=:uid",
                sub=identity.id,
                uid=account["id"],
            )
        return await find_user(session, user_id=account["id"])

    created = await execute(
        session,
        """INSERT INTO users(external_id,name,email) VALUES(:sub,:name,:email)""",
        sub=identity.id,
        name=identity.full_name or identity.email,
        email=identity.email,
    )
    return await find_user(session, user_id=created.lastrowid)


@router.post("/auth/callback", dependencies=[Depends(limit_login)])
async def login(data: Callback, response: Response, session: Session):
    identity = await fetch_identity(data.access)
    async with session.begin():
        actor = await sync_identity(session, identity)
        await execute(
            session, "UPDATE users SET last_login_at=UTC_TIMESTAMP(6) WHERE id=:uid", uid=actor.id
        )
    bind_directory_token(response, actor.id, data.access)
    create_session(response, actor.id)
    return {"user": actor}


@router.get("/users/me")
async def me(actor: Actor) -> CurrentUser:
    return actor


@router.post("/auth/refresh")
async def refresh(actor: Actor, response: Response):
    create_session(response, actor.id)
    return {"user": actor}


@router.post("/auth/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/py")
    response.delete_cookie(DIRECTORY_COOKIE, path="/py")
