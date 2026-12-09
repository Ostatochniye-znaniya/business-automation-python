"""The split schedule migration also supports databases upgraded by the old 0008."""

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_faculty_schedule_migration_creates_table_and_keeps_legacy_data():
    path = Path(__file__).parents[1] / "migrations/versions/0009_faculty_schedules.py"
    spec = importlib.util.spec_from_file_location("schedule_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert inspect(connection).has_table("faculty_schedules")
        connection.execute(text("INSERT INTO faculty_schedules VALUES (1, 1, 1, 'old.pdf', 'APPROVED', NULL)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert connection.execute(text("SELECT file_key FROM faculty_schedules")).scalar() == "old.pdf"
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        assert not inspect(connection).has_table("faculty_schedules")
