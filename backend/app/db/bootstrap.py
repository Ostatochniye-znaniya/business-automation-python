"""Initialize a local EF snapshot and apply additive Python migrations."""

import asyncio

from sqlalchemy import inspect
from sqlalchemy.engine import Connection, make_url

from app.core.config import get_settings
from app.db.tables import EF_MIGRATIONS, metadata


def create_schema(connection: Connection) -> None:
    if inspect(connection).get_table_names():
        raise RuntimeError("Для инициализации стенда нужна пустая база")
    metadata.create_all(connection)
    connection.execute(
        metadata.tables["__EFMigrationsHistory"].insert(),
        [{"MigrationId": name, "ProductVersion": "8.0.2"} for name in EF_MIGRATIONS],
    )
    connection.execute(metadata.tables["testing_planning_state"].insert().values(id=1, version=0))
    connection.execute(
        metadata.tables["order_number_sequence"].insert().values(id=1, last_number=0)
    )


async def main():
    from app.db.schema import verify_migration, verify_schema
    from app.db.session import engine

    settings = get_settings()
    url = make_url(settings.DATABASE_URL)
    verification = (
        settings.APP_ENV == "test"
        and url.host in {"localhost", "127.0.0.1"}
        and url.database == "knowledge_verification"
    )
    if not verification and (settings.APP_ENV not in {"development", "test"} or url.host != "db"):
        raise RuntimeError("Инициализация разрешена только для локального сервиса db")
    try:
        async with engine.begin() as connection:
            if not await connection.run_sync(lambda conn: inspect(conn).get_table_names()):
                await connection.run_sync(create_schema)
            else:
                await verify_migration(connection)
                await connection.run_sync(
                    metadata.tables["group_course_overrides"].create, checkfirst=True
                )
            await verify_schema(connection)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
