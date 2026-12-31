"""Backend settings. Exactly ONE database: chats.db (the evidence database is never declared here).

Three profiles:

* ``desktop`` - the shipped app (backend.exe on Windows). Forced by ``__main__``; the
  environment cannot change it. Starts only on an OS AIOS ships for (Windows); folders and the
  key store come from ``aios_common.platforms`` (Windows: the user's local app-data folder and
  Credential Manager). Every request needs the launch token. No docs pages.
* ``dev``     - a developer machine (``aios-backend serve``). Database in
  ``services/backend/.dev/``, fixed dev key, fixed port, and ``/health`` and ``/docs`` open
  without a token so you can check the backend in a browser.
* ``test``    - pytest. Database in a temp folder, fixed test key.

The Company AI server (G-06) is switched on by an operator file, ``operator.json`` (machine-wide
in the desktop profile, ``paths.operator_file()``; in ``.dev/`` in the dev profile), or else by
``company.json``, which ``aios-backend company set`` writes in the data folder (``.dev/`` in the
dev profile). Never in tests. See ``company_from_file``, ``with_company`` and
docs/operations/company-server.md.

The dev/test keys (database key and evidence signing seed) are not secrets: they only protect throw-away development data.
"""

import json
import os
import sys
import tempfile
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from aios_backend.company_config import (
    FILE_NAME,
    load_company_config,
    server_url,
    valid_model_name,
)
from aios_common import paths, platforms

APP_VERSION = "0.1.0"  # also in pyproject.toml and apps/desktop/package.json
PROFILE_ENV = "AIOS_ENV"
DEV_DIR = Path(__file__).resolve().parents[1] / ".dev"  # services/backend/.dev
REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_DB_KEY = "de" * 32  # 256-bit hex; development data only
TEST_DB_KEY = "00" * 32
DEV_SIGNING_SEED = "5e" * 32  # Ed25519 seed for the dev/test evidence stream; not a secret
# The Company AI server (G-06), set by an operator in a machine-wide file (desktop) or in the dev
# folder (dev). Never in the environment, never with its key (that stays in the OS key store).
OPERATOR_FILE = "operator.json"
COMPANY_CONTEXT_TOKENS = 16384
_OPERATOR_KEYS = {
    "company_ai",
    "company_base_url",
    "company_model_name",
    "company_context_tokens",
    # Prompt masking for linked third-party AI models: on unless an operator writes false here
    # (the only way to switch the whole feature off; single categories are in Settings).
    "prompt_masking",
    # What the organisation fixes: categories nobody can switch off or send, and words always
    # hidden ("Set by your organisation" in Settings).
    "masking_locked",
    "masking_hide",
    # False: no document of My secure knowledge goes to a linked AI model, whatever its
    # level (Document masking specs C13).
    "linked_documents",
    # Security levels (spec v1.0, R14, B13): the organisation's lowest level for My secure
    # knowledge. Levels below it cannot be chosen, and levels stored below it count as it.
    "knowledge_lowest_level",
    # Phones and tablets, Remote access (Mobile and Desktop Connectivity v1.1, MOB-RLY-02,
    # MOB-RLY-04): the relays the organisation runs for AIOS, at most two HTTPS addresses. None
    # named: Remote access is not offered, and no relay is in any list.
    "phone_relay_urls",
}
# Two relays in different locations (MOB-RLY-04); more are refused.
MAX_PHONE_RELAYS = 2
# The five codes of ``aios_backend.library.levels`` (B2); a value AIOS cannot read is SECRET (C20).
_LEVEL_CODES = ("top_secret", "secret", "confidential", "restricted", "general_release")


class Profile(StrEnum):
    DESKTOP = "desktop"
    DEV = "dev"
    TEST = "test"


@dataclass(frozen=True)
class Settings:
    profile: Profile
    chats_db: Path
    db_key: str | None  # None -> key from the OS keystore
    log_file: Path | None
    backups_dir: Path
    recovery_pkg: Path  # written at store creation (Recovery Package v1)
    models_dir: Path  # verified GGUF files (models app)
    # Evidence signing seed as 64 hex characters. None -> created in / read from the OS keystore.
    signing_seed: str | None = None
    # Operator flag for the Company provider (lab only). Off: conversations can only run locally.
    company_ai: bool = False
    # llama-server builds (engine_root/cpu, engine_root/vulkan); idle engines are unloaded.
    engine_root: Path = Path()
    engine_idle_unload_s: float = 300.0
    # whisper-server builds (voice_root/cpu, voice_root/vulkan), ADR 0016.
    voice_root: Path = Path()
    # Shown in Settings > Network and the composer while the flag is on. Set by an operator;
    # the API key is never here (it lives in the OS keystore, read only by the gateway).
    company_base_url: str | None = None
    company_model_name: str | None = None
    # How many tokens one conversation may use on the company server (its context per user).
    company_context_tokens: int = COMPANY_CONTEXT_TOKENS
    # company.json, which ``aios-backend company set`` writes and the backend follows while it
    # runs (G-06). None while operator.json decides, and in tests. Never holds a key.
    company_file: Path | None = None
    # Prompt masking for linked third-party AI models; off only through operator.json.
    prompt_masking: bool = True
    # The organisation's fixed masking choices (operator.json): locked categories, hidden words.
    masking_locked: tuple[str, ...] = ()
    masking_hide: tuple[str, ...] = ()
    linked_documents: bool = True  # operator.json: may documents go to a linked model at all
    # The organisation's lowest security level in My secure knowledge (operator.json, R14).
    # None: no lowest level.
    knowledge_lowest_level: str | None = None
    # The organisation's relays for Remote access (operator.json, MOB-RLY-02), as
    # ``https://host``. Empty: Remote access is unavailable and the connector never names a relay.
    phone_relay_urls: tuple[str, ...] = ()
    # Paths reachable without the token. Empty in the shipped app.
    public_paths: frozenset[str] = frozenset()
    docs_enabled: bool = False


