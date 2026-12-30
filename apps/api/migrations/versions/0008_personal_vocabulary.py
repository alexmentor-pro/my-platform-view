"""personal vocabulary: shared lexicon, word lists, students' dictionaries, practice rounds (stage 13)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05 16:52:12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "vocab_words",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("term", sa.String(length=200), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("pos", sa.String(length=40), nullable=False),
        sa.Column("ipa", sa.String(length=120), nullable=False),
        sa.Column("translation", sa.String(length=300), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("example", sa.Text(), nullable=False),
        sa.Column("forms", _json(), nullable=False),
        sa.Column("collocations", _json(), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_vocab_words_key"), "vocab_words", ["key"], unique=False)
    op.create_index(op.f("ix_vocab_words_state"), "vocab_words", ["state"], unique=False)

    op.create_table(
        "word_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("exam_code", sa.String(length=32), nullable=True),
        sa.Column("course_id", sa.Integer(), nullable=True),
        sa.Column("unit_id", sa.Integer(), nullable=True),
        sa.Column("in_library", sa.Boolean(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["exam_code"], ["exams.code"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_key"),
    )
    op.create_index(op.f("ix_word_lists_owner_id"), "word_lists", ["owner_id"], unique=False)

    op.create_table(
        "word_list_items",
        sa.Column("list_id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["list_id"], ["word_lists.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["word_id"], ["vocab_words.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("list_id", "word_id"),
    )

    op.create_table(
        "student_words",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_ref", _json(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("introduced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("correct_count", sa.Integer(), nullable=False),
        sa.Column("wrong_count", sa.Integer(), nullable=False),
        sa.Column("lapses", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["added_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["word_id"], ["vocab_words.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id", "word_id"),
    )
    op.create_index(op.f("ix_student_words_due_at"), "student_words", ["due_at"], unique=False)
    op.create_index(op.f("ix_student_words_status"), "student_words", ["status"], unique=False)
    op.create_index(op.f("ix_student_words_student_id"), "student_words", ["student_id"], unique=False)
    op.create_index(op.f("ix_student_words_word_id"), "student_words", ["word_id"], unique=False)

    op.create_table(
        "vocab_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("words", _json(), nullable=False),
        sa.Column("items", _json(), nullable=False),
        sa.Column("answers", _json(), nullable=False),
        sa.Column("results", _json(), nullable=False),
        sa.Column("score", sa.Double(), nullable=True),
        sa.Column("max_score", sa.Double(), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_vocab_sessions_created_at"), "vocab_sessions", ["created_at"], unique=False)
    op.create_index(op.f("ix_vocab_sessions_status"), "vocab_sessions", ["status"], unique=False)
    op.create_index(op.f("ix_vocab_sessions_student_id"), "vocab_sessions", ["student_id"], unique=False)


def downgrade() -> None:
    op.drop_table("vocab_sessions")
    op.drop_table("student_words")
    op.drop_table("word_list_items")
    op.drop_table("word_lists")
    op.drop_table("vocab_words")
