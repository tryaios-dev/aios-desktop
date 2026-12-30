"""phones and tablets

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-28 10:00:00.000000

Mobile and Desktop Connectivity v1.1 (ADR 0023): paired devices, what each may use, request
identifiers, the phone access switches (off: nothing changes), and the collections each answer was
written from (MOB-KNOW-06). Answers written from My secure knowledge before this version are
filled in from their documents; where a document is already gone the collection is "?", so that
conversation is shown on no phone.
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from db.base import UTCDateTime

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNKNOWN = "?"


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("paired_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column("last_seen", UTCDateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "device_grants",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("value", sa.String(length=260), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_device_grants_device_id", "device_grants", ["device_id"])
    op.create_index(
        "ix_device_grants_unique", "device_grants", ["device_id", "kind", "value"], unique=True
    )
    op.create_table(
        "device_requests",
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", UTCDateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("request_id"),
    )
    op.create_index("ix_device_requests_device_id", "device_requests", ["device_id"])
    op.create_table(
        "phone_access",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("firewall", sa.String(length=16), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "drawn_collections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("collection", sa.String(length=260), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_drawn_collections_conversation_id", "drawn_collections", ["conversation_id"]
    )
    op.create_index(
        "ix_drawn_collections_unique",
        "drawn_collections",
        ["conversation_id", "message_id", "collection"],
        unique=True,
    )
    _fill_drawn()


def _fill_drawn() -> None:
    """The collections of answers and document cards written from My secure knowledge so far."""
    conn = op.get_bind()
    collection_of: dict[str, str] = dict(
        conn.execute(sa.text("SELECT id, collection FROM knowledge_docs")).all()
    )
    sources: dict[str, set[str]] = {}
    for message_id, doc_id in conn.execute(
        sa.text("SELECT message_id, doc_id FROM message_sources")
    ).all():
        sources.setdefault(message_id, set()).add(doc_id)
    rows = conn.execute(
        sa.text("SELECT id, conversation_id, knowledge FROM messages WHERE knowledge IS NOT NULL")
    ).all()
    out: list[dict[str, str]] = []
    for message_id, conversation_id, raw in rows:
        try:
            meta = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(meta, dict) or not meta.get("used"):
            continue
        ids = {d for d in meta.get("doc_ids") or [] if isinstance(d, str)}
        ids |= sources.get(message_id, set())
        names = {collection_of[d] for d in ids if d in collection_of}
        if not ids or any(d not in collection_of for d in ids):
            names.add(UNKNOWN)  # a document already gone: shown on no phone
        for name in sorted(names):
            out.append(
                {"conversation_id": conversation_id, "message_id": message_id, "collection": name}
            )
    if out:
        conn.execute(
            sa.text(
                "INSERT INTO drawn_collections (conversation_id, message_id, collection) "
                "VALUES (:conversation_id, :message_id, :collection)"
            ),
            out,
        )


def downgrade() -> None:
    op.drop_index("ix_drawn_collections_unique", table_name="drawn_collections")
    op.drop_index("ix_drawn_collections_conversation_id", table_name="drawn_collections")
    op.drop_table("drawn_collections")
    op.drop_table("phone_access")
    op.drop_index("ix_device_requests_device_id", table_name="device_requests")
    op.drop_table("device_requests")
    op.drop_index("ix_device_grants_unique", table_name="device_grants")
    op.drop_index("ix_device_grants_device_id", table_name="device_grants")
    op.drop_table("device_grants")
    op.drop_table("devices")
