"""Settings rules: defaults, partial updates, the network allowlist (Settings > Network), the
support bundle (Settings > Health) and the build facts (Settings > About and Data).

The allowlist mirrors contracts/network-allowlist/v1/allowlist.json (a test keeps them equal).
It is read-only here: nothing in the backend can add a host.
"""

import os
import re
import uuid
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from aios_backend import linked_config as linked
from aios_backend import net, privacy
from aios_backend.apps.settings import repository as repo
from aios_backend.apps.settings.schemas import (
    AllowlistEntry,
    DataPaths,
    Licence,
    MaskingCategory,
    MaskingOut,
    MaskingTermOut,
    NamesModelOut,
    SettingsOut,
    SupportBundleOut,
    SystemInfo,
    UpdateAvailable,
)
from aios_backend.config import APP_VERSION, Settings
from aios_backend.errors import AppError, not_found
from aios_backend.privacy import privaite
from aios_backend.privacy import rules as privacy_rules
from aios_backend.voice import languages as voice_languages
from db.base import utcnow
from db.models import MaskingTerm

EDITABLE = (
    "update_check",
    "catalogue_check",
    "safe_mode_cpu",
    "allow_web_search",
    "default_model_id",
    "voice_languages",
    "knowledge_auto",
)

# The allowlist itself lives in aios_backend.net, the one client that enforces it (G-08).
ALLOWLIST = net.ALLOWLIST


def get(session: Session) -> SettingsOut:
    row = repo.load(session)
    update = (
        UpdateAvailable(
            version=row.update_available_version, size_bytes=row.update_available_size or 0
        )
        if row.update_available_version
        else None
    )
    return SettingsOut(
        update_check=row.update_check,
        catalogue_check=row.catalogue_check,
        safe_mode_cpu=row.safe_mode_cpu,
        allow_web_search=row.allow_web_search,
        default_model_id=row.default_model_id,
        voice_languages=row.voice_languages.split(",") if row.voice_languages else None,
        knowledge_auto=row.knowledge_auto,
        last_update_check=row.last_update_check,
        last_catalogue_check=row.last_catalogue_check,
        update_available=update,
        app_version=APP_VERSION,
        catalogue_version=row.catalogue_version,
        schema_version=repo.schema_version(),
    )


def safe_mode_cpu(session: Session) -> bool:
    """Saved Safe mode (CPU), read at start-up before any engine can start. Off by default."""
    row = repo.find(session)
    return bool(row and row.safe_mode_cpu)


def update(
    session: Session,
    patch: dict[str, Any],
    apply_safe_mode: Callable[[bool], None] | None = None,
) -> SettingsOut:
    """Change the fields in ``patch``. Booleans may not be null; the default model may.

    ``apply_safe_mode``: tells the engine's process manager. A Safe mode change is committed
    first, so a crash right after cannot lose a switch-on, then applied at once (D-06)."""
    row = repo.load(session)
    for field in EDITABLE:
        if field not in patch:
            continue
        value = patch[field]
        if field == "voice_languages":
            if value and not voice_languages.valid(value):
                raise AppError("invalid_setting", 422)
            value = ",".join(value) if value else None
        elif value is None and field != "default_model_id":
            raise AppError("invalid_setting", 422)
        setattr(row, field, value)
    repo.save(session)
    if apply_safe_mode is not None and "safe_mode_cpu" in patch:
        session.commit()
        apply_safe_mode(row.safe_mode_cpu)
    return get(session)


def record_update_check(
    session: Session, found: UpdateAvailable | None, manual: bool = False
) -> SettingsOut:
    """Store what the updater found. An automatic check is refused while the user has switched
    the check off; a manual "Check now" is always recorded."""
    row = repo.load(session)
    if not row.update_check and not manual:
        raise AppError("update_check_off", 409)
    row.last_update_check = utcnow()
    row.update_available_version = found.version if found else None
    row.update_available_size = found.size_bytes if found else None
    repo.save(session)
    return get(session)


