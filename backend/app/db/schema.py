"""Read-only startup checks for databases provisioned by EF or local Compose."""

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.tables import EF_MIGRATIONS, metadata


async def verify_schema(connection: AsyncConnection) -> None:
    tables = set(await connection.run_sync(lambda sync: inspect(sync).get_table_names()))
    missing = set(metadata.tables) - tables
    if missing:
        raise RuntimeError(f"В базе отсутствуют таблицы: {', '.join(sorted(missing))}")
    await verify_migration(connection)


async def verify_migration(connection: AsyncConnection) -> None:
    migration = await connection.scalar(
        text("SELECT MigrationId FROM __EFMigrationsHistory WHERE MigrationId = :migration"),
        {"migration": EF_MIGRATIONS[-1]},
    )
    if migration is None:
        raise RuntimeError(f"Не применена миграция {EF_MIGRATIONS[-1]}")
