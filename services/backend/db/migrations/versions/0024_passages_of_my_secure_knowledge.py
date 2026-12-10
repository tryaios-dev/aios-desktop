"""passages of my secure knowledge

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-08 12:47:58.436244

Whole-library spec v1.0, B3 and B4: the passages of every document, and one FTS5 keyword index
over them (``knowledge_search``). The index follows the table through triggers, so adding or
removing a passage (and removing a document, by ON DELETE CASCADE) changes it in the same step
(R8). Both live in chats.db, which SQLCipher encrypts. Documents read before this version get their
passages from ``knowledge.service.index_missing`` when the app starts.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TRIGGERS = (
    """CREATE TRIGGER knowledge_passages_ai AFTER INSERT ON knowledge_passages BEGIN
        INSERT INTO knowledge_search (rowid, text) VALUES (new.id, new.text);
    END""",
    """CREATE TRIGGER knowledge_passages_ad AFTER DELETE ON knowledge_passages BEGIN
        DELETE FROM knowledge_search WHERE rowid = old.id;
    END""",
    """CREATE TRIGGER knowledge_passages_au AFTER UPDATE OF text ON knowledge_passages BEGIN
        DELETE FROM knowledge_search WHERE rowid = old.id;
        INSERT INTO knowledge_search (rowid, text) VALUES (new.id, new.text);
    END""",
)


def upgrade() -> None:
    op.create_table(
        "knowledge_passages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("doc_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("place", sa.String(length=200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["doc_id"],
            ["knowledge_docs.id"],
            name=op.f("fk_knowledge_passages_doc_id_knowledge_docs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_passages")),
    )
    with op.batch_alter_table("knowledge_passages", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_knowledge_passages_doc_id"), ["doc_id"], unique=False)

    # Words with their accents folded, so "caffe" finds "caffè"; ranked with bm25().
    op.execute(
        "CREATE VIRTUAL TABLE knowledge_search USING fts5("
        "text, tokenize = 'unicode61 remove_diacritics 2')"
    )
    for trigger in TRIGGERS:
        op.execute(trigger)


def downgrade() -> None:
    for name in ("knowledge_passages_au", "knowledge_passages_ad", "knowledge_passages_ai"):
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.execute("DROP TABLE IF EXISTS knowledge_search")
    with op.batch_alter_table("knowledge_passages", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_knowledge_passages_doc_id"))
    op.drop_table("knowledge_passages")
