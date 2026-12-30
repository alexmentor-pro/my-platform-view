"""Store the type, group and private files of a library material."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    with op.batch_alter_table("materials") as batch:
        batch.add_column(sa.Column("kind", sa.String(20), server_default="link", nullable=False))
        batch.add_column(sa.Column("section", sa.String(20), server_default="resources", nullable=False))
        batch.add_column(sa.Column("topic", sa.String(200), nullable=True))
        batch.add_column(sa.Column("webinar_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("import_key", sa.String(100), nullable=True))
        batch.add_column(sa.Column("files", json_type, server_default="[]", nullable=False))
        batch.add_column(sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
        batch.create_unique_constraint("uq_materials_import_key", ["import_key"])


def downgrade() -> None:
    with op.batch_alter_table("materials") as batch:
        batch.drop_constraint("uq_materials_import_key", type_="unique")
        for column in ("revision", "files", "import_key", "webinar_date", "topic", "section", "kind"):
            batch.drop_column(column)