def _enabled(settings: Settings, kind: str, flow_id: str, web_search: bool) -> bool:
    if kind == "configured":
        return settings.company_ai
    if kind == "linked":  # only while that resource is linked (its key is in the key store)
        return linked.is_linked(linked.resource_of_flow(flow_id))
    if kind == "search":  # only while it is linked and web search is allowed (R1, B6)
        return web_search and linked.is_linked(linked.resource_of_flow(flow_id))
    return True


def network(session: Session, settings: Settings) -> list[AllowlistEntry]:
    """Every host AIOS may connect to, each on or off now (Settings > Privacy and connections)."""
    return allowlist(settings, web_search=repo.load(session).allow_web_search)


def allowlist(settings: Settings, web_search: bool = True) -> list[AllowlistEntry]:
    return [
        AllowlistEntry(
            id=flow_id,
            host=host,
            port=port,
            purpose=purpose,
            kind=kind,
            enabled=_enabled(settings, kind, flow_id, web_search),
        )
        for flow_id, host, port, purpose, kind in ALLOWLIST
    ]


# ------------------------------------------------------------------ support bundle (L-03)
LOG_NAME = re.compile(r"[A-Za-z0-9_.-]+\.log(\.\d{1,3})?")


def _log_files(folder: Path) -> list[Path]:
    """Only log files: in the dev profile the log folder also holds databases."""
    return sorted(p for p in folder.iterdir() if p.is_file() and LOG_NAME.fullmatch(p.name))


def _bundle_target(path_text: str, now: datetime) -> Path:
    path = Path(path_text)
    if not path.is_absolute():
        raise AppError("invalid_path", 400)
    if path.is_dir():
        return path / f"aios-support-bundle-{now:%Y%m%d-%H%M%S}.zip"
    if path.suffix.lower() == ".zip" and path.parent.is_dir():
        return path
    raise AppError("invalid_path", 400)


