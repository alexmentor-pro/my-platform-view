"""A student's opening balance on the day balances start, 01.01.2027 (25.12.2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("student_payments") as batch:
        batch.add_column(sa.Column("opening", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("student_payments") as batch:
        batch.drop_column("opening")
