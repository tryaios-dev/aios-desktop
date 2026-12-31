"""Windows 10 and 11: the platform AIOS ships for.

Data in %LOCALAPPDATA%\\AIOS, keys in Windows Credential Manager, hardware from the registry and
the Win32 API (``hardware``), child processes in a kill-on-close Job Object (``job``), and what
the Network security skill reads beyond connections and ports (``network``, ``network_logs``).
"""

import os
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from aios_common.platforms.base import ChildJob, Hardware, Platform
from aios_common.platforms.windows.hardware import GIB, hardware, ram_gb

if TYPE_CHECKING:
    from aios_common.platforms.link_firewall import LinkFirewall
    from aios_common.platforms.network import NetworkReader
    from aios_common.platforms.network_logs import NetworkLogs

__all__ = ["GIB", "WindowsPlatform", "ram_gb"]


class WindowsPlatform(Platform):
    id = "windows"
    shipped = True
    keyring_backend = "keyring.backends.Windows.WinVaultKeyring"
    exe_suffix = ".exe"
    orphan_parent_pid = None  # Windows does not re-parent: an orphan's parent is gone
    gpu_build = "vulkan"

    def data_dir(self) -> Path:
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
        return Path(base) / "AIOS"

    def operator_dir(self) -> Path:
        base = os.environ.get("ProgramData")
        if not base:
            base = str(Path(os.environ.get("SystemDrive", "C:") + "\\") / "ProgramData")
        return Path(base) / "AIOS"

    def installed_models_dir(self, program: Path) -> Path:
        """``<install folder>/models``, next to the program on the drive the user chose in the
        installer (backend.exe is ``<install folder>/resources/backend/backend.exe``). The
        installer keeps this folder on update (build/platforms/windows/installer/installer.nsh)."""
        return program.resolve().parents[2] / "models"

    def child_env(
        self, bin_dir: Path, temp_dir: Path, *, key_store: bool = False
    ) -> dict[str, str]:
        # Credential Manager needs nothing more in the environment: key_store changes nothing.
        root = os.environ["SystemRoot"]
        return {
            "SystemRoot": root,
            "PATH": f"{bin_dir};{root}\\System32",
            "TEMP": str(temp_dir),
            "TMP": str(temp_dir),
        }

    def kill_on_close_job(self) -> ChildJob:
        from aios_common.platforms.windows.job import KillOnCloseJob

        return KillOnCloseJob()

    def network_reader(self, own_pids: Iterable[int] = ()) -> "NetworkReader":
        from aios_common.platforms.windows.network import WindowsNetworkReader

        return WindowsNetworkReader(own_pids)

    def link_firewall(self, program: Path | None) -> "LinkFirewall":
        from aios_common.platforms.windows.link_firewall import WindowsLinkFirewall

        return WindowsLinkFirewall(program)

    def network_logs(self) -> "NetworkLogs":
        from aios_common.platforms.windows.network_logs import WindowsNetworkLogs

        return WindowsNetworkLogs()

    def hardware(self, disk: Path) -> Hardware:
        return hardware(disk)
