"""Who was in the live lesson of a class: classes held are marked by themselves (25.12.2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "class_presence",
        sa.Column(
            "slot_id", sa.Integer(), sa.ForeignKey("lesson_slots.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("online", sa.Integer(), nullable=False),
        sa.Column("together", sa.Integer(), nullable=False),
    )
    with op.batch_alter_table("lesson_slots") as batch:
        batch.add_column(sa.Column("auto_held", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("lesson_slots") as batch:
        batch.drop_column("auto_held")
    op.drop_table("class_presence")
