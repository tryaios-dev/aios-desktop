"""Request and response bodies for settings and the network allowlist (UI types Settings, AllowlistEntry)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class UpdateAvailable(BaseModel):
    version: str = Field(min_length=1, max_length=32)
    size_bytes: int = Field(ge=0)


class SettingsOut(BaseModel):
    update_check: bool
    catalogue_check: bool
    safe_mode_cpu: bool
    # Web search for the whole app (R1): off, Search the web cannot be switched on anywhere.
    allow_web_search: bool = True
    default_model_id: str | None
    # Voice: languages spoken, main first (Whisper codes); null until chosen.
    voice_languages: list[str] | None
    # My secure knowledge used automatically (whole-library spec R12): one switch for the app.
    knowledge_auto: bool = True
    # Results of the update check (Electron main) and catalogue check (models app); null until run.
    last_update_check: datetime | None
    last_catalogue_check: datetime | None
    update_available: UpdateAvailable | None
    app_version: str
    catalogue_version: str | None
    schema_version: int  # number of the newest applied migration


class SettingsPatch(BaseModel):
    """Only the fields sent change. ``default_model_id: null`` clears the default."""

    update_check: bool | None = None
    catalogue_check: bool | None = None
    safe_mode_cpu: bool | None = None
    allow_web_search: bool | None = None
    default_model_id: str | None = Field(default=None, min_length=1, max_length=100)
    # Empty list or null: no choice (Whisper's own guess, or the computer's languages).
    voice_languages: list[str] | None = Field(default=None, max_length=5)
    knowledge_auto: bool | None = None


class UpdateCheckIn(BaseModel):
    """What Electron main's updater found. ``null``: no update waiting.

    ``manual``: the user pressed "Check now", which is recorded even while the automatic
    check is switched off (Settings > General)."""

    update_available: UpdateAvailable | None
    manual: bool = False


class AllowlistEntry(BaseModel):
    id: str
    host: str
    port: int
    purpose: str
    # "search": a web search service, open only while it is linked and web search is allowed.
    kind: Literal["fixed", "configured", "linked", "search"]
    enabled: bool


class SupportBundleIn(BaseModel):
    """``path``: a folder (a file name is chosen) or a .zip file, chosen by Electron main."""

    path: str = Field(min_length=1, max_length=1024)


class SupportBundleOut(BaseModel):
    file_name: str
    path: str
    size_bytes: int
    file_count: int
    created_at: datetime


class DataPaths(BaseModel):
    root: str
    chats_db: str
    recovery_package: str
    models: str
    logs: str | None
    backups: str


class Licence(BaseModel):
    name: str
    role: str
    licence: str


class SystemInfo(BaseModel):
    app_version: str
    profile: Literal["desktop", "dev", "test"]
    schema_version: int
    data_paths: DataPaths
    licences: list[Licence]


# ------------------------------------------------------------------ prompt masking
class MaskingCategory(BaseModel):
    """One kind of private detail AIOS hides from linked third-party AI models."""

    id: str  # EMAIL, PHONE, IBAN, ... (the placeholder name)
    on: bool
    locked: bool  # passwords and secrets are always masked
    # always_hidden: never sent; default: hidden unless the person sends one; off: not hidden
    # unless switched on (company names, places, health, ages).
    group: Literal["always_hidden", "default", "off"] = "default"
    # Fixed by the organisation (operator.json): cannot be switched off or sent.
    by_organisation: bool = False


HealthCheck = Literal["off", "restricted", "all"]


class MaskingOut(BaseModel):
    categories: list[MaskingCategory]
    # Ask the local model for health details first: never, Restricted projects only, or always.
    health_check: HealthCheck
    # False when the operator switched prompt masking off (operator.json); nothing is masked.
    enabled: bool
    # The organisation's own always-hide words (operator.json), shown with a lock.
    organisation_hide: list[str] = Field(default_factory=list)


class NamesModelOut(BaseModel):
    """The better names model of prompt masking: installed or not, and its download. Without it
    AIOS finds names with the smaller model it comes with."""

    state: Literal["installed", "downloading", "failed", "not_installed"]
    received_bytes: int
    total_bytes: int
    error: str | None = None
    model: str


class MaskingPatch(BaseModel):
    """Categories to switch on (true) or off (false); omitted ones stay as they are."""

    categories: dict[str, bool] = Field(default_factory=dict, max_length=40)
    health_check: HealthCheck | None = None


class MaskingTermIn(BaseModel):
    term: str = Field(min_length=1, max_length=200)
    # hide: always hidden (client names, codenames); allow: never hidden (a public name).
    kind: Literal["hide", "allow"]


class MaskingTermOut(BaseModel):
    id: str
    workspace_id: str
    term: str
    kind: Literal["hide", "allow"]
    created_at: datetime
