"""Network security version 2 on Windows: administrator mode and reading Windows' own logs.

* Administrator mode: ``network-admin.ps1`` runs elevated, once, after the person approves
  Windows' prompt (``ShellExecuteEx`` with "runas"; declining the prompt changes nothing). It
  writes what it changed to the registry, ``HKLM\\SOFTWARE\\AIOS\\NetworkSecurity`` (value
  ``Changes``), which only administrators can make or change and everyone can read; switching off
  runs it again with "Off".
* Reading, as a standard user (R9): failed sign-ins (Security log, 4625) and Sysmon's log (events
  3 and 22) through ``network-logs.ps1``, from the record after the last one read.

Nothing is logged here: addresses and program names are Restricted data (R4).
"""

import ctypes
import json
import os
import sys
import threading
import time
from collections.abc import Mapping
from ctypes import wintypes
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, cast, get_args

from aios_common.platforms.network import MAX_TEXT, place_of
from aios_common.platforms.network_logs import (
    MAX_EVENTS,
    SOURCES,
    AdminError,
    AdminState,
    Contact,
    FailedSignIn,
    LogReading,
    LogUnchecked,
    Lookup,
    NetworkLogs,
    Source,
    SourceState,
)
from aios_common.platforms.windows_network import run_powershell

HERE = Path(__file__).parent
ADMIN_SCRIPT = HERE / "network-admin.ps1"
LOGS_SCRIPT = HERE / "network-logs.ps1"
# The approval and the changes: enabling Sysmon can take minutes on a slow disk.
ADMIN_TIMEOUT_S = 15 * 60
_SOURCE_STATES = frozenset(get_args(SourceState))
_ERROR_CANCELLED = 1223  # the person closed the prompt or said no


RECORD_KEY = "SOFTWARE\\AIOS\\NetworkSecurity"


def read_record(key: str = RECORD_KEY) -> Any:
    """The record ``network-admin.ps1`` keeps under HKLM, parsed; None if there is none."""
    if sys.platform != "win32":  # pragma: no cover - Windows only
        return None
    import winreg

    access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, access) as handle:
            value, kind = winreg.QueryValueEx(handle, "Changes")
    except OSError:
        return None
    if kind != winreg.REG_SZ or not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def parse_state(raw: Any) -> AdminState:
    """The record ``network-admin.ps1`` wrote, as AdminState. Anything odd counts as off."""
    if not isinstance(raw, dict) or raw.get("on") is not True:
        return AdminState(False, {})
    sources_raw = raw.get("sources")
    found: dict[str, Any] = sources_raw if isinstance(sources_raw, dict) else {}
    sources: dict[Source, SourceState] = {}
    for source in SOURCES:
        value = found.get(source)
        sources[source] = cast(SourceState, value) if value in _SOURCE_STATES else "failed"
    return AdminState(True, sources, _when(raw.get("at")))


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _str(value: Any) -> str | None:
    return value[:MAX_TEXT] if isinstance(value, str) and value and value != "-" else None


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _program(image: Any) -> tuple[str | None, str]:
    path = _str(image)
    return path, (PureWindowsPath(path).name if path else "unknown")


def parse_logs(data: Mapping[str, Any], cursors: Mapping[str, str]) -> LogReading:
    """``network-logs.ps1``'s answer (sign-ins and Sysmon) as a LogReading. Anything missing or
    odd counts as not read."""
    out_cursors = dict(cursors)
    unchecked: list[LogUnchecked] = []
    more: list[Source] = []

    sign_ins: tuple[FailedSignIn, ...] | None = None
    if "sign_ins_error" in data or not isinstance(data.get("sign_ins"), list | dict | None):
        unchecked.append(LogUnchecked("sign_ins", _reason(data.get("sign_ins_error"))))
    else:
        found = []
        for e in _list(data.get("sign_ins")):
            at = _when(e.get("at")) if isinstance(e, dict) else None
            if at is None or not isinstance(e.get("type"), int):
                continue
            address = _str(e.get("address"))
            place = place_of(address) if address else None
            found.append(
                FailedSignIn(
                    at,
                    e["type"],
                    address if place is not None else None,
                    _str(e.get("workstation")),
                    place,
                    e.get("unknown_account") is True,
                )
            )
        sign_ins = tuple(found)
        _cursor(data, "sign_ins", out_cursors)
        if data.get("sign_ins_more") is True:
            more.append("sign_ins")

    contacts: tuple[Contact, ...] | None = None
    lookups: tuple[Lookup, ...] | None = None
    if "activity_log_error" in data:
        unchecked.append(LogUnchecked("activity_log", _reason(data.get("activity_log_error"))))
    else:
        c_found: list[Contact] = []
        l_found: list[Lookup] = []
        for e in _list(data.get("activity_log")):
            at = _when(e.get("at")) if isinstance(e, dict) else None
            if at is None:
                continue
            path, name = _program(e.get("image"))
            if e.get("kind") == "contact":
                address = _str(e.get("address"))
                port = e.get("port")
                place = place_of(address) if address else None
                if address and place is not None and isinstance(port, int):
                    c_found.append(Contact(at, path, name, address, port, place))
            elif e.get("kind") == "lookup":
                site = _str(e.get("name"))
                if site:
                    l_found.append(Lookup(at, path, name, site, _addresses(e.get("results"))))
        contacts, lookups = tuple(c_found), tuple(l_found)
        _cursor(data, "activity_log", out_cursors)
        if data.get("activity_log_more") is True:
            more.append("activity_log")
    return LogReading(sign_ins, contacts, lookups, out_cursors, tuple(unchecked), tuple(more))


