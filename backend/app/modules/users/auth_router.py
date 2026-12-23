"""Sign-in, profile synchronization and session endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ForbiddenError
from app.core.rate_limiter import login_limiter
from app.db.queries import execute, rows
from app.integrations.identity_provider import IdentityProfile, fetch_identity
from app.integrations.student_directory import COOKIE as DIRECTORY_COOKIE
from app.integrations.student_directory import bind_directory_token
from app.modules.departments.units import department_key
from app.modules.users.identity import (
    COOKIE,
    DEMO_PREFIX,
    MOCK_ROLE_COOKIE,
    Actor,
    CurrentUser,
    Session,
    create_session,
    find_user,
    resolve_mock_actor,
    set_mock_role_cookie,
)
from app.modules.users.mock_auth import (
    MOCK_EXTERNAL_IDS,
    MOCK_PROFILES,
    ensure_mock_users,
    mock_auth_enabled,
    resolve_mock_profile,
    resolve_request_mock_profile,
    serialize_mock_profile,
)
from app.modules.users.schemas import DevelopmentLogin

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


ROLES = {
    "admin": "ADMIN",
    "lpr": "LPR",
    "rod": "DEPARTMENT_HEAD",
    "department_responsible": "DEPARTMENT_RESPONSIBLE",
    "teacher": "TEACHER",
    "hod": "CHAIR_HEAD",
    "guest": "GUEST",
}


def public_user(actor):
    role = next((ROLES[r] for r in actor.roleSlugs if r in ROLES), "GUEST")
    return dict(
        id=actor.id,
        external_id=actor.external_id,
        full_name=actor.full_name,
        email=actor.email,
        role=role,
        department_id=actor.faculty_id
        if role in {"DEPARTMENT_HEAD", "DEPARTMENT_RESPONSIBLE"}
        else department_key(actor.department_id),
        is_active=True,
        position=None,
    )


@router.get("/auth/config")
async def config():
    settings = get_settings()
    return dict(base=settings.AUTH_BASE, service=settings.SERVICE_NAME)


@router.get("/auth/dev-users")
async def demo_roles(session: Session):
    if demo_enabled():
        people = await rows(
            session,
            "SELECT id,name,external_id FROM users WHERE external_id LIKE :prefix ORDER BY id",
            prefix=DEMO_PREFIX + "%",
        )
        return [
            dict(id=p["id"], full_name=p["name"], role=ROLES[code])
            for p in people
            if (code := p["external_id"][len(DEMO_PREFIX) :].split(":")[0]) in ROLES
        ]
    if mock_auth_enabled():
        people = await rows(
            session,
            "SELECT id,name,external_id FROM users WHERE external_id LIKE 'mock-%' ORDER BY id",
        )
        by_ext = {p["external_id"]: p for p in people if p["external_id"] in MOCK_EXTERNAL_IDS}
        if len(by_ext) < len(MOCK_PROFILES):
            if session.in_transaction():
                await session.rollback()
            async with session.begin():
                await ensure_mock_users(session)
            people = await rows(
                session,
                "SELECT id,name,external_id FROM users WHERE external_id LIKE 'mock-%' ORDER BY id",
            )
            by_ext = {
                p["external_id"]: p for p in people if p["external_id"] in MOCK_EXTERNAL_IDS
            }
        return [
            dict(
                id=by_ext[p.external_id]["id"],
                full_name=by_ext[p.external_id]["name"] or p.full_name,
                role=ROLES[p.role_slug],
            )
            for p in MOCK_PROFILES
            if p.role_slug in ROLES and p.external_id in by_ext
        ]
    return []


@router.post("/auth/dev-login", dependencies=[Depends(limit_login)])
async def demo_login(data: DevelopmentLogin, response: Response, session: Session):
    if demo_enabled():
        actor = await find_user(session, user_id=data.user_id)
        if actor.external_id not in {DEMO_PREFIX + code for code in ROLES}:
            raise HTTPException(403, "Только демонстрационные учётные записи")
        create_session(response, actor.id)
        return public_user(actor)
    if mock_auth_enabled():
        actor = await find_user(session, user_id=data.user_id)
        if actor.external_id not in MOCK_EXTERNAL_IDS:
            raise HTTPException(403, "Только тестовые учётные записи")
        create_session(response, actor.id)
        set_mock_role_cookie(response, actor.roleSlug)
        return public_user(actor)
    raise HTTPException(403, "Демонстрационный вход отключён")


class Callback(BaseModel):
    access: str = Field(min_length=1, max_length=16000)


class MockSwitchBody(BaseModel):
    role: str | None = Field(default=None, max_length=128)


async def sync_identity(session: AsyncSession, identity: IdentityProfile) -> CurrentUser:
    # Only the trusted profile endpoint supplies an email. Match its stable ID first,
    # and never rebind an account already assigned to a different identity.
    if not identity.email:
        return await find_user(session, external_id=identity.id)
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
async def login(data: Callback, request: Request, response: Response, session: Session):
    if mock_auth_enabled():
        profile = resolve_request_mock_profile(request)
        actor = await resolve_mock_actor(session, profile)
        create_session(response, actor.id)
        set_mock_role_cookie(response, actor.roleSlug)
        return {"user": public_user(actor)}
    if demo_enabled():
        raise HTTPException(403, "Автономный режим")
    identity = await fetch_identity(data.access)
    async with session.begin():
        actor = await sync_identity(session, identity)
        await execute(
            session, "UPDATE users SET last_login_at=UTC_TIMESTAMP(6) WHERE id=:uid", uid=actor.id
        )
    bind_directory_token(response, actor.id, data.access)
    create_session(response, actor.id)
    return {"user": public_user(actor)}


@router.get("/auth/me")
@router.get("/users/me")
async def me(actor: Actor):
    return public_user(actor)


@router.post("/auth/refresh")
async def refresh(actor: Actor, response: Response):
    create_session(response, actor.id)
    if mock_auth_enabled():
        set_mock_role_cookie(response, actor.roleSlug)
    return {"user": public_user(actor)}


@router.post("/auth/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/py")
    response.delete_cookie(DIRECTORY_COOKIE, path="/py")
    response.delete_cookie(MOCK_ROLE_COOKIE, path="/")


@router.get("/auth/mock/roles")
async def mock_roles():
    return [serialize_mock_profile(profile) for profile in MOCK_PROFILES]


@router.get("/auth/mock/status")
async def mock_status(request: Request):
    settings = get_settings()
    active = resolve_request_mock_profile(request).role_slug if mock_auth_enabled() else None
    return {
        "enabled": settings.MOCK_AUTH_ENABLED,
        "default_role": settings.MOCK_AUTH_DEFAULT_ROLE,
        "header_name": settings.MOCK_AUTH_HEADER_NAME,
        "current_active_role": active,
        "available_roles": [serialize_mock_profile(profile) for profile in MOCK_PROFILES],
    }


async def _switch_mock_role(role: str | None, response: Response, session: Session):
    if not mock_auth_enabled():
        raise HTTPException(400, "MOCK авторизация отключена в конфигурации .env")
    if not role or not role.strip():
        raise HTTPException(400, "Укажите роль для переключения, например ?role=teacher")
    profile = resolve_mock_profile(role)
    if profile is None:
        raise HTTPException(404, f"Роль '{role}' не найдена среди доступных MOCK ролей")
    actor = await resolve_mock_actor(session, profile)
    create_session(response, actor.id)
    set_mock_role_cookie(response, profile.role_slug)
    return {
        "success": True,
        "message": f"Успешно переключено на роль: {profile.role} ({profile.role_slug})",
        "active_role": profile.role_slug,
        "user": public_user(actor),
    }


@router.get("/auth/mock/switch")
async def mock_switch_get(response: Response, session: Session, role: str | None = None):
    return await _switch_mock_role(role, response, session)


@router.post("/auth/mock/switch")
async def mock_switch_post(
    response: Response,
    session: Session,
    role: str | None = None,
    body: MockSwitchBody | None = None,
):
    return await _switch_mock_role(role or (body.role if body else None), response, session)
