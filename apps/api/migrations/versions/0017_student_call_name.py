"""How the platform addresses a student: «Как обращаться» in the student card."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("student_profiles") as batch:
        batch.add_column(sa.Column("call_name", sa.String(60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("student_profiles") as batch:
        batch.drop_column("call_name")
