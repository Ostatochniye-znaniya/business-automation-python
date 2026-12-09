"""Faculty semester schedule submissions and dean review."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008b_merge_assignments_history"
branch_labels = None
depends_on = None


def upgrade():
    # Older deployments used a combined 0008 migration that already created
    # this table. Keep that data when moving to the split migration chain.
    if sa.inspect(op.get_bind()).has_table("faculty_schedules"):
        return
    op.create_table(
        "faculty_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("faculty_id", sa.Integer(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("period_id", sa.Integer(), sa.ForeignKey("testing_periods.id"), nullable=False),
        sa.Column("file_key", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.UniqueConstraint("faculty_id", "period_id", name="uq_faculty_schedule"),
    )


def downgrade():
    if sa.inspect(op.get_bind()).has_table("faculty_schedules"):
        op.drop_table("faculty_schedules")
