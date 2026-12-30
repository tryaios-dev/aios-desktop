"""phone remote access

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-29 10:00:00.000000

Mobile and Desktop Connectivity v1.1, MOB-CONN-01: the Remote access switch, next to Phone access.
Off for every existing row and by default; only the user switches it on, after the relay is
explained (and only while the organisation names a relay in operator.json).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("phone_access") as batch:
        batch.add_column(
            sa.Column("remote", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("phone_access") as batch:
        batch.drop_column("remote")
