"""The Windows firewall rule for the phone link (ADR 0023, VAL-09).

Windows blocks unrequested inbound traffic and shows no prompt to a program a standard user
starts: in the prototype the phone simply timed out. One rule fixes it: inbound, UDP,
``connector.exe`` only, from the local subnet only. Adding or removing it needs administrator
approval, asked through Windows' own prompt (``ShellExecuteEx`` "runas", as ADR 0020); declining
changes nothing. Reading whether it is there needs no rights (``netsh``).
"""

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from aios_common.platforms.link_firewall import LinkFirewall
from aios_common.platforms.windows_network_logs import (
    _ERROR_CANCELLED,
    _SEE_MASK_NOASYNC,
    _SEE_MASK_NOCLOSEPROCESS,
    _SW_HIDE,
    _WAIT_TIMEOUT,
    _ShellExecuteInfo,
    _win32,
)

RULE = "AIOS phone link"
SCRIPT = Path(__file__).with_name("link-firewall.ps1")
TIMEOUT_S = 5 * 60


def _system32(name: str) -> str:
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    return str(Path(root) / "System32" / name)


class WindowsLinkFirewall(LinkFirewall):
    def state(self) -> str:
        if self.program is None:
            return "not_needed"  # from source: no installed connector.exe to name
        found = subprocess.run(  # noqa: S603 - fixed program, fixed arguments
            [_system32("netsh.exe"), "advfirewall", "firewall", "show", "rule", f"name={RULE}"],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=20,
            check=False,
        )
        return "added" if found.returncode == 0 else "needed"

    def add(self) -> str:
        if self.program is None:
            return "not_needed"
        return self._elevated("Add")

    def remove(self) -> str:
        if self.program is None:
            return "not_needed"
        return self._elevated("Remove")

    def _elevated(self, mode: str) -> str:
        if sys.platform != "win32":  # pragma: no cover - Windows only
            return "not_needed"
        powershell = _system32("WindowsPowerShell\\v1.0\\powershell.exe")
        params = (
            f'-NoProfile -NonInteractive -NoLogo -ExecutionPolicy Bypass -File "{SCRIPT}" '
            f"-Mode {mode}"
        )
        if mode == "Add":
            params += f' -Program "{self.program}"'
        _, kernel, shell = _win32()
        info = _ShellExecuteInfo()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC
        info.lpVerb = "runas"
        info.lpFile = powershell
        info.lpParameters = params
        info.nShow = _SW_HIDE
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            if ctypes.get_last_error() == _ERROR_CANCELLED:
                return "declined"
            return self.state()
        if not info.hProcess:
            return self.state()
        try:
            deadline = time.monotonic() + TIMEOUT_S
            while kernel.WaitForSingleObject(info.hProcess, 500) == _WAIT_TIMEOUT:
                if time.monotonic() > deadline:
                    break
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        finally:
            kernel.CloseHandle(info.hProcess)
        return self.state()
