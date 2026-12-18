"""card memory for model fit

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-16 10:00:00.000000

The graphics card's total memory, for a model's catalogue minimum and a cautious guess of an
unknown card's speed (apps/models/fit.py). Empty until the hardware is read again at start-up.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("hardware_profile", schema=None) as batch_op:
        batch_op.add_column(sa.Column("card_total_bytes", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("hardware_profile", schema=None) as batch_op:
        batch_op.drop_column("card_total_bytes")
