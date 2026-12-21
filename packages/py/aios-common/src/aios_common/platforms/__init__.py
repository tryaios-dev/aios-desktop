"""Everything in the Python code that depends on the operating system, behind one interface.

Other code asks ``current()`` for paths, hardware, the expected key store and how to start a
child program, and never checks the OS itself (a test enforces this). Each OS is one module here
plus its entry in ``_BY_SYS_PLATFORM`` (docs/platforms.md).
"""

import sys
from functools import cache

from aios_common.platforms.base import ChildJob, Hardware, Platform, UnsupportedPlatform
from aios_common.platforms.flatpak import SANDBOX_INFO, FlatpakPlatform
from aios_common.platforms.generic import GenericPlatform
from aios_common.platforms.linux import LinuxPlatform
from aios_common.platforms.windows import WindowsPlatform

__all__ = [
    "ChildJob",
    "FlatpakPlatform",
    "GenericPlatform",
    "Hardware",
    "LinuxPlatform",
    "Platform",
    "UnsupportedPlatform",
    "WindowsPlatform",
    "current",
    "for_id",
    "require_shipped",
]

# sys.platform -> implementation. Add "darwin" here when that port exists.
_BY_SYS_PLATFORM: dict[str, type[Platform]] = {"win32": WindowsPlatform, "linux": LinuxPlatform}
_BY_ID: dict[str, type[Platform]] = {
    "windows": WindowsPlatform,
    "linux": LinuxPlatform,
    "linux-flatpak": FlatpakPlatform,
    "generic": GenericPlatform,
}


@cache
def current() -> Platform:
    """The platform this process runs on; the development fallback on an OS with no port."""
    if sys.platform == "linux" and SANDBOX_INFO.exists():
        return FlatpakPlatform()
    return _BY_SYS_PLATFORM.get(sys.platform, GenericPlatform)()


def for_id(platform_id: str) -> Platform:
    """A platform by id (tests, and code that must reason about another OS's layout)."""
    return _BY_ID[platform_id]()


def require_shipped(platform: Platform | None = None) -> Platform:
    """The current platform, or ``UnsupportedPlatform`` if AIOS does not ship for it."""
    chosen = platform or current()
    if not chosen.shipped:
        raise UnsupportedPlatform(f"AIOS does not ship for this operating system ({sys.platform})")
    return chosen
