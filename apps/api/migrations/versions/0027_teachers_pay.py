"""Hired teachers, class outcomes, rates, payouts, payments, mistakes practice, parent reports
and reminders through the bots (25.12.2026)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _fk(name: str, to: str, ondelete: str, nullable: bool = True, **kw) -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(to, ondelete=ondelete), nullable=nullable, **kw)


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("can_author", sa.Boolean(), nullable=False, server_default=sa.false()))
    # teachers who already have courses of their own keep the right to make them
    op.execute(
        "UPDATE users SET can_author = true WHERE role = 'teacher' "
        "AND id IN (SELECT owner_id FROM courses WHERE owner_id IS NOT NULL)"
    )
    for table, ref in (("course_grants", "course"), ("material_grants", "material")):
        op.create_table(
            table,
            _fk("teacher_id", "users.id", "CASCADE", nullable=False, primary_key=True),
            _fk(f"{ref}_id", f"{ref}s.id", "CASCADE", nullable=False, primary_key=True),
        )
    op.create_table(
        "rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("teacher_id", "users.id", "CASCADE", nullable=False),
        _fk("student_id", "users.id", "CASCADE"),
        _fk("group_id", "groups.id", "CASCADE"),
        sa.Column("student_rate", sa.Integer(), nullable=False),
        sa.Column("teacher_rate", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("teacher_id", "student_id", "group_id", "valid_from"),
    )
    op.create_table(
        "payouts",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("teacher_id", "users.id", "CASCADE", nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("lessons", sa.Integer(), nullable=False),
        sa.Column("until", sa.Date(), nullable=False),
        sa.Column("usd_rate", sa.Double(), nullable=True),
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_table(
        "student_payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("student_id", "users.id", "CASCADE", nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_table(
        "parent_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("student_id", "users.id", "CASCADE", nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("data", json_type, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("sent_at", TS, nullable=True),
        sa.UniqueConstraint("student_id", "month"),
    )
    for table, column in (
        ("rates", "teacher_id"),
        ("rates", "student_id"),
        ("rates", "group_id"),
        ("payouts", "teacher_id"),
        ("student_payments", "student_id"),
        ("parent_reports", "student_id"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])
    with op.batch_alter_table("assignments") as batch:
        batch.add_column(sa.Column("practice", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("lesson_slots") as batch:
        batch.add_column(sa.Column("outcome", sa.String(16), nullable=True))
        batch.add_column(sa.Column("attendees", json_type, nullable=True))
        batch.add_column(sa.Column("payout_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_lesson_slots_payout_id", "payouts", ["payout_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_lesson_slots_payout_id", ["payout_id"])
    with op.batch_alter_table("bot_messages") as batch:
        batch.add_column(sa.Column("data", json_type, nullable=True))
        batch.add_column(sa.Column("ref", sa.String(80), nullable=True))
        batch.add_column(sa.Column("not_before", TS, nullable=True))
        batch.create_index("ix_bot_messages_ref", ["ref"])


def downgrade() -> None:
    with op.batch_alter_table("bot_messages") as batch:
        batch.drop_index("ix_bot_messages_ref")
        for c in ("not_before", "ref", "data"):
            batch.drop_column(c)
    with op.batch_alter_table("lesson_slots") as batch:
        batch.drop_index("ix_lesson_slots_payout_id")
        batch.drop_constraint("fk_lesson_slots_payout_id", type_="foreignkey")
        for c in ("payout_id", "attendees", "outcome"):
            batch.drop_column(c)
    with op.batch_alter_table("assignments") as batch:
        batch.drop_column("practice")
    for table in (
        "parent_reports", "student_payments", "payouts", "rates", "material_grants", "course_grants",
    ):
        op.drop_table(table)
    with op.batch_alter_table("users") as batch:
        batch.drop_column("can_author")
