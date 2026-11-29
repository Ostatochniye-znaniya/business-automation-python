"""Allow order drafts without an issue date."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "orders",
        "date",
        existing_type=sa.String(length=10),
        nullable=True,
    )


def downgrade() -> None:
    op.execute("UPDATE orders SET date = '' WHERE date IS NULL")
    op.alter_column(
        "orders",
        "date",
        existing_type=sa.String(length=10),
        nullable=False,
    )
