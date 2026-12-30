"""lessons.homework_id: a lesson's own homework; «Lesson N» → «Homework N» of the same unit

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-06 20:00:00
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Same rule as app/content/homework.py (kept here so the migration never changes with the app).
LESSON_RE = re.compile(r"^\s*lesson\s*0*(\d+)\s*$", re.I)
HOMEWORK_RE = re.compile(r"^\s*homework\s*0*(\d+)\s*$", re.I)


def upgrade() -> None:
    with op.batch_alter_table("lessons") as batch:
        batch.add_column(sa.Column("homework_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_lessons_homework_id", "lessons", ["homework_id"], ["id"], ondelete="SET NULL"
        )
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, unit_id, title FROM lessons")).all()
    lessons: dict[tuple[int, str], int] = {}
    homework: dict[tuple[int, str], int] = {}
    for lid, unit_id, title in rows:
        if m := LESSON_RE.match(title or ""):
            lessons.setdefault((unit_id, m.group(1)), lid)
        elif m := HOMEWORK_RE.match(title or ""):
            homework.setdefault((unit_id, m.group(1)), lid)
    for key, lid in lessons.items():
        if key in homework:
            conn.execute(
                sa.text("UPDATE lessons SET homework_id = :h WHERE id = :l"), {"h": homework[key], "l": lid}
            )


def downgrade() -> None:
    with op.batch_alter_table("lessons") as batch:
        batch.drop_constraint("fk_lessons_homework_id", type_="foreignkey")
        batch.drop_column("homework_id")
