"""Ubuntu Desktop 24.04 and 26.04 LTS, x86_64 (AIOS for Linux Requirements v1.0, B1 to B7, B10).

Data in ``$XDG_DATA_HOME/aios`` (else ``~/.local/share/aios``), private to the user (mode 0700,
umask 077). Keys in the login keyring through Secret Service, with no fallback. Hardware from
``/proc``, ``/sys`` and NVML. Children are started from one long-lived thread through
``setpriv --pdeathsig KILL``, so they die with the backend however it ends. Nothing here leaves
the machine.

``shipped`` stays False until the security review of the Linux rules (B14): until then the
installed app refuses to start on Linux, as it did before this port.
"""

import ctypes
import math
import os
import platform
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psutil

from aios_common.platforms.base import ChildJob, Hardware, Platform, physical_cores

GIB = 1024**3
#: util-linux, part of every Ubuntu install. Sets PR_SET_PDEATHSIG, then runs the program.
SETPRIV = "/usr/bin/setpriv"
DATA_FOLDER = "aios"
OPERATOR_DIR = Path("/etc/aios")
#: Processes that adopt an orphan: init (PID 1) and, in a desktop session, the user's systemd,
#: which is a child subreaper (B7).
ADOPTERS = frozenset({"systemd", "init"})
#: PCI vendor ids of graphics cards, as /sys/class/drm reports them.
VENDORS = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel"}
NVML_CLOCK_MEM = 2


class _ChildStarter:
    """Starts every child from one thread that lives as long as the backend (B6).

    PR_SET_PDEATHSIG fires when the *thread* that started the child ends, not only the process:
    a child started from a worker thread that later exits would be killed with it. One executor
    thread, never shut down, starts them all. ``preexec_fn`` is not used: it is not safe in a
    process with threads.
    """

    def __init__(self) -> None:
        self._pool: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()

    def start(self, argv: list[str], popen: dict[str, Any]) -> "subprocess.Popen[bytes]":
        with self._lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aios-children")
            pool = self._pool
        return pool.submit(_popen, argv, popen).result()


def _popen(argv: list[str], popen: dict[str, Any]) -> "subprocess.Popen[bytes]":
    return subprocess.Popen(argv, **popen)  # noqa: S603 - fixed programs, no shell


_starter = _ChildStarter()


class _TrackingJob(ChildJob):
    """Kills the children it was given when closed (orderly shutdown). If the backend ends any
    other way, the kernel sends each child SIGKILL (PR_SET_PDEATHSIG, ``child_launcher``)."""

    def __init__(self) -> None:
        self._procs: list[subprocess.Popen[bytes]] = []
        self._lock = threading.Lock()

    def assign(self, proc: "subprocess.Popen[bytes]") -> None:
        with self._lock:
            self._procs = [p for p in self._procs if p.poll() is None] + [proc]

    def close(self) -> None:
        with self._lock:
            procs, self._procs = self._procs, []
        for p in procs:
            if p.poll() is None:
                p.kill()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                pass


class LinuxPlatform(Platform):
    id = "linux"
    shipped = False  # B14: set True only after the security review of the Linux rules
    keyring_backend = "keyring.backends.SecretService.Keyring"
    exe_suffix = ""
    orphan_parent_pid = 1
    os_release = "/etc/os-release"
    #: Every child is run through this (B6): it asks for SIGKILL when its parent ends, then
    #: replaces itself with the program (same PID). No secret is ever in ``argv`` (IPC-30).
    child_launcher: tuple[str, ...] = (SETPRIV, "--pdeathsig", "KILL", "--")

    def data_dir(self) -> Path:
        base = os.environ.get("XDG_DATA_HOME", "")
        # The XDG spec ignores a relative path.
        root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".local/share"
        return root / DATA_FOLDER

    def operator_dir(self) -> Path:
        return OPERATOR_DIR

    def child_env(
        self, bin_dir: Path, temp_dir: Path, *, key_store: bool = False
    ) -> dict[str, str]:
        """Exactly the list in section 03: the program's own folder, and home, config, cache and
        temp in the private temporary folder. Never LLAMA_*, a proxy or the person's home. Only
        a child that reads the keyring itself (the evidence writer) gets the session bus."""
        env = {
            "PATH": str(bin_dir),
            "LD_LIBRARY_PATH": str(bin_dir),
            "HOME": str(temp_dir),
            "XDG_CONFIG_HOME": str(temp_dir),
            "XDG_CACHE_HOME": str(temp_dir),
            "TMPDIR": str(temp_dir),
        }
        bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
        if key_store and bus:
            env["DBUS_SESSION_BUS_ADDRESS"] = bus
        return env

    def kill_on_close_job(self) -> ChildJob:
        return _TrackingJob()

    def start_child(self, argv: list[str], **popen: Any) -> "subprocess.Popen[bytes]":
        popen.pop("creationflags", None)  # a Windows-only Popen option
        return _starter.start([*self.child_launcher, *argv], popen)

    def is_orphan_parent(self, parent: psutil.Process | None) -> bool:
        if parent is None or parent.pid == 1:
            return True
        try:
            return parent.name() in ADOPTERS and parent.uids().real == os.getuid()  # type: ignore[attr-defined,unused-ignore]  # not on Windows
        except psutil.Error:
            return False

    def installed_models_dir(self, program: Path) -> Path:
        # B10: the program sits in /opt, which the user cannot write; models go in the data folder.
        return self.data_dir() / "models"

    def secure_process(self) -> None:
        os.umask(0o077)  # R4: every file and folder the backend creates is private

    def make_private_dir(self, path: Path) -> None:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path, 0o700)  # also when an older run or another tool created it wider

    def hardware(self, disk: Path) -> Hardware:
        disk.mkdir(parents=True, exist_ok=True)
        total = mem_total_bytes(_read("/proc/meminfo"))
        gpu = _gpu()
        return Hardware(
            cpu=cpu_name(_read("/proc/cpuinfo")) or platform.machine() or "Unknown processor",
            cores=os.cpu_count() or 1,
            physical_cores=physical_cores(),
            ram_gb=ram_gb(total),
            gpu_name=gpu[0],
            vram_gb=gpu[1],
            gpu_driver_ok=gpu[2],
            free_disk_gb=shutil.disk_usage(disk).free // GIB,
            os=os_name(_read(self.os_release)),
            usable_ram_bytes=total,
            gpu_bandwidth_gbs=gpu[3],
        )


