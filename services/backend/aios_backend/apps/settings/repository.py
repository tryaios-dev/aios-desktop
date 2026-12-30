"""chats.db access for settings: the single row of the ``settings`` table, and the prompt masking
word lists of each workspace (``masking_terms``, shared with chat and media)."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from aios_backend.apps.settings.models import SINGLE_ROW, UserSettings
from db import migrate, outbox
from db.models import MaskingTerm, Workspace

record_event = outbox.record


def load(session: Session) -> UserSettings:
    """The settings row, created with the defaults the first time it is read."""
    row = session.get(UserSettings, SINGLE_ROW)
    if row is None:
        # Another request may create it at the same moment (the window asks in parallel at start).
        session.execute(
            sqlite_insert(UserSettings)
            .values(
                id=SINGLE_ROW,
                update_check=True,
                catalogue_check=True,
                safe_mode_cpu=False,
                allow_web_search=True,
                knowledge_auto=True,
            )
            .on_conflict_do_nothing()
        )
        row = session.get(UserSettings, SINGLE_ROW)
        assert row is not None
    return row


def find(session: Session) -> UserSettings | None:
    """The settings row, or None before it is first created. Never writes."""
    return session.get(UserSettings, SINGLE_ROW)


def save(session: Session) -> None:
    session.flush()


def schema_version() -> int:
    head = migrate.head()
    return int(head) if head and head.isdigit() else 0


# ------------------------------------------------------------------ prompt masking word lists
def workspace_exists(session: Session, workspace_id: str) -> bool:
    return session.get(Workspace, workspace_id) is not None


def masking_terms(session: Session, workspace_id: str) -> Sequence[MaskingTerm]:
    return session.scalars(
        select(MaskingTerm)
        .where(MaskingTerm.workspace_id == workspace_id)
        .order_by(MaskingTerm.kind, MaskingTerm.created_at)
    ).all()


def masking_term(session: Session, term_id: str) -> MaskingTerm | None:
    return session.get(MaskingTerm, term_id)


def add_masking_term(session: Session, row: MaskingTerm) -> None:
    session.add(row)
    session.flush()


def delete_masking_term(session: Session, row: MaskingTerm) -> None:
    session.delete(row)
    session.flush()
