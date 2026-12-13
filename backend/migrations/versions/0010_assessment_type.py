"""Store the assessment form for legacy Python statements."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("knowledge_tests", sa.Column("assessment_type", sa.String(16), nullable=True))


def downgrade():
    op.drop_column("knowledge_tests", "assessment_type")
