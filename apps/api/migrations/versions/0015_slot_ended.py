"""lesson_slots.ended_at: the teacher finished the class by hand; time never ends a class

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("lesson_slots") as batch:
        batch.add_column(sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
    # classes already finished with «Закончить урок» stay finished
    op.execute(
        "UPDATE lesson_slots SET ended_at = (SELECT a.ended_at FROM assignments a "
        "WHERE a.id = lesson_slots.assignment_id) "
        "WHERE assignment_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("lesson_slots") as batch:
        batch.drop_column("ended_at")
