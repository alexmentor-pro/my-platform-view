"""The teacher edits a student's answer on a live lesson and marks words in it (30.12.2026)."""

import sqlalchemy as sa
from alembic import op

from app.models import JSONType

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("answers") as batch:
        batch.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("notes", JSONType, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("answers") as batch:
        batch.drop_column("notes")
        batch.drop_column("rev")
