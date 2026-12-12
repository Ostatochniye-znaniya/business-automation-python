"""Create the local verification database. EF owns the shared schema."""

from alembic import op

from app.db.bootstrap import create_schema

revision = "ef_20261207"
down_revision = None


def upgrade():
    create_schema(op.get_bind())


def downgrade():
    raise RuntimeError("Для сброса стенда используйте новую пустую базу")