def _engine_root() -> Path:
    """Installed: resources/backend/backend.exe next to resources/llama/{cpu,vulkan}/
    (electron-builder.config.mjs). From source: the output of build/engines/build.py llama."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parents[1] / "llama"
    return REPO_ROOT / "build" / "out" / "llama"


def _voice_root() -> Path:
    """Installed: resources/whisper/{cpu,vulkan}/ next to resources/backend/. From source: the
    output of build/engines/build.py whisper."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parents[1] / "whisper"
    return REPO_ROOT / "build" / "out" / "whisper"


# Packaged into a test build of a target that does not ship yet (build/platforms/test-build.txt).
TEST_BUILD_MARKER = "test-build.txt"


def is_test_build() -> bool:
    """The installed app is marked as a test build (it starts only where the platform allows them,
    ``platforms.require_shipped``): the marker sits in its resources folder, next to
    ``backend/`` (backend is ``<resources>/backend/backend[.exe]``). Never true from source."""
    if not getattr(sys, "frozen", False):
        return False
    return (Path(sys.executable).resolve().parents[1] / TEST_BUILD_MARKER).is_file()


def _models_dir() -> Path:
    """Installed: where the platform keeps models (B10). Windows: ``<install folder>/models``,
    next to the program on the drive the user chose in the installer. macOS and Linux:
    ``models`` in the data folder (the app bundle and /opt cannot be written to). From source:
    the per-user data folder."""
    if getattr(sys, "frozen", False):
        return platforms.current().installed_models_dir(Path(sys.executable))
    return paths.models_dir()


def company_base_url(value: object) -> str | None:
    """The address in ``operator.json``: what the network allowlist accepts (M-22, P-4), and no
    path (AIOS adds ``/v1``). Returned as ``https://host``; None if not acceptable."""
    return server_url(value, allow_path=False)


def company_from_file(path: Path) -> dict[str, Any]:
    """The Company provider settings an operator wrote in ``path`` (G-06), ready for ``Settings``.

    Empty (Company stays off) when the file is missing, unreadable, switches Company off, or holds
    anything unexpected. A file with any other field, an API key in particular, is refused: the
    key lives only in the OS key store (invariant 3)."""
    try:
        data = json.loads(path.read_text("utf-8-sig"))  # Windows editors may add a BOM
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not set(data) <= _OPERATOR_KEYS:
        return {}
    if data.get("company_ai") is not True:
        return {}
    url = company_base_url(data.get("company_base_url"))
    name = data.get("company_model_name")
    tokens = data.get("company_context_tokens", COMPANY_CONTEXT_TOKENS)
    if url is None or not valid_model_name(name):
        return {}
    if type(tokens) is not int or not 2048 <= tokens <= 1_048_576:
        return {}
    return {
        "company_ai": True,
        "company_base_url": url,
        "company_model_name": name,
        "company_context_tokens": tokens,
    }


def masking_from_file(path: Path) -> dict[str, Any]:
    """``{"prompt_masking": False}`` when an operator switched prompt masking off in ``path``;
    empty otherwise (masking stays on), also for a missing, unreadable or unexpected file."""
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not set(data) <= _OPERATOR_KEYS:
        return {}
    out: dict[str, Any] = {"prompt_masking": False} if data.get("prompt_masking") is False else {}
    if data.get("linked_documents") is False:
        out["linked_documents"] = False
    locked = data.get("masking_locked")
    if isinstance(locked, list):
        out["masking_locked"] = tuple(str(c) for c in locked if isinstance(c, str))[:40]
    hide = data.get("masking_hide")
    if isinstance(hide, list):
        out["masking_hide"] = tuple(
            " ".join(t.split()) for t in hide if isinstance(t, str) and 0 < len(t.strip()) <= 200
        )[:500]
    return out


