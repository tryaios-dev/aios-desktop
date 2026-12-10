"""Alembic environment for chats.db.

Called from ``db.migrate`` (database passed in) or from the plain ``alembic``
command with services/backend/alembic.ini (database from $AIOS_ENV, default dev).
"""

from alembic import context

from aios_backend.apps.knowledge.models import FTS_TABLE as KNOWLEDGE_FTS
from aios_backend.apps.search.models import FTS_TABLE
from aios_backend.config import Profile, load
from db.registry import metadata
from db.session import Database

config = context.config


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """The FTS5 search indexes and their shadow tables are made by hand in a migration."""
    for fts in (FTS_TABLE, KNOWLEDGE_FTS):
        if type_ == "table" and name and (name == fts or name.startswith(fts + "_")):
            return False
    return True


def run() -> None:
    db: Database | None = config.attributes.get("database")
    if db is None:
        settings = load()
        if settings.profile is Profile.DESKTOP:
            raise SystemExit("refusing to run plain alembic against the desktop profile")
        db = Database(settings)

    with db.engine.connect() as connection:
        # Batch mode copies a table and drops the old one. Every connection turns foreign keys on
        # (db.sqlcipher), and with them on, dropping a parent table such as ``projects`` runs its
        # ON DELETE CASCADE: every conversation and message would go. So they are off while
        # migrating (SQLite's own procedure for changing a table, lang_altertable.html section
        # 7), and the result is checked before they go back on. The pragma only takes effect
        # outside a transaction, so it is sent before the migration's transaction begins.
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
        context.configure(
            connection=connection,
            target_metadata=metadata,
            render_as_batch=True,  # SQLite cannot ALTER most things; batch mode copies the table
            compare_type=True,
            include_object=include_object,
        )
        try:
            with context.begin_transaction():
                context.run_migrations()
                broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if broken:  # rolled back: the store stays as it was before the migration
                    raise RuntimeError(f"migration left {len(broken)} broken references")
            connection.commit()
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")


run()
