"""text format of my secure knowledge

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-08 15:26:26.010791

Whole-library spec v1.0, B3 and F5: ``text_format`` says how a document's text was read. 2 keeps
Word headings, sheets and rows, so passages and sources name them; documents read before (1) are
read again once at start-up from their encrypted copy (``knowledge.service.read_again_old``).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("text_format", sa.Integer(), server_default="1", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.drop_column("text_format")
