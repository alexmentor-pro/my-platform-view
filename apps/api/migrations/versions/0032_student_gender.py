"""«ты сделала» / «ты сделал» in feedback: the teacher sets it in the student's card (28.12.2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("student_profiles") as batch:
        batch.add_column(sa.Column("gender", sa.String(1), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("student_profiles") as batch:
        batch.drop_column("gender")