# ---- hardware helpers (pure functions are tested with sample files) ------------------------


def _read(path: str | Path) -> str:
    try:
        return Path(path).read_text("utf-8", "replace")
    except OSError:
        return ""


def mem_total_bytes(meminfo: str) -> int:
    """``MemTotal:  16314544 kB`` -> bytes; 0 if missing."""
    for line in meminfo.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) * 1024
    return 0


def ram_gb(total_bytes: int) -> int:
    """B4: rounded up to a whole GB. The kernel keeps some memory for itself and the built-in
    graphics, so an 8 GB computer reports about 7.6 GiB; it still counts as 8."""
    return math.ceil(total_bytes / GIB) if total_bytes > 0 else 0


def cpu_name(cpuinfo: str) -> str | None:
    for line in cpuinfo.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "model name" and value.strip():
            return " ".join(value.split())
    return None


def os_name(os_release: str) -> str:
    """``PRETTY_NAME="Ubuntu 24.04.1 LTS"`` -> ``Ubuntu 24.04.1 LTS``."""
    for line in os_release.splitlines():
        if line.startswith("PRETTY_NAME="):
            name = line.partition("=")[2].strip().strip('"').strip()
            if name:
                return name
    return f"Linux {platform.release()}".strip()


def drm_cards(drm: Path = Path("/sys/class/drm")) -> list[tuple[str, int | None, bool]]:
    """Graphics cards under /sys/class/drm: (name, VRAM bytes if the driver says, driver bound).
    The name is the driver's product name if it gives one (amdgpu), else the vendor's.
    Connector entries (``card0-HDMI-A-1``) and render nodes are skipped."""
    cards: list[tuple[str, int | None, bool]] = []
    for card in sorted(drm.glob("card[0-9]*")):
        if "-" in card.name:
            continue
        device = card / "device"
        vendor = VENDORS.get(_read(device / "vendor").strip())
        if vendor is None:
            continue
        vram = _read(device / "mem_info_vram_total").strip()  # amdgpu reports it
        name = _read(device / "product_name").strip() or f"{vendor} graphics"
        cards.append((name, int(vram) if vram.isdigit() else None, (device / "driver").exists()))
    return cards


def _gpu() -> tuple[str | None, int | None, bool, float | None]:
    """The card with the most memory: name, VRAM in GB, driver bound, NVIDIA memory bandwidth."""
    nvidia = _nvml()
    if nvidia is not None:
        nv_name, nv_vram, bandwidth = nvidia
        return nv_name, round(nv_vram / GIB) if nv_vram else None, True, bandwidth
    cards = drm_cards()
    if not cards:
        return None, None, False, None
    name, vram, driver_ok = max(cards, key=lambda c: c[1] or 0)
    return name, round(vram / GIB) if vram else None, driver_ok, None


class _NvmlMemory(ctypes.Structure):
    _fields_ = (
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    )


def _nvml() -> tuple[str, int, float | None] | None:
    """The NVIDIA card with the most memory, from the driver's NVML; None without the driver.

    NVML ships with the NVIDIA driver in the system library folder; it is loaded by its soname,
    which the dynamic linker resolves only from the system folders (the backend gets no
    LD_LIBRARY_PATH)."""
    try:
        nvml = ctypes.CDLL("libnvidia-ml.so.1")
    except OSError:
        return None
    if nvml.nvmlInit_v2() != 0:
        return None
    best: tuple[str, int, float | None] | None = None
    try:
        count = ctypes.c_uint(0)
        if nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
            return None
        for i in range(count.value):
            handle = ctypes.c_void_p()
            if nvml.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(handle)) != 0:
                continue
            name = ctypes.create_string_buffer(96)
            memory = _NvmlMemory()
            if nvml.nvmlDeviceGetName(handle, name, 96) != 0:
                continue
            if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)) != 0:
                continue
            width, clock = ctypes.c_uint(0), ctypes.c_uint(0)
            bandwidth = None
            if (
                nvml.nvmlDeviceGetMemoryBusWidth(handle, ctypes.byref(width)) == 0
                and nvml.nvmlDeviceGetMaxClockInfo(handle, NVML_CLOCK_MEM, ctypes.byref(clock)) == 0
            ):
                bandwidth = width.value / 8 * clock.value * 2 / 1000 or None
            if best is None or memory.total > best[1]:
                best = (name.value.decode("utf-8", "replace"), int(memory.total), bandwidth)
    finally:
        nvml.nvmlShutdown()
    return best