def levels_from_file(path: Path) -> dict[str, Any]:
    """The organisation's lowest security level (R14) written in ``path``: one of the five
    codes, and SECRET for a value AIOS cannot read (C20). Empty when there is none, or the file
    is missing, unreadable or holds anything unexpected."""
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not set(data) <= _OPERATOR_KEYS:
        return {}
    if "knowledge_lowest_level" not in data or data["knowledge_lowest_level"] is None:
        return {}
    value = data["knowledge_lowest_level"]
    return {"knowledge_lowest_level": value if value in _LEVEL_CODES else "secret"}


def relays_from_file(path: Path) -> dict[str, Any]:
    """The relays the organisation named for Remote access (MOB-RLY-02) in ``path``: one or two
    HTTPS addresses, each a DNS name on port 443 with no path (the network allowlist rule, M-22).
    Empty when there are none, or the file is missing, unreadable or holds anything unexpected;
    one address AIOS cannot accept leaves out the whole list, so no relay is half-configured."""
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not set(data) <= _OPERATOR_KEYS:
        return {}
    found = data.get("phone_relay_urls")
    if not isinstance(found, list) or not 1 <= len(found) <= MAX_PHONE_RELAYS:
        return {}
    urls = [server_url(u, allow_path=False) for u in found]
    if any(u is None for u in urls) or len(set(urls)) != len(urls):
        return {}
    return {"phone_relay_urls": tuple(u for u in urls if u is not None)}


def with_company(settings: Settings, path: Path | None) -> Settings:
    """Turn the Company provider on from ``company.json`` (G-06), and follow that file while the
    backend runs. When ``operator.json`` already switched Company on, the operator decides and
    ``company.json`` is not read. No valid file: Company stays off."""
    if settings.company_ai:
        return settings
    found = load_company_config(path)
    return replace(
        settings,
        company_ai=found is not None,
        company_base_url=found.base_url if found else None,
        company_model_name=found.model_name if found else None,
        company_context_tokens=found.context_length if found else COMPANY_CONTEXT_TOKENS,
        company_file=path,
    )


def company_file(profile: Profile) -> Path | None:
    """The file ``aios-backend company set`` writes for ``profile``; the test profile has none."""
    if profile is Profile.DESKTOP:
        return paths.data_dir() / FILE_NAME
    if profile is Profile.DEV:
        return DEV_DIR / FILE_NAME
    return None


def load(profile: Profile | str | None = None) -> Settings:
    """Settings for ``profile`` (default: $AIOS_ENV, else dev)."""
    chosen = Profile(profile or os.environ.get(PROFILE_ENV) or Profile.DEV)

    if chosen is Profile.DESKTOP:
        # Shipped OSes only; a test build of a port may also start (ADR 0024).
        platforms.require_shipped(test_build=is_test_build())
        paths.ensure_dirs()
        return with_company(
            Settings(
                profile=chosen,
                chats_db=paths.chats_db(),
                db_key=None,
                log_file=paths.logs_dir() / "backend.log",
                backups_dir=paths.data_dir() / "backups",
                engine_root=_engine_root(),
                voice_root=_voice_root(),
                recovery_pkg=paths.recovery_pkg(),
                models_dir=_models_dir(),
                **company_from_file(paths.operator_file()),
                **masking_from_file(paths.operator_file()),
                **levels_from_file(paths.operator_file()),
                **relays_from_file(paths.operator_file()),
            ),
            company_file(chosen),
        )

    if chosen is Profile.DEV:
        DEV_DIR.mkdir(parents=True, exist_ok=True)
        return with_company(
            Settings(
                profile=chosen,
                chats_db=DEV_DIR / "chats.db",
                db_key=DEV_DB_KEY,
                log_file=DEV_DIR / "backend.log",
                backups_dir=DEV_DIR / "backups",
                engine_root=_engine_root(),
                voice_root=_voice_root(),
                recovery_pkg=DEV_DIR / "recovery.pkg",
                models_dir=DEV_DIR / "models",
                signing_seed=DEV_SIGNING_SEED,
                public_paths=frozenset({"/health", "/docs", "/openapi.json"}),
                docs_enabled=True,
                **company_from_file(DEV_DIR / OPERATOR_FILE),
                **masking_from_file(DEV_DIR / OPERATOR_FILE),
                **levels_from_file(DEV_DIR / OPERATOR_FILE),
                **relays_from_file(DEV_DIR / OPERATOR_FILE),
            ),
            company_file(chosen),
        )

    tmp = Path(tempfile.gettempdir()) / "aios-test"
    tmp.mkdir(exist_ok=True)
    return Settings(
        profile=chosen,
        chats_db=tmp / "chats-test.db",
        db_key=TEST_DB_KEY,
        log_file=None,
        backups_dir=tmp / "backups",
        engine_root=_engine_root(),
        voice_root=_voice_root(),
        recovery_pkg=tmp / "recovery-test.pkg",
        models_dir=tmp / "models",
        signing_seed=DEV_SIGNING_SEED,
    )
