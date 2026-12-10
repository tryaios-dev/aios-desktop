"""meaning index of my secure knowledge

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-08 14:16:05.460131

Whole-library spec v1.0, B5 and C9: the meaning of each passage (``knowledge_vectors``, 384
numbers from the pinned search model, named in each row so another model's vectors are made again,
C11), in the encrypted chats.db and gone with the passage (R8); and ``read_wanted``, set when the
summary of a long document is asked for, so it is read in full in the background.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_vectors",
        sa.Column("passage_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["passage_id"],
            ["knowledge_passages.id"],
            name=op.f("fk_knowledge_vectors_passage_id_knowledge_passages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("passage_id", name=op.f("pk_knowledge_vectors")),
    )
    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("read_wanted", sa.Boolean(), server_default="0", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.drop_column("read_wanted")

    op.drop_table("knowledge_vectors")
