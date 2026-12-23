"""What POSIX systems share (ADR 0023): how child programs are started. macOS and the
development fallback use it; Linux has its own (``linux``: library path and session bus).

A child (the engine, the evidence writer) gets an environment built from scratch (IPC-32): its
own folder and the system folders on PATH, and home, config, cache and temp all in a private
folder, so no setting of the user's reaches it. Its libraries are found through the rpath it was
built with, never through the environment. An orphaned child is re-parented to init (pid 1).
"""

from abc import ABC
from pathlib import Path

from aios_common.platforms.base import Platform


class PosixPlatform(Platform, ABC):
    orphan_parent_pid: int | None = 1

    def child_env(
        self, bin_dir: Path, temp_dir: Path, *, key_store: bool = False
    ) -> dict[str, str]:
        return {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(temp_dir),
            "XDG_CONFIG_HOME": str(temp_dir),
            "XDG_CACHE_HOME": str(temp_dir),
            "TMPDIR": str(temp_dir),
        }
