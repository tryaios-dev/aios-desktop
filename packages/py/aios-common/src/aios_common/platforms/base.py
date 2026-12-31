"""What every operating system must provide, as one interface.

Each OS is one package next to ``windows/`` (``macos/``, ``linux/``) that implements
:class:`Platform`, registered in ``__init__.py`` and marked ``shipped`` once it has passed the
release checks (docs/platforms.md). No other backend code changes.
"""

import subprocess
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

if TYPE_CHECKING:
    from aios_common.platforms.link_firewall import LinkFirewall
    from aios_common.platforms.network import NetworkReader
    from aios_common.platforms.network_logs import NetworkLogs


class UnsupportedPlatform(RuntimeError):
    """The shipped app was started on an OS that AIOS does not ship for."""


@dataclass(frozen=True)
class Hardware:
    cpu: str
    cores: int
    ram_gb: int
    gpu_name: str | None
    vram_gb: int | None
    gpu_driver_ok: bool
    free_disk_gb: int
    os: str
    # What Windows (or the OS) can use: installed memory minus what the firmware and built-in
    # graphics keep. Installed memory (``ram_gb``) is only for the 8 GB minimum.
    usable_ram_bytes: int = 0
    # The memory's type and speed ("DDR5-5600") and peak bandwidth in GB/s, None if unknown.
    memory_label: str | None = None
    memory_bandwidth_gbs: float | None = None
    # The graphics card's memory bandwidth in GB/s, None if unknown.
    gpu_bandwidth_gbs: float | None = None
    # Physical processor cores (``cores`` counts logical processors); 0 if unknown.
    physical_cores: int = 0


def physical_cores() -> int:
    """Physical cores, 0 if the OS does not say. A laptop usually runs two threads on each
    core; a virtual machine often gives one thread per core."""
    try:
        return psutil.cpu_count(logical=False) or 0
    except Exception:  # an OS psutil cannot read: counted from the logical processors later
        return 0


class ChildJob:
    """Ties child processes (the engine) to this process's life. Base: does nothing."""

    def assign(self, proc: "subprocess.Popen[bytes]") -> None:
        """Kill ``proc`` when the job is closed or this process ends."""

    def close(self) -> None:
        """Kill every assigned process that is still running."""


class Platform(ABC):
    #: Stable id, also used by the UI and the build ("windows", later e.g. "macos", "linux").
    id: str
    #: True only for an OS AIOS ships for. A non-shipped platform may run dev tools and CI only.
    shipped: bool
    #: True where a package marked as a test build may start before the OS ships (ADR 0024; as
    #: ``test_build`` in build/targets.json). Elsewhere the mark in the package changes nothing.
    allows_test_builds: bool = False
    #: ``module.Class`` of the keyring backend the shipped app must use (no plaintext fallback).
    keyring_backend: str | None
    #: Appended to program names, e.g. ``llama-server`` + ``.exe``.
    exe_suffix: str = ""
    #: PID an orphaned child is re-parented to (POSIX: init). None: its parent shows as gone.
    orphan_parent_pid: int | None = 1
    #: The engine build that runs on the graphics card here: "vulkan", or "metal" on macOS.
    #: The CPU build ("cpu") exists everywhere. Same names as build/targets.json.
    gpu_build: str = "vulkan"
    #: True where every device the GPU build lists shares the system memory (the chip's own
    #: graphics), so its free memory is not on top of the computer's. False: no device does.
    #: None: it depends on the device, and the engine's start-up lines say (Vulkan's ``uma``).
    gpu_shares_memory: bool | None = None

    @abstractmethod
    def data_dir(self) -> Path:
        """Per-user folder for AIOS data (database, recovery package, models, logs)."""

    @abstractmethod
    def operator_dir(self) -> Path:
        """Machine-wide folder for settings an operator sets for every user of this computer
        (the Company AI server, G-06). Never holds a secret: keys stay in the OS key store."""

    def installed_models_dir(self, program: Path) -> Path:
        """Where the installed app keeps downloaded models; ``program`` is the installed
        backend program. Base: the per-user data folder (an app bundle or a system install
        folder cannot be written to)."""
        return self.data_dir() / "models"

    @abstractmethod
    def hardware(self, disk: Path) -> Hardware:
        """This machine's hardware. ``disk``: a folder on the drive models are stored on."""

    @abstractmethod
    def child_env(
        self, bin_dir: Path, temp_dir: Path, *, key_store: bool = False
    ) -> dict[str, str]:
        """The whole environment for a child program, built from scratch (IPC-32): only what
        the OS needs to run ``bin_dir``'s program, with temp and config in ``temp_dir``.
        ``key_store``: the child reads the OS key store itself (the evidence writer)."""

    def kill_on_close_job(self) -> ChildJob:
        """A job whose processes die with this process (IPC-50). Base: none."""
        return ChildJob()

    def network_reader(self, own_pids: Iterable[int] = ()) -> "NetworkReader":
        """What the Network security skill reads (connections, listening ports, firewall,
        shared folders), never with administrator rights. ``own_pids``: AIOS's own processes,
        shown as one program. Base: connections and ports only."""
        from aios_common.platforms.network import NetworkReader

        return NetworkReader(own_pids)

    def start_child(self, argv: list[str], **popen: Any) -> "subprocess.Popen[bytes]":
        """Start a child program (engine, voice engine, evidence writer). Where the OS ties a
        child to its parent only at start (Linux, IPC-50), the platform does that here."""
        return subprocess.Popen(argv, **popen)  # noqa: S603 - callers pass fixed programs

    def is_orphan_parent(self, parent: "psutil.Process | None") -> bool:
        """True if a child whose parent is ``parent`` was left behind (IPC-52): its parent is
        gone, or it was re-parented to the process that adopts orphans on this OS."""
        if parent is None:
            return True
        return self.orphan_parent_pid is not None and parent.pid == self.orphan_parent_pid

    def secure_process(self) -> None:  # noqa: B027 - optional hook, empty by default
        """Run once at the start of the shipped backend, before anything is written: files it
        creates are private to the user where the OS needs telling. Base: nothing to do."""

    def make_private_dir(self, path: Path) -> None:
        """Create the per-user data folder (and parents) so only this user can open it."""
        path.mkdir(parents=True, exist_ok=True)

    def link_firewall(self, program: Path | None) -> "LinkFirewall":
        """The firewall rule the phone link needs (ADR 0023): ``program`` is the installed
        connector, None when it runs from source. Base: no rule is needed."""
        from aios_common.platforms.link_firewall import LinkFirewall

        return LinkFirewall(program)

    def network_logs(self) -> "NetworkLogs":
        """Network security version 2: administrator mode and the logs the OS itself writes
        (failed sign-ins, the activity log), read without administrator
        rights once the person approved. Base: none."""
        from aios_common.platforms.network_logs import NetworkLogs

        return NetworkLogs()
