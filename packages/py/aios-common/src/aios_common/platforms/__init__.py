"""Everything in the Python code that depends on the operating system, behind one interface.

Other code asks ``current()`` for paths, hardware, the expected key store and how to start a
child program, and never checks the OS itself (a test enforces this). Each OS is one package
here plus its entry in ``_BY_SYS_PLATFORM`` (docs/platforms.md).
"""

import sys
from functools import cache

from aios_common.platforms.base import ChildJob, Hardware, Platform, UnsupportedPlatform
from aios_common.platforms.generic import GenericPlatform
from aios_common.platforms.linux import LinuxPlatform
from aios_common.platforms.macos import MacOSPlatform
from aios_common.platforms.posix import PosixPlatform
from aios_common.platforms.windows import WindowsPlatform

__all__ = [
    "ChildJob",
    "GenericPlatform",
    "Hardware",
    "LinuxPlatform",
    "MacOSPlatform",
    "Platform",
    "PosixPlatform",
    "UnsupportedPlatform",
    "WindowsPlatform",
    "current",
    "for_id",
    "require_shipped",
]

# sys.platform -> implementation.
_BY_SYS_PLATFORM: dict[str, type[Platform]] = {
    "win32": WindowsPlatform,
    "darwin": MacOSPlatform,
    "linux": LinuxPlatform,
}
_BY_ID: dict[str, type[Platform]] = {
    "windows": WindowsPlatform,
    "macos": MacOSPlatform,
    "linux": LinuxPlatform,
    "generic": GenericPlatform,
}


@cache
def current() -> Platform:
    """The platform this process runs on; the development fallback on an OS with no port."""
    return _BY_SYS_PLATFORM.get(sys.platform, GenericPlatform)()


def for_id(platform_id: str) -> Platform:
    """A platform by id (tests, and code that must reason about another OS's layout)."""
    return _BY_ID[platform_id]()


def require_shipped(platform: Platform | None = None, *, test_build: bool = False) -> Platform:
    """The current platform, or ``UnsupportedPlatform`` if AIOS does not ship for it.
    ``test_build``: the installed app is marked as a test build of a port (ADR 0024). It may start
    on an OS that does not ship yet, where the platform allows test builds: the mark is only a
    file in the package, so it does not decide alone."""
    chosen = platform or current()
    if not chosen.shipped and not (test_build and chosen.allows_test_builds):
        raise UnsupportedPlatform(f"AIOS does not ship for this operating system ({sys.platform})")
    return chosen
