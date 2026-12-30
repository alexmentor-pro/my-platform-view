"""Several lessons in one class: extra lessons of a scheduled class and of its live lesson."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    with op.batch_alter_table("lesson_slots") as batch:
        batch.add_column(sa.Column("extra_lesson_ids", json_type, nullable=True))
    with op.batch_alter_table("assignments") as batch:
        batch.add_column(sa.Column("extra_lesson_ids", json_type, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("assignments") as batch:
        batch.drop_column("extra_lesson_ids")
    with op.batch_alter_table("lesson_slots") as batch:
        batch.drop_column("extra_lesson_ids")
