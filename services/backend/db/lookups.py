"""Small reads and writes of one app's table by other apps, in plain SQL.

Apps never import each other, so an app that needs one value from another app's table uses
this module. Keep this list short; a value many apps need belongs in a shared table (db/models.py).
"""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session


def default_model_id(session: Session) -> str | None:
    """The default local model chosen in Settings (table of apps/settings)."""
    value = session.execute(text("SELECT default_model_id FROM settings WHERE id = 1")).scalar()
    return value if isinstance(value, str) else None


def clear_default_model(session: Session) -> None:
    """Called by the models app when the default model is deleted."""
    session.execute(text("UPDATE settings SET default_model_id = NULL WHERE id = 1"))


def choose_default_model(session: Session, model_id: str) -> bool:
    """Called by the models app: ``model_id`` becomes the default model if none is chosen
    (test findings, issue 11). True if it was chosen."""
    result = session.execute(
        text(
            "UPDATE settings SET default_model_id = :id WHERE id = 1 AND default_model_id IS NULL"
        ),
        {"id": model_id},
    )
    return bool(getattr(result, "rowcount", 0))


def voice_languages(session: Session) -> tuple[str, ...]:
    """The languages the person speaks for Voice, main first (table of apps/settings); empty
    until chosen."""
    value = session.execute(text("SELECT voice_languages FROM settings WHERE id = 1")).scalar()
    return tuple(value.split(",")) if isinstance(value, str) and value else ()


def setting_flag(session: Session, name: str) -> bool:
    """One boolean of the settings row (apps/settings); the column default when there is no row."""
    if name not in (
        "update_check",
        "catalogue_check",
        "safe_mode_cpu",
        "allow_web_search",
        "knowledge_auto",
    ):
        raise ValueError(name)
    value = session.execute(text(f"SELECT {name} FROM settings WHERE id = 1")).scalar()  # noqa: S608
    return name != "safe_mode_cpu" if value is None else bool(value)


# Prompt-masking categories not hidden until switched on (aios_backend.privacy.rules.DEFAULT_OFF;
# db does not import the backend).
DEFAULT_MASKING_OFF = ("COMPANY", "PLACE", "HEALTH", "AGE")


def masking_rules(
    session: Session, workspace_id: str | None
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], str]:
    """Prompt masking for one workspace: (categories switched off in Settings, words always
    hidden, words never hidden, the local-model health check: off | restricted | all). Read by
    chat and media; settings edits them."""
    row = session.execute(
        text("SELECT masking_off, masking_health_check FROM settings WHERE id = 1")
    ).first()
    off, health = (row[0], row[1]) if row is not None else (None, None)
    hide: list[str] = []
    allow: list[str] = []
    if workspace_id is not None:
        rows = session.execute(
            text("SELECT kind, term FROM masking_terms WHERE workspace_id = :w"),
            {"w": workspace_id},
        )
        for kind, term in rows:
            (hide if kind == "hide" else allow).append(str(term))
    # Nothing saved yet: the defaults (company names, places, health and ages are not hidden).
    # "-" is a saved choice of nothing switched off.
    offs = (
        tuple(c for c in off.split(",") if c and c != "-")
        if isinstance(off, str)
        else DEFAULT_MASKING_OFF
    )
    # The local-model health check is left out of the first version: off unless switched on.
    mode = health if health in ("off", "restricted", "all") else "off"
    return offs, tuple(hide), tuple(allow), mode


def catalogue_version(session: Session) -> str | None:
    """The catalogue version recorded by the last catalogue check (table of apps/settings)."""
    value = session.execute(text("SELECT catalogue_version FROM settings WHERE id = 1")).scalar()
    return value if isinstance(value, str) else None


def _sql_time(value: datetime) -> str:
    """The text form SQLAlchemy uses for DateTime columns on SQLite (UTC, no zone)."""
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")


def record_catalogue_check(session: Session, version: str, checked_at: datetime) -> None:
    """Called by the models app after a catalogue check (columns of apps/settings)."""
    now = _sql_time(checked_at)
    session.execute(
        text(
            "INSERT OR IGNORE INTO settings (id, update_check, catalogue_check, safe_mode_cpu,"
            " created_at, updated_at) VALUES (1, 1, 1, 0, :t, :t)"
        ),
        {"t": now},
    )
    session.execute(
        text(
            "UPDATE settings SET catalogue_version = :v, last_catalogue_check = :t,"
            " updated_at = :t WHERE id = 1"
        ),
        {"v": version, "t": now},
    )


def store_identity(session: Session) -> tuple[str, str, datetime | None] | None:
    """(stream_id, signing_key_id, created_at) of the store (table of apps/setup), or None."""
    row = session.execute(
        text("SELECT stream_id, signing_key_id, created_at FROM store_identity WHERE id = 1")
    ).first()
    if row is None:
        return None
    created = row[2]
    if isinstance(created, str):
        created = datetime.fromisoformat(created)
    if isinstance(created, datetime) and created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    return str(row[0]), str(row[1]), created if isinstance(created, datetime) else None


def restore_count(session: Session) -> int:
    """How often this store was restored (table of apps/setup). Each restore starts an epoch."""
    value = session.execute(text("SELECT restore_count FROM setup_state WHERE id = 1")).scalar()
    return int(value or 0)


def model_reference(session: Session, model_id: str) -> tuple[str, str, str] | None:
    """(catalogue entry id, name, artefact digest) of an installed model (table of apps/models),
    for the models.json of a Project Package. Model files are never exported."""
    row = session.execute(
        text("SELECT id, name, artifact_digest FROM installed_models WHERE id = :m"),
        {"m": model_id},
    ).first()
    return None if row is None else (str(row[0]), str(row[1]), str(row[2]))


def prompt_speed(session: Session, model_id: str) -> float | None:
    """How fast this computer's engine read a prompt with this model, tokens a second, from its
    latest speed test (table of apps/models); None if it was never measured."""
    value = session.execute(
        text(
            "SELECT prompt_tokens_per_second FROM benchmarks WHERE model_id = :id "
            "AND prompt_tokens_per_second IS NOT NULL ORDER BY run_at DESC, id DESC LIMIT 1"
        ),
        {"id": model_id},
    ).scalar()
    return float(value) if isinstance(value, int | float) else None
