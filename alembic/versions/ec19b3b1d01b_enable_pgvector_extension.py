"""Enable pgvector extension

Revision ID: ec19b3b1d01b
Revises: 
Create Date: 2026-12-21 18:49:16.272716
"""

from collections.abc import Sequence

from alembic import op

revision: str = 'ec19b3b1d01b'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Applies this revision."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    """Reverts this revision."""
    op.execute("DROP EXTENSION IF EXISTS vector")
