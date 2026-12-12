from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import bindparam, text

from app.db.queries import audit, execute
from app.modules.users.dependencies import ADMIN_ROLES, Actor, Session, require_role

router = APIRouter(tags=["users"])


@router.get("/roles")
async def roles(session: Session, actor: Actor):
    rows = await session.execute(
        text("SELECT id, role_name AS roleName FROM roles ORDER BY role_name, id")
    )
    return [dict(row) for row in rows.mappings()]


class UserRolesSave(BaseModel):
    userId: int = Field(gt=0)
    reason: str | None = Field(default=None, max_length=1000)
    roleIds: list[int] = Field(max_length=32)


@router.post("/users/roles")
async def set_roles(data: UserRolesSave, session: Session, actor: Actor):
    async with session.begin():
        ids = await replace_roles(data, session, actor)
    return {"success": True, "userId": data.userId, "roleIds": ids}


async def replace_roles(data: UserRolesSave, session: Session, actor: Actor) -> list[int]:
    require_role(actor, ADMIN_ROLES)
    if data.userId == actor.id:
        raise HTTPException(status_code=409, detail="Изменять собственные роли нельзя")
    if (
        await session.scalar(
            text("SELECT id FROM users WHERE id=:id FOR UPDATE"),
            {"id": data.userId},
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    ids = sorted(set(data.roleIds))
    if ids:
        query = text("SELECT id FROM roles WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        )
        if set(await session.scalars(query, {"ids": ids})) != set(ids):
            raise HTTPException(status_code=422, detail="Некорректный список ролей")
    before = list(
        await session.scalars(
            text("SELECT role_id FROM user_role WHERE user_id=:id"), {"id": data.userId}
        )
    )
    await audit(
        session, actor, "user.roles", "user", data.userId, str(before), str(ids), data.reason
    )
    await execute(
        session,
        """INSERT INTO user_role_changes(user_id,previous_roles,new_roles,reason,changed_by_user_id,changed_by_name,changed_at)
        VALUES(:id,:old,:new,:reason,:uid,:name,UTC_TIMESTAMP(6))""",
        id=data.userId,
        old=str(before),
        new=str(ids),
        reason=data.reason,
        uid=actor.id,
        name=actor.full_name,
    )
    await session.execute(text("DELETE FROM user_role WHERE user_id = :id"), {"id": data.userId})
    if ids:
        await session.execute(
            text("INSERT INTO user_role (user_id, role_id) VALUES (:user, :role)"),
            [{"user": data.userId, "role": role_id} for role_id in ids],
        )
    if ids:
        await execute(
            session,
            """UPDATE employee_rigths_requests SET is_active=0,updated_at=UTC_TIMESTAMP(6)
            WHERE user_id=:uid AND category_name='python_access_request' AND is_active=1
            AND job_name IN (SELECT role_name FROM roles WHERE id IN (SELECT role_id FROM user_role WHERE user_id=:uid))""",
            uid=data.userId,
        )
    return ids


@router.get("/settings/public")
async def public_settings(session: Session):
    row = (
        (
            await session.execute(
                text("""
            SELECT support_email AS supportEmail, support_phone AS supportPhone,
                   welcome_text AS welcomeText, access_request_instructions AS accessRequestInstructions
            FROM system_settings WHERE id = 1
        """)
            )
        )
        .mappings()
        .first()
    )
    return (
        dict(row)
        if row is not None
        else {
            "supportEmail": None,
            "supportPhone": None,
            "welcomeText": "Добро пожаловать в систему проверки остаточных знаний.",
            "accessRequestInstructions": None,
        }
    )