def _reason(value: Any) -> Any:
    return value if value in ("access_denied", "not_on") else "failed"


def _cursor(data: Mapping[str, Any], name: str, cursors: dict[str, str]) -> None:
    last = data.get(f"{name}_last")
    if isinstance(last, str) and last.isdigit():
        cursors[name] = last


def _addresses(results: Any) -> tuple[str, ...]:
    """Sysmon's QueryResults ("type:  5 cdn.example;::ffff:93.184.216.34;") as addresses."""
    out = []
    for part in str(results or "").split(";"):
        part = part.strip()
        if not part or part.startswith("type:"):
            continue
        address = part.removeprefix("::ffff:")
        if place_of(address) is not None and any(ch.isdigit() for ch in address):
            out.append(address[:64])
    return tuple(out[:20])


class WindowsNetworkLogs(NetworkLogs):
    def __init__(self, key: str = RECORD_KEY) -> None:
        self.key = key

    def state(self) -> AdminState:
        return parse_state(read_record(self.key))

    def turn_on(self, stop: threading.Event) -> AdminState:
        _elevated("On", stop)
        state = self.state()
        if not state.on:
            raise AdminError("failed")
        return state

    def turn_off(self, stop: threading.Event) -> AdminState:
        _elevated("Off", stop)
        state = self.state()
        if state.on:
            raise AdminError("failed")
        return state

    def read(self, cursors: Mapping[str, str], stop: threading.Event) -> LogReading:
        if not self.state().on:
            return LogReading(
                None,
                None,
                None,
                dict(cursors),
                tuple(LogUnchecked(s, "not_on") for s in SOURCES),
            )
        wanted = {k: v for k, v in cursors.items() if k in SOURCES}
        raw, reason = run_powershell(
            json.dumps({**wanted, "max": MAX_EVENTS}), stop, script=LOGS_SCRIPT
        )
        if raw is None:
            return LogReading(
                None,
                None,
                None,
                dict(cursors),
                tuple(LogUnchecked(s, reason) for s in SOURCES),
            )
        return parse_logs(raw, cursors)


# ---- the approval ------------------------------------------------------------------------------
class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


_SEE_MASK_NOCLOSEPROCESS = 0x40
_SEE_MASK_NOASYNC = 0x100
_SW_HIDE = 0
_WAIT_TIMEOUT = 0x102


def _win32() -> tuple[Any, Any, Any]:
    """advapi32, kernel32 and shell32 with their prototypes declared: without them ctypes passes
    a handle as a 32-bit int, and on 64-bit Windows the call gets a broken handle."""
    if sys.platform != "win32":  # pragma: no cover - Windows only
        raise AdminError("not_this_os")
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    advapi.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    shell.ShellExecuteExW.restype = wintypes.BOOL
    return advapi, kernel, shell


def _user_sid() -> str:
    """The person running AIOS, as a SID, read from this process's own token."""
    if sys.platform != "win32":  # pragma: no cover - Windows only
        raise AdminError("not_this_os")
    advapi, kernel, _ = _win32()
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise AdminError("failed", f"token:{ctypes.get_last_error()}")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise AdminError("failed", f"token_user:{ctypes.get_last_error()}")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER.User.Sid
        text = wintypes.LPWSTR()
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise AdminError("failed", f"sid:{ctypes.get_last_error()}")
        try:
            return str(text.value)
        finally:
            kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    finally:
        kernel.CloseHandle(token)


def _elevated(mode: str, stop: threading.Event) -> None:
    """Run the administrator script with Windows' prompt, and wait for it to end."""
    if sys.platform != "win32":  # pragma: no cover - Windows only
        raise AdminError("not_this_os")
    sid = _user_sid()
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    powershell = str(Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    params = (
        f'-NoProfile -NonInteractive -NoLogo -ExecutionPolicy Bypass -File "{ADMIN_SCRIPT}" '
        f"-Mode {mode} -UserSid {sid}"
    )
    _, kernel, shell = _win32()
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC
    info.lpVerb = "runas"
    info.lpFile = powershell
    info.lpParameters = params
    info.nShow = _SW_HIDE
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == _ERROR_CANCELLED:
            raise AdminError("declined")
        raise AdminError("failed", f"shell_execute:{error}")
    if not info.hProcess:
        raise AdminError("failed", "no_process")
    try:
        deadline = time.monotonic() + ADMIN_TIMEOUT_S
        # The changes are not stopped half-way once approved: a half-made change is worse.
        while kernel.WaitForSingleObject(info.hProcess, 500) == _WAIT_TIMEOUT:
            if time.monotonic() > deadline:
                raise AdminError("timeout")
        code = wintypes.DWORD()
        kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        if code.value != 0:
            raise AdminError("failed", f"exit:{code.value}")
    finally:
        kernel.CloseHandle(info.hProcess)
