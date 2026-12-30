"""legal documents edited on the site, every edition kept (README 10.3)

Seeds the four documents that were bundled into the web app as edition 2026-12-04,
the edition every existing consent refers to, so nothing changes for users.
The texts are read from app/legal/first_edition/ (frozen copies of that edition).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04 18:00:00
"""
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FIRST_EDITION = Path(__file__).resolve().parents[2] / 'app' / 'legal' / 'first_edition'
DOCS = ['offer', 'privacy', 'consent', 'parent-consent']
CONSENT_DOCS = {'consent', 'parent-consent'}


def upgrade() -> None:
    legal_docs = op.create_table(
        'legal_docs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('doc', sa.String(length=32), nullable=False),
        sa.Column('version', sa.String(length=16), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('reconsent', sa.Boolean(), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('published_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['published_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('doc', 'version'),
    )
    op.create_index(op.f('ix_legal_docs_doc'), 'legal_docs', ['doc'], unique=False)
    op.create_table(
        'legal_drafts',
        sa.Column('doc', sa.String(length=32), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('doc'),
    )
    published = datetime(2026, 12, 3, 21, 0, tzinfo=UTC)  # 4 December 2026, 00:00 Moscow time
    op.bulk_insert(
        legal_docs,
        [
            {
                'doc': doc,
                'version': '2026-12-04',
                'text': (FIRST_EDITION / f'{doc}.md').read_text(encoding='utf-8').replace('\r\n', '\n').strip(),
                'reconsent': doc in CONSENT_DOCS,
                'published_at': published,
                'published_by': None,
            }
            for doc in DOCS
        ],
    )


def downgrade() -> None:
    op.drop_table('legal_drafts')
    op.drop_index(op.f('ix_legal_docs_doc'), table_name='legal_docs')
    op.drop_table('legal_docs')
