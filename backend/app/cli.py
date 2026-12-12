"""Server-side bootstrap command; does not expose an unauthenticated API."""

import argparse
import asyncio

from app.db.queries import execute, lock_plan, rows
from app.db.session import engine, session_factory
from app.modules.users.dependencies import ROLE_NAMES


async def bootstrap(external_id: str, full_name: str) -> None:
    try:
        async with session_factory.begin() as db:
            await lock_plan(db)
            if await rows(db, "SELECT id FROM users WHERE external_id=:id", id=external_id):
                raise ValueError("Сотрудник с таким внешним идентификатором уже существует")
            role = ROLE_NAMES["admin"]
            found = await rows(db, "SELECT id FROM roles WHERE role_name=:role", role=role)
            role_id = (
                found[0]["id"]
                if found
                else (
                    await execute(db, "INSERT INTO roles(role_name) VALUES(:role)", role=role)
                ).lastrowid
            )
            user_id = (
                await execute(
                    db,
                    "INSERT INTO users(external_id, name) VALUES(:id, :name)",
                    id=external_id,
                    name=full_name,
                )
            ).lastrowid
            await execute(
                db,
                "INSERT INTO user_role(user_id, role_id) VALUES(:uid, :role)",
                uid=user_id,
                role=role_id,
            )
        print(f"Создан администратор: id={user_id}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Создать первого администратора на сервере")
    parser.add_argument("--external-id", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    asyncio.run(bootstrap(args.external_id, args.name))