def support_bundle(settings: Settings, path_text: str) -> SupportBundleOut:
    """A zip of the log folder and nothing more. Logs are content-free; databases never go in."""
    if settings.log_file is None or not settings.log_file.parent.is_dir():
        raise AppError("log_folder_missing", 404)
    now = utcnow()
    target = _bundle_target(path_text, now)
    files = _log_files(settings.log_file.parent)
    tmp = target.with_name(target.name + ".part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in files:
            bundle.write(file, arcname=f"logs/{file.name}")
    os.replace(tmp, target)
    return SupportBundleOut(
        file_name=target.name,
        path=str(target),
        size_bytes=target.stat().st_size,
        file_count=len(files),
        created_at=now,
    )


# ------------------------------------------------------------------ build facts (About, Data)
# The model rows mirror the bundled Model Catalogue (a test keeps them equal).
LICENCES: list[tuple[str, str, str]] = [
    ("llama.cpp", "Local inference engine", "MIT"),
    ("MiniCPM5 2B", "Model weights (Small)", "Apache-2.0"),
    ("Ornith 1.5 9B", "Model weights (Medium)", "MIT"),
    ("Sage A1.5", "Model weights (Large)", "Apache-2.0"),
    ("Qwen3.8 27B", "Model weights (Large)", "Apache-2.0"),
    ("SQLCipher", "Encrypted database", "BSD-style"),
    ("Electron", "Desktop shell", "MIT"),
]


def info(settings: Settings) -> SystemInfo:
    return SystemInfo(
        app_version=APP_VERSION,
        profile=settings.profile.value,
        schema_version=repo.schema_version(),
        data_paths=DataPaths(
            root=str(settings.chats_db.parent),
            chats_db=str(settings.chats_db),
            recovery_package=str(settings.recovery_pkg),
            models=str(settings.models_dir),
            logs=str(settings.log_file.parent) if settings.log_file else None,
            backups=str(settings.backups_dir),
        ),
        licences=[Licence(name=n, role=r, licence=lic) for n, r, lic in LICENCES],
    )


# ------------------------------------------------------------------ prompt masking
def masking(session: Session, enabled: bool = True) -> MaskingOut:
    """Which kinds of private detail are hidden from linked third-party AI models. Passwords and
    secrets are always hidden; company names, places, health details and ages are not unless
    switched on; the rest are hidden by default. What the organisation locked (operator.json) is
    always hidden too. ``enabled``: the operator's switch."""
    row = repo.load(session)
    off = _masking_off(row.masking_off)
    health = row.masking_health_check
    org = privacy_rules.ORG_LOCKED
    return MaskingOut(
        categories=[
            MaskingCategory(
                id=c,
                on=c in privacy.LOCKED or c in org or c not in off,
                locked=c in privacy.LOCKED or c in org,
                group="always_hidden"
                if c in privacy.LOCKED
                else "off"
                if c in privacy_rules.DEFAULT_OFF
                else "default",
                by_organisation=c in org and c not in privacy.LOCKED,
            )
            for c in privacy.SWITCHABLE
        ],
        health_check=health if health in privacy.HEALTH_CHECK_MODES else "off",
        enabled=enabled,
        organisation_hide=list(privacy_rules.ORG_HIDE),
    )


def names_model(files: Any) -> NamesModelOut:
    """The better names model: installed or not, and its download."""
    if files is None:
        total = sum(f.size for f in privaite.FILES)
        return NamesModelOut(
            state="not_installed", received_bytes=0, total_bytes=total, model=privaite.MODEL
        )
    return NamesModelOut(**files.status())


def download_names_model(session: Session, files: Any) -> NamesModelOut:
    """Start the download (pinned files, through the network door), recorded without content."""
    if files is None:
        raise AppError("names_model_unavailable", 409)
    files.start()
    repo.record_event(session, "names_model_download_started", actor="user", body={})
    return names_model(files)


def _masking_off(stored: str | None) -> set[str]:
    """The categories switched off: the defaults while nothing is saved; "-" is a saved empty
    choice (everything on)."""
    if stored is None:
        return set(privacy_rules.DEFAULT_OFF)
    return {c for c in stored.split(",") if c and c != "-"}


def update_masking(
    session: Session,
    changes: dict[str, bool],
    health_check: str | None = None,
    enabled: bool = True,
) -> MaskingOut:
    unknown = [c for c in changes if c not in privacy.SWITCHABLE]
    if unknown:
        raise AppError("masking_category_unknown", 400)
    locked = privacy.LOCKED | privacy_rules.ORG_LOCKED
    if any(c in locked and not on for c, on in changes.items()):
        raise AppError("masking_category_locked", 400)
    row = repo.load(session)
    off = _masking_off(row.masking_off)
    for category, on in changes.items():
        (off.discard if on else off.add)(category)
    row.masking_off = ",".join(c for c in privacy.SWITCHABLE if c in off) or "-"
    if health_check is not None:
        row.masking_health_check = health_check
    repo.save(session)
    return masking(session, enabled)


def _term_out(row: MaskingTerm) -> MaskingTermOut:
    return MaskingTermOut(
        id=row.id,
        workspace_id=row.workspace_id,
        term=row.term,
        kind="hide" if row.kind == "hide" else "allow",
        created_at=row.created_at,
    )


def masking_terms(session: Session, workspace_id: str) -> list[MaskingTermOut]:
    if not repo.workspace_exists(session, workspace_id):
        raise not_found("workspace")
    return [_term_out(r) for r in repo.masking_terms(session, workspace_id)]


def add_masking_term(session: Session, workspace_id: str, term: str, kind: str) -> MaskingTermOut:
    """A word this workspace always hides (``hide``) or never hides (``allow``). The word is kept
    only in chats.db; it is never logged."""
    if not repo.workspace_exists(session, workspace_id):
        raise not_found("workspace")
    clean = " ".join(term.split())
    if not clean:
        raise AppError("masking_term_empty", 400)
    if any(
        r.kind == kind and r.term.casefold() == clean.casefold()
        for r in repo.masking_terms(session, workspace_id)
    ):
        raise AppError("masking_term_exists", 409)
    row = MaskingTerm(id=str(uuid.uuid4()), workspace_id=workspace_id, kind=kind, term=clean)
    repo.add_masking_term(session, row)
    return _term_out(row)


def delete_masking_term(session: Session, workspace_id: str, term_id: str) -> None:
    row = repo.masking_term(session, term_id)
    if row is None or row.workspace_id != workspace_id:
        raise not_found("masking_term")
    repo.delete_masking_term(session, row)
