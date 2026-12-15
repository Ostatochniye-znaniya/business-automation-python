"""Server-side bootstrap command; does not expose an unauthenticated API."""

import argparse
import asyncio

from sqlalchemy import select

from app.db.session import engine, session_factory
from app.modules.users.identity import ROLE_NAMES
from app.modules.users.models import Role, Status, User, UserRole


async def bootstrap(external_id: str, full_name: str) -> None:
    try:
        async with session_factory.begin() as session:
            if await session.scalar(select(User.id).where(User.external_id == external_id)):
                raise ValueError("Сотрудник с таким внешним идентификатором уже существует")
            role = await session.scalar(select(Role).where(Role.role_name == ROLE_NAMES["admin"]))
            if role is None:
                role = Role(role_name=ROLE_NAMES["admin"])
                session.add(role)
            status = await session.scalar(select(Status).where(Status.status_name == "Активен"))
            if status is None:
                status = Status(status_name="Активен")
                session.add(status)
            await session.flush()
            user = User(external_id=external_id, name=full_name, status_id=status.id)
            session.add(user)
            await session.flush()
            uid = user.id
            session.add(UserRole(user_id=uid, role_id=role.id))
        print(f"Создан администратор: id={uid}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Создать первого администратора на сервере")
    parser.add_argument("--external-id", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    asyncio.run(bootstrap(args.external_id, args.name))
