"""whole library catalogue sources and checks

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-08 13:09:27.212533

Whole-library spec v1.0: the catalogue of each document (B2: hash, file date, its own date, the
version in its name, a group for copies) and its gist (B11), collections left out of automatic use
(R11), collection summaries (B11), the sources saved with an answer (R5), the answer's kind and
coverage (``messages.knowledge``, R3 and F8), checks across many files (B12) and the one switch
for automatic use (R12). Sources go with their message and with their document (R8, T14).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from db.base import UTCDateTime

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_collection_summaries",
        sa.Column("collection", sa.String(length=260), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("docs", sa.Integer(), nullable=False),
        sa.Column("made_at", UTCDateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("collection", name=op.f("pk_knowledge_collection_summaries")),
    )
    op.create_table(
        "knowledge_scopes",
        sa.Column("collection", sa.String(length=260), nullable=False),
        sa.Column("auto_use", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("collection", name=op.f("pk_knowledge_scopes")),
    )
    op.create_table(
        "knowledge_checks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("doc_ids", sa.Text(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("findings", sa.Text(), nullable=False),
        sa.Column("result_message_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_knowledge_checks_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_checks")),
    )
    with op.batch_alter_table("knowledge_checks", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_knowledge_checks_conversation_id"), ["conversation_id"], unique=False
        )

    op.create_table(
        "message_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("doc_id", sa.String(length=36), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("place", sa.String(length=200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["doc_id"],
            ["knowledge_docs.id"],
            name=op.f("fk_message_sources_doc_id_knowledge_docs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("fk_message_sources_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_message_sources")),
    )
    with op.batch_alter_table("message_sources", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_message_sources_doc_id"), ["doc_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_message_sources_message_id"), ["message_id"], unique=False
        )

    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("file_date", UTCDateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("doc_date", UTCDateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("version", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("group_key", sa.String(length=260), nullable=True))
        batch_op.add_column(sa.Column("gist", sa.Text(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_knowledge_docs_content_hash"), ["content_hash"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_knowledge_docs_group_key"), ["group_key"], unique=False
        )

    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("knowledge", sa.Text(), nullable=True))

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("knowledge_auto", sa.Boolean(), server_default="1", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("knowledge_auto")

    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_column("knowledge")

    with op.batch_alter_table("knowledge_docs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_knowledge_docs_group_key"))
        batch_op.drop_index(batch_op.f("ix_knowledge_docs_content_hash"))
        batch_op.drop_column("gist")
        batch_op.drop_column("group_key")
        batch_op.drop_column("version")
        batch_op.drop_column("doc_date")
        batch_op.drop_column("file_date")
        batch_op.drop_column("content_hash")

    with op.batch_alter_table("message_sources", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_message_sources_message_id"))
        batch_op.drop_index(batch_op.f("ix_message_sources_doc_id"))

    op.drop_table("message_sources")
    with op.batch_alter_table("knowledge_checks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_knowledge_checks_conversation_id"))

    op.drop_table("knowledge_checks")
    op.drop_table("knowledge_scopes")
    op.drop_table("knowledge_collection_summaries")
