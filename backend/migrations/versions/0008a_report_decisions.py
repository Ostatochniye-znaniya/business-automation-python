"""Store report review decisions separately from the current status."""

import sqlalchemy as sa
from alembic import op

revision = "0008_report_decisions"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "report_id",
            sa.Integer(),
            sa.ForeignKey("reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
    )
    op.create_index("ix_report_decisions_report_id", "report_decisions", ["report_id"])


def downgrade():
    op.drop_index("ix_report_decisions_report_id", table_name="report_decisions")
    op.drop_table("report_decisions")
