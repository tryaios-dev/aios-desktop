"""catalogue index

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-23 19:00:00.000000

The columns every question reads from knowledge_docs, in one index, so reading the catalogue no
longer reads and decrypts every document's text and copy.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = [
    *("status", "collection", "id", "name", "group_key", "version", "doc_date"),
    *("file_date", "detector", "kept", "held", "released", "level"),
]


def upgrade() -> None:
    op.create_index("ix_knowledge_docs_catalogue", "knowledge_docs", COLUMNS)


def downgrade() -> None:
    op.drop_index("ix_knowledge_docs_catalogue", table_name="knowledge_docs")
