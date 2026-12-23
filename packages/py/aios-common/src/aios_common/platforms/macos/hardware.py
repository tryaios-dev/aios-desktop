"""Apple silicon hardware, read with sysctl through the C library (no program is started).

The graphics processor shares the system memory (unified memory): there is no separate card
memory, and the memory bandwidth is the graphics processor's too. Imports on other OSes (for
tests); the readers return nothing there.
"""

import ctypes
import ctypes.util
import os
import platform
import shutil
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path

from aios_common.platforms.base import Hardware, physical_cores

GIB = 1024**3

# Peak memory bandwidth in GB/s of each Apple silicon chip, from Apple's published specifications.
# Where Apple sells one chip name in two memory configurations, the lower figure is used, so speed
# estimates err on the slow side. A chip not listed reports no bandwidth.
BANDWIDTH_GBS: dict[str, float] = {
    "Apple M1": 68.25,
    "Apple M1 Pro": 200.0,
    "Apple M1 Max": 400.0,
    "Apple M1 Ultra": 800.0,
    "Apple M2": 100.0,
    "Apple M2 Pro": 200.0,
    "Apple M2 Max": 400.0,
    "Apple M2 Ultra": 800.0,
    "Apple M3": 100.0,
    "Apple M3 Pro": 150.0,
    "Apple M3 Max": 300.0,
    "Apple M3 Ultra": 819.0,
    "Apple M4": 120.0,
    "Apple M4 Pro": 273.0,
    "Apple M4 Max": 410.0,
    "Apple M5": 153.0,
    "Apple M5 Pro": 307.0,
    "Apple M5 Max": 460.0,
}


@cache
def _libc() -> ctypes.CDLL | None:
    if sys.platform != "darwin":
        return None
    name = ctypes.util.find_library("c")
    return ctypes.CDLL(name) if name else None


def sysctl_bytes(name: str) -> bytes | None:
    """The raw value of a sysctl name, None if it cannot be read."""
    libc = _libc()
    if libc is None:
        return None
    key = name.encode()
    size = ctypes.c_size_t(0)
    if libc.sysctlbyname(key, None, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        return None
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctlbyname(key, buf, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        return None
    return buf.raw[: size.value]


def sysctl_str(name: str) -> str | None:
    raw = sysctl_bytes(name)
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip() if raw else None


def sysctl_int(name: str) -> int | None:
    raw = sysctl_bytes(name)
    return int.from_bytes(raw, sys.byteorder) if raw and len(raw) in (4, 8) else None


def hardware(
    disk: Path,
    read_str: Callable[[str], str | None] = sysctl_str,
    read_int: Callable[[str], int | None] = sysctl_int,
) -> Hardware:
    """This Mac's hardware. ``disk``: a folder on the drive models are stored on. ``read_str``
    and ``read_int`` read sysctl names (replaced in tests)."""
    disk.mkdir(parents=True, exist_ok=True)
    chip = read_str("machdep.cpu.brand_string") or platform.machine() or "Unknown processor"
    memory = read_int("hw.memsize") or 0
    bandwidth = BANDWIDTH_GBS.get(chip)
    return Hardware(
        cpu=chip,
        cores=os.cpu_count() or 1,
        physical_cores=read_int("hw.physicalcpu") or physical_cores(),
        ram_gb=round(memory / GIB),
        # The graphics processor is part of the chip and uses the system memory.
        gpu_name=f"{chip} graphics" if chip.startswith("Apple ") else None,
        vram_gb=None,
        gpu_driver_ok=chip.startswith("Apple "),  # Metal is part of macOS on Apple silicon
        free_disk_gb=shutil.disk_usage(disk).free // GIB,
        os=os_name(read_str("kern.osproductversion")),
        usable_ram_bytes=memory,
        memory_bandwidth_gbs=bandwidth,
        gpu_bandwidth_gbs=bandwidth,
    )


def os_name(version: str | None) -> str:
    return f"macOS {version}" if version else "macOS"
