"""automatic conversation titles

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-10 12:00:00.000000

Conversation titles (plan of 3 December 2026): ``conversations.title_auto``, true while AIOS may
still choose the title of a conversation the person did not name. Existing conversations get
false: their titles may have been typed by the person, and a typed title is never replaced.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("title_auto", sa.Boolean(), server_default="0", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        batch_op.drop_column("title_auto")
