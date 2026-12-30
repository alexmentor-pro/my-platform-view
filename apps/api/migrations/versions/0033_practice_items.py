"""«Работа над ошибками» asks only the questions the student got wrong (30.12.2026)."""

import sqlalchemy as sa
from alembic import op

from app.models import JSONType

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("assignments") as batch:
        batch.add_column(sa.Column("block_items", JSONType, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("assignments") as batch:
        batch.drop_column("block_items")
