"""bot_rows: copies of the bots' data sent by bot-bridge (stage 11)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05 22:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bot_rows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tbl", sa.String(length=40), nullable=False),
        sa.Column("row_id", sa.BigInteger(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "data",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.UniqueConstraint("tbl", "row_id"),
    )
    op.create_index("ix_bot_rows_telegram_id", "bot_rows", ["telegram_id"])


def downgrade() -> None:
    op.drop_index("ix_bot_rows_telegram_id", table_name="bot_rows")
    op.drop_table("bot_rows")
