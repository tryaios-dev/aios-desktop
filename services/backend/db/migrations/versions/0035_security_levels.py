"""security levels of my secure knowledge

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-23 10:00:00.000000

Security levels v1.0 (B3, B4): a collection's level in ``knowledge_scopes`` and a document's own
level when it was raised above its collection, with who set it. Every column starts empty, which
is SECRET: what AIOS does today, so the update changes nothing by itself (D3, C1, T1). A
collection left out of Auto stays left out.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_scopes") as batch:
        batch.add_column(sa.Column("level", sa.String(length=32), nullable=True))
    with op.batch_alter_table("knowledge_docs") as batch:
        batch.add_column(sa.Column("level", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("level_by", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_docs") as batch:
        batch.drop_column("level_by")
        batch.drop_column("level")
    with op.batch_alter_table("knowledge_scopes") as batch:
        batch.drop_column("level")
