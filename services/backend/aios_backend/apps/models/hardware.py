"""This machine's hardware (from the platform layer and the engine) as ``fit.py`` needs it.

Reading the hardware is OS-specific and lives in ``aios_common.platforms``; the graphics card's
free memory comes from the engine's GPU build (``--list-devices``), so it is what the engine
itself will see. Choosing the model is ``fit.py``, the same on every OS.
"""

from pathlib import Path

from aios_backend.apps.models.engine import GpuDevice
from aios_backend.apps.models.fit import Machine
from aios_backend.apps.models.models import HardwareProfile
from aios_common.platforms import Hardware, current

GIB = 1024**3

__all__ = ["Hardware", "card", "detect", "machine", "shares_memory"]


def detect(disk: Path) -> Hardware:
    """``disk``: a folder on the drive models are stored on (created if missing)."""
    return current().hardware(disk)


def shares_memory() -> bool:
    """This computer's graphics processor uses the system memory (Apple silicon). It is a fact
    about the OS and chip AIOS runs on, so the platform layer says it and chats.db does not."""
    return current().gpu_shares_memory is True


def card(devices: list[GpuDevice]) -> tuple[int, int, bool]:
    """(free bytes, total bytes, built-in graphics) of the device the engine offloads most to:
    the separate card with the most free memory, else built-in graphics. A device is a separate
    card only when the engine says so ("uma: 0"); if it does not say, it counts as built in, so
    an unknown device never makes a model look faster than it is. (0, 0, True) with no device."""
    if not devices:
        return 0, 0, True
    separate = [d for d in devices if d.integrated is False]
    best = max(separate or devices, key=lambda d: d.free_bytes)
    return best.free_bytes, best.total_bytes, best.integrated is not False


def machine(row: HardwareProfile) -> Machine:
    """The saved profile as fit.py's input. Built-in graphics share system memory, so they count
    as no card, and so does a device not known to be a separate card, except with unified memory
    (Apple silicon), where the graphics processor is how the engine runs fast and its free memory
    is what the OS lets it use of the shared memory. A card the engine's GPU build did not list (no
    working driver, safe mode) has no free memory recorded, so it counts as no card too."""
    unified = shares_memory()
    card = row.card_integrated is False or unified
    return Machine(
        ram_gb=row.ram_gb,
        usable_ram_bytes=row.usable_ram_bytes or row.ram_gb * GIB,
        free_disk_gb=row.free_disk_gb,
        # Two threads a core when the OS does not say (most laptops); a VM often has one.
        cores=row.physical_cores or max(1, row.cores // 2),
        memory_gbs=row.memory_bandwidth_gbs,
        card_free_bytes=(row.card_free_bytes or 0) if card else 0,
        card_gbs=row.gpu_bandwidth_gbs,
        card_total_bytes=(row.card_total_bytes or 0) if card else 0,
        unified=unified,
    )
