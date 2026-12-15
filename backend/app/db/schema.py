"""Read-only startup checks for databases provisioned by EF or local Compose."""

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.tables import EF_MIGRATIONS, metadata


async def verify_schema(connection: AsyncConnection) -> None:
    def read_columns(sync):
        return inspect(sync).get_multi_columns(filter_names=list(metadata.tables))

    columns = {
        name: {c["name"] for c in fields}
        for (_, name), fields in (await connection.run_sync(read_columns)).items()
    }
    tables = set(columns)
    missing = set(metadata.tables) - tables
    if missing:
        raise RuntimeError(f"В базе отсутствуют таблицы: {', '.join(sorted(missing))}")
    missing_columns = [
        f"{name}.{key}"
        for name, table in metadata.tables.items()
        for key in table.columns.keys()
        if key not in columns[name]
    ]
    if missing_columns:
        raise RuntimeError(f"В базе отсутствуют колонки: {', '.join(missing_columns)}")
    await verify_migration(connection)


async def verify_migration(connection: AsyncConnection) -> None:
    migration = await connection.scalar(
        text("SELECT MigrationId FROM __EFMigrationsHistory WHERE MigrationId = :migration"),
        {"migration": EF_MIGRATIONS[-1]},
    )
    if migration is None:
        raise RuntimeError(f"Не применена миграция {EF_MIGRATIONS[-1]}")
