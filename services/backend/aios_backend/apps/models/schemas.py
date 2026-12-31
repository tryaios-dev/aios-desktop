"""Request and response bodies for the catalogue, installed models and hardware.

Field names follow the UI types CatalogueEntry, InstalledModel and Hardware
(apps/ui/src/lib/types.ts).
"""

from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, Field

Tier = Literal["small", "medium", "large"]


class DeviationApproval(BaseModel):
    reviewer: str
    date: str
    quality_threshold_result: str


class CatalogueEntryOut(BaseModel):
    entry_id: str
    name: str
    tier: Tier
    upstream_model: str
    upstream_revision: str
    source_weight_digest: str | None
    conversion_tool: str
    conversion_version: str
    quantisation_method: str
    artifact_digest: str
    size_bytes: int
    file_name: str
    licence: str
    licence_reference: str
    publisher: str
    pipeline: Literal["own", "third-party"]
    deviation_approval: DeviationApproval | None
    context_length: int
    min_ram_gb: int
    min_vram_gb: int
    mirror_url: str
    description: str
    # Optional: the entry this one is a newer version of ("A newer version of your AI model is out").
    replaces: str | None = None


class CatalogueOut(BaseModel):
    version: str
    signed: bool  # false until the signed catalogue exists (ticket I-01)
    entries: list[CatalogueEntryOut]


class InstalledModelOut(BaseModel):
    id: str
    catalogue_entry_id: str
    name: str
    file_path: str
    artifact_digest: str
    size_bytes: int
    context_length: int
    licence: str
    tier: Tier
    installed_at: datetime
    source: Literal["download", "offline"]


class ImportIn(BaseModel):
    """``path``: the .gguf file the user picked. ``entry_id``: the entry they chose it for."""

    path: str = Field(min_length=1, max_length=1024)
    entry_id: str | None = Field(default=None, max_length=64)


class PackageFile(BaseModel):
    """A model file that came with the installer (the offline package, MVP 10.1), not yet checked.
    ``entry_id``: the catalogue entry its size matches, if exactly one installable entry does."""

    file_name: str
    size_bytes: int
    entry_id: str | None


class PackageInstallIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)


class Gpu(BaseModel):
    name: str
    vram_gb: int
    driver_ok: bool


# The engine builds (build/targets.json): the CPU build everywhere, and the GPU build of the
# platform (Vulkan on Windows and Linux, Metal on macOS).
Build = Literal["cpu", "vulkan", "metal"]
BUILDS: tuple[Build, ...] = get_args(Build)


def as_build(value: str | None) -> Build | None:
    """A stored or reported build name as a ``Build``; None for anything else."""
    return next((b for b in BUILDS if b == value), None)


class BenchmarkOut(BaseModel):
    model_id: str
    engine: Build
    tokens_per_second: float
    time_to_first_token_ms: int
    run_at: datetime


class ModelFit(BaseModel):
    """How one catalogue model runs on this computer (apps/models/fit.py); the app shows it."""

    entry_id: str
    # well: fast enough | slowly: runs, but slower than the limits | no: does not fit
    fit: Literal["well", "slowly", "no"]
    runs_on: Literal["card", "split", "processor"] | None
    # Why it does not run well: no room on the drive or in memory, writes slower than the
    # app's "Slow" limit, the first word takes longer than about 10 s, or this computer has
    # less than the catalogue's minimum (it is not suggested, but can be chosen).
    reason: Literal["disk", "memory", "slow", "first_word", "minimum"] | None
    tokens_per_second: float | None  # writing speed
    first_word_s: float | None  # wait for the first word of a short answer, model loaded
    measured: bool  # the speed is this computer's speed test, not an estimate


class HardwareOut(BaseModel):
    cpu: str
    cores: int
    ram_gb: int
    gpu: Gpu | None
    free_disk_gb: int
    os: str
    recommended_tier: Tier | None
    # The one model AIOS suggests for this machine (catalogue entry id), or None.
    recommended_entry_id: str | None = None
    checked_at: datetime
    benchmark: BenchmarkOut | None = None  # the latest run on this machine
    memory: str | None = None  # memory type and speed, e.g. "DDR5-5600", if the firmware says
    # The graphics processor shares the system memory (Apple silicon): no memory of its own.
    unified_memory: bool = False
    models: list[ModelFit] = []  # every catalogue model on this computer


EngineStateName = Literal[
    "not_built",  # this build has no local engine
    "no_model",
    "not_started",
    "loading",
    "ready",
    "generating",
    "idle_unloaded",
    "failed",
]


class FallbackOut(BaseModel):
    occurred_at: datetime
    from_build: Build
    to_build: Build
    acknowledged: bool


class EngineStatus(BaseModel):
    """State of the local engine (llama-server). ``not_built`` until the engine module exists."""

    state: EngineStateName
    installed: int
    build: Build | None = None
    loaded_model_id: str | None = None
    fallback: FallbackOut | None = None


class ModelChoiceIn(BaseModel):
    """``model_id``: an installed model; omitted -> the default model, else the first installed."""

    model_id: str | None = Field(default=None, max_length=64)


class ModelChecks(BaseModel):
    """What the setup Verified step shows."""

    digest_matches: bool  # the installed file's SHA-256 equals the catalogue entry
    provenance_complete: bool  # upstream, conversion and quantisation are all recorded
    pipeline: Literal["own", "third-party"]
    deviation_approval: DeviationApproval | None


class InstalledModelDetail(InstalledModelOut):
    checks: ModelChecks


DownloadStatus = Literal["queued", "downloading", "paused", "verifying", "failed", "done"]


class DownloadState(BaseModel):
    entry_id: str
    status: DownloadStatus
    received_bytes: int
    total_bytes: int
    speed_bps: int
    error: str | None
    # Optional (added in 0.9.4 design review): the connection is down and AIOS is asking again.
    retrying: bool = False
    started_at: datetime


class DownloadStart(BaseModel):
    entry_id: str = Field(min_length=1, max_length=64)


class CatalogueCheckIn(BaseModel):
    """``manual``: the user pressed "Check now", allowed even while the automatic check is off."""

    manual: bool = False


class CatalogueCheckOut(BaseModel):
    version: str
    changed: bool
    checked_at: datetime
