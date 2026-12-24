"""document finds

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-21 10:00:00.000000

What AIOS found in each document of My secure knowledge, what the person corrected, whether the
document is held back, and the collections a linked AI model may use (Document masking specs v1.0,
B4, B5, B15, B16), and the parts of documents a linked model received, as sent (B13). Every
collection starts on "This computer only".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_finds",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("doc_id", sa.String(length=36), nullable=False),
        sa.Column("passage_id", sa.Integer(), nullable=True),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("found_by", sa.String(length=8), nullable=False),
        sa.Column("hidden", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["doc_id"],
            ["knowledge_docs.id"],
            name=op.f("fk_knowledge_finds_doc_id_knowledge_docs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["passage_id"],
            ["knowledge_passages.id"],
            name=op.f("fk_knowledge_finds_passage_id_knowledge_passages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_finds")),
    )
    op.create_index(op.f("ix_knowledge_finds_doc_id"), "knowledge_finds", ["doc_id"])
    op.create_index(op.f("ix_knowledge_finds_passage_id"), "knowledge_finds", ["passage_id"])
    op.create_table(
        "masking_parts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("doc_id", sa.String(length=36), nullable=True),
        sa.Column("file_id", sa.String(length=36), nullable=True),
        sa.Column("passage_id", sa.Integer(), nullable=True),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        *(
            sa.ForeignKeyConstraint(
                [column],
                [f"{table}.id"],
                name=op.f(f"fk_masking_parts_{column}_{table}"),
                ondelete="CASCADE",
            )
            for column, table in (
                ("message_id", "messages"),
                ("doc_id", "knowledge_docs"),
                ("file_id", "chat_files"),
            )
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_masking_parts")),
    )
    for column in ("message_id", "doc_id", "file_id"):
        op.create_index(op.f(f"ix_masking_parts_{column}"), "masking_parts", [column])
    # Added in place, not by copying the table: knowledge_docs holds every document's copy.
    op.add_column("knowledge_docs", sa.Column("detector", sa.String(length=80), nullable=True))
    op.add_column("knowledge_docs", sa.Column("held", sa.String(length=32), nullable=True))
    for name in ("released", "kept"):
        op.add_column(
            "knowledge_docs",
            sa.Column(name, sa.Boolean(), nullable=False, server_default="0"),
        )
    op.add_column("chat_files", sa.Column("detector", sa.String(length=80), nullable=True))
    op.add_column("chat_files", sa.Column("finds", sa.Text(), nullable=False, server_default="{}"))
    op.add_column(
        "knowledge_scopes",
        sa.Column("linked_use", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("knowledge_scopes", "linked_use")
    for name in ("finds", "detector"):
        op.drop_column("chat_files", name)
    for name in ("kept", "released", "held", "detector"):
        op.drop_column("knowledge_docs", name)
    op.drop_table("masking_parts")
    op.drop_table("knowledge_finds")
